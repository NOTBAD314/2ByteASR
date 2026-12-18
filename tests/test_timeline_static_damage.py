"""A partial timeline update patches the cached picture to exactly the full redraw."""
import pytest
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])


def _project(count=240, step=1500):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    cues = [StudioCue(f'c{i}', i * step, i * step + 1200, f'第{i}条字幕，中等长度',
                      speaker_id=('S00', 'S01')[i % 3 == 2]) for i in range(count)]
    project = SubtitleProject(StudioMedia('unavailable.mp4', duration_ms=count * step + 2000),
                              speakers=[StudioSpeaker('S00', '主播'), StudioSpeaker('S01', '嘉宾')], cues=cues)
    project.generation_metadata['translations'] = {cue.id: f'Line {i}' for i, cue in enumerate(cues)}
    return project


def _timeline(project, size=(1180, 420)):
    from twobyteasr.studio.studio_timeline import WaveformTimeline
    timeline = WaveformTimeline()
    timeline.resize(*size)
    timeline.thumbnail_requests_enabled = False
    timeline.set_project(project)
    timeline.set_bilingual(True)
    timeline.set_visible_window(6000, 24000)
    timeline.ensurePolished()
    # Offscreen fonts resolve on the first paint; compare later pictures only.
    for _ in range(2):
        timeline.update()
        _picture(timeline, 1.0)
    return timeline


def _picture(timeline, dpr):
    timeline._finish_caption_layout()
    timeline._paint_geometry_cache = {}
    timeline._waveform_tile_jobs = {}
    try:
        return timeline._static_picture(timeline._timeline_palette(), dpr)[0].toImage().copy()
    finally:
        timeline._paint_geometry_cache = None


def _full(timeline, dpr):
    timeline.update()
    image = _picture(timeline, dpr)
    assert 'static_damage_patch' not in timeline._last_paint_stats
    return image


def _patched(timeline, dpr):
    image = _picture(timeline, dpr)
    assert timeline._last_paint_stats.get('static_damage_patch'), timeline._last_paint_stats
    return image


@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
def test_selection_switch_patches_only_the_changed_cues(dpr):
    from twobyteasr.timeline.selection_scope import SelectionScope
    timeline = _timeline(_project())
    try:
        _full(timeline, dpr)
        for key in ('c6', 'c7', 'c9'):
            timeline.set_selected(key)
            patched = _patched(timeline, dpr)
            assert patched == _full(timeline, dpr)
        # A multi-selection and the cue controller's scopes go the same way.
        timeline.set_selected_ids(['c8', 'c10', 'c11'], 'c10')
        patched = _patched(timeline, dpr)
        assert patched == _full(timeline, dpr)
        timeline.set_selection_scope(SelectionScope.explicit(('c12',), 'c12'))
        patched = _patched(timeline, dpr)
        assert patched == _full(timeline, dpr)
        timeline.set_clock_selection_scope(SelectionScope.explicit(('c13',), 'c13'))
        patched = _patched(timeline, dpr)
        assert patched == _full(timeline, dpr)
    finally:
        timeline.close()


@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
def test_narrow_neighbours_keep_their_outline_at_the_patch_edge(dpr):
    # Ten minutes in view: blocks are a few pixels wide and the patch edge
    # cuts through a neighbour's outline (found in a real window, 2026-12-07).
    timeline = _timeline(_project(count=2000, step=2400), (1600, 420))
    try:
        timeline.set_visible_window(1_200_000, 600_000)
        _full(timeline, dpr)
        for index in range(503, 515):
            timeline.set_selected(f'c{index}')
            patched = _patched(timeline, dpr)
            assert patched == _full(timeline, dpr), index
    finally:
        timeline.close()


