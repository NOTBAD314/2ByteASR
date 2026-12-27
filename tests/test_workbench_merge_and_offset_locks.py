"""2026-12-26 The workbench's own merge and 整体偏移 leave locked captions alone and say so."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.studio import studio_shortcut_actions, translation_actions
from twobyteasr.studio.studio_ui import SubtitleStudioPage

TEXTS = {"a": "甲", "b": "乙", "c": "丙", "d": "丁"}                # a b on S01, c d on S02
TIMES = {"a": 1000, "b": 3000, "c": 5000, "d": 7000}


@pytest.fixture
def studio(tmp_path):
    app = QApplication.instance() or QApplication([])
    pages = []

    def make(translations=None, **state):
        project = SubtitleProject(
            media=StudioMedia(path=str(tmp_path / "video.mp4"), duration_ms=60_000),
            speakers=[StudioSpeaker("S01", "一"), StudioSpeaker("S02", "二")],
            cues=[StudioCue(key, start, start + 1500, TEXTS[key], speaker_id="S01" if key in "ab" else "S02")
                  for key, start in TIMES.items()],
            studio_state=state,
        )
        if translations:
            project.generation_metadata["translations"] = dict(translations)
        page = SubtitleStudioPage()
        page.open_project(save_project(project, tmp_path / "studio.2byteproj"))
        app.processEvents()
        pages.append(page)
        return page

    yield make
    for page in pages:
        page.undo_stack.setClean()
        page.close_page()
        page.deleteLater()
        QCoreApplication.sendPostedEvents(page, QEvent.Type.DeferredDelete)
    app.processEvents()


def _texts(page):
    return {cue.id: cue.text for cue in page.project.cues}


def _times(page):
    return {cue.id: cue.start_ms for cue in page.project.cues}


def _merge_tool(page):
    page.timeline.merge_pair_requested.emit("a", "b")


def _merge_next(page):
    page.select_cue("a")
    page._merge_next()


def _merge_and_translate(page):
    page.select_cue("a")
    translation_actions.translate_selected(page, merge=True)


MERGES = [_merge_tool, _merge_next, _merge_and_translate]


@pytest.fixture
def asked(monkeypatch):
    """Translation requests that would have been sent."""
    requests = []
    monkeypatch.setattr(SubtitleStudioPage, "_open_translation_dialog", lambda _page, **how: requests.append(how))
    return requests


@pytest.mark.parametrize("merge", MERGES)
@pytest.mark.parametrize("locks", [{"locked_cue_ids": ["b"]}, {"locked_speakers": ["S01"]}])
def test_a_merge_with_a_locked_caption_is_refused(studio, asked, merge, locks):
    page = studio(**locks)
    merge(page)
    assert _texts(page) == TEXTS and not page.undo_stack.canUndo()
    assert "锁定" in page.save_state.text() and not asked


@pytest.mark.parametrize("merge", MERGES)
def test_a_merge_of_free_captions_works_beside_locked_ones(studio, asked, merge):
    page = studio(locked_speakers=["S02"])
    merge(page)
    assert _texts(page) == {"a": "甲乙", "c": "丙", "d": "丁"}
    assert len(asked) == (merge is _merge_and_translate)


def test_a_locked_translation_track_stops_a_merge_that_would_join_translations(studio):
    page = studio({"b": "second"}, locked_speakers=["translation"])
    _merge_tool(page)
    assert _texts(page) == TEXTS and "译文轨" in page.save_state.text()
    page.timeline.merge_pair_requested.emit("c", "d")              # neither has a translation
    assert _texts(page) == {"a": "甲", "b": "乙", "c": "丙丁"}


def test_an_offset_moves_the_free_captions_and_says_how_many_it_left(studio):
    page = studio(locked_cue_ids=["b"], locked_speakers=["S02"])
    page._apply_timing_offset(list(TEXTS), 100)
    assert _times(page) == {**TIMES, "a": 1100}
    assert "1 条" in page.save_state.text() and "跳过锁定的字幕 3 条" in page.save_state.text()
    page.undo_stack.undo()
    assert _times(page) == TIMES and not page.undo_stack.canUndo()


@pytest.mark.parametrize("keys", [["b"], ["b", "c", "d"]])
def test_an_offset_of_locked_captions_only_is_refused(studio, keys):
    page = studio(locked_cue_ids=["b"], locked_speakers=["S02"])
    page._apply_timing_offset(keys, 100)
    assert _times(page) == TIMES and not page.undo_stack.canUndo()
    assert "锁定" in page.save_state.text()


def test_the_nudge_keys_leave_the_locked_ones_of_a_selection(studio, monkeypatch):
    page = studio(locked_speakers=["S02"])
    monkeypatch.setattr(page, "selected_cue_ids", lambda: list(TEXTS))
    studio_shortcut_actions._nudge(page, 100)
    assert _times(page) == {"a": 1100, "b": 3100, "c": 5000, "d": 7000}


def test_an_offset_without_locks_reads_as_before(studio):
    page = studio()
    page._apply_timing_offset(list(TEXTS), 100)
    assert _times(page) == {key: start + 100 for key, start in TIMES.items()}
    assert "4 条" in page.save_state.text() and "锁定" not in page.save_state.text()


@pytest.mark.parametrize("locks, merged", [({"locked_cue_ids": ["b"]}, False), ({"locked_speakers": ["S02"]}, True)])
def test_merging_a_selection_to_translate_it_keeps_the_locks_too(studio, asked, monkeypatch, locks, merged):
    page = studio(**locks)
    monkeypatch.setattr(page, "selected_cue_ids", lambda: ["a", "b"])
    translation_actions.translate_selected(page, merge=True)
    assert (_texts(page) == TEXTS) is not merged and bool(asked) is merged
