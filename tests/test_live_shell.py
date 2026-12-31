"""Exercise the actual Studio sheet, MainWindow and task worker with a local fixture."""
import json
import os
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from tests.live_shard_fixture import material, LocalRecognizer, Shards, options
from twobyteasr.app.ui import MainWindow
from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.unified_document import attached
from twobyteasr.projects.studio_project import load_project
from twobyteasr.recognition.task_journal import TaskJournal, read_record


def run(home, log, headed=False):
    import subtitle_core
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    import psutil
    app = QApplication.instance() or QApplication([])
    assert app.platformName()==('windows' if headed else 'offscreen')
    movie,target = material(home)
    blocks = [threading.Event() for _ in range(3)]
    def hold(i):
        assert blocks[i].wait(42), 'no editor progress'
    pipeline = Shards(hold)
    local = LocalRecognizer(home)
    errors = []
    old_hook = sys.excepthook
    def failed(*args):
        errors.append(''.join(traceback.format_exception(*args)))
        print(errors[-1],file=sys.stderr,flush=True)
    sys.excepthook = failed

    class AcceptanceWindow(MainWindow):
        def _start_run(self,**kw):
            # Use the synthetic provider instead of real model/profile selection.
            snapshot = self._studio_recognition_context['snapshot']
            assert snapshot['live_edit']
            log('request',live=snapshot['live_edit'],project=snapshot['project_id'])
            self._run_in_progress = True
            previous = self.legacy
            try:
                self.legacy = local
                self._launch_pipeline_worker(options(snapshot))
            finally:
                self.legacy = previous

    w = AcceptanceWindow([],subtitle_core,pipeline,{'id':'fixture','checks':1})
    page = w.studio_page
    page.audio_engine.set_output_suppressed(True)
    unload = page.audio_engine.unload
    def mute():
        value = unload()
        page.audio_engine.set_output_suppressed(True)
        return value
    page.audio_engine.unload = mute
    w.resize(1460,900)
    w.show()
    watch = QTimer(w)
    def modal():
        dialog = app.activeModalWidget()
        if isinstance(dialog,QDialog) and dialog.isVisible():
            errors.append('dialog '+dialog.windowTitle())
            dialog.reject()
    watch.timeout.connect(modal)
    watch.start(100)

    def pump(ms=60):
        QTest.qWait(ms)
        if errors:
            raise RuntimeError(errors[-1])
        assert page.audio_engine._output_suppressed
        assert not (Path(os.environ['TWOBYTE_UNIFIED_HOME'])/'denied.log').exists()

    def until(fn,seconds=15):
        end = time.perf_counter()+seconds
        while not fn():
            if time.perf_counter()>end:
                live = getattr(page,'_live_edit_pump',None)
                task = getattr(page,'_live_edit_task',None)
                raise TimeoutError((page.save_state.text(),page.recognition_chip_label.text(),pipeline.calls,
                                    getattr(task,'problem',None),live.live.states if live else None))
            pump(25)

    def snap(name):
        pump(160)
        if headed:
            assert w.windowHandle().isExposed()
            image = w.screen().grabWindow(int(w.winId())).toImage()
            assert not image.isNull()
            assert len({image.pixelColor(x,y).rgb() for x in range(5,image.width(),32)
                        for y in range(5,image.height(),32)})>15
            assert image.save(str(home/(name+'.png')))
        log('operation',name=name,rows=[(c.start_ms,c.end_ms,c.text) for c in read_cues(page.project)],
            status=page.recognition_chip_label.text(),tip=page.recognition_chip_label.toolTip(),
            head=attached(page.project).head)

    try:
        log('opening',path=target.name)
        opened=[]
        w.open_studio_project(str(target),on_ready=lambda *args:opened.append(True))
        until(lambda: opened and page.project and attached(page.project),50)
        core=attached(page.project)
        assert isinstance(page.undo_stack,HistoryStack)
        assert Path(core.client.proc.args[0]).samefile(os.environ['TWOBYTE_DOCUMENT_EXE'])
        log('writer',pid=core.client.proc.pid,head=core.head)
        if headed:
            for proc in psutil.Process().children():
                if proc.is_running():
                    log('native-child',pid_native=proc.pid,exe=proc.name(),
                        cwd=proc.cwd(),roots={k:proc.environ()[k] for k in ('TEMP','LOCALAPPDATA','TWOBYTE_UNIFIED_HOME')})
                    assert all(Path(proc.environ()[k]).resolve().is_relative_to(home)
                               for k in ('TEMP','LOCALAPPDATA','TWOBYTE_UNIFIED_HOME'))
        until(lambda: page.cue_recognize_button.isVisible())
        QTest.mouseClick(page.cue_recognize_button,Qt.LeftButton)
        until(lambda: getattr(page,'_recognition_sheet',None) and page._recognition_sheet.isVisible())
        controls = page._recognition_controls
        live = controls['live_edit']
        assert live.isVisible() and not live.isChecked()
        QTest.mouseClick(live,Qt.LeftButton)
        assert live.isChecked()
        snap('01-sheet')
        QTest.mouseClick(controls['start'],Qt.LeftButton)
        until(lambda: len(read_cues(page.project))==1,65)
        assert pipeline.calls==[1]
        first = read_cues(page.project)[0]
        page.select_cue(first.id)
        assert page.live_edit_bar.isVisible() and '1/3' in page.recognition_chip_label.text()
        snap('02-first')
        began=time.perf_counter()
        page._split_at(first.id,2900)
        until(lambda:len(read_cues(page.project))==2,3)
        log('foreground-cut',ms=(time.perf_counter()-began)*1000)
        cut = [(c.start_ms,c.end_ms,c.text) for c in read_cues(page.project)]
        assert ''.join(c[2] for c in cut)=='中段剪輯'
        snap('03-cut')
        blocks[1].set()
        until(lambda:len(read_cues(page.project))==3)
        assert '2/3' in page.recognition_chip_label.text()
        snap('04-third')
        blocks[2].set()
        until(lambda:len(read_cues(page.project))==4)
        snap('05-ordered')
        blocks[0].set()
        until(lambda:not w.worker.isRunning() and getattr(page,'_live_edit_task',None) is None,40)
        snap('06-finished')
        assert [(c.start_ms,c.end_ms,c.text) for c in read_cues(page.project)][1:3]==cut
        page.undo_stack.undo()
        assert len(read_cues(page.project))==3
        page.undo_stack.redo()
        saved=[]
        page.save(on_finished=lambda path,error:saved.append((path,error)))
        until(lambda:saved)
        assert saved[0][1] is None
        reopened=load_project(target)
        assert [(c.start_ms,c.end_ms,c.text) for c in reopened.cues][1:3]==cut
        journal=TaskJournal(w._active_job_id)
        record=read_record(journal.path)
        assert record['status']=='completed',record['status']
        receipt=json.loads((journal.directory/'studio-shards.json').read_text(encoding='utf8'))
        assert receipt['receipt']['consumed']==[0,1,2]
        log('verified',job=journal.job_id,head=core.head,calls=pipeline.calls,
            receipt=receipt['receipt']['consumed'],status=record['status'],saved=str(target))
        assert '3/3' in page.save_state.text() or '3/3' in page._recognition_status_sticky, page._recognition_status_sticky
        # Reopen through the existing Studio page and deliver a stale event to the shell.
        from twobyteasr.projects.studio_project import save_project, SubtitleProject
        from twobyteasr.recognition.service import PipelineEvent
        raw = reopened.to_dict()
        raw.update(project_id='other-live',cues=[],studio_state={},generation_metadata={},
                   edit_history=[],asr_evidence={})
        other = Path(save_project(SubtitleProject.from_dict(raw),home/'other.2byteproj'))
        def reopen(path):
            ready=[]
            page.open_project(path,on_ready=lambda *args:ready.append(True))
            until(lambda:ready and Path(page.project_path).resolve()==path.resolve() and attached(page.project),28)
            pump(120)
        reopen(other)
        assert not read_cues(page.project)
        w._handle_event(PipelineEvent(kind='ready_shard_completed',timestamp='late',job_id=journal.job_id,
                       payload={'shard_id':'r002','input_version':'late'}))
        pump(100)
        assert not read_cues(page.project)
        snap('07-other')
        reopen(target)
        assert [(c.start_ms,c.end_ms,c.text) for c in read_cues(page.project)][1:3]==cut
        snap('08-reopened')
    finally:
        for b in blocks:
            b.set()
        if w.worker is not None and w.worker.isRunning():
            w.token.cancel()
            w.worker.wait(10000)
        watch.stop()
        page.close_page()
        w.hide()
        w.deleteLater()
        sys.excepthook = old_hook
        app.processEvents()


def test_shell(tmp_path):
    run(tmp_path,lambda event,**data:print(event,data,flush=True))

