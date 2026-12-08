"""2026-12-06: cut / undo made playback loop on the same frame forever.

User diagnostics (daily 38cb8ecd10): 128 seeks in 10 s, 160 programmatic
seeks in 295 s, the playhead pulled back to the same piece start 0.3–1 ms
after every resume. Chain: a multitrack (imported / non-primary) clip makes
the canvas publish PROJECT time; the edit refresh after a razor cut rewrote
the page mode to "mapped"; the next frame compared the project time with a
SOURCE in-point and sought there without ``project_ms``; the clock clamped
the source value into the project range and the loop restarted.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from twobyteasr.playback.transport_coordinator import (
    SeekLoopBreaker,
    clock_domain_of,
    coherent_playback_mode,
)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline.studio_edit_sequence import (
    delete_timeline_range,
    ensure_edit_sequence,
    replace_runtime_sequence,
    split_at_playhead,
)
from twobyteasr.timeline.studio_media_pool import (
    add_media_asset,
    add_video_clip,
    create_video_track,
    set_video_track_state,
    sync_primary_video_track_from_sequence,
)


def _app():
    return QApplication.instance() or QApplication([])


class _Controller:
    running = True

    def __init__(self):
        self.load_at = []
        self.seeks = []
        self.paused = []

    def post_load_at(self, path, seconds, *, generation):
        self.load_at.append((str(Path(path).resolve()), seconds, generation))
        return True

    def post_seek(self, seconds, **kwargs):
        self.seeks.append((seconds, kwargs))
        return True

    def post_set_paused(self, paused):
        self.paused.append(bool(paused))
        return True

    def set_speed(self, value):
        return None

    def set_raw_overlay(self, *args, **kwargs):
        return None

    def remove_overlay(self, *args, **kwargs):
        return None


def _project(tmp_path: Path) -> SubtitleProject:
    """V1 primary is cut (source 1..30 s deleted) and hidden; V2 is the base.

    The V2 clip plays from timeline 9 s, so at project 10 s the canvas runs
    in project time while the primary sequence piece under the playhead
    starts at SOURCE 30 s — the exact numbers that produced the loop.
    """
    v1 = tmp_path / "v1.mp4"
    v2 = tmp_path / "v2.mp4"
    v1.write_bytes(b"v1")
    v2.write_bytes(b"v2")
    project = SubtitleProject(
        media=StudioMedia(path=str(v1), duration_ms=175_000, width=1920, height=1080),
        cues=[StudioCue("c1", 0, 1_000, "cue")],
    )
    project.validate()
    project.video_tracks[0].locked = False
    sequence = ensure_edit_sequence(project)
    sequence = delete_timeline_range(sequence, 1_000, 30_000)
    sequence = split_at_playhead(sequence, 20_000)
    replace_runtime_sequence(project, sequence)
    sync_primary_video_track_from_sequence(project, sequence)
    asset = add_media_asset(project, v2, fingerprint="v2", duration_ms=180_000)
    track = create_video_track(project)
    add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=9_000)
    set_video_track_state(project, "V1", enabled=False)
    project.validate()
    return project


def _page(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("TWOBYTEASR_CUT_PREVIEW", "0")
    project = _project(tmp_path)
    page = SubtitleStudioPage()
    page.project = project
    controller = _Controller()
    page.video.controller = controller
    page.video._media_path = project.media.path
    page.video._paused = True
    page._sync_video_compositor = lambda *_args, **_kwargs: None
    page._apply_active_video_track_volume = lambda _track_id: None
    page._refresh_edit_playback_state()
    page._sync_multitrack_preview_at(10_000)
    _acknowledge_seek(page)
    return page, controller


def _acknowledge_seek(page):
    """mpv confirmed the bind seek; positions now come from playback."""
    clock = page.video._playback_clock
    clock._exact_seek_pending = False
    clock._seeking = False
    clock._seek_target_ms = None


def _close(page):
    page.close_page()
    page.deleteLater()


def test_transport_coordinator_contract():
    class Canvas:
        _project_time_mapping_enabled = False
        _clock_only = False

    canvas = Canvas()
    assert clock_domain_of(canvas) == "source"
    canvas._project_time_mapping_enabled = True
    assert clock_domain_of(canvas) == "project"
    canvas._project_time_mapping_enabled = False
    canvas._clock_only = True  # timeline gap: unattached project clock
    assert clock_domain_of(canvas) == "project"
    assert coherent_playback_mode("mapped", "project") == "multitrack"
    assert coherent_playback_mode("mapped", "source") == "mapped"
    assert coherent_playback_mode("source", "project") == "source"


def test_seek_loop_breaker_refuses_third_seek_to_same_target():
    now = [0.0]
    breaker = SeekLoopBreaker(clock=lambda: now[0])
    assert breaker.allow(30_000)
    now[0] += 0.1
    assert breaker.allow(30_010)  # within tolerance: same target
    now[0] += 0.1
    assert not breaker.allow(30_000)
    assert breaker.tripped == 1
    assert breaker.allow(45_000)  # a different target is a real seek
    now[0] += 1.0  # the window expired
    assert breaker.allow(30_000)


def test_edit_refresh_keeps_project_time_mode_for_multitrack_base(tmp_path, monkeypatch):
    page, _controller = _page(tmp_path, monkeypatch)
    try:
        assert page._playback_mode == "multitrack"
        assert page.video.clock_domain == "project"
        # Razor cut / undo schedules this refresh on the next event-loop turn.
        page._refresh_edit_playback_state()
        assert page._playback_mode != "mapped"
        assert page.video.clock_domain == "project"
        # A project-time canvas keeps the TIMELINE duration: a source
        # duration here clamped seeks to the project end (340830 ms).
        assert page.video._duration_override > 0
    finally:
        _close(page)


def test_playing_after_cut_and_undo_never_reseeks_the_piece_start(tmp_path, monkeypatch):
    page, controller = _page(tmp_path, monkeypatch)
    seeks = []
    applied = []
    try:
        page._refresh_edit_playback_state()
        page.video._paused = False
        page.video.seek = lambda *args, **kwargs: seeks.append((args, kwargs))
        page._apply_project_playhead = lambda ms, **_kwargs: applied.append(int(ms))
        # 60 frames of the project clock after the cut ...
        for frame in range(60):
            page._position_changed(10.0 + frame * 0.016, _bypass_throttle=True)
        # ... then undo (another refresh) and 60 more frames.
        page._refresh_edit_playback_state()
        for frame in range(60):
            page._position_changed(11.0 + frame * 0.016, _bypass_throttle=True)
        assert seeks == []
        assert applied[0] == 10_000 and applied[-1] >= 11_900
        # Monotonic project time: no backward jump to a source in-point.
        assert all(b >= a for a, b in zip(applied, applied[1:]))
        assert controller.seeks == []
    finally:
        _close(page)


def test_stale_mapped_mode_on_project_canvas_is_repaired_not_reseeked(tmp_path, monkeypatch):
    page, _controller = _page(tmp_path, monkeypatch)
    seeks = []
    applied = []
    try:
        page._playback_mode = "mapped"  # the pre-fix stale state
        page.video._paused = False
        page.video.seek = lambda *args, **kwargs: seeks.append((args, kwargs))
        page._apply_project_playhead = lambda ms, **_kwargs: applied.append(int(ms))
        page._position_changed(10.5, _bypass_throttle=True)
        assert seeks == []
        assert applied == [10_500]
        assert page._playback_mode == "multitrack"
    finally:
        _close(page)


def test_corrective_seek_carries_project_ms_and_trips_the_breaker(tmp_path, monkeypatch):
    """Source-domain mapped route: the in-point correction stays bounded."""
    _app()
    monkeypatch.setenv("TWOBYTEASR_CUT_PREVIEW", "0")
    project = _project(tmp_path)
    set_video_track_state(project, "V1", enabled=True)
    page = SubtitleStudioPage()
    page.project = project
    seeks = []
    applied = []
    try:
        page._refresh_edit_playback_state()
        assert page._playback_mode == "mapped"
        assert page.video.clock_domain == "source"
        _acknowledge_seek(page)
        page.video.controller = _Controller()
        page.video._paused = False
        page.timeline.set_playhead(25_000)  # second piece: source 50 s+
        page._active_video_preview_clip_id = ""
        page.video.seek = lambda *args, **kwargs: seeks.append((args, kwargs))
        page._apply_project_playhead = lambda ms, **_kwargs: applied.append(int(ms))
        for _ in range(5):
            page._position_changed(10.0, _bypass_throttle=True)  # deleted source range
        assert 1 <= len(seeks) <= 2
        for args, kwargs in seeks:
            assert "project_ms" in kwargs
        assert getattr(page, "_seek_loop_breaker").tripped >= 1
    finally:
        _close(page)


def test_player_recovery_keeps_the_project_position(tmp_path, monkeypatch):
    """Real window, media on a slow share: mpv stalled right after a seek to
    project 10 s. The rebuilt player loaded source 1 s (correct: the clip
    starts at 9 s) but that 1 s was also written into the project clock; the
    playhead fell to 1 s, a second recovery took it to 0, playback stopped."""
    page, _controller = _page(tmp_path, monkeypatch)
    video = page.video
    try:
        clip_path = video._media_path
        assert video._project_time_mapping_enabled
        video._set_interpolation_base(10.0, paused=True, reason="test")
        for _attempt in range(2):  # the stall may repeat while the share is slow
            intent = video._recovery_load_intent()
            assert intent["seconds"] == 1.0 and intent["project_seconds"] == 10.0
            replacement = _Controller()
            replacement.source_epoch = video._playback_clock.generation
            replacement.post_load_at = lambda path, seconds, *, generation, _c=replacement, **_kw: (
                _c.load_at.append((path, seconds)) or True)
            replacement.set_paused = lambda _paused: None
            replacement.post_set_subtitle_visible = lambda _visible: True
            token = dict(intent=intent, previous=None, cancel=threading.Event())
            video._recovery_request = token
            video._receive_player_recovery(token, replacement, "")
            assert replacement.load_at[-1] == (clip_path, 1.0)
            assert video._base_time == 10.0
            assert video._playback_clock.snapshot().presentation_media_ms == 10_000
    finally:
        _close(page)
