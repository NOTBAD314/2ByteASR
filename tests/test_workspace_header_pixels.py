"""Check both the rendered headers and their independent fresh reference.

The full picture can itself reuse fixed headers. Clear only that cache when
asking for a fresh reference, as in test_timeline10_headers. The production
path, including the interactive zoom preview, stays intact.
"""
import pytest
from PySide6.QtCore import QRect

from tests.test_timeline_static_damage import _full, _picture, _project, _timeline


@pytest.mark.parametrize('dpr', (1., 1.25, 1.5, 1.75, 2.))
def test_zoomed_video_rows_match_a_real_uncached_draw(monkeypatch, dpr):
    from twobyteasr.studio import studio_video_track, timeline_static_zoom
    from twobyteasr.timeline.studio_media_pool import create_video_track
    monkeypatch.setattr(timeline_static_zoom, 'ZOOM_PREVIEW_MIN_S', 0.)
    project = _project()
    project.validate()
    create_video_track(project, 'V2')
    timeline = _timeline(project, (1180, 680))
    original = studio_video_track.paint_video_track_header
    calls = []

    def draw(*args, **kwargs):
        calls.append(kwargs['track_id'])
        return original(*args, **kwargs)

    def fresh():
        calls.clear()
        timeline._retained_headers = None
        result = _full(timeline, dpr)
        assert set(calls) == {'V1', 'V2'}
        assert not timeline._last_paint_stats.get('fixed_headers_reused')
        return result

    monkeypatch.setattr(studio_video_track, 'paint_video_track_header', draw)
    try:
        before = _full(timeline, dpr)
        assert before == fresh()
        calls.clear()
        timeline._zoom_at(650, .8)
        preview = _picture(timeline, dpr)
        assert timeline._last_paint_stats.get('static_zoom_preview') and not calls
        exact = _full(timeline, dpr)
        assert exact == fresh()
        for row in timeline._video_track_rects().values():
            rect = QRect(0, round((round(row.top()) + 2) * dpr),
                         int((timeline._content_right() - 1) * dpr), int((round(row.height()) - 4) * dpr))
            assert preview.copy(rect) == exact.copy(rect)
    finally:
        timeline.close()
