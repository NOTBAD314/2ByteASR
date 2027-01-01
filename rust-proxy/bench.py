"""Run from an empty scratch directory with bundled tools on PATH."""
import av, json, os, psutil, statistics as st, subprocess as sp, time, uuid
from pathlib import Path
from time import perf_counter as now
psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
def run(args):
    t=now()
    p=psutil.Popen(['ffmpeg','-nostdin','-v','error','-filter_threads','1','-threads','2',*args],creationflags=sp.CREATE_NO_WINDOW)
    cpu=0
    while p.poll() is None:
        try:
            c=p.cpu_times()
            cpu=c.user+c.system
        except psutil.Error: pass
        time.sleep(.04)
        if now()-t>150:
            p.kill()
            raise TimeoutError()
    assert not p.returncode
    return dict(build=round(now()-t,2),cpu_s=round(cpu,2))
src='game.mp4'
if not Path(src).exists():
    run(['-f','lavfi','-i','testsrc2=size=1920x1080:rate=60000/1001:duration=30','-f','lavfi','-i','sine=f=440:d=30','-f','lavfi','-i','sine=f=880:d=30','-map','0:v','-map','1:a','-map','2:a','-c:v','libx264','-preset','veryfast','-g','300','-bf','3','-sc_threshold','0','-threads','2','-c:a','aac',src])
def op(path):
    a=av.open(path)
    s=a.streams.video[0]
    s.thread_count=2
    return a,s
def seek(a,s,t):
    target=int(t/s.time_base)
    a.seek(target,stream=s)
    return next(f for f in a.decode(s) if f.pts>=target)
def measure(path):
    p=psutil.Process()
    r=p.io_counters().read_bytes
    t=now()
    a,s=op(path)
    it=a.decode(s)
    next(it)
    first=now()-t
    t=now()
    for _ in range(120): next(it)
    fps=120/(now()-t)
    times=[]
    for pos in [4.82,16.3,1.16,29.6,8.4,13.2,26.5,19.73,6.7,22.9,9.1,24.5]:
        t=now()
        seek(a,s,pos)
        times.append(now()-t)
    t=now()
    for i in range(16): seek(a,s,9+i*.073)
    drag=now()-t
    t=now()
    for pos in [5.31,22.02,3.54,18.12]:
        b,v=op(path)
        seek(b,v,pos)
        b.close()
    seam=(now()-t)/4
    a.close()
    return dict(first=round(first*1000,2),fps=round(fps),median=round(st.median(times)*1000,2),
        max=round(max(times)*1000,2),drag16_ms=round(drag*1000),switch_ms=round(seam*1000,2),
        read_mb=round((p.io_counters().read_bytes-r)/1e6,2),MB=round(Path(path).stat().st_size/1e6,2))
def quality(path):
    import numpy as np
    a,s=op(src)
    b,v=op(path)
    err=[]
    for pos in (2.2,11.3,19.1,24.2):
        def gray(f): return f.reformat(width=960,height=540,format='gray').to_ndarray().astype(float)
        f=seek(a,s,pos)
        g=seek(b,v,pos)
        assert abs(f.time-g.time)<.00001
        err.append(np.mean((gray(f)-gray(g))**2))
    a.close()
    b.close()
    return round(float(10*np.log10(255**2/np.mean(err))),2)
for key,args in dict(original='',long='libx264 -preset veryfast -crf 24 -g 120',short='libx264 -preset veryfast -crf 24 -g 12',intra='libx264 -preset veryfast -crf 24 -g 1',prores='prores_ks -profile:v proxy -pix_fmt yuv422p10le',dnxhr='dnxhd -profile:v dnxhr_lb -pix_fmt yuv422p',mjpeg='mjpeg -q:v 5 -pix_fmt yuvj420p',ffv1='ffv1 -level 3 -g 1').items():
    path=key+'.mov' if args else src
    row=dict(codec=key)
    if not Path(path).exists():
        row.update(run(['-i',src,'-map','0:v','-vf','scale=960:540:flags=bicubic','-c:v',*args.split(),'-threads','2','-video_track_timescale','1000000',path]))
    row.update(measure(path))
    if args: row.update(psnr=quality(path))
    print(json.dumps(row),flush=True)
