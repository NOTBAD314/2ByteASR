import gc
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QDialog

from twobyteasr.glossary import glossary_skill_ui, main_ui_smart_glossary
from twobyteasr.studio import dubbing_ui, highlight_summary_ui, knowledge_extract_ui, onscreen_text_ui, subtitle_sync_ui


@pytest.mark.parametrize('cls,args', [
    (main_ui_smart_glossary.SmartGlossaryWorker, (None,'g','pasted','',None)),
    (glossary_skill_ui.GlossaryUpdateWorker, (None,'g',{})),
    (glossary_skill_ui.BatchGlossaryUpdateWorker, (None,[],{})),
    (subtitle_sync_ui._SpeechJob, (None,[])),
    (dubbing_ui._Job, (None,)),
    (highlight_summary_ui._SummaryJob, (None,None,1000,0,[])),
    (knowledge_extract_ui._ExtractJob, (None,None,[],False)),
    (onscreen_text_ui._Job, (None,)),
])
def test_close_and_collect_running_job(cls, args):
    app = QApplication.instance() or QApplication([])
    owner = QDialog()
    owner.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    owner.show()
    gate = threading.Event()
    class Busy(cls):
        def run(self):
            gate.wait(2)
    worker = Busy(*args, owner)
    # Check ownership before starting, so a regression cannot abort the test host.
    assert worker.parent() is None
    worker.start()
    try:
        start = time.perf_counter()
        owner.close()
        assert time.perf_counter() - start < .05
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()
        assert worker.isRunning() and worker.isInterruptionRequested()
    finally:
        gate.set()
        assert worker.wait(2000)
    app.processEvents()


def test_deleting_dialogs_do_not_parent_threads():
    import ast
    from pathlib import Path
    package = Path(subtitle_sync_ui.__file__).parents[1]
    errors = []
    for path in package.rglob('*.py'):
        src = path.read_text(encoding='utf-8-sig')
        if 'QThread' not in src or 'WA_DeleteOnClose' not in src and 'show_content' not in src:
            continue
        tree = ast.parse(src)
        raw = {'QThread', *(c.name for c in ast.walk(tree) if isinstance(c, ast.ClassDef)
                           and any(getattr(n, 'id', '') == 'QThread' for n in c.bases))}
        for cls in (c for c in ast.walk(tree) if isinstance(c, ast.ClassDef)):
            nodes = list(ast.walk(cls))
            delete_on_close = any(isinstance(n, ast.Call) and ast.unparse(n.func) == 'self.setAttribute'
                                  and n.args and 'WA_DeleteOnClose' in ast.unparse(n.args[0]) for n in nodes)
            if not delete_on_close and cls.name not in ('SmartGlossaryDialog','BatchUpdateDialog'):
                continue
            for n in nodes:
                if isinstance(n, ast.Call) and getattr(n.func, 'id', '') in raw:
                    if any(ast.unparse(arg) == 'self' for arg in [*n.args, *(k.value for k in n.keywords)]):
                        errors.append((str(path.relative_to(package)), cls.name, n.lineno))
    assert not errors, errors
