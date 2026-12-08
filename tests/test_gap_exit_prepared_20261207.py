"""2026-12-07: leaving a timeline gap shows a picture that is already decoded.

Parking the file (2026-12-06) still left one exact seek at the gap's end:
120-150 ms of decoding. The next clip is known while the gap plays, so the
seek now runs under the black mask and the exit lifts the mask and unpauses.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from twobyteasr.playback.studio_mpv import MpvController
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_media_pool import (
    add_media_asset, add_video_clip, create_video_track, set_video_track_state)

from tests import test_gap_keepalive_20261206 as gap


class _Actor:
    """Records requests; runs no thread and no pipe."""

    _connection_generation = 1

    def __init__(self):
        self.posts, self.remembered, self.seeks, self.witnessed = [], [], [], 0
        self._source_generation = 0

    def post(self, callback, *, coalesce_key="", foreground=False, deferred=False, on_discard=None):
        self.posts.append((callback, coalesce_key, foreground))
        return True

    def begin_seek(self, generation, target):
        self._source_generation = generation
        self.seeks.append((generation, target))

    def _remember_property(self, name, value, *, source="property_change"):
        self.remembered.append((name, value, self._source_generation))

    def _queue_frame_witness(self):
        self.witnessed += 1


@pytest.fixture
def parked(tmp_path):
    executable = tmp_path / "mpv.exe"
    executable.write_bytes(b"mpv")
    controller = MpvController(executable)
    controller._process = gap._RunningProcess()
    controller._actor = _Actor()
    sent = []
    controller._send = lambda command, timeout=2.0: sent.append(list(command)) or {"data": 12.5}
    controller._clear_owned_overlays = lambda: None
    controller._subtitle_media_path = str(tmp_path / "a.mp4")
    controller._subtitle_media_ready = True
    assert controller.post_park_media()
    controller._actor.posts.pop()[0]()
    sent.clear()
    return controller, controller._actor, sent


def _prepare(controller, actor, target, *, ready=True):
    assert controller.post_prepare_gap_exit(target)
    callback, _key, foreground = actor.posts.pop()
    assert not foreground  # a foreground request could overtake the park
    callback()
    controller._gap_prepared.update(started=True, ready=ready)


def test_prepared_exit_lifts_the_mask_and_plays_without_a_seek(parked):
    controller, actor, sent = parked
    _prepare(controller, actor, 12.5)
    assert sent == [["seek", 12.5, "absolute+exact"]]
    sent.clear()
    assert controller.post_unpark_at(12.512, generation=7, paused=False)
    assert not controller._video_masked  # the canvas must not wait to unmask
    actor.posts.pop()[0]()
    assert [command for command in sent if command[0] == "seek"] == []
    assert sent[:3] == [["set_property", "brightness", 0], ["set_property", "contrast", 0],
                        ["set_property", "pause", False]]
    # The clock gets its acknowledgement for the new generation at once.
    assert actor.seeks == [(7, 12.5)] and ("time-pos", 12.5, 7) in actor.remembered
    assert actor._seek_completed_generation == 7 and actor.witnessed == 1
    assert controller.applied_seek_state()["generation"] == 7


@pytest.mark.parametrize("exit_at, change", [
    (20.0, {}),                     # the user clicked elsewhere in the clip
    (12.4, {}),                     # before the prepared picture
    (12.5, {"ready": False}),       # a gap shorter than the decode
    (12.5, {"connection": 99}),     # the pipe was reopened meanwhile
])
def test_anything_else_still_leaves_with_an_exact_seek(parked, exit_at, change):
    controller, actor, sent = parked
    _prepare(controller, actor, 12.5)
    controller._gap_prepared.update(change)
    sent.clear()
    assert controller.post_unpark_at(exit_at, generation=7, paused=True)
    assert controller._video_masked  # released by the canvas once the frame is there
    actor.posts.pop()[0]()
    assert sent == [["seek", exit_at, "absolute+exact"], ["set_property", "pause", True]]


def test_a_late_prepare_cannot_move_the_picture_after_the_gap(parked):
    controller, actor, sent = parked
    assert controller.post_prepare_gap_exit(12.5)
    late = actor.posts.pop()[0]
    controller.post_unpark_at(30.0, generation=7, paused=False)
    actor.posts.pop()[0]()
    sent.clear()
    assert late() is None and sent == []


def test_nothing_is_prepared_outside_a_gap(parked):
    controller, _actor, _sent = parked
    controller._video_masked = False
    assert not controller.post_prepare_gap_exit(12.5)


def _project(tmp_path):
    media = tmp_path / "v1.mp4"
    other = tmp_path / "v2.mp4"
    media.write_bytes(b"v1")
    other.write_bytes(b"v2")
    project = SubtitleProject(media=StudioMedia(path=str(media), duration_ms=60_000, width=1920, height=1080),
                              cues=[StudioCue("c1", 0, 1_000, "cue")])
    project.validate()
    project.video_tracks[0].locked = False
    track = create_video_track(project)
    asset = add_media_asset(project, other, fingerprint="v2", duration_ms=30_000)
    for start, source in ((0, 0), (8_000, 11_000), (20_000, 4_000)):
        add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=start,
                       source_in_ms=source, source_out_ms=source + 5_000)
    set_video_track_state(project, "V1", enabled=False)
    project.validate()
    return project


def test_the_page_prepares_each_following_clip_once(tmp_path, monkeypatch):
    page = gap._page(_project(tmp_path), monkeypatch)
    prepared = []
    page.video.prepare_gap_exit = lambda path, seconds: prepared.append((os.path.basename(path), seconds))
    try:
        page._resolve_multitrack_preview(3_000)
        for milliseconds in range(5_100, 7_900, 16):  # playing through the first gap
            assert page._resolve_multitrack_preview(milliseconds) is None
        assert prepared == [("v2.mp4", 11.0)]
        page._resolve_multitrack_preview(15_000)  # straight into the next gap
        page._resolve_multitrack_preview(6_000)   # and back
        assert prepared == [("v2.mp4", 11.0), ("v2.mp4", 4.0), ("v2.mp4", 11.0)]
    finally:
        page.close_page()
        page.deleteLater()
