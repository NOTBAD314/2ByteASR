"""Run one isolated 1080p60 native-effect export and measure actual mux packets.

Example from the source root:
    python scripts/benchmark_gpu_effect_windows.py --case flv --seconds 20 --output ../../tmp/flv-trial

The output directory must be new. Synthetic media creation precedes the timer.
The timed call includes planning, FLV indexing, shader preparation, workers, audio,
mux, validation and publication. --reference uses the software reference compositor.
"""
import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


class PacketClock:
    """A distinct loopback port per encoder prevents concurrent text records interleaving."""
    def __init__(self):
        self.receivers = {}
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.thread = None
        self.gpu = False
        self.cpu_pipe = False
        self.cuda = False

    def trace(self, event, value):
        if event == 'command_created':
            command = value
        elif event == 'parallel_video_command':
            command = value['command']
        else:
            return
        self.gpu |= any('libplacebo=' in str(word) for word in command)
        self.cuda |= 'nut' in command and 'copy' in command and 'pipe:0' in command
        self.cpu_pipe |= 'pipe:0' in command and not self.cuda
        with self.lock:
            while '-stats_mux_pre:v:0' in command:
                i=command.index('-stats_mux_pre:v:0')
                del command[i:i+4]
            positions = [i for i,word in enumerate(command[:-1])
                         if word=='-c:v' and command[i+1]=='h264_nvenc']
            for i in reversed(positions):
                channel=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
                channel.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,1024**2)
                channel.bind(('127.0.0.1',0))
                self.receivers[channel]=[]
                url=f'udp://127.0.0.1:{channel.getsockname()[1]}?pkt_size=256'
                command[i:i]=['-stats_mux_pre:v:0',url,'-stats_mux_pre_fmt:v:0','{n}']
            if positions and self.thread is None:
                self.thread=threading.Thread(target=self.read,daemon=True)
                self.thread.start()

    def read(self):
        while True:
            with self.lock:
                channels=list(self.receivers)
            ready=select.select(channels,[],[],.05)[0]
            if not ready and self.stopped.is_set():
                return
            for channel in ready:
                data=channel.recv(8192)
                at=time.perf_counter()
                self.receivers[channel].extend((int(n),at) for n in data.splitlines() if n.isdigit())

    def close(self):
        self.stopped.set()
        if self.thread:
            self.thread.join(2)
        for channel in self.receivers:
            channel.close()

    def steady_fps(self, count):
        if not self.receivers:
            return None             # the CUDA route encodes in-process; FFmpeg only copies the packets
        times=[]
        for rows in self.receivers.values():
            if sorted(n for n,_ in rows)!=list(range(len(rows))):
                raise ValueError('Packet receipts are not contiguous')
            times.extend(at for _,at in rows)
        if len(times)!=count:
            raise ValueError(f'Received {len(times)} packet receipts for {count} frames')
        times.sort()
        a,b=int(.1*count),int(.9*count)
        return (b-a)/(times[b]-times[a])