def test_text_edit_and_timing_range_patch_matches_full_redraw():
    project = _project()
    timeline = _timeline(project)
    try:
        _full(timeline, 1.0)
        cue = next(c for c in project.cues if c.id == 'c8')
        cue.text = '改过的字幕，长一点才能看出换行和省略的效果'
        timeline.invalidate_cue('c8')
        patched = _patched(timeline, 1.0)
        assert patched == _full(timeline, 1.0)
        project.generation_metadata['translations']['c9'] = 'A changed translation'
        timeline.invalidate_cue('c9')
        patched = _patched(timeline, 1.0)
        assert patched == _full(timeline, 1.0)
        # A ripple through the list path: later cues shift, the controller
        # reindexes without repainting and damages the shifted span.
        for later in project.cues:
            if later.start_ms >= 15000:
                later.start_ms -= 700
                later.end_ms -= 700
        timeline.reindex_project(repaint=False)
        timeline.invalidate_ranges([(14000, 31000)], {c.id for c in project.cues if c.start_ms >= 14000})
        patched = _patched(timeline, 1.0)
        assert patched == _full(timeline, 1.0)
    finally:
        timeline.close()


@pytest.mark.parametrize('duration', (8000, 24000))
def test_translation_row_patch_uses_the_same_font(duration):
    # The row took its font from the last cue block painted before it, which
    # a patch of the translation row alone never painted.
    timeline = _timeline(_project())
    try:
        timeline.set_visible_window(6000, duration)
        _full(timeline, 1.0)
        row = timeline._row_layout()[1].toAlignedRect()
        timeline.update(row.adjusted(300, 0, -500, 0))
        patched = _patched(timeline, 1.0)
        assert patched == _full(timeline, 1.0)
    finally:
        timeline.close()


def test_narrow_translation_blocks_do_not_style_their_text(monkeypatch):
    project = _project(count=2000, step=2400)
    translations = project.generation_metadata['translations']
    translations['c505'] = ''       # no block
    translations['c506'] = '……！'   # its display text can be empty: ask
    timeline = _timeline(project, (1600, 420))
    try:
        timeline.set_visible_window(1_200_000, 600_000)
        asked, display = [], type(timeline)._caption_display_text

        def record(self, cue, text, translation=False):
            if translation:
                asked.append(cue.id)
            return display(self, cue, text, translation)

        monkeypatch.setattr(type(timeline), '_caption_display_text', record)
        _full(timeline, 1.0)
        assert set(asked) == {'c505', 'c506'}
        assert timeline._last_paint_stats['translation_items'] == timeline._last_paint_stats['cue_items'] - 1
    finally:
        timeline.close()


def test_layout_changes_still_redraw_the_whole_picture():
    timeline = _timeline(_project())
    try:
        _full(timeline, 1.0)
        # The rows grow: the recorded damage is not enough.
        timeline._track_height_overrides['subtitle'] = 90
        timeline.set_selected('c7')
        _picture(timeline, 1.0)
        assert 'static_damage_patch' not in timeline._last_paint_stats
        # A view change is a full redraw as before.
        timeline.set_selected('c8')
        timeline.visible_start_ms += 500
        _picture(timeline, 1.0)
        assert 'static_damage_patch' not in timeline._last_paint_stats
    finally:
        timeline.close()


def test_header_hover_patch_keeps_track_titles():
    timeline = _timeline(_project())
    try:
        _full(timeline, 1.0)
        _kind, key, rect = next(row for row in timeline._row_layout()[3] if row[0] == 'speaker')
        header = rect.toAlignedRect()
        header.setWidth(timeline.TRACK_HEADER_WIDTH)
        timeline._hover_header_action = ('speaker', key)
        timeline.update(header)
        patched = _patched(timeline, 1.0)
        assert patched == _full(timeline, 1.0)
    finally:
        timeline.close()


def test_published_text_repaints_the_changed_span_before_the_panels(monkeypatch):
    timeline = _timeline(_project())
    try:
        _full(timeline, 1.0)
        requests = []
        monkeypatch.setattr(timeline, 'repaint', lambda *a: requests.append(a))
        timeline._damage_time_span(9000, 10200)
        timeline.repaint_published_captions()
        region, = requests.pop()
        assert region == timeline._static_damage
        assert 0 < region.boundingRect().width() < timeline.width() // 4
        timeline.set_visible_window(8000, 24000)
        timeline.repaint_published_captions()
        assert requests.pop() == ()  # a shifted view needs a new frame
    finally:
        timeline.close()


