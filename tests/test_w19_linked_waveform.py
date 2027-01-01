"""The same waveform peaks are reused on a long, densely edited timeline."""
import numpy as np
import pytest
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QPainterPath, QRegion
from PySide6.QtWidgets import QApplication

from scripts.verify_document_matched import fixture
from twobyteasr.playback.waveform_cache import WaveformLevel
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.timeline_waveform_lanes import _PeakTiles
from twobyteasr.studio.waveform_tiles import build_envelope


class Peaks:
    def __init__(self):
        self.calls = []

    def read_window(self, start, end, width):
        self.calls.append((start, end, width))
        samples = np.arange(int(start // 10), int(np.ceil(end / 10)))
        values = (np.sin(samples * .031) ** 4 + .05).astype('float32')
        return WaveformLevel(0, len(samples), 10., 'peaks'), np.column_stack((-values, values))


@pytest.fixture
def timeline():
    app = QApplication.instance() or QApplication([])
    t = WaveformTimeline()
    try:
        yield t
    finally:
        t.close()
        t.deleteLater()
        app.processEvents()


def test_many_short_intervals_fit_the_original_point_budget(timeline):
    reader = Peaks()
    row = QRectF(0, 0, 1600, 60)
    def pieces(clip, width):
        start = clip * 5000
        return timeline._waveform_envelope_tiles(reader, start, start+4000, 0, width, row, start, start+4000)

    first = [pieces(i, 4) for i in range(315)]
    reads = len(reader.calls)
    assert reads >= 315
    assert first == [pieces(i, 4) for i in range(315)]
    assert len(reader.calls) == reads
    assert pieces(22, 12) != first[22]
    assert len(reader.calls) > reads
    tiles = timeline._waveform_tile_cache
    assert tiles._points == sum(path.elementCount() for path, _ in tiles.values())
    assert tiles._points <= tiles.MAX_POINTS
    tiles.clear()
    assert tiles._points == 0


def test_peak_budget_handles_replacement_and_eviction():
    tiles = _PeakTiles()
    path = QPainterPath()
    for i in range(1024):
        path.lineTo(i, i % 2)
    for key in range(150):
        tiles[key] = (path, {})
        tiles[key] = (path, {})
    assert 0 not in tiles and 149 in tiles
    assert tiles._points == len(tiles) * path.elementCount() <= tiles.MAX_POINTS
    for key in range(3000):
        tiles[key] = (QPainterPath(), {})
    assert len(tiles) == tiles.MAX_ENTRIES and not tiles._points


def test_narrow_damage_in_long_clip_skips_unaffected_tiles_without_changing_scale(timeline):
    reader = Peaks()
    args = (reader, 0, 30000, 228, 3228, QRectF(0, 40, 3228, 60), 0, 30000)
    timeline._waveform_repaint_region = QRegion(QRect(1600, 50, 25, 20))
    cropped = timeline._waveform_envelope_tiles(*args)
    assert len(cropped) == 1 and len(reader.calls) == 1
    timeline._waveform_repaint_region = None
    full = timeline._waveform_envelope_tiles(*args)
    assert cropped == full[1:2] and len(reader.calls) == 3


@pytest.mark.parametrize('dpr', [1., 1.25, 1.75])
def test_one_arrival_preserves_other_requests_and_matches_full_paint(timeline, tmp_path, monkeypatch, dpr):
    movie = tmp_path / 'linked.mp4'
    raw = fixture(movie, 200, 180)
    raw['studio_state']['video_thumbnails_visible'] = False
    t = timeline
    t.resize(1200, 520)
    t.set_project(SubtitleProject.from_dict(raw))
    t.thumbnail_requests_enabled = False
    t.set_waveform_visible(True)
    t.set_visible_window(0, 180 * 4000)
    t.ensurePolished()
    reader = Peaks()
    monkeypatch.setattr(t, 'waveform_cache_for_source', lambda *_: reader)
    t._paint_geometry_cache = {}
    t._waveform_tile_jobs = {}
    palette = t._timeline_palette()
    t._static_picture(palette, dpr)  # resolve fallback fonts before comparing complete pictures
    t.update()
    t._static_picture(palette, dpr)
    all_requests = t._waveform_tile_jobs
    assert len(all_requests) >= 25
    key, job = list(all_requests.items())[8]
    expected_locations = dict(t._display_wave_rects)
    t._waveform_tile_jobs = {}
    t._waveform_tile_ready(t.project, key, reader, build_envelope(*job))
    t._wave_patch_all = False
    dirty = t._wave_patch_region
    assert not dirty.isEmpty()
    calls = []
    original = t._waveform_envelope_tiles

    def envelope(*args):
        calls.append(1)
        return original(*args)

    monkeypatch.setattr(t, '_waveform_envelope_tiles', envelope)
    assert t._patch_waveform_rows(t._static_timeline_cache, palette, dpr)
    assert 0 < len(calls) < 40
    assert not t._waveform_tile_jobs, 'a partial job would cancel the remaining viewport'
    assert t._display_wave_rects == expected_locations
    assert t._waveform_repaint_region is None
    partial = t._static_timeline_cache[1].toImage().copy()
    t.update()
    full = t._static_picture(palette, dpr)[0].toImage()
    assert full == partial
    t.set_visible_window(240000, 16000)
    t.update()
    t._waveform_tile_jobs = {}
    t._static_picture(palette, dpr)
    assert 0 < len(t._waveform_tile_jobs) <= 8
    assert not (set(t._display_wave_rects) & set(expected_locations))
    t._paint_geometry_cache = None
