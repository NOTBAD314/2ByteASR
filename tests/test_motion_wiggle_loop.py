"""摆动 (wiggle) and 循环 (loop): procedural motion beside the keys, the same in every painter."""
import numpy as np
import pytest

from twobyteasr.timeline import keyframe_modifiers as motion

from .layer_parity import all_painters, assert_same, clip, exported, graph_of, write_movie

BASE = {'position_x': .5, 'position_y': .5, 'scale_x': 1., 'scale_y': 1., 'rotation': 0., 'opacity': 1.}


def at(effects, ms, modifiers=True, base=BASE):
    from twobyteasr.timeline.video_keyframes import sampled_transform
    return sampled_transform(dict(base), effects, ms, modifiers=modifiers)


def wiggled(group, **values):
    return {motion.KEY: {group: dict(motion.default('wiggle', group), **values)}}


def keyed(**curves):
    return {'video_keyframes': {name: [[ms, value, 'linear'] for ms, value in points] for name, points in curves.items()}}


# ---------------------------------------------------------------- wiggle
def test_wiggle_moves_a_layer_without_keys_and_repeats_exactly():
    effects = wiggled('position', amplitude=.05, frequency=3.)
    xs = np.array([at(effects, ms)['position_x'] for ms in range(0, 4000, 10)])
    ys = np.array([at(effects, ms)['position_y'] for ms in range(0, 4000, 10)])
    assert np.ptp(xs) > .04 and np.ptp(ys) > .04, 'it did not move'
    assert np.all(np.abs(xs - .5) <= .05 + 1e-9) and np.all(np.abs(ys - .5) <= .05 + 1e-9)
    assert np.abs(np.diff(xs)).max() < .01, 'not smooth: a jump between two 10 ms samples'
    assert not np.allclose(xs, ys), 'X and Y must shake on their own'
    assert [at(effects, ms) for ms in (0, 1234, 3999)] == [at(effects, ms) for ms in (0, 1234, 3999)]
    assert at(effects, 777, modifiers=False) == BASE                           # number boxes see the plain value
    other = np.array([at(wiggled('position', amplitude=.05, frequency=3., seed=7), ms)['position_x']
                      for ms in range(0, 4000, 10)])
    assert np.abs(other - xs).mean() > .005, 'another seed should shake another way'


def test_wiggle_frequency_octaves_and_the_other_groups():
    def crossings(frequency):
        """Times the rotation passes its centre in 10 s, over six seeds."""
        total = 0
        for seed in range(6):
            values = np.array([at(wiggled('rotation', frequency=frequency, seed=seed), ms)['rotation'] for ms in range(0, 10000, 5)])
            total += int(np.count_nonzero(np.diff(np.sign(values))))
        return total / 6
    slow, fast = crossings(1.), crossings(6.)
    assert 2 <= slow <= 10 and fast > 3 * slow                 # about one new target per 1/frequency s
    smooth = np.array([at(wiggled('rotation', amplitude=10.), ms)['rotation'] for ms in range(0, 3000, 5)])
    rough = np.array([at(wiggled('rotation', amplitude=10., octaves=4), ms)['rotation'] for ms in range(0, 3000, 5)])
    assert np.abs(np.diff(rough, 2)).mean() > 2 * np.abs(np.diff(smooth, 2)).mean()
    assert np.abs(rough).max() <= 10 + 1e-9
    # Scale breathes as one: the picture keeps its proportions.
    for ms in range(0, 3000, 97):
        value = at(wiggled('scale', amplitude=.2), ms, base=dict(BASE, scale_x=2., scale_y=1.))
        assert value['scale_x'] == pytest.approx(2 * value['scale_y'])
        assert 1.6 - 1e-9 <= value['scale_x'] <= 2.4 + 1e-9
    # Opacity only flickers darker, never above the value it has, and follows a fade.
    flicker = [at(wiggled('opacity', amplitude=.4), ms, base=dict(BASE, opacity=.5))['opacity'] for ms in range(0, 3000, 7)]
    assert min(flicker) >= .5 * .6 - 1e-9 and max(flicker) <= .5 + 1e-9 and max(flicker) - min(flicker) > .05


