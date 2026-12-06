"""Waveform lane tiles: playback follow reuses envelopes instead of rebuilding.

2026-10-12: at 4x the follow scroll repainted the timeline ~38 times a second
and every paint re-read and re-bucketed the visible waveform (about a third
of the GUI thread). Tiles on a fixed source-time grid keep their envelope
while only the view moves; still-decoding tiles are never cached.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication


class _Cache:
    """10 ms buckets whose values depend only on absolute time."""

    def __init__(self, covered_until_ms=None):
        self.calls = []
        self.covered_until_ms = covered_until_ms

    def read_window(self, start_ms, end_ms, pixel_width):
        from twobyteasr.playback.waveform_cache import WaveformLevel

        self.calls.append((start_ms, end_ms))
        end = end_ms if self.covered_until_ms is None else min(end_ms, self.covered_until_ms)
        first, last = int(start_ms // 10), int(max(start_ms, end) // 10)
        index = np.arange(first, last)
        values = (0.2 + 0.6 * np.abs(np.sin(index * 0.37))).astype("float32")
        pairs = np.stack([-values, values], axis=1)
        return WaveformLevel(0, 1, 10.0, "fixture"), pairs


def _timeline():
    QApplication.instance() or QApplication([])
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    return WaveformTimeline()


def test_arriving_tile_fades_from_prior_pixels_without_touching_neighbours(monkeypatch):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QPainter, QPixmap, QRegion
    from twobyteasr.studio import studio_timeline

    timeline = _timeline()
    timeline.resize(800, 220)
    timeline.show()
    area = QRect(timeline.TRACK_HEADER_WIDTH + 20, 120, 40, 18)
    baseline = QPixmap(timeline.size())
    baseline.fill(Qt.GlobalColor.black)
    clock = [0.0]
    monkeypatch.setattr(studio_timeline, 'perf_counter', lambda: clock[0])
    monkeypatch.setattr(timeline, '_audio_track_rects', lambda: {'audio': QRectF(0, 110, 800, 50)})
    def render(painter, *args, **kwargs):
        assert kwargs['media_partition'] == 'audio'
        assert painter.device().size() == area.size()
        painter.fillRect(area, Qt.GlobalColor.white)
        timeline._wave_arrivals.append(area)
    monkeypatch.setattr(timeline, '_render_static', render)
    timeline._wave_patch_region = QRegion(area)
    try:
        assert timeline._patch_waveform_rows((None, baseline, None, (0, 0, 0, 0, 0)), None, 1)
        levels = []
        for clock[0] in (0, .030, .060, .090, .121):
            frame = baseline.copy()
            with QPainter(frame) as painter:
                timeline._paint_wave_reveals(painter, 0)
            image = frame.toImage()
            levels.append(image.pixelColor(area.center()).red())
            assert image.pixelColor(area.right()+1, area.center().y()).red() == 0
        assert levels[0] == 0 and levels[-1] == 255
        assert all(a < b for a, b in zip(levels, levels[1:]))
    finally:
        timeline.close()
        timeline.deleteLater()


def test_scrolling_at_one_zoom_reuses_tiles():
    timeline = _timeline()
    cache = _Cache()
    rect = QRectF(0, 100, 1600, 40)
    try:
        # 5 s of source across 800 px, then the view moves by 40 px steps.
        first = timeline._waveform_envelope_tiles(cache, 10_000, 15_000, 228, 1028, rect, 0, 60_000)
        assert first
        calls = len(cache.calls)
        for step in range(1, 20):
            shift = step * 250  # 250 ms = 40 px at 6.25 ms/px
            pieces = timeline._waveform_envelope_tiles(cache, 10_000 + shift, 15_000 + shift,
                                                       228, 1028, rect, 0, 60_000)
            assert pieces
        # Moving 4.75 s at this zoom crosses at most one new tile (6.4 s each).
        assert len(cache.calls) - calls <= 1
    finally:
        timeline.deleteLater()


def test_tile_positions_follow_time_and_stay_inside_the_clip():
    timeline = _timeline()
    cache = _Cache()
    rect = QRectF(0, 100, 1600, 40)
    try:
        pieces = timeline._waveform_envelope_tiles(cache, 10_000, 15_000, 228, 1028, rect, 9_000, 14_000)
        ms_per_px = 5000 / 800
        for path, origin_x in pieces:
            bounds = path.boundingRect()
            start_ms = 10_000 + (origin_x - 228) * ms_per_px
            end_ms = start_ms + bounds.width() * ms_per_px
            assert start_ms >= 9_000 - 1 and end_ms <= 14_000 + ms_per_px
        # Every source read stays inside the clip's own source range.
        assert all(9_000 <= start and end <= 14_000 for start, end in cache.calls)
    finally:
        timeline.deleteLater()


def test_partially_decoded_tiles_are_not_cached():
    timeline = _timeline()
    cache = _Cache(covered_until_ms=11_000)
    rect = QRectF(0, 100, 1600, 40)
    try:
        timeline._waveform_envelope_tiles(cache, 10_000, 15_000, 228, 1028, rect, 0, 60_000)
        calls = len(cache.calls)
        timeline._waveform_envelope_tiles(cache, 10_000, 15_000, 228, 1028, rect, 0, 60_000)
        assert len(cache.calls) > calls  # re-read until the decode covers it
        cache.covered_until_ms = None
        timeline._waveform_envelope_tiles(cache, 10_000, 15_000, 228, 1028, rect, 0, 60_000)
        calls = len(cache.calls)
        timeline._waveform_envelope_tiles(cache, 10_000, 15_000, 228, 1028, rect, 0, 60_000)
        assert len(cache.calls) == calls
    finally:
        timeline.deleteLater()


def test_lane_height_changes_reuse_tiles():
    # 2026-10-22: dragging the workspace divider changes the audio lane
    # height on every step; tiles are kept at unit amplitude and scaled.
    timeline = _timeline()
    cache = _Cache()
    try:
        short = timeline._waveform_envelope_tiles(cache, 10_000, 15_000, 228, 1028, QRectF(0, 100, 1600, 40), 0, 60_000)
        calls = len(cache.calls)
        tall = timeline._waveform_envelope_tiles(cache, 10_000, 15_000, 228, 1028, QRectF(0, 100, 1600, 80), 0, 60_000)
        assert len(cache.calls) == calls
        assert [x for _path, x in short] == [x for _path, x in tall]
        for (low, _x), (high, _x2) in zip(short, tall):
            assert abs(high.boundingRect().height() - 2 * low.boundingRect().height()) < 0.01
            assert abs(high.boundingRect().width() - low.boundingRect().width()) < 0.01
    finally:
        timeline.deleteLater()


def test_incomplete_retry_never_erases_or_shortens_displayed_waveform():
    timeline = _timeline()
    cache = _Cache(covered_until_ms=11_300)
    args = (cache, 10_000, 15_000, 0, 800, QRectF(0, 0, 800, 40), 10_000, 15_000)
    try:
        original = timeline._waveform_envelope_tiles(*args)[0][0]
        assert not original.isEmpty()
        for cache.covered_until_ms in (10_600, 10_000):
            assert timeline._waveform_envelope_tiles(*args)[0][0] == original
    finally:
        timeline.deleteLater()
