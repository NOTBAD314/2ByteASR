"""2026-12-26 The assistant's and the finish page's replacements pass over locked captions and say so."""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.app import bunny_subtitle_tools
from twobyteasr.app.bunny_tools import ToolError
from twobyteasr.app.film_places import _fix_name
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.studio import studio_finish_flow
from twobyteasr.studio.studio_ui import SubtitleStudioPage

SPEAKERS = {"free": "S01", "locked_cue": "S01", "locked_track": "S02"}
OLD, NEW = "迪莫来了，迪莫", "迪摩来了，迪摩"


@pytest.fixture
def page(tmp_path):
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(
        media=StudioMedia(path=str(tmp_path / "video.mp4"), duration_ms=60_000),
        speakers=[StudioSpeaker("S01", "甲"), StudioSpeaker("S02", "乙")],
        cues=[StudioCue(key, i * 3000, i * 3000 + 1500, OLD, speaker_id=who) for i, (key, who) in enumerate(SPEAKERS.items())],
        studio_state={"locked_cue_ids": ["locked_cue"], "locked_speakers": ["S02"]},
    )
    studio = SubtitleStudioPage()
    studio.open_project(save_project(project, tmp_path / "studio.2byteproj"))
    app.processEvents()
    yield studio
    studio.undo_stack.setClean()
    studio.close_page()
    studio.deleteLater()
    app.processEvents()


def _texts(page):
    return {cue.id: cue.text for cue in page.project.cues}


def _lock_the_rest(page):
    page.project.studio_state["locked_cue_ids"] = ["free", "locked_cue"]


def _assistant(page, **args):
    window = SimpleNamespace(built_page=lambda name: page if name == "studio" else None)
    return bunny_subtitle_tools._replace_text(window, {"find": "迪莫", "replace": "迪摩", **args})[0]


ONE_CHANGED = {"free": NEW, "locked_cue": OLD, "locked_track": OLD}
NONE_CHANGED = dict.fromkeys(SPEAKERS, OLD)


def test_the_assistant_skips_locked_captions_and_says_how_many(page, monkeypatch):
    monkeypatch.setattr("twobyteasr.app.bunny_chat.current_page", lambda _window: "字幕工作台")
    said = _assistant(page, scope="all")
    assert _texts(page) == ONE_CHANGED
    assert "1 条字幕、2 处" in said and "跳过锁定的字幕 2 条" in said
    page.undo_stack.undo()
    assert _texts(page) == NONE_CHANGED


def test_the_assistant_refuses_when_only_locked_captions_match(page, monkeypatch):
    monkeypatch.setattr("twobyteasr.app.bunny_chat.current_page", lambda _window: "字幕工作台")
    with pytest.raises(ToolError, match="锁定"):
        _assistant(page, number=3)
    _lock_the_rest(page)
    with pytest.raises(ToolError, match="锁定"):
        _assistant(page, scope="all")
    assert _texts(page) == NONE_CHANGED and not page.undo_stack.canUndo()


def test_the_finish_page_skips_locked_captions_and_says_so(page):
    assert studio_finish_flow.apply_glossary_hit(page, "迪莫", "迪摩") == 2
    assert _texts(page) == ONE_CHANGED
    said = page.finish_checklist_panel._status_text
    assert "共 2 处" in said and "锁定的字幕里还有 4 处「迪莫」" in said


def test_the_finish_page_does_not_claim_the_word_is_gone(page):
    _lock_the_rest(page)
    assert studio_finish_flow.apply_glossary_hit(page, "迪莫", "迪摩") == 0
    assert _texts(page) == NONE_CHANGED
    said = page.finish_checklist_panel._status_text
    assert "已经没有" not in said and "锁定的字幕里还有 6 处「迪莫」" in said
    studio_finish_flow.apply_glossary_hit(page, "没出现过", "迪摩")
    assert "已经没有「没出现过」" in page.finish_checklist_panel._status_text


def test_fixing_a_name_from_the_film_page_says_what_stayed(page):
    _fix_name(page, SimpleNamespace(swap=("迪莫", "迪摩")))
    assert _texts(page) == ONE_CHANGED
    assert "2" in page.save_state.text() and "锁定的字幕里还有 4 处「迪莫」" in page.save_state.text()


def test_nothing_is_added_when_nothing_is_locked(page):
    page.project.studio_state.update(locked_cue_ids=[], locked_speakers=[])
    page.timeline.locked_speakers.clear()
    assert studio_finish_flow.apply_glossary_hit(page, "迪莫", "迪摩") == 6
    assert _texts(page) == dict.fromkeys(SPEAKERS, NEW)
    assert "锁定" not in page.finish_checklist_panel._status_text


def _edit_one(page, monkeypatch, **args):
    monkeypatch.setattr("twobyteasr.app.bunny_chat.current_page", lambda _window: "字幕工作台")
    window = SimpleNamespace(built_page=lambda name: page if name == "studio" else None)
    return bunny_subtitle_tools._edit_cue(window, args)[0]


@pytest.mark.parametrize("number", [2, 3])                          # locked itself; on a locked track
@pytest.mark.parametrize("change", [{"text": "改掉了"}, {"text": "changed", "layer": "translation"}, {"speaker": "丙"}])
def test_the_assistant_refuses_to_edit_one_locked_caption(page, monkeypatch, number, change):
    speakers = [cue.speaker_id for cue in page.project.cues]
    with pytest.raises(ToolError, match=f"第 {number} 条锁定了"):
        _edit_one(page, monkeypatch, number=number, **change)
    assert _texts(page) == NONE_CHANGED and not page.undo_stack.canUndo()
    assert [cue.speaker_id for cue in page.project.cues] == speakers
    assert not page.project.generation_metadata.get("translations")


def test_the_assistant_still_edits_a_free_caption(page, monkeypatch):
    _edit_one(page, monkeypatch, number=1, text="改掉了")
    assert _texts(page) == {**NONE_CHANGED, "free": "改掉了"}


def test_a_locked_translation_track_stops_only_translations(page, monkeypatch):
    page.project.studio_state["locked_speakers"] = ["translation"]
    with pytest.raises(ToolError, match="锁定"):
        _edit_one(page, monkeypatch, number=1, text="changed", layer="translation")
    _edit_one(page, monkeypatch, number=1, text="改掉了")
    assert page.project.cues[0].text == "改掉了"