def test_caption_tree_publication_patches_rows_that_moved():
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.caption_revision import CaptionRevision, current
    from twobyteasr.timeline.studio_caption_timeline import ripple_caption_range
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    project = _project(count=400)
    ensure_independent_captions(project)
    root = CaptionRevision.capture(project)
    assert root is not None
    root.install(project)
    runtime = state_for(project)
    runtime.reindex_cues(project)
    timeline = _timeline(project)
    try:
        assert timeline._caption_tree is not None
        _full(timeline, 1.0)
        # Delete 0.6 s in the middle of the window; rows to its right move left.
        ripple_caption_range(project, 18_000, 18_600)
        runtime.adopt_caption_root(project, current(project))
        assert timeline.publish_caption_view(runtime)
        patched = _patched(timeline, 1.0)
        assert patched == _full(timeline, 1.0)
        # An edit outside the visible window has nothing to redraw.
        ripple_caption_range(project, 500_000, 500_600)
        runtime.adopt_caption_root(project, current(project))
        assert timeline.publish_caption_view(runtime)
        image = _picture(timeline, 1.0)
        assert 'static_cache_hit' in timeline._last_paint_stats
        assert image == _full(timeline, 1.0)
    finally:
        timeline.close()


def _close(a, b, tolerance=2):
    """Same picture up to antialiasing rounding (scrolled float geometry)."""
    import numpy as np
    if a.size() != b.size():
        return False
    shape = (a.height(), a.bytesPerLine())
    first = np.frombuffer(a.constBits(), np.uint8, a.sizeInBytes()).reshape(shape).astype(np.int16)
    second = np.frombuffer(b.constBits(), np.uint8, b.sizeInBytes()).reshape(shape).astype(np.int16)
    return int(np.abs(first - second).max()) <= tolerance


@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
def test_pan_scrolls_the_picture_and_redraws_its_edges(dpr):
    timeline = _timeline(_project())
    try:
        timeline.set_selected_ids(['c6', 'c9', 'c14'], 'c9')
        _full(timeline, dpr)
        for step in (700, 333, -1250, 90, 4100, -2600, 37, 1900, -3300):
            timeline.set_visible_window(timeline.visible_start_ms + step, timeline.visible_duration_ms)
            assert not timeline._static_timeline_dirty
            panned = _picture(timeline, dpr)
            assert timeline._last_paint_stats.get('static_pan_patch'), timeline._last_paint_stats
            # The scrolled picture keeps its sub-pixel phase: compare with a
            # full redraw at the start it was scrolled to.
            current = timeline.visible_start_ms
            effective = timeline._static_timeline_cache[3][0]
            assert abs(effective - current) * (1166 - 228) / 24000 <= 2 + 1e-6
            timeline.visible_start_ms = effective
            try:
                expected = _full(timeline, dpr)
            finally:
                timeline.visible_start_ms = current
            assert _close(panned, expected), step
            # Drawn in full at the exact start again, as after the settle delay.
            _full(timeline, dpr)
    finally:
        timeline.close()


def test_pan_fractional_video_edge_does_not_expand_all_caption_rows(monkeypatch):
    project = _project(800, 1200)
    project.validate()  # include the pinned V1/A1 rows
    timeline = _timeline(project, size=(2279, 264))
    try:
        timeline.set_visible_window(30_000, 60_000)
        dpr = 1.75
        _full(timeline, dpr)
        assert timeline._track_viewport().bottom() * dpr % 1 != 0
        counts = []
        render = timeline._render_static
        def observed(*args, **kwargs):
            render(*args, **kwargs)
            counts.append(timeline._paint_item_counts.get('cue_items', 0))
        monkeypatch.setattr(timeline, '_render_static', observed)
        for i in range(8):
            timeline.set_visible_window(30_000 + (i + 1) * 1_200, 60_000)
            panned = _picture(timeline, dpr)
            assert timeline._last_paint_stats.get('static_pan_patch')
        assert max(counts) < len(timeline.visible_cues()) // 2
        timeline.visible_start_ms = timeline._static_timeline_cache[3][0]
        assert _close(panned, _full(timeline, dpr))
    finally:
        timeline.close()