def compare_pixels(source, target, indices):
    import av
    import math
    import numpy as np
    from scipy.ndimage import gaussian_filter

    def frame(mux, n):
        stream=mux.streams.video[0]
        stamp=Fraction(n,60)
        mux.seek(int(stamp/stream.time_base),stream=stream,backward=True)
        picture=next(f for f in mux.decode(stream) if f.pts*f.time_base>=stamp)
        if picture.pts*picture.time_base!=stamp:
            raise ValueError(f'Missing reference frame {n}')
        return picture.to_ndarray(format='rgb24').astype(np.float32)

    metrics=[]
    blur=lambda plane:gaussian_filter(plane,1.5,truncate=3.34)
    with av.open(str(source)) as reference, av.open(str(target)) as encoded:
        for n in indices:
            a,b=frame(reference,n),frame(encoded,n)
            diff=np.abs(a-b)
            x,y=(p[:,:,0]*.299+p[:,:,1]*.587+p[:,:,2]*.114 for p in (a,b))
            mx,my=blur(x),blur(y)
            ssim=((2*mx*my+6.5025)*(2*(blur(x*y)-mx*my)+58.5225)
                  /((mx*mx+my*my+6.5025)*(blur(x*x)-mx*mx+blur(y*y)-my*my+58.5225)))
            metrics.append(dict(frame=n,ssim=float(ssim.mean()),mean_absolute_rgb=float(diff.mean()),
                                peak_rgb=int(diff.max()),psnr_db=10*math.log10(255**2/max(1e-9,float((diff**2).mean())))))
    return metrics


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case',required=True,choices=('mp4','flv','sparse','foreground','cutout','stack','simple','mosaic'))
    parser.add_argument('--seconds',type=int,choices=(3,20,30),default=20)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--ffmpeg',type=Path)
    parser.add_argument('--source',type=Path,help='reuse the same 1080p60 fixture, including its audio')
    parser.add_argument('--compare',type=Path,help='compare output pixels against a matching reference MP4')
    parser.add_argument('--workers',type=int,choices=(0,1,2,3,4),default=0)
    parser.add_argument('--reference',action='store_true')
    parser.add_argument('--cpu',action='store_true',help='keep the CUDA effect route off (the CPU route on a machine without Vulkan)')
    parser.add_argument('--repeat',action='store_true',help='export once untimed first, as the app does after its first export')
    parser.add_argument('--prewarm',action='store_true',help='the export page warm-up first (cuda_effect_route.prewarm), finished before the timed export')
    args=parser.parse_args()
    out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=False)
    os.environ.update(TWOBYTEASR_TEST_ROOT=str(out/'profile'),QT_QPA_PLATFORM='offscreen')
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtWidgets import QApplication
    app=QApplication.instance() or QApplication([])
    from dataclasses import replace
    import av
    import numpy as np
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.exports.studio_render import RenderJob,RenderSettings,run_render_job
    from twobyteasr.exports.timeline_media import TIME_CONTRACT
    from twobyteasr.timeline.object_masks import ObjectMask,Shape
    import shutil
    binary=args.ffmpeg or ffmpeg_tool()
    if args.ffmpeg is None and not binary.is_file() and shutil.which('ffmpeg'):
        binary=Path(shutil.which('ffmpeg'))
    ff=str(binary.resolve())
    src=out/'source.mp4'
    length=max(20,args.seconds)
    if args.source:
        src=args.source.resolve(strict=True)
    else:
        subprocess.run([ff,'-v','error','-f','lavfi','-i','testsrc2=s=1920x1080:r=60',
                        '-f','lavfi','-i',r'aevalsrc=0.3*sin(2*PI*(410+31*floor(t))*t)*lt(mod(t\,1)\,0.08):s=48000',
                        '-t',str(length),'-c:v','h264_nvenc','-preset','p1','-g','60','-bf','0','-c:a','aac',str(src)],
                       check=True,timeout=45)
    if args.case=='flv' and src.suffix.lower()!='.flv':
        dest=out/'source.flv'
        subprocess.run([ff,'-v','error','-i',str(src),'-c','copy',str(dest)],check=True,timeout=15)
        src=dest
    start,end=0,1000*args.seconds
    if args.case=='sparse':
        start,end=(1000,2000) if args.seconds==3 else (8000,11000)
    alpha=np.zeros((108,192),np.uint8)
    alpha[21:68,39:88]=alpha[40:60,70:103]=255
    bitmap=replace(ObjectMask.new(start,Shape.bitmap(alpha),end),use='replace',replacement_color='#ef1c77',feather=3)
    ellipse=replace(ObjectMask.new(start,Shape.box('ellipse',(.52,.35,.72,.69)),end),use='grade')
    masks=[bitmap,ellipse]
    ass=''
    if args.case in ('foreground','cutout','stack'):
        masks=[replace(ellipse,use='foreground' if args.case=='foreground' else 'cutout',
                       above_text=args.case!='foreground',feather=3),bitmap]
        ass=out/'captions.ass'
        ass.write_text(r'''[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Default,Arial,85,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
Dialogue: 0,0:00:00.25,0:00:19.50,Default,,0,0,0,,{\pos(1130,540)}GPU foreground caption
''',encoding='utf-8-sig')
    elif args.case=='simple':
        masks=[]
    elif args.case=='mosaic':
        masks=[replace(ellipse,use='mosaic')]
    keys={key:[[start,a,'bezier:0.3,0.05,0.6,1'],[(start+end)//2,b,'ease-out'],[end-17,a,'linear']]
          for key,a,b in [('position_x',.5,.58),('scale_x',1,.81),('scale_y',1,.88),('rotation',0,22)]}
    clip=dict(id='clip',asset_id='asset',source_in_ms=0,timeline_in_ms=0,source_out_ms=length*1000,
              timeline_out_ms=length*1000,playback_rate=1.,enabled=True,transform={},
              effects=dict(video_keyframes=keys,object_masks=[m.to_dict() for m in masks]))
    tracks=[dict(id='V1',clips=[clip],z_index=1)]
    if args.case=='stack':
        tracks.insert(0,dict(id='base',z_index=0,clips=[dict(clip,id='baseclip',effects={})]))
    audio=dict(source_path=str(src),timeline_in_ms=0,timeline_out_ms=length*1000,source_in_ms=0,
               source_out_ms=length*1000,playback_rate=1.,gain_db=0,media_time_contract=TIME_CONTRACT)
    graph=dict(width=1920,height=1080,fps=60,duration_ms=length*1000,media_time_contract=TIME_CONTRACT,
               audio_mix=[audio],video_tracks=tracks,media_pool=[dict(asset_id='asset',canonical_source=str(src),
               video_metadata=dict(width=1920,height=1080,fps=60))])
    output=out/'output.mp4'
    settings=RenderSettings(encoder='h264_nvenc',preset='fast',quality=20,fps=60,audio_codec='aac')
    job=RenderJob(str(src),str(ass),str(output),settings,video_graph=graph,start_seconds=0,
                  duration_seconds=args.seconds,export_context=dict(parallel_segments=args.workers,
                  native_windows_disabled=args.reference,decode_backend='software' if args.reference else 'auto',
                  **({'cuda_effects':False} if args.cpu else {})))
    if args.repeat:
        warm=out/'warm.mp4'
        run_render_job(ff,replace(job,output_path=str(warm),completion_metadata={},export_context=dict(job.export_context)),
                       cancelled=lambda:False)
        warm.unlink()
    prewarm_seconds=None
    if args.prewarm:
        from types import SimpleNamespace
        from twobyteasr.exports.cuda_effect_route import prewarm
        moved=SimpleNamespace(enabled=True,effects=dict(video_keyframes=keys),transform=None)
        began=time.perf_counter()
        thread=prewarm(ff,SimpleNamespace(video_tracks=[SimpleNamespace(clips=[moved])]))
        if thread:thread.join()
        prewarm_seconds=time.perf_counter()-began
    clock=PacketClock()
    begin=time.perf_counter()
    try:
        run_render_job(ff,job,cancelled=lambda:time.perf_counter()-begin>110,trace=clock.trace)
        elapsed=time.perf_counter()-begin
    finally:
        clock.close()
    with av.open(str(output)) as mux:
        stream=mux.streams.video[0]
        pts=sorted(p.pts*p.time_base for p in mux.demux(stream) if p.size)
        count=args.seconds*60
        if pts!=[Fraction(i,60) for i in range(count)]:
            raise ValueError('Output sample grid does not match the requested range')
    report=dict(case=args.case,seconds=args.seconds,frames=count,elapsed_seconds=elapsed,
                effective_fps=count/elapsed,speed=args.seconds/elapsed,steady_packet_fps=clock.steady_fps(count),
                shader_used=clock.gpu,raw_pipe=clock.cpu_pipe,cuda_route=clock.cuda,repeat=args.repeat,prewarm_seconds=prewarm_seconds,workers=job.completion_metadata.get('parallel_segments'))
    if args.compare:
        points={0,count//4,count//2,3*count//4,count-1}
        if args.case=='sparse':
            for ms in (start,end):
                cut=round(ms*60/1000)
                points.update((cut-1,cut,cut+1))
        report['pixel_samples']=compare_pixels(args.compare,output,sorted(n for n in points if 0<=n<count))
    (out/'result.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(json.dumps(report))


if __name__=='__main__':
    main()
