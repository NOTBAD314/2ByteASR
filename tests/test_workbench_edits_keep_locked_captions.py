"""2026-12-26 Nudging, retiming, trimming, reassigning and deleting leave locked captions alone and say so."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.studio import studio_shortcut_actions
from twobyteasr.studio.cue_list_inline_edit import begin_list_inline_edit
from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.studio_translation_edit import clear_translation
from twobyteasr.timeline.studio_selection import ClipSelection
from twobyteasr.timeline.studio_track_delete import delete_current
from twobyteasr.timeline.text_split import SplitChoice

START, END = 3000, 4500                                              # of "b", the caption every edit is aimed at


@pytest.fixture
def studio(tmp_path):
    app = QApplication.instance() or QApplication([])
    pages = []

    def make(**state):
        project = SubtitleProject(
            media=StudioMedia(path=str(tmp_path / "video.mp4"), duration_ms=60_000),
            speakers=[StudioSpeaker("S01", "一"), StudioSpeaker("S02", "二")],
            cues=[StudioCue("a", 1000, 2500, "甲", speaker_id="S01"), StudioCue("b", START, END, "乙一乙二", speaker_id="S02"),
                  StudioCue("c", 5000, 6500, "丙", speaker_id="S02")],
            studio_state=state,
        )
        page = SubtitleStudioPage()
        page.open_project(save_project(project, tmp_path / "studio.2byteproj"))
        app.processEvents()
        page.select_cue("b")
        pages.append(page)
        return page

    yield make
    for page in pages:
        page.undo_stack.setClean()
        page.close_page()
        page.deleteLater()
        QCoreApplication.sendPostedEvents(page, QEvent.Type.DeferredDelete)
    app.processEvents()


def _rows(page):
    texts = page.project.generation_metadata.get("translations") or {}
    return {cue.id: (cue.start_ms, cue.end_ms, cue.speaker_id, cue.text, texts.get(cue.id, "")) for cue in page.project.cues}


def _nudge(page):
    studio_shortcut_actions._nudge(page, 100)


def _speaker_box(page):
    page.speaker.setCurrentIndex(page.speaker.findData("S01"))


def _time_fields(page):
    page.start_ms.setValue(3200)
    page.start_ms.editingFinished.emit()


def _drag(page):
    from dataclasses import replace
    cue = page.timeline._timeline_cue_by_id["b"]
    page.timeline.timing_edit_committed.emit({"b": replace(cue, start_ms=3200, end_ms=4700)})


def _drag_to_track(page):
    page.timeline.speaker_changed.emit("b", "S02", "S01")


def _trim(page):
    page._manual_selection_hold = True
    page.timeline.set_playhead(3500)
    page._trim_to_playhead("start")


def _delete(page):
    page._manual_selection_hold = True
    delete_current(page)


def _delete_marquee(page):
    page.timeline._publish_clip_selection(ClipSelection(cue_ids={"b"}))
    page.timeline._unified_selection = True
    page._delete_current()


def _move_marquee(page):
    page._move_selected_clip_group(ClipSelection(cue_ids={"b"}), 300)


def _assign_in_the_manager(page):
    dialog = SpeakerManagerDialog(page)
    dialog._assign_selected_cues("S01")
    dialog.close()
    dialog.deleteLater()


def _razor(page):
    page.timeline.razor_split_requested.emit("b", 3700)


def _split_choice(page):
    page.cue_controller.commit_text_split("b", SplitChoice("estimate", 2, 3700, "乙一", "乙二"))


def _type_text(page):
    page.cue_controller.set_text("b", "改了")


def _type_on_the_timeline(page):
    page.timeline.text_edit_committed.emit("b", False, "改了")


def _type_in_the_panel(page):
    page.cue_text.setPlainText("改了")


def _type_translation(page):
    page.cue_controller.set_translation("b", "changed")


EDITS = [_nudge, _speaker_box, _time_fields, _drag, _drag_to_track, _trim, _delete, _delete_marquee, _move_marquee,
         _assign_in_the_manager, _razor, _split_choice, _type_text, _type_on_the_timeline, _type_in_the_panel, _type_translation]


@pytest.mark.parametrize("edit", EDITS)
@pytest.mark.parametrize("locks", [{"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}])
def test_a_locked_caption_stays_and_the_page_says_why(studio, edit, locks):
    page = studio(**locks)
    before = _rows(page)
    page.save_state.setText("")
    edit(page)
    assert _rows(page) == before and not page.undo_stack.canUndo()
    assert "锁定" in page.save_state.text()
    assert page.speaker.currentData() == "S02" and page.start_ms.value() == START      # the fields show what is true


@pytest.mark.parametrize("edit", EDITS)
def test_a_free_caption_is_edited_as_before(studio, edit):
    page = studio(locked_speakers=["S09"], locked_cue_ids=["c"])
    before = _rows(page)
    edit(page)
    after = _rows(page)
    assert after.get("b") != before["b"] and after["a"] == before["a"] and after["c"] == before["c"]
    assert page.undo_stack.count() == 1


def test_deleting_a_selection_takes_only_the_free_captions(studio, monkeypatch):
    page = studio(locked_cue_ids=["b"])
    monkeypatch.setattr(page.cue_controller.__class__, "selected_cue_ids", lambda _self: ["a", "b", "c"])
    page.cue_controller.delete_current()
    assert set(_rows(page)) == {"b"} and "锁定的字幕 1 条" in page.save_state.text()
    page.undo_stack.undo()
    assert set(_rows(page)) == {"a", "b", "c"}


def test_an_edit_of_several_says_how_many_locked_ones_it_left(studio):
    from dataclasses import replace
    page = studio(locked_cue_ids=["b"])
    before = _rows(page)
    cues = page.timeline._timeline_cue_by_id
    page.timeline.timing_edit_committed.emit({key: replace(cues[key], end_ms=cues[key].end_ms + 200) for key in ("a", "b")})
    assert _rows(page)["b"] == before["b"] and _rows(page)["a"][1] == 2700
    assert "锁定的字幕 1 条" in page.save_state.text()


def test_a_locked_translation_track_keeps_translations_only(studio):
    page = studio(locked_speakers=["translation"])
    before = _rows(page)
    _type_translation(page)
    assert _rows(page) == before and "锁定" in page.save_state.text()
    _type_text(page)
    assert _rows(page)["b"][3] == "改了"


@pytest.mark.parametrize("locks", [{"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}])
def test_no_editor_opens_on_a_locked_caption(studio, locks):
    page = studio(**locks)
    page.save_state.setText("")
    page._open_caption_editor("b", "original")
    assert getattr(page, "_caption_draft", None) is None and "锁定" in page.save_state.text()
    page.save_state.setText("")
    assert not begin_list_inline_edit(page, "b", "original") and "锁定" in page.save_state.text()
    page._open_caption_editor("a", "original")
    assert page._caption_draft.target.cue_id == "a"
    assert page._end_caption_editor(keep_open=False, restore_focus=False)


def test_the_text_editor_keeps_what_was_typed_when_the_caption_is_locked_meanwhile(studio):
    page = studio()
    page._open_caption_editor("b", "original")
    page.subtitle_edit_input.setPlainText("改了")
    page.project.studio_state["locked_cue_ids"] = ["b"]
    assert not page._submit_caption_draft()
    assert _rows(page)["b"][3] == "乙一乙二" and page.subtitle_edit_input.toPlainText() == "改了"
    assert "锁定" in page.save_state.text()
    page.project.studio_state["locked_cue_ids"] = []
    assert page._submit_caption_draft() and _rows(page)["b"][3] == "改了"


@pytest.mark.parametrize("locks", [{"locked_speakers": ["S02"]}, {"locked_cue_ids": ["b"]}, {"locked_speakers": ["translation"]}])
def test_clearing_translations_leaves_the_locked_ones(studio, locks):
    page = studio()
    for key in ("a", "b"):
        page.cue_controller.set_translation(key, f"text {key}")
    page.project.studio_state.update(locks)
    page.timeline.locked_speakers = set(locks.get("locked_speakers", ()))
    count = page.undo_stack.count()
    page.timeline.translation_selected_ids = {"b"}
    assert not clear_translation(page)
    assert _rows(page)["b"][4] == "text b" and page.undo_stack.count() == count and "锁定" in page.save_state.text()
    page.timeline.translation_selected_ids = {"a", "b"}
    clear_translation(page)
    everything = "translation" in locks.get("locked_speakers", ())
    assert _rows(page)["b"][4] == "text b" and _rows(page)["a"][4] == ("text a" if everything else "")


def test_clearing_free_translations_still_works(studio):
    page = studio(locked_speakers=["S01"])
    page.cue_controller.set_translation("b", "text b")
    page.timeline.translation_selected_ids = {"b"}
    assert clear_translation(page) and _rows(page)["b"][4] == ""
