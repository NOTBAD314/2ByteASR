"""Exercise one real dialog and its running worker in a disposable process."""
import atexit
import gc
import json
import os
import sys
import threading
import time
import weakref
from pathlib import Path
from types import SimpleNamespace as NS


def main(case):
    from twobyteasr import test_isolation
    test_isolation.install()
    test_isolation.install_pytest_network_guard()
    from PySide6.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
    from PySide6.QtWidgets import QApplication, QWidget
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(Path(os.environ['APPDATA'])/'qsettings'))
    app=QApplication([])
    app.setQuitOnLastWindowClosed(False)
    started,gate=threading.Event(),threading.Event()
    calls=[]
    atexit.register(lambda: print('LATE_CALLS',json.dumps(calls),flush=True))
    def fake(value):
        def run(*a,**kw):
            started.set()
            if not gate.wait(8): raise TimeoutError('release slow service')
            return value
        return run
    from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,StudioCue,StudioSpeaker
    owner=QWidget()
    owner.legacy=NS(RUNTIME_SETTINGS={},resolve_glossary_identity=lambda n:n)
    owner.project=SubtitleProject(StudioMedia('synthetic.mp4',duration_ms=60000),
        cues=[StudioCue(f'c{i}',i*2000,i*2000+1400,'游戏字幕样本',speaker_id='s') for i in range(20)],
        speakers=[StudioSpeaker('s','甲')])
    owner.timeline=NS(playhead_ms=0)
    owner.project_path=''
    owner.resize(1024,680);owner.show()
    host=None
    if case in ('smart','batch'):
        from twobyteasr.app.modal_host_widgets import ModalHost
        host=owner._modal_host=ModalHost(owner)
        if case=='smart':
            from twobyteasr.glossary import main_ui_smart_glossary as ui, smart_glossary as service
            service.fetch_web_text=fake('<html><body>测试</body></html>')
            def ai(*a,**k):
                calls.append('unwanted AI call')
                return [],None
            service.ai_enhance=ai
            dialog=ui.SmartGlossaryDialog(owner,'隔离游戏',host.body,library_id='test')
            dialog._select_source_card('wiki');dialog.wiki_url.setText('https://example.invalid/fixture')
            dialog._ai_endpoint={'model':'fake'}
            dialog.ai_check.setEnabled(True);dialog.ai_check.setChecked(True)
            start=dialog.start_extraction
        else:
            from twobyteasr.glossary import glossary_skill_ui as ui
            from twobyteasr.app import api_key_explainer
            api_key_explainer.ask_for_key_if_missing=lambda *a,**k:False
            ui.run_term_search=fake({'diffs':[]})
            dialog=ui.BatchUpdateDialog(owner,['游戏甲','游戏乙'],lambda:{},parent=host.body)
            for i in range(2): dialog.list.item(i).setCheckState(Qt.Checked)
            start=dialog._start
        host.show_content(dialog,title=case,size=(880,600),min_size=(600,440),on_closed=lambda:None)
        close=host._request_close
    else:
        if case=='sync':
            from twobyteasr.studio.subtitle_sync_ui import SubtitleSyncDialog
            dialog=SubtitleSyncDialog(owner,project=owner.project,track_id='s',speech_source=fake([]),
                                      apply=lambda *a:None,playhead=lambda:0,locked=())
            start=dialog._detect
        elif case=='dubbing':
            from twobyteasr.studio.dubbing_ui import DubbingDialog
            dialog=DubbingDialog(owner,runner=fake(None))
            dialog._check=lambda:{}
            dialog.bed.setCurrentIndex(dialog.bed.findData('none'))
            start=dialog._generate
        elif case=='summary':
            from twobyteasr.studio.highlight_summary_ui import HighlightSummaryDialog
            dialog=HighlightSummaryDialog(owner,project=owner.project,
                                            provider_factory=lambda:NS(structured_complete=fake({})))
            start=dialog.start
        elif case=='knowledge':
            from twobyteasr.studio import knowledge_extract_ui as ui
            ui.kb.extract=fake(([], ''))
            dialog=ui.KnowledgeExtractionDialog(owner,lines=['游戏字幕'],provider_factory=lambda:object())
            dialog._ensure_profile=lambda:NS()
            start=dialog.start
        elif case=='ocr':
            from twobyteasr.studio.onscreen_text_ui import OnscreenTextDialog
            dialog=OnscreenTextDialog(owner,scanner=fake([]))
            start=dialog._trial
        else: raise ValueError(case)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.show()
        close=dialog.close

    def pump_until(predicate,limit=2):
        deadline=time.monotonic()+limit
        while not predicate():
            if time.monotonic()>deadline:raise TimeoutError(case)
            app.processEvents();time.sleep(.002)
    app.processEvents()
    try:
        start()
        pump_until(started.is_set)
        job=next(getattr(dialog,n,None) for n in ('job','_job','worker','_worker') if getattr(dialog,n,None) is not None)
        assert job.isRunning()
        ref=weakref.ref(job);del job
        before=time.perf_counter();close();elapsed=(time.perf_counter()-before)*1000
        if host:
            pump_until(lambda:host._current_content is None)
        else:
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        visible_close_ms=(time.perf_counter()-before)*1000
        del start,close,dialog
        gc.collect()
        running=ref() is not None and ref().isRunning() and ref().isInterruptionRequested()
        assert running, 'worker did not survive/cancel'
        print('WINDOW_CLOSE',json.dumps(dict(case=case,close_ms=round(elapsed,3),
              detached_ms=round(visible_close_ms,3),gc_running=running,platform=app.platformName())),flush=True)
        # Quit the event loop before the simulated I/O returns; exercise the actual process exit drain.
        later=threading.Timer(.12,gate.set);later.daemon=True;later.start()
        QTimer.singleShot(0,app.quit)
        return app.exec()
    except BaseException:
        gate.set()
        raise


if __name__=='__main__':
    raise SystemExit(main(sys.argv[1]))
