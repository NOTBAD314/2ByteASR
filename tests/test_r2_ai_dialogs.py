"""F73/F75: the real dialog buttons, configured provider and HTTP loopback."""
import json
from types import SimpleNamespace

import pytest

from tests.test_ai_questions_once import project, service  # noqa: F401


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_reference_proposes_without_touching_the_cue(app, service, monkeypatch):
    from PySide6.QtWidgets import QWidget, QPushButton
    from twobyteasr.app.home_script_match_ui import WizardDialog
    from twobyteasr.studio.studio_script_match import open_script_match_dialog
    from twobyteasr.i18n import tr

    page = QWidget()
    page.project = project(['接下来我们聊一聊尼夏的故事'])
    page.legacy = SimpleNamespace(RUNTIME_SETTINGS=service.settings())
    fix = dict(cue_id='c0', heard='尼夏', reference='妮夏', confidence=.98, reason='专名')
    service.answer = lambda *_: json.dumps(dict(fixes=[fix], summary='一处'))

    def compare(dialog):
        dialog._mode_bar.reference_btn.click()
        dialog._editor.input.setPlainText('妮夏的故事')
        button = next(b for b in dialog.findChildren(QPushButton) if b.text() == tr('AI 参考'))
        button.click()
        worker = dialog._state['ai_worker']
        assert worker.wait(10000)
        app.processEvents()
        assert dialog._ref_table.rowCount() == 1, dialog._status.text()
        assert dialog._state['ref_result'].fixes[0].reference == '妮夏'
        return 0

    monkeypatch.setattr(WizardDialog, 'exec', compare)
    try:
        for _ in range(2):
            assert not open_script_match_dialog(page)
            assert page.project.cues[0].text == '接下来我们聊一聊尼夏的故事'
            assert service.came == 1
    finally:
        page.deleteLater()
        app.processEvents()


def test_quick_terms_go_to_configured_service_and_stop_at_preview(app, service):
    from twobyteasr.glossary.quick_term_dialog import QuickTermCaptureDialog
    entry = {'to': '妮夏', 'from': '尼夏', 'aliases': [], 'category': '角色', 'note': ''}
    service.answer = lambda *_: json.dumps(dict(entries=[entry], summary='一人'))
    legacy = SimpleNamespace(RUNTIME_SETTINGS=service.settings())
    dialog = QuickTermCaptureDialog(library_name='词库', library_id='one', legacy=legacy)
    panel = dialog.panel
    committed = []
    panel.committed.connect(committed.append)
    try:
        panel.input_box.setPlainText('妮夏是一名角色，常听成尼夏')
        for _ in range(2):
            panel.ai_button.click()
            assert panel._worker.wait(10000)
            app.processEvents()
            assert any(c.source == '尼夏' and c.target == '妮夏' for c in panel._candidates), panel.status_label.text()
            assert service.came == 1
            assert not committed
    finally:
        dialog.deleteLater()
        app.processEvents()