def test_wiggle_rides_on_top_of_the_keys():
    effects = dict(keyed(position_x=[(0, .2), (1000, .8)]), **wiggled('position', amplitude=.03))
    for ms in (0, 300, 650, 1000, 1500):
        plain, shaken = at(effects, ms, modifiers=False), at(effects, ms)
        assert abs(shaken['position_x'] - plain['position_x']) <= .03 + 1e-9
    assert any(abs(at(effects, ms)['position_x'] - at(effects, ms, modifiers=False)['position_x']) > .005
               for ms in range(0, 1000, 50))


def test_stored_records_are_cleaned_per_group():
    assert motion.default('wiggle', 'rotation')['amplitude'] > 1          # degrees
    assert motion.default('wiggle', 'position')['amplitude'] < .1         # part of the picture
    assert motion.clean({'kind': 'wiggle', 'amplitude': 900}, 'rotation')['amplitude'] == 180.
    assert motion.clean({'kind': 'wiggle', 'amplitude': 900}, 'opacity')['amplitude'] == 1.
    assert motion.clean({'kind': 'wiggle', 'octaves': 3.6, 'seed': -4})['octaves'] == 4
    assert motion.clean({'kind': 'loop', 'mode': 'sideways'})['mode'] == 'cycle'
    assert motion.clean({'kind': 'loop', 'mode': 'pingpong', 'keys': 2.2}) == {'kind': 'loop', 'mode': 'pingpong', 'keys': 2}
    assert motion.clean({'kind': 'wobble'}) is None and motion.clean({'kind': 'loop', 'enabled': False}) is None
    assert motion.moves_without_keys(wiggled('opacity'))
    assert not motion.moves_without_keys({motion.KEY: {'position': motion.default('loop')}})
    assert not motion.moves_without_keys({motion.KEY: {'position': {'kind': 'wiggle', 'enabled': False}}})


# ---------------------------------------------------------------- loop
def looped(mode, keys=0, **curves):
    return dict(keyed(**curves), **{motion.KEY: {'position': dict(motion.default('loop'), mode=mode, keys=keys)}})


def test_cycle_and_pingpong_repeat_the_keys_after_the_last_one():
    points = dict(position_x=[(100, .2), (500, .8), (900, .4)])
    cycle, pingpong = looped('cycle', **points), looped('pingpong', **points)
    for ms in (0, 100, 300, 700, 900):                                   # the keys play as they are
        assert at(cycle, ms) == at(cycle, ms, modifiers=False) == at(pingpong, ms)
    assert at(cycle, 1100)['position_x'] == pytest.approx(at(cycle, 300)['position_x'])       # 900 + 200 -> 100 + 200
    assert at(cycle, 900 + 3 * 800 + 400)['position_x'] == pytest.approx(at(cycle, 500)['position_x'])
    assert at(pingpong, 1100)['position_x'] == pytest.approx(at(pingpong, 700)['position_x'])  # backwards first
    assert at(pingpong, 1700)['position_x'] == pytest.approx(.2)
    assert at(pingpong, 1900)['position_x'] == pytest.approx(at(pingpong, 300)['position_x'])
    assert at(cycle, 2000, modifiers=False)['position_x'] == .4                # number boxes: the last key holds
    # Only the last two keys loop.
    tail = looped('cycle', keys=2, **points)
    assert at(tail, 1100)['position_x'] == pytest.approx(at(tail, 700)['position_x'])
    assert at(tail, 1300)['position_x'] == pytest.approx(.4) or at(tail, 1300)['position_x'] == pytest.approx(.8)


