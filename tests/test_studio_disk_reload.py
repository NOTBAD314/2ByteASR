"""Explicit disk reload discards only after validation, scoped to one session."""
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QPushButton

from tests.studio_layers import studio
from tests.test_studio_manual_save import drain
from twobyteasr.projects import studio_project as files, studio_save
from twobyteasr.projects.project_read_cache import identity


def conflict(page):
    path = Path(page.project_path)
    assert page.cue_controller.set_text("cue", "editor")
    disk = files.load_project(path)
    disk.cues[0].text = "disk"
    files.save_project(disk, path)
    page.save()
    drain(page)
    assert page._save_conflict and not page.undo_stack.isClean()
    assert page.project.cues[0].text == "editor"
    return path


def test_reload_ignores_recovery_but_leaves_other_windows_recovery(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        path = conflict(page)
        original = page.project
        other = files.load_project(path)
        other.cues[0].text = "another recovery"
        foreign, _ = files.save_autosave_revision(studio_save.capture_manual_save(
            type("Capture", (), {})(), other, 1), path, session_id="foreign")
        monkeypatch.setattr(page, "_resolve_project_recovery", lambda *_: pytest.fail("unexpected recovery"))
        monkeypatch.setattr(studio_save, "_conflict_choice", lambda *_: "reload")
        page.save()
        assert page.project is not original and page.project.cues[0].text == "disk"
        assert page.project._studio_disk_version == identity(path)
        assert not page._save_conflict and page.undo_stack.isClean() and not page.undo_stack.canUndo()
        assert foreign.is_file()
        assert page.cue_controller.set_text("cue", "next")
        page.save()
        drain(page)
        assert files.load_project(path).cues[0].text == "next"


def test_cancel_reload_then_copy_keeps_both_files(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        path = conflict(page)
        original = page.project
        monkeypatch.setattr(studio_save, "_conflict_choice", lambda *_: "cancel")
        page.save()
        assert page.project is original and page.project.cues[0].text == "editor"
        assert page.undo_stack.canUndo() and not page.undo_stack.isClean()
        monkeypatch.setattr(studio_save, "_conflict_choice", lambda *_: "copy")
        target = tmp_path / "副本.2byteproj"
        monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getSaveFileName", lambda *_: (str(target), ""))
        page.save()
        drain(page)
        assert files.load_project(path).cues[0].text == "disk"
        assert files.load_project(target).cues[0].text == "editor"
        assert page.undo_stack.isClean()


def test_bad_disk_file_keeps_editor_and_undo(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        path = conflict(page)
        path.write_bytes(b"broken")
        failures = []
        monkeypatch.setattr("twobyteasr.projects.subtitle_consistency_ui.show_load_failure",
                            lambda *a: failures.append(a))
        monkeypatch.setattr(studio_save, "_conflict_choice", lambda *_: "reload")
        page.save()
        assert failures and page.project.cues[0].text == "editor"
        assert page._save_conflict and not page.undo_stack.isClean() and page.undo_stack.canUndo()
        assert path.read_bytes() == b"broken"


def test_reload_raced_by_a_new_writer_keeps_editor_usable(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        path = conflict(page)
        old_view = page._project_view_state
        def replace_again(*_):
            newer = files.load_project(path)
            newer.cues[0].text = "newer"
            files.save_project(newer, path)
            return True
        monkeypatch.setattr("twobyteasr.studio.studio_readiness.mcp_handoff_allowed", replace_again)
        monkeypatch.setattr(studio_save, "_conflict_choice", lambda *_: "reload")
        page.save()
        assert page._project_view_state == old_view and not page._project_opening_path
        assert page._save_conflict and page.undo_stack.canUndo()
        assert page.project.cues[0].text == "editor" and files.load_project(path).cues[0].text == "newer"


@pytest.mark.parametrize("language,label,warning", [("zh", "重新加载磁盘版本", "放弃"),
                                                   ("zh-Hant", "重新載入磁碟版本", "放棄")])
def test_destructive_action_needs_confirmation(tmp_path, monkeypatch, language, label, warning):
    monkeypatch.setattr("twobyteasr.i18n._CURRENT_LANGUAGE_CACHE", language)
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "test.2byteproj"
    path.touch()
    found = []
    buttons = []
    timer = QTimer()
    def answer():
        dialog = app.activeModalWidget()
        if not dialog or dialog in found:
            return
        found.append(dialog)
        if dialog.objectName() == "studioSaveConflict":
            button = next((b for b in dialog.findChildren(QPushButton) if b.text() == label), None)
            if button is None:
                dialog.reject()
                return
            buttons.append(button.text())
            button.click()
        else:
            found.append((dialog.text_label.text(), dialog.reject_button.isDefault()))
            dialog.reject_button.click()
    timer.timeout.connect(answer)
    timer.start(50)
    try:
        assert studio_save._conflict_choice(None, path) == "cancel"
        assert buttons == [label]
        assert len(found) == 3 and warning in found[-1][0] and found[-1][1]
    finally:
        timer.stop()