def test_large_pan_zoom_and_settle_redraw_in_full():
    timeline = _timeline(_project())
    try:
        _full(timeline, 1.0)
        timeline.set_visible_window(timeline.visible_start_ms + 20_000, timeline.visible_duration_ms)
        _picture(timeline, 1.0)
        assert 'static_pan_patch' not in timeline._last_paint_stats
        timeline.set_visible_window(timeline.visible_start_ms, timeline.visible_duration_ms // 2)
        assert timeline._static_timeline_dirty
        _picture(timeline, 1.0)
        timeline.set_visible_window(timeline.visible_start_ms + 500, timeline.visible_duration_ms)
        _picture(timeline, 1.0)
        assert timeline._last_paint_stats.get('static_pan_patch')
        timeline._settle_static_pan()
        assert timeline._static_timeline_dirty
    finally:
        timeline.close()


@pytest.mark.parametrize('height', (248, 280, 281, 420))
@pytest.mark.parametrize('dpr', (1.0, 1.25, 1.75))
def test_caption_only_patch_does_not_visit_filmstrip(monkeypatch, dpr, height):
    timeline = _timeline(_project(), (1200, height))
    try:
        _full(timeline, dpr)
        timeline.set_selected('c6')
        with monkeypatch.context() as m:
            m.setattr(timeline, '_paint_video_lanes', lambda *a, **k: pytest.fail('filmstrip'))
            patched = _patched(timeline, dpr)
        assert patched == _full(timeline, dpr)
    finally:
        timeline.close()


@pytest.mark.parametrize('dpr', (1., 1.5, 1.75))
@pytest.mark.parametrize('light', (True, False))
def test_thumbnail_batch_matches_full_paint(monkeypatch, dpr, light, tmp_path):
    from PySide6.QtGui import QPixmap, QColor
    from twobyteasr.design.timeline_theme import timeline_palette
    from twobyteasr.design.ui_theme import THEMES
    project = _project()
    project.validate()
    project.media_pool[0].offline = False
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
    source = tmp_path / 'overlay.jpg'
    source.write_bytes(b'x')  # decode is replaced with a controlled tile
    asset = add_media_asset(project, source, duration_ms=5000, video_metadata={'has_video': True},
                            audio_metadata={'has_audio': False}, materialize_audio=False)
    for at in (9400, 15500):
        track = create_video_track(project, locked=False, synchronize=False)
        add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=at, audio_enabled=False)
    timeline = _timeline(project, (1180, 640))
    try:
        palette = timeline_palette(next(k for k, v in THEMES.items() if v.is_light == light))
        monkeypatch.setattr(timeline, '_timeline_palette', lambda: palette)
        cache = timeline._thumbnails
        cache.set_paused(True)
        before = _full(timeline, dpr)
        tile = QPixmap(128, 72)
        tile.fill(QColor('#19ca37'))
        monkeypatch.setattr(cache, 'get', lambda path, *args, **kwargs: tile if path == asset.canonical_source else None)
        key = cache.identity(asset.canonical_source)
        assert len(timeline._filmstrip_damage[key]) == 2
        cache.changed_sources.add(key)
        timeline._thumbnail_refinement_ready()
        patched = timeline._static_timeline_cache[1].toImage().copy()
        assert patched != before
        assert patched == _full(timeline, dpr)
    finally:
        timeline.close()


def test_hidden_caption_rows_cannot_take_ruler_or_pinned_media_clicks(monkeypatch):
    from PySide6.QtCore import QPoint
    timeline = _timeline(_project())
    try:
        def forbidden(point):
            pytest.fail("must not search caption rows outside their viewport")
        monkeypatch.setattr(timeline, '_speaker_at', forbidden)
        assert timeline._caption_seam_at(QPoint(420, 10)) is None
        assert timeline._caption_seam_at(QPoint(420, timeline.height()-2)) is None
    finally:
        timeline.close()


def test_moving_file_ghost_keeps_the_static_picture():
    timeline = _timeline(_project())
    try:
        _full(timeline, 1.5)
        timeline.set_file_drop_preview(dict(ghosts=[(8000, 9000, 'photo')]))
        assert not timeline._static_timeline_dirty
        timeline.set_file_drop_preview(None)
        assert not timeline._static_timeline_dirty
        timeline.set_media_drop_preview(dict(timeline_in_ms=9000, timeline_out_ms=12000))
        assert not timeline._static_timeline_dirty
    finally:
        timeline.close()