def test_continue_goes_on_at_the_last_speed_and_stops_at_the_limits():
    keep = looped('continue', position_x=[(0, .2), (500, .4)], position_y=[(0, .5), (500, .5)])
    assert at(keep, 1000)['position_x'] == pytest.approx(.6, abs=1e-6)
    assert at(keep, 1500)['position_x'] == pytest.approx(.8, abs=1e-6)
    assert at(keep, 1500)['position_y'] == pytest.approx(.5)
    assert at(keep, 10 ** 7)['position_x'] == 5.                            # the field's own maximum
    single = looped('cycle', position_x=[(0, .3)])
    assert at(single, 2000) == at(single, 2000, modifiers=False)


# ---------------------------------------------------------------- the painters and the fast paths
@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('wiggle')/'film.mkv')


def test_a_wiggle_without_keys_is_the_same_in_every_painter(movie):
    small = dict(scale_x=.4, scale_y=.4, position_x=.6, position_y=.4)
    still = graph_of(movie, [clip('base'), clip('shaken', {}, small)])
    both = {motion.KEY: {'position': dict(motion.default('wiggle', 'position'), amplitude=.08, frequency=4.),
                         'rotation': dict(motion.default('wiggle', 'rotation'), amplitude=12.)}}
    shaken = graph_of(movie, [clip('base'), clip('shaken', both, small)])

    def away(ms):
        moved = at(both, ms, base=dict(BASE, **small))
        return abs(moved['position_x'] - .6) + abs(moved['position_y'] - .4)
    ms = max(range(40, 960, 40), key=away)          # a frame where the layer is well off its place
    assert away(ms) > .04
    pictures = all_painters(shaken, ms)
    assert_same(pictures)
    assert np.abs(pictures['exported'] - exported(still, ms)).mean() > 1, 'the wiggle did not reach the picture'


def test_a_looped_layer_is_the_same_in_every_painter(movie):
    small = dict(scale_x=.4, scale_y=.4, position_y=.5)
    graph = graph_of(movie, [clip('base'), clip('loop', looped('pingpong', position_x=[(0, .3), (300, .7)]), small)])
    pictures = all_painters(graph, 450)                                    # half way back
    assert_same(pictures)
    middle = graph_of(movie, [clip('base'), clip('loop', {}, dict(small, position_x=.5))])
    assert np.abs(pictures['exported'] - exported(middle, 450)).mean() < .5


def test_fast_paths_do_not_skip_a_wiggle():
    from types import SimpleNamespace
    from twobyteasr.exports.export_filtergraph import _default_geometry
    from twobyteasr.playback.playback_plan import own_raster
    from twobyteasr.studio.video_keyframe_editor import sample_layer
    effects = wiggled('position')
    still = dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1., anchor_x=.5, anchor_y=.5,
                 fit_mode='contain')
    from twobyteasr.exports.effect_stream import has_video_effects
    assert own_raster(SimpleNamespace(effects=effects, transform=SimpleNamespace(**still)))
    assert has_video_effects(dict(video_tracks=[dict(clips=[dict(effects=effects)])]))   # saved frames and films
    assert not has_video_effects(dict(video_tracks=[dict(clips=[dict(effects={motion.KEY: {'scale': motion.default('loop')}})])]))
    assert not _default_geometry(dict(effects=effects, transform=still))
    layer = dict(source_ms=400, effects=effects, transform=dict(still), transition_fx=None)
    sampled = sample_layer(layer)
    assert sampled is not layer and sampled['keyframe_source'] is not None
    assert sampled['transform']['position_x'] != .5


def test_the_film_export_paints_a_wiggled_clip(movie):
    from fractions import Fraction
    from twobyteasr.exports.effect_stream import split_effects
    graph = graph_of(movie, [clip('base'), clip('shaken', wiggled('position'), dict(scale_x=.5, scale_y=.5))])
    clean, spans, _shield = split_effects(graph, Fraction(0), Fraction(25), 25, False)
    assert spans == [(0, 25)]                       # every frame of its lifetime goes through the painter
