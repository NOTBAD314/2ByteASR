"""2026-12-08 (user): Shift+F without E, and Ctrl+F with the current caption.

* Shift+F while the workbench plays or is paused cycles the target pronoun (他 → 她 → 它) of the
  caption E would open, as one undo step; no pronoun or a locked track changes nothing; the E
  editor keeps its own Shift+F; a focused text field keeps the letter.
* 「查找键带入当前字幕」 (off by default): Ctrl+F puts the current caption into 查找; selecting a
  few of its characters and pressing Ctrl+F again searches only those, cursor in 替换为.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.studio import shortcut_registry as reg
from tests.test_review_replay_and_window_bounds import _page

CUES = [StudioCue("a", 0, 2000, "他说马上到"), StudioCue("b", 3000, 5000, "下一句"),
        StudioCue("c", 6000, 8000, "我觉得尼奈这波打得好")]


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(reg, "settings_path", lambda: tmp_path / "shortcuts.json")
    monkeypatch.setattr(reg, "_listeners", [])
    # Studio preferences (the card's option) stay in this test.
    from twobyteasr.app import application_settings
    from twobyteasr.studio import studio_ui
    for module in (application_settings, studio_ui):
        monkeypatch.setattr(module, "studio_settings_path", lambda: tmp_path / "studio-settings.json")
    app, page = _page(tmp_path, monkeypatch, [StudioCue(c.id, c.start_ms, c.end_ms, c.text) for c in CUES])
    yield app, page
    dialog = getattr(page, "_find_dialog", None)
    if dialog is not None and dialog.isVisible():
        dialog.reject()
    page.close_page()
    page.deleteLater()
    app.processEvents()


def _text(page, cue_id):
    return page._cue_lookup[cue_id].text


def _at(page, milliseconds):
    page.timeline.set_playhead(milliseconds)
    QApplication.processEvents()


# ------------------------------------------------------------ registry


def test_pronoun_key_is_a_workbench_key_and_yields_to_a_custom_one():
    action = reg.BY_ID["review_cycle_pronoun"]
    assert action.scope == "studio" and action.default == "Shift+F"
    assert not reg.blocking_conflicts(reg.platform_defaults("win32"))
    # A workbench key the user had already put on Shift+F keeps it; the pronoun key steps aside.
    values, unbound = reg.load_values({"review_cycle_pronoun": "Shift+F", "add_marker": "Shift+F"}, "win32")
    assert values["add_marker"] == "Shift+F" and values["review_cycle_pronoun"] == ""
    assert "review_cycle_pronoun" in unbound and not reg.blocking_conflicts(values)
    values, unbound = reg.load_values({}, "win32")
    assert values["review_cycle_pronoun"] == "Shift+F" and "review_cycle_pronoun" not in unbound


# ------------------------------------------------------------ Shift+F outside the editor


def test_shift_f_cycles_the_caption_under_the_playhead_one_undo_each(studio):
    app, page = studio
    assert not page._review_mode and page._caption_draft is None
    _at(page, 500)
    index = page.undo_stack.index()
    assert page._dispatch_shortcut_sequence("Shift+F")
    assert _text(page, "a") == "她说马上到"
    assert page.undo_stack.index() == index + 1
    row = next(r for r in range(page.cue_model.rowCount()) if page.cue_model.cue_at(r).id == "a")
    assert page.cue_model.cue_at(row).text == "她说马上到"
    assert page._dispatch_shortcut_sequence("Shift+F")      # the same place keeps cycling
    assert _text(page, "a") == "它说马上到"
    assert page._dispatch_shortcut_sequence("Shift+F")
    assert _text(page, "a") == "他说马上到"
    assert page.undo_stack.index() == index + 3
    page.undo_stack.undo()                                   # one Ctrl+Z, one press back
    assert _text(page, "a") == "它说马上到"
    assert page._caption_draft is None and not getattr(page, '_caption_following', False)  # no E


def test_shift_f_follows_the_playhead_past_an_old_selection(studio):
    app, page = studio
    page.select_cue("a")
    QTest.qWait(50)
    _at(page, 6500)                                          # played on into c (no pronoun)
    assert page.timeline.playhead_ms == 6500
    index = page.undo_stack.index()
    assert page._dispatch_shortcut_sequence("Shift+F")      # consumed, nothing changed
    assert page.undo_stack.index() == index
    assert (_text(page, "a"), _text(page, "c")) == ("他说马上到", "我觉得尼奈这波打得好")
    assert page.save_state.text() == "这一条没有可切换的 他 / 她 / 它"


def test_shift_f_respects_a_locked_track(studio):
    app, page = studio
    _at(page, 500)
    page.select_cue("a")
    page.timeline.locked_speakers.add(page._cue_lookup["a"].speaker_id)
    index = page.undo_stack.index()
    assert page._dispatch_shortcut_sequence("Shift+F")
    assert _text(page, "a") == "他说马上到" and page.undo_stack.index() == index
    assert page.save_state.text() == "轨道已锁定，请先解锁"


def test_shift_f_key_press_on_the_timeline_and_not_in_a_text_field(studio):
    app, page = studio
    _at(page, 500)
    QApplication.setActiveWindow(page.window())
    page.timeline.setFocus()
    QTest.keyClick(page.timeline, Qt.Key.Key_F, Qt.KeyboardModifier.ShiftModifier)
    assert _text(page, "a") == "她说马上到"
    # A focused text field (the find box) keeps the letter.
    page._open_find_replace()
    dialog = page._find_dialog
    dialog.find_edit.setFocus()
    QTest.keyClick(dialog.find_edit, Qt.Key.Key_F, Qt.KeyboardModifier.ShiftModifier)
    assert dialog.find_edit.text().casefold() == "f"
    assert _text(page, "a") == "她说马上到"


def test_shift_f_in_the_open_editor_still_changes_only_the_draft(studio):
    app, page = studio
    _at(page, 500)
    page._open_caption_editor("a", "original")
    page._lock_caption_editor()
    QTest.qWait(20)
    try:
        editor = page.subtitle_edit_input
        cursor = editor.textCursor()
        cursor.setPosition(0)
        editor.setTextCursor(cursor)
        editor.setFocus()
        index = page.undo_stack.index()
        assert page._caption_editor_key(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F,
                                                  Qt.KeyboardModifier.ShiftModifier, "F"), text_focus=True)
        assert editor.toPlainText() == "她说马上到"
        assert _text(page, "a") == "他说马上到" and page.undo_stack.index() == index  # draft only
    finally:
        page._cancel_canvas_inline_edit()


# ------------------------------------------------------------ Ctrl+F with the current caption


def test_current_caption_option_is_off_by_default(studio):
    app, page = studio
    _at(page, 6500)
    page._open_find_replace()
    dialog = page._find_dialog
    assert not dialog.cue_prefill_box.isChecked()
    assert not dialog.cue_prefill_box.isVisible()            # behind 「+ 更多选项」
    assert dialog.find_edit.text() == ""
    dialog._show_more_options(True)
    assert dialog.cue_prefill_box.isVisible()


def test_find_key_twice_narrows_the_whole_caption_to_the_selection(studio):
    from twobyteasr.studio.studio_find_replace import CUE_PREFILL_PREFERENCE, cue_prefill_enabled
    app, page = studio
    page._open_find_replace()
    dialog = page._find_dialog
    dialog._show_more_options(True)
    dialog.cue_prefill_box.click()
    assert cue_prefill_enabled(page) and page._studio_preferences()[CUE_PREFILL_PREFERENCE] is True
    dialog.reject()
    app.processEvents()

    _at(page, 6500)
    page._open_find_replace()
    assert dialog.isVisible() and dialog.cue_prefill_box.isVisible()   # turned on, so shown
    assert dialog.find_edit.text() == "我觉得尼奈这波打得好"
    assert dialog.focusWidget() is dialog.find_edit and not dialog.find_edit.hasSelectedText()
    for _ in range(150):                                     # the search runs in slices
        if dialog.count_badge.label.text() not in ("0", "!"):
            break
        QTest.qWait(20)
    assert dialog.count_badge.label.text() == "1"            # a whole-caption query still matches
    dialog.find_edit.setSelection(3, 2)                      # 尼奈
    QTest.keyClick(dialog.find_edit, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert dialog.isVisible()
    assert dialog.find_edit.text() == "尼奈"
    assert dialog.focusWidget() is dialog.replace_edit
    # Without a selection the key does what it did before: nothing to replace, so it closes.
    dialog.find_edit.setFocus()
    dialog.find_edit.deselect()
    QTest.keyClick(dialog.find_edit, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert not dialog.isVisible()


def test_text_chosen_in_a_caption_wins_over_the_current_caption(studio):
    from twobyteasr.studio.studio_find_replace import save_cue_prefill
    app, page = studio
    save_cue_prefill(True)
    _at(page, 6500)
    page._open_find_replace_with("打得")
    dialog = page._find_dialog
    assert dialog.cue_prefill_box.isChecked()
    assert dialog.find_edit.text() == "打得" and dialog.focusWidget() is dialog.replace_edit


def test_option_off_keeps_the_second_find_key_as_before(studio):
    app, page = studio
    _at(page, 6500)
    page._open_find_replace()
    dialog = page._find_dialog
    QApplication.setActiveWindow(page.window())
    dialog.find_edit.setFocus()
    dialog.find_edit.setText("尼奈这波")
    dialog.find_edit.setSelection(0, 2)
    QTest.keyClick(dialog.find_edit, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert not dialog.isVisible() and dialog.find_edit.text() == "尼奈这波"
