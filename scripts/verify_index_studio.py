"""Run via scripts/unified_sandbox.py. Only synthetic media under this run."""
import os, json, time, sys, subprocess, math, traceback, gc
from pathlib import Path
import psutil
from unified_sandbox import ROOT
from verify_document_matched import fixture
if __name__=='__main__':
    home=Path(os.environ['TWOBYTE_UNIFIED_HOME'])
    assert (home/f'roots-{os.getpid()}.json').is_file()
    out=home/'index-evidence'
    out.mkdir()
    os.environ['TWOBYTEASR_GPU_ENGINE']=str(ROOT/'artifacts/rust-studio-2-dev/r2daily2b/2ByteASR/native/twobyte_gpu.cp310-win_amd64.pyd')
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1',TUBAI_JOURNAL_MODE='native',
        TWOBYTEASR_MPV=str(ROOT/'tools/mpv/mpv.exe'),TWOBYTEASR_DISABLE_UPDATE_CHECK='1',
        TWOBYTE_INDEX_CACHE=str(home/'v3'),TWOBYTE_INDEX_HOVER='1',QT_QPA_PLATFORM='windows')
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    assert configure_gui_settings_profile()
    from PySide6.QtCore import Qt, QEventLoop, QTimer, QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMainWindow
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector
    app=QApplication([])
    install_gui_thread_collector(app)
    assert app.platformName()=='windows'
    clock=time.perf_counter
    proc=psutil.Process()
    errors=[]
    def exception(*args):
        errors.append(''.join(traceback.format_exception(*args)))
        print(errors[-1],flush=True)
    sys.excepthook=exception
    def pump(ms):
        loop=QEventLoop()
        QTimer.singleShot(ms,loop.quit)
        loop.exec()
    def p95(xs):
        return round(sorted(xs)[math.ceil(.95*len(xs))-1],2)
    def profile():
        ps=[proc]+proc.children(recursive=True)
        cpu=rss=read=written=0
        names=[]
        for p in ps:
            try:
                c=p.cpu_times()
                cpu+=c.user+c.system
                rss+=p.memory_info().rss
                io=p.io_counters()
                read+=io.read_bytes
                written+=io.write_bytes
                names.append(p.name())
            except psutil.Error:
                pass
        return [round(cpu,2),round(rss/1048576,1),round(read/1048576,1),round(written/1048576,1),names]
    def movie(name):
        path=home/(name+'.mp4')
        subprocess.run(['ffmpeg','-nostdin','-v','error','-filter_threads','1','-f','lavfi','-i',
            'testsrc2=size=320x180:rate=25:duration=100','-f','lavfi','-i','sine=f=440:d=100',
            '-itsoffset','0.375','-f','lavfi','-i','sine=f=880:d=99','-map','0:v','-map','1:a','-map','2:a',
            '-c:v','libx264','-preset','veryfast','-crf','34','-threads','2','-g','75','-bf','2',
            '-c:a','aac','-b:a','32k',path],check=True,timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
        return path
    def run(name,minutes,source,enable,measure):
        os.environ['TWOBYTE_MEDIA_INDEX']=str(int(enable))
        os.environ['TWOBYTE_INDEX_SIM_DELAY']='0.035' if 'slow' in name else '0'
        clips=minutes*15
        data=fixture(source,min(3000,clips),clips)
        data['project_id']='idx-'+name
        data['audio_tracks'].append(dict(id='A2',name='A2',locked=True,muted=True,
            clips=[dict(c,id='dub'+str(i),stream_index=1,linked_video_clip_id='',link_group_id='')
                   for i,c in enumerate(data['audio_tracks'][0]['clips'])]))
        path=home/(name+'.2byteproj')
        path.write_text(json.dumps(data),encoding='utf8')
        w=QMainWindow()
        page=SubtitleStudioPage()
        w.setCentralWidget(page)
        w.resize(1300,860)
        t=page.timeline
        result={'name':name,'minutes':minutes,'clips':clips,'input':source.stat().st_size}
        start=clock()
        elapsed=lambda:round((clock()-start)*1000,2)
        try:
            page.open_project(path)
            result['open_call']=elapsed()
            w.show()
            w.activateWindow()
            until=clock()+12
            while clock()<until:
                pump(12)
                if page.project and w.windowHandle().isExposed() and 'exposed' not in result:
                    result['exposed']=elapsed()
                    t.set_visible_window(0,12000)
                if t._thumbnails.memory:
                    result.setdefault('thumbnail',elapsed())
                if any(not v[0].isEmpty() for v in getattr(t,'_waveform_tile_cache',{}).values()):
                    result.setdefault('wave',elapsed())
                if 'wave' in result and 'thumbnail' in result and elapsed()>1250:
                    break
            assert page.project and attached(page.project) and w.windowHandle().isExposed()
            result.update(state=t.waveform_state,tracks=len(t.waveform_caches),types=[type(c).__name__ for c in t.waveform_caches.values()],
                          timeline=t._duration_ms(),thumbs=t._thumbnails.metrics.copy(),tip=t.toolTip()[:100])
            print('visible',result,flush=True)
            if not measure: assert 'thumbnail' in result and 'wave' in result
            assert not enable or set(result['types'])=={'Wave'}, result
            page.video.set_paused(True)
            if enable:
                rect=t._lanes_with_rows()['V1']
                from PySide6.QtGui import QMouseEvent
                from PySide6.QtCore import QEvent,QPointF
                point=QPointF(t._time_to_x(1500),rect.center().y())
                app.sendEvent(t,QMouseEvent(QEvent.MouseMove,point,point,Qt.NoButton,Qt.NoButton,Qt.NoModifier))
                pump(850)
                link=t._thumbnails.index_link
                result['hover']=bool(link and link.label and link.label.isVisible())
                result['worker']=link.pool.last.copy()
            result['player']=bool(page.video.controller)
            result['notice']=page.save_state.text()
            image=w.screen().grabWindow(int(w.winId()))
            image.save(str(out/(name+'.png')))
            image.scaledToWidth(1000,Qt.SmoothTransformation).save(str(out/(name+'-sample.png')))
            if measure:
                if enable:
                    link.cancel_hover()
                result['before']=profile()
                try:
                    result['gpu_total_mib']=int(subprocess.check_output(['nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits'],timeout=3,creationflags=subprocess.CREATE_NO_WINDOW).splitlines()[0])
                except Exception:
                    result['gpu_total_mib']=None
                for phase in ['pan','zoom','play']:
                    if phase=='play':
                        page.video.controller.set_volume(0) if page.video.controller else None
                        page._toggle_playback()
                        pump(400)
                        result['play_start']=t.playhead_ms
                    costs=[]
                    for i in range(30):
                        x=clock()
                        t.set_visible_window(40*(i+1),12000 if phase!='zoom' else 11000+125*i)
                        app.processEvents()
                        app.processEvents()
                        costs.append((clock()-x)*1000)
                        pump(9)
                    result[phase]=p95(costs)
                    if phase=='play':
                        result['play_end']=t.playhead_ms
                        page.video.set_paused(True)
                result['after']=profile()
                if enable and minutes==10 and name!='slow':
                    t.setFocus()
                    pump(240)
                    result['edits']={}
                    for key in ('Q','W'):
                        t.set_playhead(2000)
                        before=page.undo_stack.index()
                        caches=dict(t.waveform_caches)
                        QTest.keyClick(t,getattr(Qt,'Key_'+key))
                        pump(280)
                        applied=page.undo_stack.index()==before+1
                        if applied:
                            QTest.keyClick(t,Qt.Key_Z,Qt.ControlModifier)
                            pump(350)
                        result['edits'][key]=[applied,page.undo_stack.index()==before,caches==t.waveform_caches]
            result['legacy_bytes']=sum(f.stat().st_size for c in t.waveform_caches.values()
                if type(c).__name__=='WaveformCache' for f in c.root.iterdir() if f.is_file())
            result['bytes']=sum(p.stat().st_size for p in (home/'v3').glob('*.sqlite'))
            result['errors']=len(errors)
            if enable:
                result['live_decoder_workers']=sum(p.name()=='tubai_media.exe' for p in proc.children(recursive=True) if p.is_running())
        finally:
            from twobyteasr.projects.unified_document import release
            current=page.project
            page.close_page()
            release(current)
            w.close()
            w.deleteLater()
            pump(200)
        result['closed']=profile()
        assert 'tubai_media.exe' not in result['closed'][4], result['closed']
        print(json.dumps(result),flush=True)
        with (out/'results.jsonl').open('a',encoding='utf8') as f:
            f.write(json.dumps(result)+'\n')
        assert not errors

    src=movie('synth')
    if '--paired' in sys.argv:
        for enabled in (False,True,False,True):
            name=('new' if enabled else 'old')+str(len(list(out.glob('*.png'))))
            run(name,360,src,enabled,True)
            gc.collect()
    elif '--matrix' in sys.argv:
        for minutes in (10,60,360):
            for enabled in (False,True):
                run(('new' if enabled else 'old')+str(minutes),minutes,src,enabled,True)
                gc.collect()
        run('slow',10,movie('slower'),True,True)
    else:
        run('smoke',10,src,True,False)
