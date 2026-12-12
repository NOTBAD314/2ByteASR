"""Measure a 30 s 1080p60 noisy video project on a private Windows desktop.

The supplied input is a 1080p60 recording or a noise sample. No user project or settings are opened.
"""
import argparse
import csv
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]


def measure_present(out,name,pid):
    exe=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'NVIDIA Corporation/FrameViewSDK/bin/PresentMon_x64.exe'
    if not exe.exists():return None
    log=(out/(name+'-presentmon.log')).open('wb')
    try:return subprocess.Popen([str(exe),'--process_id',str(pid),'--session_name','tb-preview-'+str(os.getpid()),
        '--output_file',str(out/(name+'.csv')),'--timed','5','--terminate_after_timed','--no_console_stats'],
        stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
    finally:log.close()


def presents(out,name):
    path=out/(name+'.csv')
    if not path.exists():return {}
    with path.open(encoding='utf-8-sig') as f: rows=list(csv.DictReader(f))
    groups={}
    for r in rows:groups.setdefault(r.get('SwapChainAddress'),[]).append(r)
    if not groups:return {}
    rows=max(groups.values(),key=len)
    def numbers(field):
        values=[]
        for r in rows[1:]:
            try:v=float(r[field])
            except (KeyError,ValueError,TypeError):continue
            if v>0:values.append(v)
        return values
    calls=numbers('MsBetweenPresents') or numbers('FrameTime')
    display=numbers('MsBetweenDisplayChange') or numbers('DisplayedTime')
    return dict(rows=len(rows),present_fps=1000/statistics.mean(calls) if calls else None,
                max_present_ms=max(calls,default=None),display_fps=1000/statistics.mean(display) if display else None,
                max_display_ms=max(display,default=None),columns=list(rows[0]))


def fixture(source,out):
    from copy import deepcopy
    import av
    from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,StudioCue,save_project
    from twobyteasr.timeline import studio_media_pool as pool,layer3d
    with av.open(str(source)) as c:
        s=c.streams.video[0]
        assert (s.width,s.height,s.average_rate)==(1920,1080,60) and c.duration>=29900000
    project=SubtitleProject(StudioMedia(path=str(source),duration_ms=30000,width=1920,height=1080),
                            cues=[StudioCue('s',0,28000,'1080p 缓存检查')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True,width=1920,height=1080,fps=60)
    for i in range(3):
        track=pool.create_video_track(project);clip=deepcopy(project.video_tracks[0].clips[0]);clip.id='layer'+str(i)
        clip.transform.position_x=.21+.28*i
        clip.transform.scale_x=clip.transform.scale_y=.38
        clip.effects['video_keyframes']={'rotation':[[0,0,'linear'],[30000,40,'linear']]}
        if i==0:clip.effects['fxStack']=[dict(id='vignette',instance='v',enabled=True,params={})]
        if i==1:clip.effects['colorGradeV1']=dict(version=1,exposure=.3)
        if i==2:clip.effects[layer3d.KEY]=layer3d.cleaned(dict(enabled=True,position_z=.15,rotation_y=12))
        track.clips.append(clip)
    return save_project(project,out/'1080p.2byteproj')


def audit(args):
    from twobyteasr.test_isolation import install
    install()
    import psutil
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt,QTimer
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.playback.render_cache_settings import configure
    from twobyteasr.projects.studio_project import studio_data_root
    app=QApplication([]);out=args.output.resolve();report=dict(size=[1920,1080],fps=60,seconds=30)
    configure(dict(render_cache_profile='preview',render_cache_gib=4))
    project=(args.reuse.resolve()/'1080p.2byteproj') if args.reuse else fixture(args.source.resolve(),out)
    from twobyteasr.playback import studio_mpv
    marker=out/'markers.txt';trace=out/'vo-timing.txt';lua=out/'frame-marker.lua'
    lua.write_text("mp.register_script_message('prerender-audit-stamp',function(n) local f=assert(io.open("+
        json.dumps(marker.as_posix())+",'a')); f:write(n,' ',string.format('%.9f',mp.get_time()),'\\n'); f:close() end)",encoding='utf8')
    startup=studio_mpv.mpv_startup_arguments
    def instrument(*a,**kw):
        return [*startup(*a,**kw),'--dump-stats='+str(trace),'--script='+str(lua)]
    studio_mpv.mpv_startup_arguments=instrument
    page=SubtitleStudioPage();page.resize(1100,700);page.show()
    def until(fn,seconds):
        end=time.perf_counter()+seconds
        while time.perf_counter()<end:
            app.processEvents()
            if fn():return True
            time.sleep(.001)
        return False
    def stop_program(p):
        if p is not None and p.poll() is None:
            p.terminate()
            try:p.wait(timeout=2)
            except subprocess.TimeoutExpired:p.kill();p.wait(timeout=2)
    def play(name,cached):
        ctl=page.video.controller
        page.video.set_paused(True);page._seek(2.)
        until(lambda:not page.video._seek_hold_active and not page.video.playback_position_snapshot().exact_seek_pending,3)
        command_at=time.perf_counter()
        ctl._send(['script-message','prerender-audit-stamp',name+'-command'])
        page.video.set_paused(False)
        # The primary mpv stays on its original video, even on a rendered interval.
        assert until(lambda:not page.video._paused,4),'play'
        ready_ms=1000*(time.perf_counter()-command_at)
        until(lambda:False,.6)
        backend=ctl.get_property('hwdec-current','')
        p=measure_present(out,name,ctl._process.pid)
        stop=threading.Event();cpu=[];gpu=[]
        def sample():
            psutil.cpu_percent()
            import ctypes
            lib=None
            try:
                lib=ctypes.WinDLL('nvml.dll')
                handle=ctypes.c_void_p()
                if lib.nvmlInit_v2()!=0 or lib.nvmlDeviceGetHandleByIndex_v2(0,ctypes.byref(handle))!=0:
                    lib=None
            except OSError:pass
            try:
                while not stop.wait(.25):
                    cpu.append(psutil.cpu_percent())
                    if lib:
                        percent=ctypes.c_uint();period=ctypes.c_uint()
                        if lib.nvmlDeviceGetDecoderUtilization(handle,ctypes.byref(percent),ctypes.byref(period))==0:
                            gpu.append(percent.value)
            finally:
                if lib:lib.nvmlShutdown()
        th=threading.Thread(target=sample,daemon=True);th.start()
        try:
            started_at=time.perf_counter()
            start_frame=ctl.get_property('estimated-frame-number');dropped=ctl.get_property('frame-drop-count')
            ctl._send(['script-message','prerender-audit-stamp',name+'-begin'])
            began=time.perf_counter()
            until(lambda:False,5.5)
            ctl._send(['script-message','prerender-audit-stamp',name+'-end'])
            end=time.perf_counter()
            report[name]=dict(ready_after_play_ms=ready_ms,estimated_fps=(ctl.get_property('estimated-frame-number')-start_frame)/(end-began),
                mpv_drops=ctl.get_property('frame-drop-count')-dropped,mpv_hwdec=backend,
                cpu_mean=statistics.mean(cpu) if cpu else None,gpu_decoder_mean=statistics.mean(gpu) if gpu else None,
                original_vid=ctl.get_property('vid'),cached_uploads=sum(
                    bool(r.get('accepted') and r.get('render_chunk') and (r.get('applied_at') or 0)>=started_at)
                    for r in tuple(page.video._video_upload_samples)))
        finally:
            stop.set();th.join(3)
            if p is not None:
                try:p.wait(timeout=2)
                except subprocess.TimeoutExpired:stop_program(p)
        report[name].update(presents(out,name))
        if cached:
            ctl._send(['screenshot-to-file',str(out/(name+'.png')),'video'])
        page.video.set_paused(True)
        assert until(lambda:ctl.get_property('vid')==1,4),'source track did not return'
    try:
        page.open_project(str(project),skip_dirty_guard=True)
        assert until(lambda:page.project and not page._readiness.active and page.video._startup_state=='READY',35),'open'
        area=page._render_work_area;area.invalidate();area.timer.stop()
        play('live',False)
        page._seek(0.0)
        times=[];timer=QTimer(page);timer.setTimerType(Qt.PreciseTimer);timer.setInterval(4)
        timer.timeout.connect(lambda:times.append(time.perf_counter()));timer.start()
        began=time.perf_counter();area.timer.start();area.request()  # explicit full work area
        assert until(lambda:area.complete or bool(area.error),285),('render timeout',area.error,len(area.starts))
        report.update(render_seconds=time.perf_counter()-began,manual_gui_max_ms=max((1000*(b-a) for a,b in zip(times,times[1:])),default=None),
                      green=sum(bool(r['path']) for r in area.rows.values()),codec=getattr(area,'codec_info',{}),error=area.error)
        timer.stop()
        assert report['green']==30 and not area.error,report
        root=studio_data_root()/'render-cache'
        files={Path(r['path']) for r in area.rows.values() if r['path']}
        runs={Path(r['run']['path']) for r in area.rows.values() if r.get('run')}
        report['bytes_per_minute']=2*sum(f.stat().st_size for f in files|runs|{f.with_suffix('.json') for f in files})
        from twobyteasr.playback.video_decode_worker import open_decoder
        file=next(iter(runs or files))
        c,_,report['follower']=open_decoder(str(file),'auto');c.close()
        play('green1',True);play('green2',True)
    finally:
        page.close_page();page.close();app.processEvents()
        if trace.exists() and marker.exists():
            edges={n:float(t) for n,t in (line.split() for line in marker.read_text().splitlines())}
            flips=[int(line.split()[0])/1e9 for line in trace.read_text(errors='replace').splitlines() if line.endswith(' end video-flip')]
            for name in ('live','green1','green2'):
                if name+'-end' not in edges or name not in report:continue
                stamps=[f for f in flips if edges[name+'-begin']<=f<=edges[name+'-end']]
                gaps=[1000*(b-a) for a,b in zip(stamps,stamps[1:])]
                duration=edges[name+'-end']-edges[name+'-begin']
                boundaries=[1000*(stamps[0]-edges[name+'-begin']),1000*(edges[name+'-end']-stamps[-1])] if stamps else [duration*1000]
                starting=[f for f in flips if edges[name+'-command']<=f<=edges[name+'-begin']]
                startup=[edges[name+'-command'],*starting,edges[name+'-begin']]
                report[name]['startup_max_gap_ms']=max(1000*(b-a) for a,b in zip(startup,startup[1:]))
                report[name].update(vo_flips=len(stamps),vo_fps=len(stamps)/duration,
                                    vo_max_gap_ms=max(gaps+boundaries),vo_gaps_over_33=sum(g>33 for g in gaps+boundaries),
                                    boundary_wait_ms=boundaries)
        report['steady_gate']=all(
            report.get(name,{}).get('vo_fps',0)>=59 and report[name]['vo_max_gap_ms']<=33
            for name in ('green1','green2'))
        report['including_startup_gate']=report['steady_gate'] and all(
            report[name]['startup_max_gap_ms']<=33 for name in ('green1','green2'))
        (out/'result.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
    return 0 if report['steady_gate'] else 2


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--reuse',type=Path);parser.add_argument('--tools',type=Path,required=True);parser.add_argument('--inside',action='store_true')
    args=parser.parse_args();sys.path.insert(0,str(ROOT))
    if args.inside:return audit(args)
    from isolated_windows_desktop import run_on_desktop
    out=args.output.resolve();tools=args.tools.resolve()
    if 'tmp' not in out.parts:raise ValueError('use a new folder under tmp')
    out.mkdir(parents=True,exist_ok=False)
    if args.reuse and ('tmp' not in args.reuse.resolve().parts or not (args.reuse/'result.json').is_file()):raise ValueError('expected a previous test run')
    env=dict(os.environ,TWOBYTEASR_TEST_ROOT=str((args.reuse.resolve() if args.reuse else out)/'data'),QT_QPA_PLATFORM='windows',QT_SCALE_FACTOR='1.75',
             TWOBYTEASR_MPV=str(next((tools/'mpv').rglob('mpv.exe'))),
             TWOBYTEASR_FFMPEG=str(next((tools/'ffmpeg').rglob('ffmpeg.exe'))),PYTHONFAULTHANDLER='1')
    return run_on_desktop([sys.executable,str(Path(__file__).resolve()),*sys.argv[1:],'--inside'],
                          cwd=ROOT,env=env,output=out/'process',timeout=370)
if __name__=='__main__':raise SystemExit(main())
