"""Run the real Studio export page inside an isolated candidate/installed GUI."""
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import traceback


def start(window, output):
    import av
    import numpy as np
    import psutil
    from PySide6.QtCore import QEvent, QObject, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton, QWidget
    from ..diagnostics.build_identity import load_build_identity
    from ..exports.studio_render import RenderSettings
    from ..projects.project_range import set_range
    from ..test_isolation import require_isolated_paths

    require_isolated_paths('mask-export-daily')
    roughcut=os.environ.get('TWOBYTEASR_ROUGHCUT_DAILY_AUDIT')=='1'
    app=QApplication.instance()
    result=dict(passed=False,gui_shutdown=False,frozen=bool(getattr(sys,'frozen',False)),
                pid=os.getpid(),executable=sys.executable,
                sha256=hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest(),
                build=load_build_identity().to_dict(),operations=[],modals=[])
    def save():
        (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    def wait_for(predicate,seconds):
        until=time.monotonic()+seconds
        while not predicate() and time.monotonic()<until:
            app.processEvents()
            time.sleep(.008)
        if not predicate():
            raise RuntimeError('Timed out waiting for '+predicate.__name__)
    class ModalWatch(QObject):
        def eventFilter(self,obj,event):
            if event.type()==QEvent.Show and isinstance(obj,QWidget) and obj.isModal():
                result['modals'].append(obj.metaObject().className())
                if hasattr(obj,'reject'):
                    QTimer.singleShot(0,obj.reject)
            return False
    observer=ModalWatch(window)
    def run():
        page=None
        try:
            wait_for(lambda:window.built_page('studio') is not None and window.studio_page.project is not None,25)
            page=window.studio_page
            wait_for(lambda:page._project_view_state=='open',20)
            if Path(page.project.media.path).name!='mask-fixture.mp4':
                raise AssertionError('isolated fixture was not opened')
            app.installEventFilter(observer)
            for cancel in (False,True):
                set_range(page.project,0,3000)
                wait_for(lambda:page.studio_render_button.isEnabled(),10)
                page._open_render_dialog()
                wait_for(lambda:page.export_workspace is not None,10)
                ui=page.export_workspace
                if not result['frozen']:
                    ui.ffmpeg=Path(os.environ['TWOBYTEASR_INVOKER_CWD'])/'tools/ffmpeg/bin/ffmpeg.exe'
                folder=output/('cancel' if cancel else 'success')
                folder.mkdir()
                ui.directory.setText(str(folder))
                ui.filename_prefix.clear()
                ui.filename_suffix.clear()
                ui.filename.setText('result')
                mode='all' if cancel else 'in_out'
                ui.export_range.setCurrentIndex(ui.export_range.findData(mode))
                if not cancel:
                    set_range(page.project,0,3000)
                    ui._update_range()
                ui.parallel_segments.setCurrentIndex(ui.parallel_segments.findData(3 if roughcut else 0))
                ui._render_settings=lambda:RenderSettings(encoder='h264_nvenc',fps=30,width=640,height=360,
                                                            audio_codec='aac' if roughcut else 'none',preset='fast')
                wait_for(lambda:ui.export_button.isVisible() and ui.export_button.isEnabled(),8)
                QTest.qWait(250)
                ui.export_button.click()
                if ui.pages.currentWidget() is not ui.exporting_page:
                    from PySide6.QtWidgets import QLabel
                    result['page_debug']=dict(released=ui._released,running=ui._running,stack=ui.pages.currentIndex(),
                        range=ui._range_seconds(),click_enabled=ui.export_button.isEnabled(),
                        labels=[w.text()[:180] for w in ui.findChildren(QLabel) if w.isVisible() and w.text()][-35:])
                    ui.grab().save(str(output/'preflight.png'))
                    raise AssertionError('click did not enter the export page: '+str(ui._last_failure))
                op=dict(cancel=cancel,page_switched=True)
                if cancel:
                    def encoder_started():
                        for child in psutil.Process().children(recursive=True):
                            try:
                                if child.name().lower()=='ffmpeg.exe' and '-c:v' in child.cmdline():
                                    return True
                            except psutil.NoSuchProcess:
                                pass
                        return False
                    wait_for(encoder_started,15)
                    button=next(b for b in ui.exporting_page.findChildren(QPushButton) if '取消' in b.text())
                    ui.grab().save(str(output/'press.png'))
                    QTest.mouseClick(button,Qt.LeftButton)
                wait_for(lambda:not ui._running,28)
                op['failure']=ui._last_failure
                if cancel:
                    op['files']=[f.name for f in folder.iterdir()]
                    op['worker_alive']=bool(ui._worker and ui._worker.is_alive())
                    op['threads']=[t.name for t in threading.enumerate() if any(n in t.name for n in
                        ('parallel-export','export-frame-preview','effect-window','advanced-render','streaming-process-stdin','export-validation','studio-export'))]
                    op['encoders']=[p.pid for p in psutil.Process().children(recursive=True) if p.name().lower()=='ffmpeg.exe']
                    if any(op[key] for key in ('files','worker_alive','threads','encoders','failure')):
                        raise AssertionError(str(op))
                else:
                    path,=folder.glob('*.mp4')
                    if roughcut:
                        op['source_clips']=sum(len(t.clips) for t in page.project.video_tracks)
                        op['sessions']=ui._last_job.completion_metadata.get('parallel_segments')
                        with av.open(str(path)) as mux:
                            op['audio_samples']=sum(f.samples for f in mux.decode(audio=0))
                        if op['audio_samples']<3*44000 or op['source_clips']!=3 or op['sessions']<2:
                            raise AssertionError(str(op))
                    counts=[]
                    with av.open(str(path)) as mux:
                        for i,frame in enumerate(mux.decode(video=0)):
                            if abs(float(frame.pts*frame.time_base)-i/30)>1e-7:
                                raise AssertionError('output off its frame grid')
                            rgb=frame.to_ndarray(format='rgb24')
                            counts.append(int(np.count_nonzero(rgb.min(axis=2)>150)))
                    op.update(frames=len(counts),glyph_pixels=[counts[i] for i in (15,29,30,59,60,75)] if len(counts)==90 else [])
                    if len(counts)!=90 or min(counts[15:30]+counts[60:76])<5 or max(counts[30:60])>0 or op['failure']:
                        raise AssertionError(str(op))
                result['operations'].append(op)
                save()
                page._close_export_workspace()
                app.processEvents()
            result['passed']=not result['modals']
        except Exception:
            result['error']=traceback.format_exc()
        finally:
            app.removeEventFilter(observer)
            if page is not None:
                page.undo_stack.setClean()
            save()
            window.close()
            QTimer.singleShot(100,app.quit)
    def shutdown():
        result['gui_shutdown']=True
        save()
    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(200,run)
