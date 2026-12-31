"""The AI button of 随手贴 asks the service the user has set up, from every window that opens it."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest

SET = {'models': {'ai_service': 'custom', 'polish_provider': 'custom', 'polish_model': 'chosen-by-the-user'}}


@pytest.fixture
def asked(monkeypatch):
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication
    from twobyteasr.glossary import quick_term_dialog as module
    app = QApplication.instance() or QApplication([])
    seen = []

    class Worker:
        def __init__(self, text, game, settings, suggest, parent=None):
            seen.append(settings)
            self.finished_ok = self.failed = SimpleNamespace(connect=lambda _: None)

        def start(self):
            pass

    monkeypatch.setattr(module, '_AiExtractWorker', Worker)

    def press(**ways):
        dialog = module.QuickTermCaptureDialog(library_name='词库', library_id='one', **ways)
        dialog.panel.input_box.setPlainText('捷风是一名角色')
        dialog.panel.run_ai_extract()
        dialog.panel._worker = None
        dialog.deleteLater()
        app.processEvents()
        return seen.pop()
    return press


def test_without_a_getter_the_running_settings_are_used(asked):
    legacy = SimpleNamespace(RUNTIME_SETTINGS=SET)
    given = asked(legacy=legacy)
    assert given == SET and given is not SET


def test_a_getter_still_decides(asked):
    assert asked(legacy=SimpleNamespace(RUNTIME_SETTINGS=SET), settings_getter=lambda: {'models': {}}) == {'models': {}}


def test_nothing_known_is_still_no_settings(asked):
    assert asked() == {}
