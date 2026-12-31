"""A zoom in motion stretches the last exact picture and settles on a full redraw."""
import pytest
from PySide6.QtCore import QRect
from PySide6.QtTest import QTest

from tests.test_timeline_static_damage import _full, _picture, _project, _timeline


@pytest.fixture
def preview(monkeypatch):
    """Previews regardless of how fast this machine redraws."""
    from twobyteasr.studio import timeline_static_zoom
    monkeypatch.setattr(timeline_static_zoom, 'ZOOM_PREVIEW_MIN_S', 0.0)


def _previewed(timeline, dpr=1.0):
    image = _picture(timeline, dpr)
    assert timeline._last_paint_stats.get('static_zoom_preview'), timeline._last_paint_stats
    return image


def _exact(timeline, dpr=1.0):
    image = _full(timeline, dpr)
    assert 'static_zoom_preview' not in timeline._last_paint_stats
    return image


def _part(image, rect, dpr):
    return image.copy(QRect(round(rect.x() * dpr), round(rect.y() * dpr),
                            int(rect.width() * dpr), int(rect.height() * dpr)))


@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
def test_video_headers_are_reused_only_for_content_patches(preview, monkeypatch, dpr):
    from twobyteasr.studio import studio_video_track
    from twobyteasr.timeline.studio_media_pool import create_video_track

    project = _project()
    project.validate()
    create_video_track(project, 'V2')
    timeline = _timeline(project, (1180, 680))
    original = studio_video_track.paint_video_track_header
    calls = []

    def draw(*args, **kwargs):
        calls.append(kwargs['track_id'])
        return original(*args, **kwargs)

    monkeypatch.setattr(studio_video_track, 'paint_video_track_header', draw)
    try:
        _exact(timeline, dpr)
        assert set(calls) == {'V1', 'V2'}
        calls.clear()
        timeline._zoom_at(650, 0.8)
        shown = _previewed(timeline, dpr)
        assert calls == []
        exact = _exact(timeline, dpr)
        assert set(calls) == {'V1', 'V2'}
        for row in timeline._video_track_rects().values():
            rect = QRect(0, round(row.top()) + 2, timeline._content_right() - 1, round(row.height()) - 4)
            assert _part(shown, rect, dpr) == _part(exact, rect, dpr)
    finally:
        timeline.close()


@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
@pytest.mark.parametrize('factor', (0.8, 1.25))
def test_zoom_preview_keeps_headers_ruler_and_new_time_exact(preview, dpr, factor):
    timeline = _timeline(_project())
    try:
        _exact(timeline, dpr)
        header, right = timeline.TRACK_HEADER_WIDTH, timeline._content_right()
        timeline._zoom_at((header + right) / 2, factor)
        assert not timeline._static_timeline_dirty
        shown, exact = _previewed(timeline, dpr), _exact(timeline, dpr)
        assert shown != exact  # stretched in between
        height = timeline.height()
        parts = [QRect(0, 0, header - 8, height), QRect(right + 2, 0, timeline.width() - right - 2, height),
                 QRect(header + 2, 0, right - header - 4, timeline.RULER_HEIGHT - 2)]
        if factor > 1:  # a tenth of the window came into view on each side
            parts += [QRect(header + 2, 0, 80, height), QRect(right - 82, 0, 80, height)]
        for part in parts:
            assert _part(shown, part, dpr) == _part(exact, part, dpr), part
    finally:
        timeline.close()


def test_steps_stretch_the_same_exact_picture_and_rest_redraws_it(preview):
    timeline = _timeline(_project())
    try:
        timeline.show()
        _exact(timeline)
        source = timeline._static_timeline_cache[1].cacheKey()
        for factor in (0.9, 0.9, 1.1):
            timeline._zoom_at(600, factor)
            _previewed(timeline)
            assert timeline._static_timeline_cache[1].cacheKey() == source
        # A cursor repaint at the same window reuses the stretched picture.
        kept = timeline._zoom_preview[1]
        _previewed(timeline)
        assert timeline._zoom_preview[1] is kept
        QTest.qWait(400)
        assert timeline._zoom_preview is None and not timeline._zoom_preview_wanted
        assert timeline._static_timeline_cache[3][1] == timeline.visible_duration_ms
        settled = timeline._static_timeline_cache[1].toImage().copy()
        assert settled == _exact(timeline)
    finally:
        timeline.close()


