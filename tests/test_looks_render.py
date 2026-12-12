"""A look on a clip or an adjustment layer: the same pixels in all four painters, and no export shortcut past it."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtGui import QImage

from twobyteasr.playback import color_grading_engine as color, looks_engine as looks
from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
from tests.layer_parity import SIZE, all_painters, assert_same, clip, exported, graph_of, pattern, write_movie

LAYERS = dict(clip={}, effect={'fxLayer': 'adjustment', 'fxStack': []}, grade={'colorAdjustmentV1': True})


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('looks')/'pattern.mkv')


def look(strength=1., **tools):
    return dict(version=1, strength=strength, tools=tools)


def mask(use='none', **values):
    """An ellipse that walks from left to right during the second."""
    record = ObjectMask.new(0, Shape.box('ellipse', (.05, .25, .35, .75)), 1000)
    record = record.with_keys([Key(960, Shape.box('ellipse', (.6, .25, .9, .75)))])
    return replace(record, use=use, start_ms=0, end_ms=1000, **values).to_dict()


def layered(movie, kind, effects, transform=None):
    """The look on the film itself, or on an adjustment layer above it."""
    if kind == 'clip':
        return graph_of(movie, [clip('base', effects, transform)])
    return graph_of(movie, [clip('base'), clip('adjust', dict(LAYERS[kind], **effects), transform)])


OPTICS = look(diffusion={}, bloom={}, vignette={}, halation={}, print={})
GRAIN = look(grain=dict(amount=.8))
INSIDE = look(object=dict(side='subject', whole=True, exposure=1.2), print={})


@pytest.mark.parametrize('kind', LAYERS)
@pytest.mark.parametrize('effects', [
    {'looksV1': OPTICS},
    {'looksV1': GRAIN},
    {'looksV1': OPTICS, 'colorGradeV1': dict(version=1, exposure=-.4, saturation=.3)},
    {'looksV1': INSIDE, 'object_masks': [mask()]},
], ids=['optics', 'grain', 'after the grade', 'one object'])
def test_four_painters_agree(movie, kind, effects):
    if kind != 'clip' and 'object_masks' in effects:
        effects = dict(effects, object_masks=[mask('adjust')])
    graph = layered(movie, kind, effects)
    pictures = all_painters(graph, 400)
    assert_same(pictures, mean=.35)
    without = {name: value for name, value in effects.items() if name != 'looksV1'}
    assert np.abs(pictures['exported']-exported(layered(movie, kind, without), 400)).mean() > 1


@pytest.mark.parametrize('kind', ['effect', 'grade'])
def test_a_look_on_a_moved_adjustment_layer(movie, kind):
    effects = {'looksV1': OPTICS, 'adjustmentTransform': dict(edge_mode='mirror')}
    assert_same(all_painters(layered(movie, kind, effects, dict(scale_x=1.2, scale_y=1.2, rotation=5)), 400), mean=.35)


def test_the_look_comes_after_the_grade():
    frame = pattern()
    grade, spec = dict(version=1, exposure=-1.), look(print={}, clarity=dict(amount=.6))
    image = color.rgba_image(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)]))
    drawn = color.rgba_array(color.color_image(image, {color.GRADE: grade, looks.KEY: spec}, 0))[..., :3]
    wanted = looks.render(color.grade_frame(frame, grade), spec, 0)
    assert np.abs(drawn.astype(int)-wanted).max() <= 1


def test_grain_is_new_in_every_frame_and_the_same_each_time(movie):
    graph = layered(movie, 'clip', {'looksV1': GRAIN})
    first, again, following = exported(graph, 400), exported(graph, 400), exported(graph, 440)
    assert np.array_equal(first, again)
    plain = layered(movie, 'clip', {})
    moved = np.abs(exported(plain, 400)-exported(plain, 440)).mean()
    assert np.abs(first-following).mean() > moved+2


def test_the_object_is_taken_at_the_time_of_the_picture(movie):
    """Only the walking ellipse is lit, so the lit columns have to move with it."""
    graph = layered(movie, 'clip', {'looksV1': look(object=dict(side='subject', exposure=1.5)), 'object_masks': [mask()]})
    plain = layered(movie, 'clip', {})

    def centre(ms):
        lit = np.abs(exported(graph, ms)-exported(plain, ms)).sum(axis=(0, 2))
        return float((lit*np.arange(SIZE[0])).sum()/lit.sum())/SIZE[0]
    assert centre(0) == pytest.approx(.2, abs=.04)
    assert centre(920) == pytest.approx(.73, abs=.05)


# ---- which layers count

def test_a_look_makes_a_layer_coloured_only_while_it_does_something():
    assert color.has_color({looks.KEY: OPTICS})
    assert not color.has_color({looks.KEY: dict(OPTICS, on=False)})
    assert not color.has_color({looks.KEY: dict(OPTICS, strength=0.)})
    assert not color.has_color({looks.KEY: look()})
    assert color.has_color({looks.KEY: dict(version=7)}), 'a look of a newer version is reported, not passed over'


def decorated(effects, ms, **values):
    layer = dict(dict(clip_id='a', timeline_in_ms=1000, source_ms=ms-600, effects=effects, transform={}, playback_rate=2.), **values)
    return color.decorate_layers([layer], ms)[0]


def test_only_what_moves_gets_a_clock():
    """A still look keeps one cached picture; grain and a walking object do not."""
    still, grain = decorated({looks.KEY: OPTICS}, 1500), decorated({looks.KEY: GRAIN}, 1500)
    assert still['transition_fx']['local_ms'] == 0 and grain['transition_fx']['local_ms'] == 500
    walking = decorated({looks.KEY: INSIDE, 'object_masks': [mask()]}, 1500)
    assert walking['transition_fx']['mask_source_ms'] == 900
    assert decorated({looks.KEY: dict(version=7)}, 1500)['transition_fx']['local_ms'] == 0


def test_the_playback_thread_moves_the_clock_between_two_visits_of_the_window():
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker as Worker
    frame = SimpleNamespace(pts_ms=980)
    grain = Worker._sample(decorated({looks.KEY: GRAIN}, 1500), frame, 40.)
    assert grain['transition_fx']['local_ms'] == 540
    still = decorated({looks.KEY: OPTICS}, 1500)
    assert Worker._sample(still, frame, 40.)['transition_fx']['local_ms'] == 0
    walking = decorated({looks.KEY: INSIDE, 'object_masks': [mask()]}, 1500)
    assert Worker._sample(walking, frame, 40.)['transition_fx']['mask_source_ms'] == 980, 'the time of the picture shown'
    generated = dict(walking, one_frame=True)
    assert Worker._sample(generated, SimpleNamespace(pts_ms=0), 40.)['transition_fx']['mask_source_ms'] == 980


def test_the_playback_thread_moves_the_mask_of_an_effect_layer():
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker as Worker
    from twobyteasr.playback.video_effects_engine import stage_effects
    effects = {'fxLayer': 'adjustment', looks.KEY: INSIDE, 'object_masks': [mask('adjust')]}
    layer = dict(clip_id='a', timeline_in_ms=0, source_ms=300, one_frame=True, effects=effects, transform={},
                 transition_fx=stage_effects(effects, (0, 1000), (), {}, 300, source_ms=300))
    moved = Worker._sample(layer, SimpleNamespace(pts_ms=0), 40.)['transition_fx']['catalog']
    assert moved['mask_source_ms'] == 340 and moved['color_local_ms'] == 340


def test_the_same_look_is_painted_while_playing_and_afterwards(movie):
    """A picture the window has not asked for yet: the thread draws it as the export does."""
    import threading
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    from tests.layer_parity import decoded, preview_layers, rgb_of
    graph = layered(movie, 'clip', {'looksV1': look(object=dict(side='subject', exposure=1.2), grain=dict(amount=.8)), 'object_masks': [mask()]})
    delivered, ready = [], threading.Event()

    def publish(image, rect, context):
        delivered.append(image.copy())
        ready.set()
    worker = VideoCompositionWorker(publish)
    try:
        layers = preview_layers(graph, 400)
        worker.configure(dict(size=SIZE, display_rect=(0, 0, *SIZE), base=True, project_ms=400, layers=layers))
        later = dict(layers[0], source_ms=480)
        image = decoded(graph, later).convertToFormat(QImage.Format_ARGB32)
        worker.receive('base', PipeFrame(1, 1, later['path'], 480, 480, image.width(), image.height(),
                                         memoryview(bytes(image.constBits()))))
        assert ready.wait(5)
    finally:
        worker.close()
        worker.thread.join(2)
    assert np.abs(rgb_of(delivered[-1])-exported(graph, 480)).mean() <= .35


# ---- what the export may not skip

def test_every_shortcut_lets_a_look_go(movie):
    from twobyteasr.exports.adjustment_masks import fold_adjustment
    from twobyteasr.exports.effect_stream import has_video_effects, split_effects
    from twobyteasr.exports.export_filtergraph import direct_video_layout
    from twobyteasr.exports.export_media import identity_video_graph
    plain, dressed = (graph_of(movie, [clip('base', effects)]) for effects in ({}, {'looksV1': OPTICS}))
    assert identity_video_graph(dict(plain, audio_mix=None), str(movie))
    assert not identity_video_graph(dict(dressed, audio_mix=None), str(movie))
    assert direct_video_layout(plain) and direct_video_layout(dressed) is None
    assert has_video_effects(dressed) and not has_video_effects(plain)
    clean, spans, _ = split_effects(dressed, 0, 25, 25, False)
    assert spans == [(0, 25)] and clean['video_tracks'] == []
    adjusted = layered(movie, 'grade', {'looksV1': INSIDE, 'object_masks': [mask('adjust')]})
    assert fold_adjustment(adjusted) is adjusted
    below = graph_of(movie, [clip('base', {'looksV1': OPTICS}),
                             clip('adjust', dict(LAYERS['grade'], colorGradeV1=dict(version=1, exposure=.4), object_masks=[mask('adjust')]))])
    assert fold_adjustment(below) is below


def test_only_the_clip_with_the_look_is_painted(movie):
    from twobyteasr.exports.effect_stream import split_effects
    graph = graph_of(movie, [clip('one', source_out_ms=400, timeline_out_ms=400)])
    graph['video_tracks'][0]['clips'].append(clip('two', {'looksV1': OPTICS}, source_in_ms=400, timeline_in_ms=400))
    clean, spans, _ = split_effects(graph, 0, 25, 25, False)
    assert spans == [(10, 25)]
    assert not any(item['effects'] for item in clean['video_tracks'][0]['clips']), 'the rest keeps the direct route'


def test_a_look_that_is_off_costs_the_export_nothing(movie):
    from twobyteasr.exports.effect_stream import has_video_effects, split_effects
    graph = graph_of(movie, [clip('base', {'looksV1': dict(OPTICS, on=False)})])
    assert not has_video_effects(graph)
    clean, spans, _ = split_effects(graph, 0, 25, 25, False)
    assert spans == [] and [item['id'] for item in clean['video_tracks'][0]['clips']] == ['base']


def test_masks_are_read_once_for_a_run_of_frames(monkeypatch):
    from twobyteasr.timeline.object_masks import ObjectMask
    records, values = [mask(), mask()], looks.TOOLS['object'].values({})
    reads = []
    original = ObjectMask.from_dict.__func__
    monkeypatch.setattr(ObjectMask, 'from_dict', classmethod(lambda cls, row: reads.append(1) or original(cls, row)))
    for ms in range(0, 400, 40):
        assert looks.object_share(records, values, ms, SIZE).any()
    assert len(reads) == 2


def test_the_export_keeps_a_selection_that_only_the_look_uses():
    """A selection without a use is dropped before an export, unless the look works on that object."""
    from twobyteasr.exports.video_export import _without_unused_masks
    used, unused, off = (clip(name, {'object_masks': [mask()], 'looksV1': spec}) for name, spec in (
        ('a', INSIDE), ('b', OPTICS), ('c', dict(INSIDE, on=False))))
    _without_unused_masks([dict(clips=[used, unused, off])])
    assert len(used['effects']['object_masks']) == 1
    assert 'object_masks' not in unused['effects'] and 'object_masks' not in off['effects']


def test_an_idle_look_is_not_part_of_the_exported_graph():
    from twobyteasr.exports.video_export import _without_idle_looks
    tracks = _without_idle_looks([dict(clips=[clip('a', {'looksV1': OPTICS}), clip('b', {'looksV1': dict(OPTICS, on=False)})])])
    assert [sorted(item['effects']) for item in tracks[0]['clips']] == [['looksV1'], []]


def test_an_export_waits_for_the_gpu_before_its_first_frame(movie, monkeypatch):
    """Otherwise the first frames come from the CPU and the rest from the GPU."""
    from twobyteasr.playback import effect_gpu
    waited = []
    monkeypatch.setattr(effect_gpu, 'shared', lambda: SimpleNamespace(wait=lambda *a: waited.append(1), ready=lambda: False))
    exported(layered(movie, 'clip', {}), 400)
    assert not waited
    exported(layered(movie, 'clip', {'looksV1': OPTICS}), 400)
    assert waited
