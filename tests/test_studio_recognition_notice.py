"""A recognition started in the workbench says when it is done (2026-12-12, user).

Failures already raised the completion card; a success only changed one small
line above the caption list, so nobody away from that line could know.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from twobyteasr.app.studio_recognition_notice import announce, remember
from twobyteasr.app.ui import MainWindow

app = QApplication.instance() or QApplication([])
NOTE = ("字幕已生成", "完成 1 个", QMessageBox.Icon.Information, "待检查问题 3 项")


def window_with(studio, context):
    shown = []
    window = SimpleNamespace(studio_page=studio, _studio_recognition_context=context, shown=shown,
                             _show_task_notification=lambda *args: shown.append(args))
    remember(window, NOTE, 456.4)
    return window


def studio_with(cues=5, status=""):
    return SimpleNamespace(project=SimpleNamespace(project_id="p", cues=[object()] * cues, to_dict=lambda: {}),
                           note_recognition_kept_in_memory=lambda: None, _recognition_status_sticky=status)


def full_run(monkeypatch, studio, **context):
    from twobyteasr.recognition.recognition_input import project_content_revision
    window = window_with(studio, {"snapshot": {"project_id": "p", "project_revision": project_content_revision({})},
                                  **context})
    opened = []
    window._adopt_studio_recognition_result = lambda path, _snapshot, _context: (path, "")
    window.open_studio_project = lambda path, **kwargs: opened.append(kwargs)
    MainWindow._finish_studio_recognition(window, "result.2byteproj")
    return window, opened[0]["on_ready"]


def test_a_finished_run_is_announced_once_its_subtitles_are_loaded(monkeypatch):
    studio = studio_with(500)
    window, ready = full_run(monkeypatch, studio)
    app.processEvents()
    assert window.shown == []                       # not before the project is there
    ready(studio)
    app.processEvents()
    (title, message, icon, details), = window.shown
    assert title == "字幕已生成" and icon == QMessageBox.Icon.Information and details == NOTE[3]
    assert "500" in message and "7:36" in message
    ready(studio)                                   # a later reload is not another result
    app.processEvents()
    assert len(window.shown) == 1


@pytest.mark.parametrize("applied, status", [(True, "这一段识别完成 · 3 条换成 5 条（可撤销）"),
                                             (False, "这一段没有生成可用字幕，已保留原字幕和人工修改")])
def test_a_finished_stretch_says_what_happened_to_it(applied, status):
    studio = studio_with(status=status)
    studio.apply_range_recognition_result = lambda *_args: applied
    window = window_with(studio, {"snapshot": {"project_id": "p", "range_ms": [0, 1000]}})
    MainWindow._finish_studio_recognition(window, "result.2byteproj")
    app.processEvents()
    (title, message, icon, _details), = window.shown
    assert message == status
    assert (icon == QMessageBox.Icon.Information) is applied


def test_no_card_after_the_user_answered_the_replace_question():
    from twobyteasr.studio.studio_range_recognition import kept_by_choice
    studio = studio_with(status=kept_by_choice())
    studio.apply_range_recognition_result = lambda *_args: False
    window = window_with(studio, {"snapshot": {"project_id": "p", "range_ms": [0, 1000]}})
    MainWindow._finish_studio_recognition(window, "result.2byteproj")
    app.processEvents()
    assert window.shown == []


def test_a_run_the_assistant_started_does_not_block_it_with_a_card(monkeypatch):
    studio = studio_with()
    window, ready = full_run(monkeypatch, studio, handoff_guard=lambda: True, handoff_done=lambda _ok: None)
    ready(studio)
    app.processEvents()
    assert window.shown == []


def test_a_failure_card_already_shown_is_corrected_not_repeated():
    from twobyteasr.app.studio_recognition_notice import loaded
    window = window_with(studio_with(), {})
    remember(window, None, 456.4)
    hints = []
    window._update_completion_delivery_hint = lambda *, synced: hints.append(synced)
    loaded(window)
    app.processEvents()
    assert hints == [True] and window.shown == []


def test_nothing_is_announced_without_a_finished_run():
    window = SimpleNamespace(studio_page=studio_with(), _show_task_notification=lambda *_a: pytest.fail("shown"))
    announce(window)
    app.processEvents()
