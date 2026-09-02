"""Round 13 (2026-09-02): three user-reported regressions.

1. AI web-theme completion left the design-draft card stuck on
   "正在生成网页视觉主题..." — _finish_ai_progress_bar referenced
   generation/stage from a different function (NameError aborted the slot
   before the card update and theme application).
2. Natural EOF black-screen: playhead == last clip out (half-open interval)
   resolved to "__gap__" → suspend_media_async → mpv ``stop`` → idle player
   rejected every later seek; same-path re-entry never reloaded.
3. 2-4x playhead judder: singleShot(20) vs 16ms source ticks beat
   (10/32ms intervals); replaced by a persistent 20ms flush timer.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QProgressBar, QPushButton

import pytest

from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _project(tmp_path: Path) -> SubtitleProject:
    v1 = tmp_path / "v1.mp4"
    v1.write_bytes(b"v1")
    project = SubtitleProject(
        media=StudioMedia(path=str(v1), duration_ms=600_000, width=1920, height=1080),
        cues=[StudioCue("c1", 0, 3_200, "字幕")],
    )
    project.validate()
    project.video_tracks[0].locked = False
    project.validate()
    return project


# ---------------------------------------------------------------------------
# 1) AI completion slot must not NameError and must update the card
# ---------------------------------------------------------------------------

def test_web_theme_ready_updates_card_and_applies_theme(tmp_path):
    _app()
    from twobyteasr.studio_ai_flow import StudioAIFlowMixin

    holder = SimpleNamespace()
    for name in (
        "_finish_ai_progress_bar", "_set_ai_input_sections_visible",
        "_ai_web_theme_ready",
    ):
        setattr(holder, name, getattr(StudioAIFlowMixin, name).__get__(holder))
    holder.ai_progress_bar = QProgressBar()
    holder.ai_progress_bar.setVisible(True)  # the buggy branch needs a visible bar
    holder.ai_generate = QPushButton("取消生成")
    holder.ai_confidence = QPushButton("conf")
    holder.ai_suggestion_title = QPushButton("title")
    from PySide6.QtWidgets import QTextEdit

    holder.ai_preview = QTextEdit()
    holder.ai_use_local_fallback = QPushButton("fallback")
    holder.ai_suggestion_card = QPushButton("card")
    holder._ai_request_active = True
    holder._ai_cancel_event = object()
    holder._ai_request_generation = 7
    holder._ai_generation_window = None
    holder.project = _project(tmp_path)
    traces: list[tuple] = []
    holder._studio_trace = lambda event, **fields: traces.append((event, fields))
    applied: list[tuple] = []
    holder._apply_web_theme = lambda cue_id, theme: applied.append((cue_id, theme)) or True

    suggestion = SimpleNamespace(
        source="ai",
        message="已生成",
        elapsed_seconds=49.1,
        provider="grok_oauth",
        theme={"name": "Joker Slot", "concept": "小丑牌", "notes": "像素老虎机"},
        trace_path="",
    )
    holder._ai_web_theme_ready(7, "c1", suggestion)

    # Before the fix this raised NameError(generation) and every assertion
    # below failed: the card stayed on "正在生成网页视觉主题...".
    assert holder.ai_generate.text() == "重新生成"
    assert "Joker Slot" in holder.ai_suggestion_title.text()
    assert "49s" in holder.ai_confidence.text()
    assert "小丑牌" in holder.ai_preview.toPlainText()
    assert applied and applied[0][0] == "c1"
    assert holder._ai_request_active is False


def test_stage_changed_records_design_stage_trace(tmp_path):
    _app()
    from twobyteasr.studio_ai_flow import StudioAIFlowMixin

    holder = SimpleNamespace()
    holder._ai_stage_changed = StudioAIFlowMixin._ai_stage_changed.__get__(holder)
    holder._update_ai_progress_bar = StudioAIFlowMixin._update_ai_progress_bar.__get__(holder)
    holder.ai_confidence = QPushButton("conf")
    holder.ai_progress_bar = QProgressBar()
    holder._ai_generation_window = None
    holder._ai_request_generation = 3
    traces: list[tuple] = []
    holder._studio_trace = lambda event, **fields: traces.append((event, fields))

    holder._ai_stage_changed(3, "VALIDATING")

    assert ("AI_DESIGN_STAGE", {"generation": 3, "stage": "VALIDATING"}) in traces


# ---------------------------------------------------------------------------
# 2) EOF keeps the transport attached; gap re-entry rebinds
# ---------------------------------------------------------------------------

def _preview_page(tmp_path: Path):
    from twobyteasr.studio_ui import SubtitleStudioPage

    page = SubtitleStudioPage()
    page.project = _project(tmp_path)
    return page


def test_natural_eof_keeps_mpv_attached(tmp_path):
    _app()
    page = _preview_page(tmp_path)
    suspends: list[bool] = []
    page.video.suspend_media_async = lambda: suspends.append(True) or True
    page.video._media_attached = True
    page._active_video_preview_key = "primary"

    end = page._activate_multitrack_preview(600_000)
    past = page._activate_multitrack_preview(605_000)

    assert end is None and past is None
    assert suspends == []  # the old code stopped mpv here → black + dead audio
    assert page._active_video_preview_key == "primary"  # seeks keep working


def test_true_gap_still_suspends(tmp_path):
    _app()
    from twobyteasr.studio_media_pool import add_media_asset, add_video_clip
    from twobyteasr.studio_ui import SubtitleStudioPage

    page = SubtitleStudioPage()
    project = _project(tmp_path)
    v2 = tmp_path / "v2.mp4"
    v2.write_bytes(b"v2")
    asset = add_media_asset(project, v2, fingerprint="v2", duration_ms=100_000)
    # Hole: V1 [0, 300s) ... V-clip [500s, 600s); playhead 450s is a real gap.
    project.video_tracks[0].clips[0].timeline_out_ms = 300_000
    from twobyteasr.studio_media_pool import create_video_track

    track = create_video_track(project)
    add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=500_000)
    # No validate() here: it would re-sync V1 from the EditSequence and
    # restore the pre-shrink clip extent.
    page.project = project

    suspends: list[bool] = []
    page.video.suspend_media_async = lambda: suspends.append(True) or True
    page.video._media_attached = True
    page._active_video_preview_key = "primary"

    assert page._activate_multitrack_preview(450_000) is None
    assert suspends == [True]
    assert page._active_video_preview_key == "__gap__"


def test_gap_reentry_rebinds_same_path_after_suspend(tmp_path):
    _app()
    page = _preview_page(tmp_path)
    media = Path(page.project.media.path).resolve()
    page.video._media_path = str(media)
    page.video._media_attached = False  # what suspend leaves behind
    page._active_video_preview_key = "__gap__"
    rebinds: list[tuple] = []
    page.video.switch_media_at_async = (
        lambda *a, **k: rebinds.append(a) or True
    )

    result = page._activate_multitrack_preview(120_000)

    assert result is not None
    assert len(rebinds) == 1  # same path but detached → must loadfile again
    assert page._active_video_preview_key != "__gap__"


# ---------------------------------------------------------------------------
# 3) Playhead flush timer: persistent, steady, self-disarming
# ---------------------------------------------------------------------------

def test_position_changed_uses_persistent_flush_timer(tmp_path):
    _app()
    page = _preview_page(tmp_path)
    applied: list[int] = []
    page._apply_project_playhead = (
        lambda ms, *, defer_follow=False: applied.append(ms)
    )
    page.video._paused = False

    page._position_changed(1.0)
    timer = getattr(page, "_playhead_flush_timer", None)
    assert timer is not None and timer.isActive() and timer.interval() == 20
    assert applied == []  # throttled: queued, not applied synchronously
    assert page._playhead_ui_pending == (1.0, False)

    page._position_changed(1.5)  # newer sample replaces the queued one
    assert page._playhead_ui_pending == (1.5, False)

    page._flush_pending_playhead()
    assert applied == [1_500]
    assert page._playhead_ui_pending is None

    page._flush_pending_playhead()  # nothing new → disarm
    assert not timer.isActive()
    assert applied == [1_500]

    # Paused updates bypass the throttle entirely and cancel stale pending.
    page.video._paused = True
    page._position_changed(2.0)
    assert applied == [1_500, 2_000]
    assert page._playhead_ui_pending is None


def test_flush_timer_cadence_is_steady_50hz(tmp_path):
    """End-to-end cadence: 16ms source ticks must yield ~20ms UI updates.

    Guards the 10/32ms beat regression (visible as 2-4x playhead judder).
    """
    _app()
    page = _preview_page(tmp_path)
    import time

    stamps: list[float] = []
    page._apply_project_playhead = (
        lambda ms, *, defer_follow=False: stamps.append(time.perf_counter() * 1000.0)
    )
    page.video._paused = False
    from PySide6.QtCore import QTimer

    tick = QTimer()
    started = time.perf_counter()

    def on_tick() -> None:
        elapsed = time.perf_counter() - started
        if elapsed >= 1.2:
            tick.stop()
            return
        page._position_changed(elapsed * 4.0)

    tick.setInterval(16)
    tick.timeout.connect(on_tick)
    tick.start(16)
    horizon = time.perf_counter()
    while time.perf_counter() - horizon < 2.0 and tick.isActive():
        QApplication.processEvents()
        time.sleep(0.001)
    page.video._paused = True

    assert len(stamps) > 40, len(stamps)
    intervals = [stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1)]
    mean = sum(intervals) / len(intervals)
    assert 15.0 <= mean <= 26.0, mean  # ~20ms steady, not the 26+ms old beat
    jitter = (sum((v - mean) ** 2 for v in intervals) / len(intervals)) ** 0.5
    assert jitter < 4.0, jitter  # was ~12ms with the singleShot design
