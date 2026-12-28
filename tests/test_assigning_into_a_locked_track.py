"""2026-12-27 A caption that is not locked is not given to a speaker whose track is locked, wherever the speaker is chosen."""
from __future__ import annotations

import os
from dataclasses import replace
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMenu

from twobyteasr.app import bunny_subtitle_tools
from twobyteasr.app.bunny_tools import ToolError
from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog
from tests.test_workbench_edits_keep_locked_captions import _rows, studio  # noqa: F401

INTO_LOCKED = {"locked_speakers": ["S01"]}                          # "b" is free, on S02; the target track is not


def _speaker_box(page):
    page.speaker.setCurrentIndex(page.speaker.findData("S01"))


def _speaker_box_with_the_keyboard(page):
    page.speaker.setFocus()
    QTest.keyClick(page.speaker, Qt.Key_Home)


def _track_signal(page):
    page.timeline.speaker_changed.emit("b", "S02", "S01")


def _dragged(page):
    cue = page.timeline._timeline_cue_by_id["b"]
    page.timeline.timing_edit_committed.emit({"b": replace(cue, start_ms=3200, end_ms=4700, speaker_id="S01")})


def _in_the_manager(page):
    dialog = SpeakerManagerDialog(page)
    dialog._assign_selected_cues("S01")
    page.said = dialog.status.text()
    dialog.close()


EDITS = [_speaker_box, _speaker_box_with_the_keyboard, _track_signal, _dragged, _in_the_manager]


@pytest.mark.parametrize("edit", EDITS)
def test_a_locked_track_takes_no_caption_in_and_says_which_track_it_is(studio, edit):
    page = studio(**INTO_LOCKED)
    before, steps = _rows(page), page.undo_stack.count()
    edit(page)
    assert _rows(page) == before and page.undo_stack.count() == steps
    assert "一 轨道已锁定，请先解锁" in getattr(page, "said", page.save_state.text())
    assert page.speaker.currentData() == "S02" and page.start_ms.value() == 3000      # the fields show what is true


@pytest.mark.parametrize("edit", EDITS)
def test_the_same_choice_works_once_the_track_is_unlocked(studio, edit):
    page = studio(**INTO_LOCKED)
    page.timeline.locked_speakers.clear()
    page.project.studio_state["locked_speakers"] = []
    before = _rows(page)
    edit(page)
    assert _rows(page)["b"][2] == "S01"
    page.undo_stack.undo()
    assert _rows(page) == before


@pytest.mark.parametrize("edit", EDITS)
def test_a_caption_locked_by_itself_on_the_target_track_does_not_close_the_track(studio, edit):
    page = studio(locked_cue_ids=["a"])
    edit(page)
    assert _rows(page)["b"][2] == "S01"


def test_a_locked_track_beside_the_edit_changes_nothing(studio):
    page = studio(locked_speakers=["S09", "translation"])
    _speaker_box(page)
    assert _rows(page)["b"][2] == "S01"


def test_moving_in_time_on_the_same_track_needs_no_other_track(studio):
    page = studio(**INTO_LOCKED)
    cue = page.timeline._timeline_cue_by_id["b"]
    page.timeline.timing_edit_committed.emit({"b": replace(cue, start_ms=3200, end_ms=4700)})
    assert _rows(page)["b"][:3] == (3200, 4700, "S02")


def test_lines_dragged_together_stay_together_when_one_would_join_a_locked_track(studio):
    page = studio(**INTO_LOCKED)
    before, cues = _rows(page), page.timeline._timeline_cue_by_id
    page.timeline.timing_edit_committed.emit({
        "b": replace(cues["b"], start_ms=3200, end_ms=4700, speaker_id="S01"),
        "c": replace(cues["c"], start_ms=5200, end_ms=6700)})
    assert _rows(page) == before


# ---------------------------------------------------------------- several captions chosen, given away from the speaker's menu
def test_the_menu_of_a_locked_speaker_takes_none_of_the_chosen_captions(studio, monkeypatch):
    page = studio(**INTO_LOCKED)
    monkeypatch.setattr(page, "selected_cue_ids", lambda: ["a", "b", "c"])
    before, steps = _rows(page), page.undo_stack.count()
    dialog = SpeakerManagerDialog(page)
    menu = QMenu(dialog)
    dialog._card_fill_more_menu(SimpleNamespace(key="S01"), menu)
    next(action for action in menu.actions() if action.text() == "把选中的 3 条字幕归给这位").trigger()
    assert _rows(page) == before and page.undo_stack.count() == steps
    assert "一 轨道已锁定，请先解锁" in dialog.status.text()
    dialog.close()


def test_free_captions_still_go_to_a_free_speaker_and_locked_ones_are_counted(studio, monkeypatch):
    page = studio(locked_cue_ids=["c"])
    monkeypatch.setattr(page, "selected_cue_ids", lambda: ["b", "c"])
    dialog = SpeakerManagerDialog(page)
    dialog._assign_selected_cues("S01")
    assert [_rows(page)[key][2] for key in "bc"] == ["S01", "S02"]
    assert "跳过锁定的字幕 1 条" in dialog.status.text()
    dialog.close()


# ---------------------------------------------------------------- the assistant
def _ask(page, **args):
    window = SimpleNamespace(built_page=lambda name: page if name == "studio" else None)
    return bunny_subtitle_tools._edit_cue(window, args)


@pytest.fixture
def ask(monkeypatch):
    monkeypatch.setattr("twobyteasr.app.bunny_chat.current_page", lambda _window: "字幕工作台")
    return _ask


@pytest.mark.parametrize("more", [{}, {"text": "乙的新文字"}, {"text": "translated", "layer": "translation"}])
def test_the_assistant_gives_no_caption_to_a_locked_track_and_changes_no_text_either(studio, ask, more):
    page = studio(**INTO_LOCKED)
    before, steps = _rows(page), page.undo_stack.count()
    with pytest.raises(ToolError, match="第 2 条没有改：一 轨道已锁定，请先解锁"):
        ask(page, number=2, speaker="一", **more)
    assert _rows(page) == before and page.undo_stack.count() == steps


def test_the_assistant_still_names_a_new_speaker_or_the_one_it_has(studio, ask):
    page = studio(**INTO_LOCKED)
    ask(page, number=2, speaker="二", text="乙的新文字")            # its own speaker: only the text changes
    assert _rows(page)["b"][2:4] == ("S02", "乙的新文字")
    ask(page, number=2, speaker="新来的")
    speaker = _rows(page)["b"][2]
    assert speaker not in ("S01", "S02")
    assert next(item.name for item in page.project.speakers if item.id == speaker) == "新来的"