@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
def test_covered_zoom_burst_uses_existing_video_until_settle(preview, monkeypatch, dpr):
    project = _project()
    project.validate()
    timeline = _timeline(project, (1180, 620))
    calls = []
    paint = timeline._paint_video_lanes

    def traced(*args, **kwargs):
        calls.append(timeline.visible_duration_ms)
        return paint(*args, **kwargs)

    try:
        _exact(timeline, dpr)
        monkeypatch.setattr(timeline, '_paint_video_lanes', traced)
        for _ in range(4):
            timeline._zoom_at(600, .8)
            _previewed(timeline, dpr)
        assert calls == [19200]
        timeline._settle_static_pan()
        settled = _picture(timeline, dpr)
        assert calls[-1] == timeline.visible_duration_ms
        assert settled == _exact(timeline, dpr)
        timeline._zoom_at(600, .8)
        _previewed(timeline, dpr)
        timeline._zoom_at(600, 1.6)
        _previewed(timeline, dpr)
        assert calls[-1] == timeline.visible_duration_ms  # uncovered edge
    finally:
        timeline.close()


def test_only_slow_interactive_zooms_are_previewed(monkeypatch):
    from twobyteasr.studio import timeline_static_zoom
    timeline = _timeline(_project())
    try:
        _exact(timeline)
        monkeypatch.setattr(timeline_static_zoom, 'ZOOM_PREVIEW_MIN_S', 60.0)
        timeline._zoom_at(600, 0.8)
        assert timeline._static_timeline_dirty  # fast enough: exact every step
        _picture(timeline, 1.0)
        monkeypatch.setattr(timeline_static_zoom, 'ZOOM_PREVIEW_MIN_S', 0.0)
        timeline.set_visible_window(timeline.visible_start_ms, timeline.visible_duration_ms // 2)
        assert timeline._static_timeline_dirty  # a jump from a command is exact
    finally:
        timeline.close()


def test_edits_selection_and_large_stretch_end_the_preview(preview):
    timeline = _timeline(_project())
    try:
        def zoom():
            timeline._zoom_at(600, 0.9)
            _previewed(timeline)

        def drawn_exactly():
            _picture(timeline, 1.0)
            assert 'static_zoom_preview' not in timeline._last_paint_stats
            shown = timeline._static_timeline_cache[1].toImage().copy()
            assert shown == _exact(timeline)

        _exact(timeline)
        zoom()
        timeline.set_selected('c8')
        drawn_exactly()
        zoom()
        timeline.project.cues[8].text = '改过的字幕'
        timeline.invalidate_cue('c8')
        drawn_exactly()
        zoom()
        timeline._zoom_at(600, 0.4)
        drawn_exactly()
    finally:
        timeline.close()


def test_dense_overview_is_not_partly_cached_by_a_zoom(preview):
    timeline = _timeline(_project(count=12_000, step=1500), (1180, 420))
    try:
        timeline.set_visible_window(2_000_000, 6_000_000)
        _exact(timeline)
        assert timeline._static_dense_overview
        timeline._zoom_at(600, 1.25)
        shown = _picture(timeline, 1.0)
        assert 'static_zoom_preview' not in timeline._last_paint_stats
        timeline._dense_cue_span_cache.clear()
        assert shown == _exact(timeline)
    finally:
        timeline.close()


@pytest.mark.parametrize('move', ('zoom in', 'zoom out', 'pan'))
def test_a_clip_name_is_not_left_behind_while_the_view_moves(preview, move):
    # It sticks to the left edge; the stretched or scrolled lane showed a second one.
    project = _project()
    project.media.display_name = 'a fairly long recording name 2026-12-07.mp4'
    project.validate()
    timeline = _timeline(project, (1180, 620))
    try:
        rows = list(timeline._video_track_rects().values())
        assert rows and project.video_tracks[0].clips
        _exact(timeline)
        if move == 'pan':
            timeline.set_visible_window(timeline.visible_start_ms + 2400, timeline.visible_duration_ms)
            shown = _picture(timeline, 1.0)
            assert timeline._last_paint_stats.get('static_pan_patch')
            timeline.visible_start_ms = timeline._static_timeline_cache[3][0]
        else:
            timeline._zoom_at(700, 0.8 if move == 'zoom in' else 1.25)
            shown = _previewed(timeline)
        exact = _exact(timeline)
        for row in rows:
            lane = QRect(230, round(row.top()) + 1, timeline._content_right() - 232, round(row.height()) - 2)
            assert _part(shown, lane, 1.0) == _part(exact, lane, 1.0)
    finally:
        timeline.close()
