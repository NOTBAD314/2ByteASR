"""A single headed, audible Studio session. Launch via unified_sandbox.py only.

python scripts/unified_sandbox.py scripts/verify_studio_continuous.py --minutes 60 --name hour-1
S6_MEDIA names the folder with S6-Studio-RC8.mp4 and base.2byteproj when they are not in this checkout.
"""
import argparse
from pathlib import Path
import gc
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback


def project_data(root, home):
    import orjson
    from verify_document_matched import fixture
    folder = Path(os.environ['S6_MEDIA']) if os.getenv('S6_MEDIA') else None
    movie = Path(shutil.copyfile(folder/'S6-Studio-RC8.mp4' if folder else
                                 root/'artifacts/rust-studio-8/S6-Studio-RC8.mp4', home/'picture.mp4'))
    if folder and (folder/'track.mp3').is_file():
        music = folder/'track.mp3'
    else:
        raw = orjson.loads(((folder or root/'tmp/rust7/s6-check')/'base.2byteproj').read_bytes())
        a2 = raw['audio_tracks'][1]['clips'][0]
        music = next(a for a in raw['media_pool'] if a['asset_id']==a2['asset_id'])['canonical_source']
    sound = Path(shutil.copyfile(music, home/'track.mp3'))
    p = fixture(movie, 250, 125)
    p['media'].update(width=1920,height=1080,duration_ms=1094060)
    p['edit_sequence']['source_duration_ms']=1094060
    p['media_pool'][0].update(duration_ms=1094060,video_metadata=dict(width=1920,height=1080,fps=60,vfr=False))
    p['media_pool'].append(dict(asset_id='bed',canonical_source=str(sound),duration_ms=1094060,
        audio_metadata=dict(has_audio=True,sample_rate=48000,channels=2),video_metadata=dict(has_video=False)))
    p['audio_tracks'].append(dict(id='A2',name='BGM',clips=[dict(id='background',asset_id='bed',
        source_in_ms=0,source_out_ms=500000,timeline_in_ms=0,timeline_out_ms=500000)]))
    p['studio_state'].update(audio_master_mode='mix_all',audio_track_gain_db={'A2':-20.0,'A1':-6.0})
    p['project_id']='live-'+home.name
    path=home/'continuous.2byteproj'
    path.write_bytes(orjson.dumps(p))
    return path


