"""Real optional extension at the Studio boundary, no live user documents."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent, QWindow
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio import native_timeline_widget as native
from twobyteasr.studio.native_timeline_projection import ORIGINAL, TRANSLATION
from twobyteasr.timeline.timeline_cue_gesture import CueInterval


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def canvas():
    c = native.load_canvas()
    if c is None:
        pytest.skip('build the matching optional extension using scripts/build_timeline_canvas.py')
    yield c
    c.detach()


def project(count=1000):
    return SubtitleProject(
        media=StudioMedia(path='synthetic.mp4', duration_ms=count * 216),
        speakers=[StudioSpeaker(id='S00', name='Alice'), StudioSpeaker(id='S01', name='Bob')],
        render_settings={'_cue_domain': 'timeline'},
        cues=[StudioCue(f'c{i}', i * 216, i * 216 + 180, f'第{i}句', speaker_id='S00') for i in range(count)],
        generation_metadata={'translations': {f'c{i}': f'Line {i}' for i in range(count)}},
    )


@pytest.fixture
def timeline(app, canvas):
    t = native.NativeTimelineWidget(canvas=canvas)
    t.resize(1150, 490)
    t.set_project(project())
    t.set_bilingual(True)
    t.set_visible_window(0, 4000)
    simulate_frame(t)
    yield t
    t.native_active = False
    t.close()
    t.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)


def simulate_frame(t):
    # No fake swapchain on offscreen. Exercise the real retained index,
    # geometry, callbacks and query route independently of headed checks.
    t.projection.sync(t)
    palette = t._timeline_palette()
    t._native_view = t._view_key()
    t.native_active = True
    t._native_brush_dirty = False
    t._native_rows = list(native.paint._rows(t, palette)), native.paint._tokens(palette)
    return t.canvas.prepare(
        (t._content_right() - t.TRACK_HEADER_WIDTH, t._canvas_bottom(), 1.0),
        (t.visible_start_ms, t.visible_duration_ms, t._duration_ms()),
        (t.RULER_HEIGHT, 1000, 500),
        *t._native_rows,
        False,
    )


def test_missing_or_incompatible_extension_uses_the_original_widget(app, monkeypatch):
    monkeypatch.setattr(native.QApplication, 'platformName', lambda: 'windows')
    for fail in (None, ImportError('missing binary'), OSError('ABI')):

        def load(error=fail):
            if error:
                raise error

        monkeypatch.setattr(native, 'load_canvas', load)
        t = native.create_timeline(native.WaveformTimeline)
        assert type(t) is native.WaveformTimeline
        t.close()
        t.deleteLater()


def test_window_lease_detaches_before_destroy_and_is_idempotent(app):
    calls = []
    c = SimpleNamespace(detach=lambda: calls.append(1))
    lease = native._SurfaceLease(app, c)
    lease.hwnd = 42
    window = QWindow()
    window.create()
    window.installEventFilter(lease)
    window.destroy()
    assert not lease.hwnd
    lease.release()
    assert not lease.hwnd and calls == [1]


def test_dirty_edit_preview_revert_and_project_switch(timeline):
    t = timeline
    before = t.canvas.counters()
    for _ in range(3):
        t.set_playhead(100)
        simulate_frame(t)
    assert t.canvas.counters()[:2] == before[:2]
    t._timing_preview = {'c3': CueInterval(2400, 2550, 'S01')}
    simulate_frame(t)
    assert t.canvas.window('s:S01', 2400, 2550) == ['c3']
    assert not t.canvas.window('s:S00', 648, 828)
    assert t.project.cues[3].speaker_id == 'S00' and t.project.cues[3].start_ms == 648
    t._timing_preview = {}
    simulate_frame(t)
    assert t.canvas.window('s:S00', 648, 828) == ['c3']
    assert not t.canvas.window('s:S01', 2400, 2550)
    assert t.canvas.counters()[1] == before[1] + 4
    t.set_project(None)
    assert not t.native_active and not t.canvas.counters()[0]
    assert not t.canvas.window('s:S00', 0, 216000)


def test_translation_presence_and_current_empty_placeholder_follow_same_tree(timeline):
    t = timeline
    assert any(r[:3] == (TRANSLATION, 's:S00', 'c4') for r in simulate_frame(t))
    del t.project.generation_metadata['translations']['c4']
    t.set_bilingual(True)
    assert not any(r[:3] == (TRANSLATION, 's:S00', 'c4') for r in simulate_frame(t))
    t.set_selected('c4')
    assert any(r[:3] == (TRANSLATION, 's:S00', 'c4') for r in simulate_frame(t))
    t.set_selected('')
    t.project.generation_metadata['translations']['c4'] = 'new'
    t.set_bilingual(True)
    assert any(r[:3] == (TRANSLATION, 's:S00', 'c4') for r in simulate_frame(t))


def test_pick_and_snap_match_qt_overlapping_grips_and_hidden_speaker(timeline):
    t = timeline
    row = t._track_layout()[0]['S00']
    t.set_selected('c2')
    for at in [0, 1, 75, 177, 209, 217, 279, 395, 417, 459, 703, 2210, 3999]:
        point = QPoint(round(t._time_to_x(at)), round(row.center().y()))
        actual = t._cue_at(point)
        expected = native.WaveformTimeline._cue_at(t, point)
        assert actual == expected, (point, actual, expected)
        native_snap = t._snap_time(at, 'c2')
        t.native_active = False
        try:
            assert t._snap_time(at, 'c2') == native_snap
        finally:
            t.native_active = True
    t.hidden_speakers.add('S00')
    assert t._cue_at(point) == (None, '')
    t.snap_enabled = False
    assert t._snap_time(217, 'c3') == 217


def test_large_marquee_only_materializes_on_commit_and_count_returns(timeline):
    t = timeline
    t.set_visible_window(0, 216000)
    simulate_frame(t)
    counts = []
    t.selection_count_changed.connect(counts.append)
    row = t._track_layout()[0]['S00']
    y = round(row.center().y())
    t._marquee_origin = QPoint(t.TRACK_HEADER_WIDTH, y - 10)
    t._marquee_rect = QRectF(t._marquee_origin, t._marquee_origin)
    assert t._selection_items() == [] and t._native_marquee

    def drag(dx):
        p = QPointF(t.TRACK_HEADER_WIDTH + dx, y + 10)
        t.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, p, p, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))

    drag(75)
    small = counts[-1]
    assert 0 < small < 256
    drag(1800)
    assert counts[-1] == 1000 and len(t.selected_ids) == small
    assert len(t._selection_at_rect(t._marquee_rect).cue_ids) == 1000
    drag(75)
    assert counts[-1] == small
    t.locked_speakers.add('S00')
    assert not t._selection_at_rect(t._marquee_rect).cue_ids
    t.cancel_selection_gesture(interrupted=True)
    assert not t._native_marquee and not t._count_only


def test_window_moves_preserve_bindings_and_refresh_at_both_ends(timeline):
    t = timeline
    n = t.canvas.counters()[1]
    for i in range(20):
        t.set_visible_window(100 * i, 4000)
        simulate_frame(t)
    assert t.canvas.counters()[1] == n
    t.set_visible_window(212000, 4000)
    simulate_frame(t)
    assert t.canvas.window('s:S00', 215784, 216000) == ['c999']
    assert not t.canvas.window('s:S00', 0, 200)
    t.set_visible_window(0, 4000)
    assert not t.projection.current(t)
    simulate_frame(t)
    assert t.canvas.window('s:S00', 0, 200) == ['c0']


def test_clock_activity_and_edit_selection_remain_distinct(timeline):
    t = timeline
    t.set_selected('c0')
    simulate_frame(t)
    assert not t.draws_an_edit()
    for key in ('c1', 'c2'):
        t.set_active_cues([key])
        assert t.draws_an_edit()
        simulate_frame(t)
        assert t.projection.feedback[0] == {key}
        assert t.projection.selection[1][0] == {'c0'} and t.selected_id == 'c0'


def test_unsupported_layers_and_device_failure_retain_the_controller(timeline):
    t = timeline
    assert t._supports_frame()
    for attr, value in [
        ('word_times_visible', True),
        ('selected_gap', ('V1', 0, 10)),
        ('selected_clip_edge', ('V1', 'c1', 'left')),
        ('_highlight_preview_range', (0, 800)),
    ]:
        original = getattr(t, attr, None)
        setattr(t, attr, value)
        assert not t._supports_frame()
        setattr(t, attr, original)
    t.waveform_caches['cache'] = SimpleNamespace(published_stage='indexed')
    assert not t._supports_frame()
    t.waveform_caches.clear()
    t.set_selected('c4')
    previous = t.project
    t._fail(RuntimeError('test device lost'))
    t._fail(RuntimeError('second error'))
    assert not t.native_active and not t._supports_frame()
    assert t.native_failure == 'test device lost' and t.project is previous and t.selected_id == 'c4'
    t.set_playhead(620)
    assert t.playhead_ms == 620
    assert t._transport_overlay.isHidden() is False


def test_bridge_rejects_invalid_updates_without_damaging_existing_rows(canvas):
    canvas.lane('s:a', [('a', 0, 200, True)], [], [], True)
    with pytest.raises(ValueError):
        canvas.lane('s:a', [('b', 200, 200, False)], ['a'], [], False)
    assert canvas.window('s:a', 0, 200) == ['a']
    with pytest.raises(ValueError):
        canvas.wave('asset', 0.0, 16.0, b'truncated')
    assert canvas.nearest('s:a', 190, 20, []) == ['a']
    assert canvas.nearest('s:a', 190, 20, ['a']) == []
    assert canvas.pick('s:a', 0, 5, '', 0, 200) == ('a', 'left')
    assert canvas.zoom(1000, 4000, 0.5, 0.8, 10000) == (1400, 3200)
    assert ORIGINAL != TRANSLATION


def test_pointer_owns_presentation_but_scrub_still_seeks_and_releases_exactly(app, monkeypatch):
    from PySide6.QtCore import QObject

    from twobyteasr.studio import timeline_scrub
    from twobyteasr.studio.native_timeline_input import NativeScrub

    page = QObject()
    page.timeline = SimpleNamespace(_scrub_drag=True, native_active=True)
    state = SimpleNamespace(paused=False, seeking=False)
    pauses, seeks = [], []
    page.video = SimpleNamespace(playback_position_snapshot=lambda: state, set_paused=pauses.append)
    clock = [0.0]
    monkeypatch.setattr(timeline_scrub, 'perf_counter', lambda: clock[0])

    def seek(target, accurate=True):
        seeks.append((target, accurate))
        state.seeking = True
        clock[0] += 0.023

    page._seek = seek
    scrub = NativeScrub(page)
    scrub.request(0.1)
    scrub.request(0.2)
    scrub._flush()
    assert seeks == [(0.2, False)] and 16 < scrub.timer.interval() <= 50
    scrub.request(0.4)
    scrub.request(0.5)
    scrub._flush()
    assert len(seeks) == 1 and scrub.pending == 0.5
    state.seeking = False
    scrub._flush()
    scrub.request(0.6)
    scrub.finish(0.7)
    assert seeks == [(0.2, False), (0.5, False), (0.7, True)]
    assert pauses == [True, False] and not scrub.timer.isActive() and scrub.timer.interval() == 16
    scrub.request(0.8)
    scrub.request(0.9)
    scrub.cancel()
    app.processEvents()
    assert not scrub.active and scrub.pending is None and len(seeks) == 3


def test_media_query_retains_long_overlaps_and_unsorted_precedence_without_playback_plan(canvas):
    p = native.TimelineProjection(canvas)
    p.media_bounds = 1280, 1300
    clips = [SimpleNamespace(timeline_in_ms=10 * i, timeline_out_ms=10 * i + 10) for i in range(300)]
    clips[0].timeline_out_ms = 3000
    assert list(p._bound_clips('v:1', clips)) == [clips[0], clips[128], clips[129]]
    shuffled = [clips[129], *clips[:129], *clips[130:]]
    assert list(p._bound_clips('v:2', shuffled)) == [clips[129], clips[0], clips[128]]


def test_reset_and_erroring_wave_cache_never_reuse_previous_bytes(timeline):
    import numpy as np

    t = timeline
    p = t.projection

    class Cache:
        metadata = SimpleNamespace(
            source_path='source', duration_ms=5000, levels=(1,), audio_stream=0, sample_timeline_origin_ms=0
        )

        def read_window(self, a, b, width):
            return SimpleNamespace(milliseconds_per_frame=16), np.ones((10, 2), np.float32)

    t.waveform_caches = {'source': Cache()}
    t.waveform_cache_for_source = lambda *_: t.waveform_caches['source']
    p._sync_waves(t)
    assert 'source' in p.wave_tokens

    class Broken(Cache):
        def read_window(self, *args):
            raise ValueError('retired')

    t.waveform_caches['source'] = Broken()
    p._sync_waves(t)
    assert 'source' not in p.wave_tokens


def test_hidden_speaker_between_marquee_press_and_release(timeline):
    t = timeline
    row = t._track_layout()[0]['S00']
    y = round(row.center().y())
    t._marquee_origin = QPoint(t.TRACK_HEADER_WIDTH, y - 10)
    rect = QRectF(t._marquee_origin, QPoint(t.TRACK_HEADER_WIDTH + 600, y + 10))
    t._marquee_rect = rect
    assert t._selection_items() == [] and t._native_marquee
    assert t._selection_at_rect(rect).cue_ids
    t.hidden_speakers.add('S00')
    assert not t._selection_at_rect(rect).cue_ids
    assert not t._native_marquee


def test_disabled_picture_lane_keeps_legacy_half_opacity_and_picking(timeline, tmp_path):
    from scripts.verify_document_matched import fixture

    t = timeline
    data = fixture(tmp_path / 'synthetic.mp4', 40, 8)
    source = SubtitleProject.from_dict(data)
    t.set_project(source)
    assert t._supports_frame()
    source.video_tracks[0].enabled = False
    assert not t._supports_frame()
    assert t._video_clip_at('V1', 1000).id == 'v0'


def test_append_only_wave_publication_reads_only_the_new_buckets(timeline):
    import numpy as np

    t = timeline
    p = t.projection
    publication = object()
    calls = []

    class Cache:
        def __init__(self, frames):
            self.publication = publication
            self.level = SimpleNamespace(file='lod0', frames=frames, milliseconds_per_frame=16.0)
            self.metadata = SimpleNamespace(
                duration_ms=2000,
                coverage_end_ms=frames * 16,
                levels=(self.level,),
                source_path='voice.wav',
                audio_stream=0,
                sample_timeline_origin_ms=10.0,
            )

        def choose_level(self, *args):
            return self.level

        def window_first_ms(self, level, at):
            return at

        def read_window(self, a, b, width):
            calls.append(a)
            n = self.level.frames - int((a - 10.0) / 16)
            return self.level, np.zeros((n, 2), dtype='<f4')

    t.waveform_cache_for_source = lambda *_: t.waveform_caches['audio']
    for count in (5, 13, 99):
        t.waveform_caches = {'audio': Cache(count)}
        p._sync_waves(t)
        assert p.wave_tokens['audio'][-1] == count
    assert calls == [10, 90, 218]


def test_label_tiles_follow_display_only_changes_and_undo(timeline):
    from twobyteasr.subtitle_rules.math_text import state_value

    invalidations = []
    projection = SimpleNamespace(canvas=SimpleNamespace(invalidate=invalidations.append))
    t = timeline

    def refresh():
        invalidations.clear()
        native.paint._label_context(t, projection, 1.75)
        return tuple(invalidations)

    initial = refresh()
    assert ORIGINAL in initial and TRANSLATION in initial
    assert not refresh()
    t.project.studio_state['punctuation'] = {'mode': 'none', 'edit_epoch': 1}
    assert refresh() == initial
    t.project.studio_state['punctuation']['edit_epoch'] = 2
    assert refresh() == initial
    t.project.studio_state.pop('punctuation')
    assert refresh() == initial
    t.project.studio_state['math_formulas'] = state_value(True)
    assert refresh() == initial
    t.project.generation_metadata['canonical_terms'] = ['词条']
    assert refresh() == initial
    t.project.generation_metadata['language'] = {'code': 'en'}
    assert refresh() == initial
    assert not refresh()
