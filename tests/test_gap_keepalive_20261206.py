"""2026-12-06: the preview went gray at cuts and gaps.

* A timeline gap ran ``stop`` in mpv: the file and the hardware decoder were
  unloaded, leaving the gap cost a full loadfile (968 ms in the user's log)
  and a deferred rebind left an empty gray surface. A gap now parks the file
  paused under a black video mask; returning to the same file is one seek.
* Grid rounding leaves seams of 1-30 ms between two clips. The half-open clip
  lookup saw "no clip" there and entered a gap at every such cut. A seam
  narrower than one frame now shows the next clip, like the export does.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from twobyteasr.playback.studio_mpv import MpvController
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.studio_video_canvas import MpvCanvas
from twobyteasr.timeline.studio_media_pool import (
    add_media_asset,
    add_video_clip,
    create_video_track,
    set_video_track_state,
)

APP = QApplication.instance() or QApplication([])


class _Controller:
    running = True

    def __init__(self, *, can_park=True):
        self.calls = []
        self._video_masked = False
        if not can_park:
            self.post_park_media = None
            self.post_unpark_at = None

    def post_park_media(self):
        self.calls.append(("park",))
        self._video_masked = True
        return True

    def post_unpark_at(self, seconds, *, generation, paused):
        self.calls.append(("unpark", round(seconds, 3), bool(paused)))
        return True

    def post_set_video_masked(self, masked):
        self.calls.append(("mask", bool(masked)))
        self._video_masked = bool(masked)
        return True

    def post_load_at(self, path, seconds, *, generation, **_kwargs):
        self.calls.append(("loadfile", Path(path).name, round(seconds, 3)))
        return True

    def post_clear_media(self):
        self.calls.append(("stop",))
        self._video_masked = False
        return True

    def post_set_speed(self, value):
        return True

    def post_subtitle_file(self, path):
        self.calls.append(("subtitle", Path(path).name))
        return True

    def remove_overlay(self, *args, **kwargs):
        return None

    def set_raw_overlay(self, *args, **kwargs):
        return None


def _canvas(tmp_path, controller):
    canvas = MpvCanvas()
    canvas.controller = controller
    source = tmp_path / "a.mp4"
    source.write_bytes(b"a")
    canvas._media_path = str(source.absolute())
    canvas._media_attached = True
    canvas._startup_state = "READY"
    return canvas, source


def test_gap_parks_the_file_and_the_same_file_resumes_with_one_seek(tmp_path):
    controller = _Controller()
    canvas, source = _canvas(tmp_path, controller)
    try:
        canvas.enter_timeline_gap(5_000, 60_000)
        assert controller.calls == [("park",)]  # no "stop": decoder stays warm
        assert canvas._clock_only and not canvas._media_attached
        assert canvas._parked_media_path == str(source.absolute())

        controller.calls.clear()
        assert canvas.switch_media_at_async(str(source), "", source_seconds=12.0, project_ms=8_000)
        assert ("unpark", 12.0, True) in controller.calls
        assert not any(call[0] == "loadfile" for call in controller.calls)
        assert canvas._media_attached and not canvas._clock_only
        assert canvas._parked_media_path == ""

        # The black mask comes off once the new frame settles (or by timeout).
        assert canvas._gap_mask_release_generation is not None
        canvas._release_gap_mask(canvas._gap_mask_token, reason="timeout")
        assert controller.calls[-1] == ("mask", False)
        assert canvas._gap_mask_release_generation is None
    finally:
        canvas.deleteLater()


def test_leaving_a_gap_to_another_file_loads_it_and_still_unmasks(tmp_path):
    controller = _Controller()
    canvas, _source = _canvas(tmp_path, controller)
    other = tmp_path / "b.mp4"
    other.write_bytes(b"b")
    try:
        canvas.enter_timeline_gap(5_000, 60_000)
        controller.calls.clear()
        assert canvas.switch_media_at_async(str(other), "", source_seconds=3.0, project_ms=8_000)
        assert ("loadfile", "b.mp4", 3.0) in controller.calls
        assert not any(call[0] == "unpark" for call in controller.calls)
        stale = canvas._gap_mask_token
        canvas._release_gap_mask(stale - 1, reason="timeout")  # an older timer is ignored
        assert controller._video_masked
        canvas._release_gap_mask(stale, reason="timeout")
        assert not controller._video_masked
    finally:
        canvas.deleteLater()


def test_controller_without_parking_keeps_the_old_stop(tmp_path):
    controller = _Controller(can_park=False)
    canvas, _source = _canvas(tmp_path, controller)
    try:
        canvas.enter_timeline_gap(5_000, 60_000)
        assert controller.calls == [("stop",)]
        assert canvas._parked_media_path == ""
    finally:
        canvas.deleteLater()


def test_empty_state_clears_a_parked_file(tmp_path):
    controller = _Controller()
    canvas, _source = _canvas(tmp_path, controller)
    try:
        canvas.enter_timeline_gap(5_000, 60_000)
        controller.calls.clear()
        canvas.enter_empty_playback_state()
        assert ("stop",) in controller.calls
        assert canvas._parked_media_path == ""
    finally:
        canvas.deleteLater()


class _RecordingActor:
    def __init__(self):
        self.posts = []

    def post(self, callback, *, coalesce_key="", foreground=False, deferred=False, on_discard=None):
        self.posts.append((callback, coalesce_key))
        return True

    def begin_seek(self, generation, target):
        return None


class _RunningProcess:
    def poll(self):
        return None


def test_controller_parks_with_a_black_mask_and_resumes_with_a_seek(tmp_path):
    executable = tmp_path / "mpv.exe"
    executable.write_bytes(b"mpv")
    controller = MpvController(executable)
    controller._process = _RunningProcess()
    controller._actor = actor = _RecordingActor()
    sent = []
    controller._send = lambda command, timeout=2.0: sent.append(list(command)) or {}
    controller._clear_owned_overlays = lambda: None

    assert not controller.post_park_media()  # nothing loaded: nothing to keep
    controller._subtitle_media_path = str(tmp_path / "a.mp4")
    controller._subtitle_media_ready = True
    assert controller.post_park_media()
    actor.posts[-1][0]()
    assert sent == [["set_property", "pause", True],
                    ["set_property", "brightness", -100],
                    ["set_property", "contrast", -100]]
    assert "stop" not in [command[0] for command in sent]

    sent.clear()
    assert controller.post_unpark_at(12.5, generation=7, paused=False)
    actor.posts[-1][0]()
    assert sent == [["seek", 12.5, "absolute+exact"], ["set_property", "pause", False]]
    assert controller.source_epoch >= 7

    sent.clear()
    assert controller.post_set_video_masked(False)
    actor.posts[-1][0]()
    assert sent == [["set_property", "brightness", 0], ["set_property", "contrast", 0]]

    # A real stop while masked also restores the picture for the next file.
    controller._video_masked = True
    sent.clear()
    assert controller.post_clear_media()
    actor.posts[-1][0]()
    assert sent[-1] == ["stop"]
    assert ["set_property", "brightness", 0] in sent and not controller._video_masked


def _seam_project(tmp_path, gap_ms):
    v1 = tmp_path / "v1.mp4"
    v2 = tmp_path / "v2.mp4"
    v3 = tmp_path / "v3.mp4"
    for path in (v1, v2, v3):
        path.write_bytes(path.name.encode())
    project = SubtitleProject(
        media=StudioMedia(path=str(v1), duration_ms=60_000, width=1920, height=1080),
        cues=[StudioCue("c1", 0, 1_000, "cue")],
    )
    project.validate()
    project.video_tracks[0].locked = False
    track = create_video_track(project)
    first = add_media_asset(project, v2, fingerprint="v2", duration_ms=30_000)
    second = add_media_asset(project, v3, fingerprint="v3", duration_ms=30_000)
    add_video_clip(project, track.id, first.asset_id, timeline_in_ms=0,
                   source_in_ms=0, source_out_ms=6_535)
    add_video_clip(project, track.id, second.asset_id, timeline_in_ms=6_535 + gap_ms,
                   source_in_ms=0, source_out_ms=5_000)
    set_video_track_state(project, "V1", enabled=False)
    project.validate()
    return project


def _page(project, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_CUT_PREVIEW", "0")
    page = SubtitleStudioPage()
    page.project = project
    page.video.controller = _Controller()
    page.video._paused = True
    page._sync_video_compositor = lambda *_args, **_kwargs: None
    page._apply_active_video_track_volume = lambda _track_id: None
    return page


def test_a_subframe_seam_at_a_cut_shows_the_next_clip_not_a_gap(tmp_path, monkeypatch):
    page = _page(_seam_project(tmp_path, gap_ms=12), monkeypatch)
    try:
        page._resolve_multitrack_preview(3_000)
        result = page._resolve_multitrack_preview(6_540)  # inside the 12 ms seam
        assert result is not None
        target, _switched = result
        assert Path(str(target["source_path"])).name == "v3.mp4"
        assert page._active_video_preview_key != "__gap__"
        assert not page.video._clock_only
    finally:
        page.close_page()
        page.deleteLater()


def test_a_real_gap_of_more_than_a_frame_still_enters_the_gap(tmp_path, monkeypatch):
    page = _page(_seam_project(tmp_path, gap_ms=500), monkeypatch)
    try:
        page._resolve_multitrack_preview(3_000)
        assert page._resolve_multitrack_preview(6_700) is None
        assert page._active_video_preview_key == "__gap__"
        assert page.video._clock_only
    finally:
        page.close_page()
        page.deleteLater()