def run():
    import psutil
    import win32api, win32job
    from unified_sandbox import ROOT
    home=Path(os.environ['TWOBYTE_UNIFIED_HOME'])
    assert (home/f'roots-{os.getpid()}.json').is_file()
    parser=argparse.ArgumentParser()
    parser.add_argument('--minutes',type=int,default=1,help='1 is the short trial of this script')
    parser.add_argument('--name',default='')
    args=parser.parse_args()
    long=args.minutes>1
    if not long and os.getenv('TWOBYTE_COMPARE_WARP')=='1':
        # Test-only route selection. All production settings, shader options
        # and the full editing sequence remain identical.
        from twobyteasr.playback import mpv_graphics
        mpv_graphics.remembered=lambda identity:3
    out=ROOT/'tmp/rust10'/(args.name or ('continuous-' if long else 'pilot-')+home.name)
    out.mkdir(parents=True,exist_ok=False)
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1', TUBAI_JOURNAL_MODE='native',QT_QPA_PLATFORM='windows',
                      TWOBYTEASR_MPV=str(ROOT/'tools/mpv/mpv.exe'),TWOBYTEASR_DISABLE_UPDATE_CHECK='1')
    job=win32job.CreateJobObject(None,'')
    info=win32job.JobObjectExtendedLimitInformation
    bounds=win32job.QueryInformationJobObject(job,info)
    bounds['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job,info,bounds)
    win32job.AssignProcessToJobObject(job,win32api.GetCurrentProcess())
    timer=threading.Timer(args.minutes*60+(240 if long else 90),lambda:os._exit(124))
    timer.daemon=True
    timer.start()
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    assert configure_gui_settings_profile()
    from PySide6.QtCore import Qt,QEventLoop,QObject,QPoint,QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication,QMainWindow
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.unified_document import attached,release
    from twobyteasr.timeline.studio_selection import ClipSelection
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    from twobyteasr.timeline.studio_track_gain import gain_command
    from twobyteasr.projects.document_read import read_cue_by_id
    seen_event=[None]
    app=QApplication([])
    class Noting(QObject):
        # Diagnosis only (NOTE_EVENTS=1): names what Qt delivered last before the window stood still.
        def eventFilter(self,receiver,event):
            seen_event[0]=(event.type().name,type(receiver).__name__,receiver.objectName())
            return False
    noting=Noting()
    if os.getenv('NOTE_EVENTS')=='1':app.installEventFilter(noting)
    assert app.platformName()=='windows'
    install_gui_thread_collector(app)
    path=project_data(ROOT,home)
    clock=time.perf_counter
    start=clock()
    errors=[]
    def log(event,**values):
        row=dict(event=event,elapsed=round(clock()-start,3),**values)
        with (out/'events.jsonl').open('a',encoding='utf8') as f:
            f.write(json.dumps(row,default=str,ensure_ascii=False)+'\n')
        if event in ('minute','failure','ready','finish','exception'):print(event,row['elapsed'],values.get('minute'),flush=True)
    def exception(*args):
        errors.append(''.join(traceback.format_exception(*args)))
        log('exception',message=errors[-1])
    sys.excepthook=exception
    def pump(ms):
        loop=QEventLoop()
        QTimer.singleShot(max(1,int(ms)),loop.quit)
        loop.exec()
    def wait(test,limit=5):
        stop=clock()+limit
        while not test():
            if clock()>stop:raise TimeoutError(test)
            pump(10)
    w=QMainWindow()
    page=SubtitleStudioPage()
    w.setCentralWidget(page)
    t=page.timeline
    v=page.video
    v.error.connect(lambda message: log('player-error',message=message))
    proc=psutil.Process()
    samples=[]
    gaps=[]
    gc_times=[]
    gpu=[]
    stop_gpu=threading.Event()
    def capture_stalls():
        # A native wait is visible even when there is no next Qt event yet.
        seen=None
        main=threading.main_thread().ident
        with (out/'stalls.jsonl').open('a',encoding='utf8') as stream:
            while not stop_gpu.wait(.12):
                marker=last
                delay=clock()-marker
                if delay<.30 or marker==seen:
                    continue
                seen=marker
                stacks={}
                for tid,frame in sys._current_frames().items():
                    rows=[]
                    while frame and len(rows)<14:
                        rows.append((Path(frame.f_code.co_filename).name,frame.f_code.co_name,frame.f_lineno))
                        frame=frame.f_back
                    if tid==main or any('mpv' in r[0] or 'document' in r[0] or 'audio' in r[0] for r in rows):
                        stacks['gui' if tid==main else str(tid)]=rows
                stream.write(json.dumps(dict(elapsed=clock()-start,gap=delay,event=seen_event[0],stacks=stacks))+'\n')
                stream.flush()
    def sample_gpu():
        while not stop_gpu.is_set():
            try:
                res=subprocess.run(['nvidia-smi','--query-gpu=memory.used,utilization.gpu,utilization.decoder',
                        '--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=4,
                        creationflags=subprocess.CREATE_NO_WINDOW)
                gpu.append((clock(),res.stdout.strip()))
            except (OSError,subprocess.TimeoutExpired):pass
            stop_gpu.wait(12)
    def command(name,fn):
        before=clock()
        revision=core.client.revision
        fn()
        sent=clock()
        app.processEvents()
        app.processEvents()
        samples.append((name,round(1000*(sent-before),3),round(1000*(clock()-before),3)))
        log('input',name=name,revision_before=revision,revision=core.client.revision,
            head=core.head,position=t.playhead_ms,**transport_status())
    def transport_status():
        c=v.controller
        return dict(instance=getattr(c,'instance_id',None),startup=getattr(v,'_startup_state',None),
                    seek_hold=getattr(v,'_seek_hold_active',None),intent=bool(v.playback_intended),
                    pending=getattr(v,'_pending_play_intent',None),decoder_paused=bool(v._paused),
                    actor=c.actor_status() if c else {})
    def key(k,mods=Qt.NoModifier):
        t.setFocus()
        QTest.keyClick(t,k,mods)
    def source_of(at):
        clip=next(c for c in page.project.video_tracks[0].clips if c.timeline_in_ms<=at<c.timeline_out_ms)
        return clip.source_in_ms+at-clip.timeline_in_ms
    def prepare(pos):
        page.cue_controller.cancel_selection()
        t._publish_clip_selection(ClipSelection())
        t.set_tool_mode('selection')
        t.set_visible_window(0,(t._content_right()-t.TRACK_HEADER_WIDTH)*10)
        page._seek(pos/1000)
        pump(300)
        t.set_playhead(pos)
        t.setFocus()
    def transport(paused):
        intended = bool(v.playback_intended)
        if bool(v._paused)==paused and intended != paused:return
        began=clock()
        # A seek hold pauses the decoder while preserving the play intent.
        # Space in this interval would cancel the pending resume.
        if intended == paused:
            key(Qt.Key_Space)
        else:
            log('await-existing-intent',paused=paused)
        try:
            wait(lambda:bool(v._paused)==paused,10)
        except TimeoutError:
            errors.append(f'transport pause={paused} timeout')
            log('transport_timeout',paused=paused,readiness=str(page.audio_engine.playback_readiness()),**transport_status())
            v.set_paused(True)
            return
        samples.append(('pause' if paused else 'play',None,round((clock()-began)*1000,3)))
    def change(name,fn,redo=False):
        old=core.head
        before=stack.index()
        command(name,fn)
        if core.head==old:
            log('refused',op=name,status=page.save_state.text())
            return False
        new=core.head
        command('undo',lambda:key(Qt.Key_Z,Qt.ControlModifier))
        assert core.head==old,(name,before,stack.index(),core.head,old)
        if redo:
            command('redo',lambda:key(Qt.Key_Y,Qt.ControlModifier))
            assert core.head==new,name
            command('undo',lambda:key(Qt.Key_Z,Qt.ControlModifier))
            assert core.head==old,name
        return True
    last=clock()
    def tick():
        nonlocal last
        now=clock()
        if now-last>.035:gaps.append(round((now-last)*1000,2))
        last=now
    gc_start=0
    def collected(phase,info):
        nonlocal gc_start
        if phase=='start':gc_start=clock()
        elif gc_start:gc_times.append((info['generation'],round((clock()-gc_start)*1000,2)))
    def observe(minute):
        rss=proc.memory_info().rss
        tasks={}
        for child in proc.children(recursive=True):
            try:tasks[str(child.pid)]=(child.name(),child.memory_info().rss)
            except psutil.Error:pass
        observed=v.controller.observed_properties()
        dropped={prop:observed.get(prop) for prop in ('frame-drop-count','decoder-frame-drop-count',
                 'mistimed-frame-count','avsync','hwdec-current','time-pos')}
        worker=getattr(page,'_qc_worker',None)
        queue=getattr(page,'_persistence_queue',None)
        log('minute',minute=minute,revisions=core.client.revision,head=core.head,depth=stack.index(),**transport_status(),
            project_id=page.project.project_id,reader_pid=core.client.proc.pid,
            rss=rss,rust_rss=rust.memory_info().rss,tree_rss=rss+sum(x[1] for x in tasks.values()),
            children=tasks,handles=proc.num_handles(),threads=proc.num_threads(),gpu=gpu[-5:],
            stalls_ms=list(gaps),gc=list(gc_times),latency=list(samples),player=dropped,errors=len(errors),
            current_audio=str(page.audio_engine.playback_readiness()),silent=bool(getattr(page,'_silent_preview_selected',False)),
            background=dict(qc={k:getattr(worker,k,None) for k in ('submitted','completed','discarded')},
                autosave=bool(getattr(page,'_autosave_worker_running',False)),queue=bool(getattr(queue,'busy',False)),
                saved=getattr(page,'_last_autosave_at',None),qc_pending=page._qc_scan_token if hasattr(page,'_qc_scan_token') else None))
        samples.clear()
        gaps.clear()
        gc_times.clear()
    heartbeat=QTimer()
    heartbeat.setInterval(16)
    heartbeat.timeout.connect(tick)
    try:
        page.open_project(path)
        w.resize(1440,925)
        w.show()
        w.activateWindow()
        wait(lambda:page.project and attached(page.project) and v.controller and v.controller.running
             and getattr(getattr(page,'_readiness',None),'ready',True),55)
        pump(800)
        v.set_paused(True)
        pump(250)
        core=attached(page.project)
        rust=psutil.Process(core.client.proc.pid)
        stack=page.undo_stack
        current=page.project
        assert len(current.audio_tracks)==2
        assert not core.broken and w.windowHandle().isExposed()
        threading.Thread(target=sample_gpu,daemon=True).start()
        machine=subprocess.Popen([sys.executable,'-X','utf8',str(Path(__file__).with_name('machine_load.py')),
                                  str(out/'machine.jsonl'),str(os.getpid())],creationflags=subprocess.CREATE_NO_WINDOW)
        gc.callbacks.append(collected)
        log('ready',home=home,exe=os.environ['TWOBYTE_DOCUMENT_EXE'],id=current.project_id,dpr=w.devicePixelRatioF(),
            active=[(a.id,len(a.clips)) for a in current.audio_tracks],clock=clock(),pilot=not long,
            graphics_level=getattr(v.controller,'graphics_level',None))
        last=clock()
        threading.Thread(target=capture_stalls,daemon=True).start()
        heartbeat.start()
        origin=clock()
        for minute in range(args.minutes):
            assert page.project is current and attached(current) is core and not core.broken
            limit=origin+(minute+1)*(60 if long else 58)
            if minute in (0,args.minutes//2,args.minutes-1):w.grab().save(str(out/f'window-{minute}.png'))
            prepare(2000)
            for op,k,mod in [('Q',Qt.Key_Q,Qt.NoModifier),('W',Qt.Key_W,Qt.NoModifier),
                              ('split',Qt.Key_K,Qt.ControlModifier),('delete',Qt.Key_Delete,Qt.NoModifier),
                              ('ripple',Qt.Key_Delete,Qt.ShiftModifier)]:
                prepare(6000 if 'delete' in op or op=='ripple' else 2000)
                if op in ('delete','ripple'):
                    pt=QPoint(round(t._time_to_x(6000)),round(t._video_track_rect('V1').center().y()))
                    QTest.mouseClick(t,Qt.LeftButton,Qt.NoModifier,pt)
                    pump(100)
                change(op,lambda:key(k,mod),op in ('Q','ripple'))
                pump(140)
            prepare(2100)
            cid=f'c{10+minute}'
            command('caption-select',lambda:page.select_cue(cid))
            old=read_cue_by_id(current,cid)
            command('text',lambda:page.cue_controller.set_text(cid,old.text+'。'))
            assert read_cue_by_id(current,cid).text.endswith('。')
            row=read_cue_by_id(current,cid)
            change('caption-time',lambda:page._timeline_timing_changed(cid,row.start_ms,row.end_ms-70))
            change('BGM-gain',lambda:stack.push(gain_command(current,'A2',-18.0)))
            t.setFocus()
            command('zoom-in',lambda:page._zoom_timeline(1.2))
            command('zoom-out',lambda:page._zoom_timeline(1/1.2))
            panel=page.context_drawer
            original=panel.currentIndex()
            command('panel',lambda:panel.setCurrentIndex((original+1)%panel.count()))
            pump(180)
            panel.setCurrentIndex(original)
            prepare(1000)
            pos=QPoint(round(t._time_to_x(1000)),8)
            QTest.mousePress(t,Qt.LeftButton,Qt.NoModifier,pos)
            for offset in range(5,106,10):
                point=pos+QPoint(offset,0)
                command('drag',lambda:QTest.mouseMove(t,point))
                pump(20)
            QTest.mouseRelease(t,Qt.LeftButton,Qt.NoModifier,point)
            pump(250)
            # Ten seeks faster than a decoder can answer. Only the last one has to arrive.
            for at in (4100,9300,2600,17400,3050,30500,8800,21700,5200,1500):
                command('seek-burst',lambda:page._seek(at/1000))
                pump(35)
            began=clock()
            try:
                wait(lambda:abs((v.controller.observed_properties().get('time-pos') or -9)*1000-source_of(1500))<40,6)
                samples.append(('seek-settled',None,round((clock()-began)*1000,3)))
            except TimeoutError:
                errors.append('the last of ten seeks never arrived')
                log('seek_lost',actual=v.controller.observed_properties().get('time-pos'),**transport_status())
            if minute%5==4:
                done=[]
                began=clock()
                command('save',lambda:page.save(on_finished=lambda path,error:done.append((path,error))))
                try:
                    wait(lambda:done,20)
                    log('saved',ok=done[0][1] is None,ms=round((clock()-began)*1000),error=str(done[0][1] or ''))
                    if done[0][1] is not None:errors.append(f'save failed: {done[0][1]}')
                except TimeoutError:
                    errors.append('save never finished')
            transport(False)
            pump(1500)
            telemetry = page.audio_engine._telemetry
            request = page.audio_engine._last_payload
            layers=page._multitrack_audio_layers(int(t.playhead_ms))
            log('audio',minute=minute,readiness=str(page.audio_engine.playback_readiness()),
                requested=request.get('audible'),live_mix=len(request.get('mix_layers') or ()),
                project_pcm=bool(request.get('project_pcm')),
                timeline_audio=[(r.get('audio_track_id'),r.get('asset_id'),r.get('gain_db')) for r in layers],
                sink={k:telemetry.get(k) for k in ('state','decoded_bytes','buffer_bytes','sink_consumed_bytes',
                    'sink_error','endpoint_generation','estimated_source_ms','underruns')},
                silent=bool(getattr(page,'_silent_preview_selected',False)),position=t.playhead_ms,
                actual=v.controller.observed_properties().get('time-pos'),**transport_status())
            if minute%3==0:
                change('playing-W',lambda:key(Qt.Key_W))
            elif minute%3==1:
                change('playing-split',lambda:key(Qt.Key_K,Qt.ControlModifier))
            else:
                change('playing-Q',lambda:key(Qt.Key_Q))
            if v._paused:
                pump(900)
                transport(False)
            last_audio=clock()
            while clock()<limit-1:
                pump(250)
                if not long and t.playhead_ms>=44800:
                    # Cross the two source boundaries seen around the original
                    # stall, then issue the next paused seek without a restart.
                    transport(True)
                    prepare(2000)
                    log('replay-end',position=t.playhead_ms,**transport_status())
                    break
                telemetry=page.audio_engine._telemetry
                if not v._paused and clock()-last_audio>4:
                    snap=v.playback_position_snapshot()
                    log('audible_span',minute=minute,position=t.playhead_ms,decoded=telemetry.get('decoded_bytes'),
                        clock_generation=snap.source_generation,presentation=snap.presentation_media_ms,
                        observed=snap.observed_media_ms,source=snap.source,
                        estimated_audio=telemetry.get('estimated_source_ms'),drift=telemetry.get('drift_ms'),
                        consumed=telemetry.get('sink_consumed_bytes'),state=telemetry.get('state'),
                        error=telemetry.get('sink_error'),dropped=v.controller.observed_properties().get('frame-drop-count'),
                        **transport_status())
                    last_audio=clock()
            transport(True)
            if long and clock()<limit:pump(1000*(limit-clock()))
            observe(minute+1)
        heartbeat.stop()
        log('finish',duration=clock()-origin,planned=args.minutes,errors=errors,project=current.project_id,
            head=core.head,revision=core.client.revision)
        if errors:raise AssertionError(errors[:2])
    except BaseException:
        log('failure',detail=traceback.format_exc())
        sys.excepthook=sys.__excepthook__
        raise
    finally:
        heartbeat.stop()
        stop_gpu.set()
        if collected in gc.callbacks:gc.callbacks.remove(collected)
        w.hide()
        if page.project:
            page.close_page()
            release(current if 'current' in locals() else page.project)
        w.deleteLater()
        pump(180)
        timer.cancel()


if __name__=='__main__':
    run()
