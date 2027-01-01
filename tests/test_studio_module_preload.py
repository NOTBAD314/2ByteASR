from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtTest import QTest

from twobyteasr.app.studio_module_preload import StudioModulePreloader

APP=QCoreApplication.instance() or QCoreApplication([])


def test_preload_yields_between_imports_and_duplicate_start_does_not_duplicate_work():
    calls=[];beats=[]
    timer=QTimer();timer.setInterval(1);timer.timeout.connect(lambda:beats.append(len(calls)));timer.start()
    loader=StudioModulePreloader(importer=lambda name:calls.append(name),modules=['qa_one','qa_two','qa_three'])
    finished=[];loader.ready.connect(lambda:finished.append(True))
    loader.start();loader.start()
    QTest.qWait(150);timer.stop()
    assert calls==['qa_one','qa_two','qa_three'] and finished==[True]
    assert 1 in beats and 2 in beats
    loader.start();QTest.qWait(30);assert finished==[True]
    loader.deleteLater()


def test_preload_failure_retains_the_failed_dependency_for_explicit_retry():
    calls=[]
    def load(name):
        calls.append(name)
        if len(calls)==1:raise ImportError('controlled')
    loader=StudioModulePreloader(importer=load,modules=['qa_retry'])
    errors=[];loader.failed.connect(errors.append)
    loader.start();QTest.qWait(40)
    assert len(errors)==1 and not loader.completed and list(loader.pending)==['qa_retry']
    loader.start();QTest.qWait(60)
    assert loader.completed and calls==['qa_retry','qa_retry']
    loader.deleteLater()


def test_optional_views_do_not_hold_up_a_project_and_keep_their_class_aliases():
    import subprocess
    import sys
    from pathlib import Path
    code = """
import sys
from twobyteasr.app import ui, studio_module_preload as preload
from twobyteasr.local_models import workshop_catalog
from twobyteasr.glossary import library_words, term_library_ui
assert ui.MODELS is workshop_catalog.MODELS
assert ui.term_library_game_names is library_words.term_library_game_names
for name in ('local_models.model_workshop', 'glossary.main_ui_glossary', 'glossary.main_ui_smart_glossary'):
    assert 'twobyteasr.' + name not in sys.modules, name
from twobyteasr.studio import studio_ui, studio_ass_flow
from twobyteasr.cover import cover_studio
for name in ('cover.cover_editor', 'cover.cover_canvas', 'exports.studio_export_ui'):
    assert 'twobyteasr.' + name not in sys.modules, name
    assert name not in preload.MODULES and name in preload.OPENING_MODULES
# Direct access before an idle turn must resolve the real type on the first try.
for module, alias, source in ((ui, 'ModelWorkshopPage', 'local_models.model_workshop'),
                              (ui, 'TermLibraryDialog', 'glossary.main_ui_glossary'),
                              (studio_ui, 'StudioExportWorkspace', 'exports.studio_export_ui'),
                              (studio_ass_flow, 'SubtitleExportDialog', 'exports.studio_export_ui'),
                              (cover_studio, 'CoverEditor', 'cover.cover_editor'),
                              (cover_studio, 'CoverJob', 'cover.cover_editor')):
    first = getattr(module, alias)
    assert first is getattr(preload.import_module('twobyteasr.' + source), alias)
    assert getattr(module, alias) is first
"""
    result = subprocess.run([sys.executable, '-X', 'utf8', '-c', code], cwd=Path(__file__).resolve().parents[1],
                            capture_output=True, timeout=45)
    assert result.returncode == 0, result.stderr.decode('utf8', 'replace')[-1800:]
