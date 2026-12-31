"""Offline Windows Studio workflow. All writes, including recovered versions, go to a new sandbox."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

TREE = Path(__file__).resolve().parents[1]
ROOT = TREE.parents[1]
BASE = ROOT / 'tmp/rust7/integrated-workflow'


def check(out, worker):
    from unified_sandbox import install
    home = out / 'profile'
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1', TWOBYTE_DOCUMENT_EXE=str(worker),
                      TWOBYTE_VERSION_VAULT='1', TWOBYTEASR_MPV=str(ROOT / 'tools/mpv/mpv.exe'))
    install(home)
    import faulthandler
    faulthandler.enable()
    import av
    from PySide6.QtCore import Qt, QPoint, QTimer
    from PySide6.QtWidgets import QApplication, QMainWindow, QDialog
    from PySide6.QtTest import QTest
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    from twobyteasr.projects.studio_project import save_project, project_from_runtime_cues
    from twobyteasr.projects.unified_document import attached
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.projects.version_service import snapshot
    from twobyteasr.projects.version_vault import Vault, restore, compare
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_find_replace import replace_all
    from twobyteasr.timeline.studio_track_gain import gain_command, track_gain_db
    from twobyteasr.timeline.studio_selection import ClipSelection
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
    assert configure_gui_settings_profile()
    app = QApplication([])
    assert app.platformName() == 'windows'
    events = []
    errors = []
    def log(action, **details):
        events.append(dict(action=action, t=time.perf_counter(), **details))
        (out/'events.json').write_text(json.dumps(events,ensure_ascii=False,indent=1),'utf8')
        print(action,flush=True)

    def exception(kind, exc, tb):
        import traceback
        errors.append(''.join(traceback.format_exception(kind,exc,tb)))
        print(errors[-1],file=sys.stderr,flush=True)
    sys.excepthook = exception

    def pump(ms=100):
        end=time.monotonic()+ms/1000
        while time.monotonic()<end:
            app.processEvents()
            time.sleep(.004)
        if errors:
            raise RuntimeError(errors[-1])

    def wait(condition, seconds=25):
        deadline=time.monotonic()+seconds
        while not condition():
            if time.monotonic()>deadline:
                raise TimeoutError(events[-1] if events else 'open')
            pump(15)

    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    media=home/'numbered.mp4'
    ffmpeg=next(p for p in [ROOT/'tools/ffmpeg/bin/ffmpeg.exe', ROOT/'tools/ffmpeg/ffmpeg.exe',
                            ROOT/'dist/2ByteASR/tools/ffmpeg/bin/ffmpeg.exe'] if p.is_file())
    # All played sections are silent. A probe tone in the final second checks the exported gain.
    subprocess.run([ffmpeg,'-v','error','-n','-f','lavfi','-i','testsrc2=s=960x540:r=25:d=12',
                    '-f','lavfi','-i','aevalsrc=0.03*sin(2*PI*440*t)*gte(t\\,11):s=48000:d=12',
                    '-c:v','libx264','-threads','3','-preset','veryfast','-g','50','-pix_fmt','yuv420p',
                    '-c:a','aac','-b:a','192k',str(media)],check=True,timeout=55,creationflags=subprocess.CREATE_NO_WINDOW)
    before=digest(media)
    cues=[SimpleNamespace(cue_id=f'c{i}',start=i+.1,end=i+.82,text=f'字幕 {i} 待改',speaker='S00') for i in range(12)]
    def make(name):
        project=project_from_runtime_cues(media,cues,generation_metadata={'language':{'code':'zh','requested':'zh'}})
        return Path(save_project(project,home/(name+'.2byteproj')))
    src=make('work')
    second=make('switch')
    second_sha=digest(second)
    w=QMainWindow()
    page=SubtitleStudioPage()
    w.setCentralWidget(page)
    w.resize(1440,925)
    w.show()
    w.activateWindow()
    watch=QTimer(w)
    def modal():
        d=app.activeModalWidget()
        if isinstance(d,QDialog) and d.isVisible():
            log('unexpected-modal',title=d.windowTitle())
            d.reject()
            errors.append('unexpected dialog')
    watch.timeout.connect(modal)
    watch.start(300)
    def open_project(path):
        ok=[]
        page.open_project(path,on_ready=lambda:ok.append(True))
        wait(lambda:ok and page.project is not None and Path(page.project_path).resolve()==path.resolve(),45)
        wait(lambda:page.video.controller is not None and page.video.controller.running)
        pump(400)
        owner=attached(page.project)
        assert owner and not owner.broken and Path(owner.client.proc.args[0]).resolve()==worker
        log('opened',name=path.name,count=len(read_cues(page.project)),head=owner.head,revision=owner.client.revision)
        return owner
    def save():
        result=[]
        page.project_controller.save(on_finished=lambda path,err:result.append((path,err)))
        wait(lambda:result,40)
        assert result[0][1] is None,result
        assert Path(result[0][0]).resolve()==src
        assert src.read_bytes()[:8]==b'2BYTES01'
        log('saved',head=attached(page.project).head)
    try:
        owner=open_project(src)
        assert page._versions_enabled and len(read_cues(page.project))==12
        track=page.project.audio_tracks[0].id
        original=snapshot(page,'before edits',important=True)
        assert original
        wait(original.done)
        first=original.result()
        assert first
        page.cue_search.setText('待改')
        wait(lambda:page.cue_model.rowCount()==12)
        pump(200)
        assert page.cue_model._filtered_root is not None
        oldhead=owner.head
        changed=replace_all(page,needle='待改',replacement='完成',scope='all')
        assert changed==(12,12) and owner.head!=oldhead,changed
        wait(lambda:page.cue_model.rowCount()==0)
        page.cue_search.clear()
        wait(lambda:page.cue_model.rowCount()==12)
        assert all('完成' in c.text for c in read_cues(page.project))
        log('replace',count=changed[1])
        t=page.timeline
        t.setFocus()
        t.set_visible_window(0,12000)
        pump(300)
        page._seek(.55)
        pump(400)
        page._toggle_playback()
        wait(lambda:not page.video._paused and t.playhead_ms>750,10)
        page._toggle_playback()
        wait(lambda:page.video._paused)
        pump(220)
        prior=t.playhead_ms
        pos=QPoint(round(t._time_to_x(1000)),8)
        QTest.mousePress(t,Qt.LeftButton,pos=pos)
        for x in range(20,121,20):
            QTest.mouseMove(t,pos+QPoint(x,0))
        QTest.mouseRelease(t,Qt.LeftButton,pos=pos+QPoint(120,0))
        pump(320)
        assert t.playhead_ms!=prior and page.video._paused
        log('play-drag',start=prior,end=t.playhead_ms)
        def cut(at,key,mod=Qt.NoModifier):
            t._publish_clip_selection(ClipSelection())
            page.cue_controller.cancel_selection()
            page._seek(at/1000)
            pump(260)
            t.set_playhead(at)
            t.setFocus()
            head=owner.head
            QTest.keyClick(t,key,mod)
            assert owner.head!=head,(at,page.save_state.text())
            log('cut',key=key.name,at=at,head=owner.head)
        cut(4000,Qt.Key_K,Qt.ControlModifier)
        cut(8000,Qt.Key_K,Qt.ControlModifier)
        before_pair=owner.head
        cut(1000,Qt.Key_Q)
        cut(2000,Qt.Key_W)
        final_pair=owner.head
        length=timeline_duration_ms(page.project)
        assert length==10000,length
        for _ in range(2):
            page.undo_stack.undo()
            page.undo_stack.undo()
            assert owner.head==before_pair
            page.undo_stack.redo()
            page.undo_stack.redo()
            assert owner.head==final_pair
        log('undo-redo',duration_ms=length)
        page.undo_stack.push(gain_command(page.project,track,-3.))
        assert track_gain_db(page.project,track)==-3.
        cue=read_cues(page.project)[-1]
        last_id=cue.id
        assert page.cue_controller.set_text(last_id,'保留的手工修改')
        pump(300)
        assert owner.client.request('get',id='cue:'+last_id)['text']=='保留的手工修改'
        accepted=owner.head
        save()
        final=snapshot(page,'after edits',important=True)
        wait(final.done)
        last=final.result()
        assert last and last!=first
        log('named-versions',first=first,last=last)
        preserved=digest(src)
        open_project(second)
        wait(lambda:owner.client.proc.poll()==0)
        reopened=open_project(src)
        assert reopened.head==accepted and track_gain_db(page.project,track)==-3.
        assert reopened.client.request('get',id='cue:'+last_id)['text']=='保留的手工修改'
        assert timeline_duration_ms(page.project)==length
        log('reopened-exact',head=accepted)
        w.screen().grabWindow(int(w.winId())).save(str(out/'studio.png'))
        beat = QTimer(w)
        beat.setTimerType(Qt.PreciseTimer)
        beats = []
        beat.timeout.connect(lambda: beats.append(time.perf_counter()))
        beat.start(16)
        start=time.perf_counter()
        beats.append(start)
        page._open_render_dialog()
        dispatch=time.perf_counter()
        wait(lambda:page.export_workspace is not None and page.export_workspace.isVisible())
        panel=page.export_workspace
        visible=time.perf_counter()
        pump(250)
        beat.stop()
        gaps=[round(1000*(b-a),2) for a,b in zip(beats,beats[1:])]
        log('export-panel',ms=round(1000*(visible-start),2),dispatch=round(1000*(dispatch-start),2),
            max_gap=max(gaps,default=None),over250=sum(t>250 for t in gaps),
            has_subtitle_panel=panel.page.subtitles is not None)
        destination=home/'output'
        destination.mkdir()
        panel.directory.setText(str(destination))
        panel.filename.setText('review')
        wait(lambda:panel.encoder.findData('libx264')>=0,35)
        panel.encoder.setCurrentIndex(panel.encoder.findData('libx264'))
        done=[]
        panel.render_succeeded.connect(lambda path:done.append((True,path)))
        panel.render_failed.connect(lambda msg:done.append((False,msg)))
        pump(350)
        assert panel.export_button.isEnabled() and panel.export_button.isVisible()
        QTest.mouseClick(panel.export_button,Qt.LeftButton)
        wait(lambda:done,90)
        assert done[0][0],done
        movie,=list(destination.glob('*.mp4'))
        with av.open(str(movie)) as clip:
            frames=[float(f.time) for f in clip.decode(video=0)]
        assert len(frames)==250 and all(a<b for a,b in zip(frames,frames[1:])),len(frames)
        import numpy as np
        def rms(path):
            data=subprocess.check_output([ffmpeg,'-v','error','-ss',str(11.25 if path==media else 9.25),'-i',str(path),
                  '-t','0.4','-map','0:a:0','-ac','1','-ar','48000','-f','f32le','-'],timeout=20,
                  creationflags=subprocess.CREATE_NO_WINDOW)
            samples=np.frombuffer(data,dtype='<f4')
            assert len(samples)>=18000
            return float(np.sqrt(np.mean(samples**2)))
        gain=20*np.log10(rms(movie)/rms(media))
        assert abs(gain+3)<.8,gain
        log('exported',file=movie.name,frames=len(frames),last=frames[-1],gain_db=round(float(gain),3))
        page._close_export_workspace()
        pump(300)
        vault=Vault()
        assert compare(vault.read(first)[1],vault.read(last)[1])
        recovered=restore(vault,first,home/'prior.2byteproj')
        restored=open_project(recovered)
        assert restored.head==oldhead and len(read_cues(page.project))==12
        assert all('待改' in c.text for c in read_cues(page.project))
        assert digest(src)==preserved and digest(second)==second_sha and digest(media)==before
        log('restored-copy',head=restored.head)
    finally:
        page.close_page()
        w.close()
        pump(150)
    log('closed')


if __name__=='__main__':
    label, exe, *extra=sys.argv[1:]
    assert label.isalnum()
    folder=BASE/label
    worker=Path(exe).resolve(strict=True)
    if extra==['child']:
        check(folder,worker)
    else:
        from isolated_windows_desktop import run_on_desktop
        folder.mkdir(parents=True,exist_ok=False)
        env=dict(os.environ,TWOBYTEASR_TEST_ROOT=str(folder/'env'),QT_QPA_PLATFORM='windows',
                 TWOBYTEASR_DISABLE_UPDATE_CHECK='1',PYTHONDONTWRITEBYTECODE='1')
        print(folder,flush=True)
        raise SystemExit(run_on_desktop([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),label,
                                        str(worker),'child'],cwd=TREE,env=env,output=folder/'process',timeout=255))
