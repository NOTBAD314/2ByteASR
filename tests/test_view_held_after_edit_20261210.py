"""2026-12-10: with 播放头居中 on, an edit or its undo threw the timeline view back to the playhead
(the view "scrolled to -14 s": the playhead at 6 s in the middle of a 40 s window) even when the
user had scrolled away and the playhead did not move.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio import studio_video_canvas
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_media_pool import add_media_asset


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def settle():
    for _ in range(10):
        QApplication.processEvents()


def open_page(tmp_path, monkeypatch):
    (tmp_path / "main.mp4").write_bytes(b"x")
    Image.new("RGBA", (64, 64), "#ff00ff").save(tmp_path / "mark.png")
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "main.mp4"), display_name="main.mp4",
                                                duration_ms=60_000, fingerprint="main", width=1920, height=1080),
                              cues=[StudioCue(f"cue{i}", i * 1_000, i * 1_000 + 900, f"你好{i}") for i in range(50)])
    project.validate()
    add_media_asset(project, tmp_path / "mark.png", fingerprint="mark", duration_ms=5_000,
                    video_metadata={"has_video": True, "width": 64, "height": 64},
                    audio_metadata={"has_audio": False}, materialize_audio=False)
    mark = next(a.asset_id for a in project.media_pool if a.display_name == "mark.png")
    SourceInsertCommand(project, SourceSelection.capture(project, mark, "video"), 30_000, "new").redo()
    path = save_project(project, tmp_path / "view.2byteproj")
    monkeypatch.setattr(studio_video_canvas.MpvCanvas, "load", lambda self, media_path, *_a, **_k: None)
    studio = SubtitleStudioPage()
    monkeypatch.setattr(studio, "_generate_waveform", lambda *_args, **_kwargs: None)
    studio.resize(1600, 1000)
    studio.show()
    studio.open_project(path)
    settle()
    return studio


@pytest.fixture
def page(tmp_path, monkeypatch):
    studio = open_page(tmp_path, monkeypatch)
    yield studio
    studio.close_page()


def test_an_edit_and_its_undo_keep_the_view_the_user_scrolled_to(page):
    timeline = page.timeline
    page.selection_center_toggle.setChecked(True)
    settle()
    page._seek(6.)
    settle()
    timeline.set_visible_window(timeline.visible_start_ms, 40_000)
    # The user scrolls to see the picture at 30 s; the playhead stays at 6 s.
    timeline.horizontal_scrollbar.setValue(20_000)
    settle()
    assert timeline.visible_start_ms == 20_000 and timeline.playhead_ms == 6_000
    track = page.project.video_tracks[1]
    clip = track.clips[0]
    page.undo_stack.push(clip_edit_command(page.project, track.id, 'move', clip_id=clip.id, start=32_000, page=page))
    settle()
    assert timeline.visible_start_ms == 20_000, "the edit kept the view"
    page.undo_stack.undo()
    settle()
    assert timeline.visible_start_ms == 20_000, "its undo kept the view"
    assert timeline.playhead_ms == 6_000


def test_a_view_starting_at_0_does_not_jump_to_minus_14_s_after_an_edit_and_its_undo(page):
    """The report itself: the view showed 0-40 s, the playhead at 6 s; after an undo it started at -14 s."""
    timeline = page.timeline
    page.selection_center_toggle.setChecked(True)
    settle()
    page._seek(6.)
    settle()
    timeline.set_visible_window(0, 40_000)
    settle()
    track = page.project.video_tracks[1]
    clip = track.clips[0]
    page.undo_stack.push(clip_edit_command(page.project, track.id, 'move', clip_id=clip.id, start=33_000, page=page))
    settle()
    page.undo_stack.undo()
    settle()
    assert timeline.visible_start_ms == 0 and timeline.playhead_ms == 6_000


def test_a_click_on_the_ruler_still_centres_the_playhead_there(page):
    """The ruler paints the playhead before it seeks: that is still navigation."""
    timeline = page.timeline
    page.selection_center_toggle.setChecked(True)
    settle()
    page._seek(6.)
    settle()
    timeline.set_visible_window(timeline.visible_start_ms, 40_000)
    timeline.horizontal_scrollbar.setValue(20_000)
    settle()
    timeline._paint_playhead_at(25_000)
    page._seek(25.)
    settle()
    assert timeline.visible_start_ms == 25_000 - 20_000


def test_a_seek_that_moves_the_playhead_still_centres_it(page):
    timeline = page.timeline
    page.selection_center_toggle.setChecked(True)
    settle()
    timeline.set_visible_window(0, 40_000)
    timeline.horizontal_scrollbar.setValue(20_000)
    settle()
    page._seek(12.)
    settle()
    assert timeline.visible_start_ms == 12_000 - 20_000, "a real seek centres the playhead (the window may start before 0)"


def test_a_ripple_delete_after_the_playhead_and_its_undo_keep_the_view_too(page, monkeypatch):
    """No call centres the view by force while the playhead stays at 6 s."""
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    timeline = page.timeline
    page.selection_center_toggle.setChecked(True)
    settle()
    page._seek(6.)
    settle()
    timeline.set_visible_window(timeline.visible_start_ms, 40_000)
    timeline.horizontal_scrollbar.setValue(20_000)
    settle()
    calls = []
    real = type(timeline).center_playhead

    def spy(self, ms, *, force=False):
        calls.append((ms, force))
        return real(self, ms, force=force)
    monkeypatch.setattr(type(timeline), 'center_playhead', spy)
    page.undo_stack.push(ripple_ranges_command(page.project, [(40_000, 45_000)], page=page))
    settle()
    page.undo_stack.undo()
    settle()
    assert not any(force for _ms, force in calls), calls
    assert timeline.visible_start_ms == 20_000 and timeline.playhead_ms == 6_000
