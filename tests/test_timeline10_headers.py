import pytest
from PySide6.QtWidgets import QApplication

from scripts.verify_document_matched import fixture
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio.studio_timeline import WaveformTimeline

APP = QApplication.instance() or QApplication([])


def _frame(t, dpr):
    t.update()
    with t._timeline_paint_pass():
        return t._static_picture(t._timeline_palette(), dpr)[0].toImage().copy()


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.75])
def test_header_reuse_matches_fresh_pixels(dpr):
    t = WaveformTimeline()
    try:
        t.resize(1280, 400)
        t.thumbnail_requests_enabled = False
        t.set_project(SubtitleProject.from_dict(fixture("missing.mp4", 50, 3)))
        t.ensurePolished()
        t.set_visible_window(0, 12000)
        _frame(t, dpr)
        _frame(t, dpr)
        t.selected_video_clip_id = "v1"
        t.selected_segment_ids = {"v1"}
        t.set_visible_window(60000, 12000)
        t.set_selected("c0")
        reused = _frame(t, dpr)
        assert t._last_paint_stats.get("fixed_headers_reused")
        t._retained_headers = None
        assert _frame(t, dpr) == reused
        # Playback overscan extends only the right edge of the time window.
        t._following = lambda: True
        wide = _frame(t, dpr)
        assert wide.width() > reused.width()
        assert t._last_paint_stats.get("fixed_headers_reused")
        t._retained_headers = None
        assert _frame(t, dpr) == wide
        t._following = lambda: False
        for change in (
            lambda: setattr(t, "_hover_header_action", ("audio:A1", "solo")),
            lambda: setattr(t, "_gain_previews", {"A1": -4.5}),
            lambda: setattr(t.project.audio_tracks[0], "locked", True),
            lambda: setattr(t.project.video_tracks[0], "name", "重命名"),
            lambda: setattr(t.project.speakers[0], "name", "说话人"),
        ):
            change()
            fresh = _frame(t, dpr)
            assert not t._last_paint_stats.get("fixed_headers_reused")
            assert _frame(t, dpr) == fresh
            assert t._last_paint_stats.get("fixed_headers_reused")
    finally:
        t.close()


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.75])
def test_small_media_patch_draws_only_local_cards(monkeypatch, dpr):
    from PySide6.QtCore import QRect
    from twobyteasr.studio import studio_video_track

    t = WaveformTimeline()
    try:
        t.resize(1280, 400)
        t.thumbnail_requests_enabled = False
        t.set_project(SubtitleProject.from_dict(fixture("missing.mp4", 1000, 500)))
        t.ensurePolished()
        t.set_visible_window(240000, 80000)
        _frame(t, dpr)
        calls = []
        paint = studio_video_track.paint_folder_media_clip
        def count(*args, **kwargs):
            calls.append(kwargs["left"])
            return paint(*args, **kwargs)
        monkeypatch.setattr(studio_video_track, "paint_folder_media_clip", count)
        reference = _frame(t, dpr)
        assert len(calls) >= 20
        calls.clear()
        rows = t._media_repaint_region().boundingRect()
        t.update(QRect(655, rows.top(), 45, rows.height()))
        with t._timeline_paint_pass():
            image = t._static_picture(t._timeline_palette(), dpr)[0].toImage()
        assert t._last_paint_stats["static_damage_patch"]
        assert 1 <= len(calls) <= 4
        assert image == reference
        assert t._partition_time_window is None
    finally:
        t.close()
