"""Check export snapshots and offline setup screens from current Studio entry points."""
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QInputDialog

from tests.test_native_clip_gestures import editor
from tests.test_single_language_subtitle_export import run_task
from tests.test_visual_ocr_context import studio
from twobyteasr.studio import visual_context_ui
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


def test_subtitle_export_follows_native_history(editor, tmp_path):
    page, core = editor
    initial = core.head
    page.undo_stack.push(SetCueFieldsCommand(page.project, 'c0', {'text': 'Verified export'}, 'Edit'))
    updated = core.head
    assert initial != updated

    def check(folder, wanted, absent):
        directory = tmp_path / folder
        directory.mkdir()
        result = run_task(page.project, directory, {'srt', 'vtt', 'txt'}, ('original',))
        assert {Path(key).suffix for key in result} == {'.srt', '.vtt', '.txt'}
        for artifact in result.values():
            text = artifact.path.read_text(encoding='utf-8-sig')
            assert wanted in text and absent not in text

    check('applied', 'Verified export', 'Line 0')
    page.undo_stack.undo()
    assert core.head == initial
    check('undo', 'Line 0', 'Verified export')
    page.undo_stack.redo()
    assert core.head == updated
    check('redo', 'Verified export', 'Line 0')


def test_moss_setup_routes_to_credentials_without_writing(studio, monkeypatch):
    calls = []
    studio._open_api_setup_guide = lambda provider, stage: calls.append((provider, stage))
    monkeypatch.setattr(visual_context_ui, 'nex_readiness', lambda: (False, 'offline'))
    studio.cue_ai_button.click()
    assert studio.ai_actions_page.run('visual_nex')
    panel = studio._visual_context_panel
    assert not panel.key_setup.isHidden()
    panel.key_setup.click()
    assert calls == [('mosi_moss_pro', 'asr')]
    assert panel.stop is None


def test_cancel_audio_model_setup_does_not_start_download(studio, monkeypatch):
    import sys
    from twobyteasr.studio.ai_actions_page import variants_menu
    from twobyteasr.studio.ai_actions import BY_ID
    monkeypatch.setattr('twobyteasr.system.runtime_registry.resolve_runtime_python', lambda _: sys.executable)
    requested, choices = [], []
    monkeypatch.setattr('twobyteasr.media.vocal_enhancement._run', lambda *a, **k: requested.append(True))

    def cancel():
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QInputDialog):
            choices.extend(dialog.comboBoxItems())
            dialog.reject()

    menu = variants_menu(studio, BY_ID['reasr'], studio)
    QTimer.singleShot(0, cancel)
    menu.actions()[-1].trigger()
    assert len(choices) == (4 if sys.platform == 'win32' else 1)
    assert not getattr(studio, '_studio_audio_setup_active', False)
    assert not requested
