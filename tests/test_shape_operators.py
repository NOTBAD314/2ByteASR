"""Path effects, gradients and 合成一个 / 拆开 of shape layers: the document side (2026-12-11, M4).

The geometry itself is checked against other programs' formulas in ``test_tb_vector_operators``; here: what
a document may hold, what it was before, what the kernel is told at one moment, and one picture in every
painter.
"""
import json

import numpy as np
import pytest

from twobyteasr.timeline import content_shapes as cs
from twobyteasr.timeline import shape_groups as sg
from twobyteasr.timeline import shape_operators as so
from twobyteasr.timeline import shape_presets as sp

BOX = dict(type='rect', cx=200., cy=120., w=160., h=100., r=0.)
DISC = dict(type='ellipse', cx=270., cy=150., rx=60., ry=60.)
STAR = dict(type='star', cx=420., cy=180., points=5, outer=80., inner=35., outer_round=0., inner_round=0., rotation=0.,
            polygon=False)


def layer_with(*items, size=(640, 360)):
    return cs.clean(dict(kind='shape', doc=dict(version=1, size=list(size), items=list(items))))


def op(kind, **values):
    return dict(so.new_op(kind), **values)


def told(layer, ms=0):
    return cs.frame_at(layer, ms)['items'][0]


@pytest.fixture(scope='module')
def kernel():
    from twobyteasr.playback import gpu_engine
    found = gpu_engine.module()
    if not getattr(found, 'SHAPE_OPERATORS', None):
        pytest.skip('this kernel has no path operators')
    return found


def drawn(kernel, layer, ms=0, size=(640, 360)):
    pixels = bytes(kernel.render_shapes(cs.frame_json(layer, ms), *size))
    return np.frombuffer(pixels, np.uint8).reshape(size[1], size[0], 4)


# ---------------------------------------------------------------- the document

def test_a_document_without_effects_is_the_one_it_was():
    layer = layer_with(dict(paths=[BOX], id='a'))
    (item,) = layer['doc']['items']
    assert 'ops' not in item and 'gradient' not in item['fill'] and 'gradient' not in item['stroke'] and 'part' not in item['paths'][0]
    assert set(told(layer)) == {'paths', 'fill', 'stroke', 'trim'}
    emptied = layer_with(dict(paths=[dict(BOX, part=False)], id='a', ops=[], fill=dict(item['fill'], gradient=None)))
    assert emptied == layer and cs.digest(emptied) == cs.digest(layer)


def test_every_effect_survives_a_round_trip_and_changes_the_digest():
    plain = layer_with(dict(paths=[BOX, DISC], id='a'))
    seen = {cs.digest(plain)}
    for kind in so.TYPES:
        layer = layer_with(dict(paths=[BOX, DISC], id='a', ops=[op(kind)]))
        assert cs.clean(json.loads(json.dumps(layer))) == layer
        seen.add(cs.digest(layer))
    assert len(seen) == len(so.TYPES)+1


@pytest.mark.parametrize('ops', [
    [dict(type='melt')], ['twist'], dict(type='twist'), [op('repeater', copies='many')],
    [op('twist', angle=float('nan'))], [op('merge', mode='melt')], [op('offset', join='arcs')], [op('repeater', above='up')],
    [op('twist', keys={'radius': [[0, 1., 'linear']]})], [op('pucker', keys={'amount': [['now', 1., 'linear']]})],
    [op('twist', origin=[1.])], [op('round')]*(so.MAX_OPS+1)])
def test_a_bad_effect_is_refused_and_never_crashes_the_layer(ops):
    value = dict(kind='shape', doc=dict(version=1, size=[640, 360], items=[dict(paths=[BOX], ops=ops)]))
    with pytest.raises(ValueError):
        cs.clean(value)
    assert cs.layer_of({cs.KEY: value}) is None


@pytest.mark.parametrize('gradient', [
    'sunset', dict(type='cone', stops=[[0, '#ffffff', 1], [1, '#000000', 1]]), dict(stops=[[0, '#ffffff', 1]]),
    dict(stops=[[0, '#ffffff'], [1, '#000000']]), dict(stops=[[0, 'red', 1], [1, '#000000', 1]]),
    dict(stops=[[0, '#ffffff', 1]]*17), dict(stops=[[0, '#ffffff', 1], [1, '#000000', 1]], box=[0, 0, 5])])
def test_a_bad_gradient_is_refused(gradient):
    with pytest.raises(ValueError):
        layer_with(dict(paths=[BOX], fill=dict(gradient=gradient)))


def test_numbers_out_of_reach_are_held_at_the_edge():
    """As every number of a shape layer is: nothing a kernel would refuse gets past the document."""
    layer = layer_with(dict(paths=[BOX], ops=[op('repeater', copies=5000.), op('pucker', keys={'amount': [[0, 4., 'linear']]})],
                            fill=dict(gradient=dict(stops=[[-1, '#ffffff', 3], [1, '#000000', 1]], box=[0, 0, -5, 10]))))
    item = layer['doc']['items'][0]
    assert item['ops'][0]['copies'] == so.MAX_COPIES and item['ops'][1]['keys']['amount'][0][1] == 1.
    assert item['fill']['gradient']['stops'][0] == [0., '#ffffff', 1.] and item['fill']['gradient']['box'][2] == 0.


def test_effects_have_names_of_their_own():
    twice = op('twist')
    layer = layer_with(dict(paths=[BOX], ops=[twice, dict(twice)]))
    first, second = layer['doc']['items'][0]['ops']
    assert first['id'] == twice['id'] != second['id']


# ---------------------------------------------------------------- one moment

def test_the_kernel_is_told_in_order_with_the_middle_of_the_paths():
    layer = layer_with(dict(paths=[BOX], ops=[op('round', radius=12.), op('round', on=False), op('twist', angle=30., center_x=5.),
                                              op('repeater', copies=4., x=10., y=20., scale_x=.5, above=True)]))
    round_, twist, repeater = told(layer)['ops']
    assert round_ == dict(type='round', radius=12.)
    assert twist == dict(type='twist', angle=30., center=[205., 120.])
    assert repeater['anchor'] == [200., 120.] and repeater['position'] == [10., 20.] and repeater['scale'] == [.5, 1.]
    assert repeater['above'] is True and repeater['copies'] == 4.
    pinned = layer_with(dict(paths=[BOX], ops=[op('twist', origin=[7., 9.], center_y=1.)]))
    assert told(pinned)['ops'][0]['center'] == [7., 10.]
    assert 'ops' not in told(layer_with(dict(paths=[BOX], ops=[op('round', on=False)]))), 'switched off: as if it were not there'


def test_effect_keys_move_the_layer_and_are_listed():
    still = layer_with(dict(paths=[BOX], ops=[op('twist')]))
    moving = layer_with(dict(paths=[BOX], ops=[op('twist', keys={'angle': [[2000, 90., 'linear'], [1000, 0., 'linear']]})]))
    assert not cs.is_animated(still) and cs.is_animated(moving)
    assert cs.key_times(moving) == [1000, 2000]
    assert [told(moving, ms)['ops'][0]['angle'] for ms in (0, 1000, 1500, 2000, 9000)] == pytest.approx([0., 0., 45., 90., 90.])
    off = layer_with(dict(paths=[BOX], ops=[dict(moving['doc']['items'][0]['ops'][0], on=False)]))
    assert not cs.is_animated(off)


def test_a_wiggle_moves_by_itself():
    wiggle = layer_with(dict(paths=[BOX], ops=[op('wiggle')]))
    assert cs.is_animated(wiggle) and cs.key_times(wiggle) == []
    assert told(wiggle, 2500)['ops'][0]['time'] == 2.5
    assert not cs.is_animated(layer_with(dict(paths=[BOX], ops=[op('wiggle', speed=0.)])))
    assert not cs.is_animated(layer_with(dict(paths=[BOX], ops=[op('wiggle', size=0.)])))


def test_the_copies_drawn_are_the_ones_the_kernel_draws(kernel):
    assert so.MAX_COPIES == kernel.SHAPE_MAX_COPIES and set(so.TYPES) == set(kernel.SHAPE_OPERATORS)
    cases = [[5.], [2.25], [0.], [40., 40.], [1000., 3.], [7., 0.], [300., 3., 2.], [1., 1000.]]
    for counts in cases:
        ops = [op('repeater', copies=count) for count in counts]
        layer = layer_with(dict(paths=[BOX], ops=ops))
        asked, shown = so.copies_at(layer['doc']['items'][0]['ops'], 0, cs.sample_number)
        assert asked == np.prod(np.ceil(counts))
        assert shown == len(json.loads(kernel.shape_outlines(cs.frame_json(layer, 0)))[0]), counts


def test_a_gradient_takes_the_place_of_the_colour():
    gradient = dict(type='radial', stops=[[1., '#000000', .5], [0., '#FFFFFF', 1.]], angle=30.)
    layer = layer_with(dict(paths=[BOX], fill=dict(color='#ff0000', opacity=.5, gradient=gradient),
                            stroke=dict(on=True, width=4., color='#00ff00', glow=10.)))
    item = layer['doc']['items'][0]
    assert item['fill']['color'] == '#ff0000' and [stop[0] for stop in item['fill']['gradient']['stops']] == [0., 1.]
    glow, shown = cs.frame_at(layer, 0)['items']
    assert 'color' not in shown['fill'] and shown['fill']['gradient']['stops'] == [[0., [1., 1., 1., .5]], [1., [0., 0., 0., .25]]]
    assert shown['stroke']['color'][1] == 1. and glow['fill'] is None
    assert not cs.is_animated(layer)


# ---------------------------------------------------------------- 合成一个, 拆开

def test_shapes_become_one_and_come_apart_again(kernel):
    items = [dict(id='a', name='一', paths=[BOX], fill=dict(color='#ff0000')), dict(id='b', name='二', paths=[DISC]),
             dict(id='c', name='三', paths=[STAR])]
    layer = layer_with(*items)
    joined, place = sg.combine(layer, [2, 0], 0, kernel.shape_outlines)
    assert place == 0 and [item['id'] for item in joined['doc']['items']] == ['a', 'b']
    one = cs.clean(joined)['doc']['items'][0]
    assert [source['type'] for source in one['paths']] == ['rect', 'star'] and one['fill']['color'] == '#ff0000'
    assert [entry['type'] for entry in one['ops']] == ['merge'] and len(sg.groups(one)) == 2
    assert layer == layer_with(*items), 'the layer given is left as it was'
    apart, count = sg.split(cs.clean(joined), 0)
    apart = cs.clean(apart)['doc']['items']
    assert count == 2 and [item['paths'][0]['type'] for item in apart] == ['rect', 'star', 'ellipse']
    assert len({item['id'] for item in apart}) == 3 and all('ops' not in item for item in apart)
    with pytest.raises(ValueError):
        sg.split(layer, 0)
    with pytest.raises(ValueError):
        sg.combine(layer, [1], 0, kernel.shape_outlines)


def test_a_shape_with_effects_goes_in_as_it_looks(kernel):
    """A disc with a hole: joined to the box, it must still have its hole."""
    ring = dict(id='r', paths=[DISC, dict(DISC, rx=30., ry=30.)], fill=dict(color='#ff0000', rule='evenodd'),
                ops=[op('repeater', copies=2., x=150.)])
    base = dict(id='b', paths=[dict(BOX, cx=80., w=60.)], fill=dict(color='#ff0000'))
    layer = layer_with(base, ring)
    before = drawn(kernel, layer)[..., 3]
    joined, _place = sg.combine(layer, [0, 1], 0, kernel.shape_outlines)
    joined = cs.clean(joined)
    after = drawn(kernel, joined)[..., 3]
    assert after[150, 270] == 0 and after[150, 420] == 0 and after[120, 80] == 255
    assert np.abs(before.astype(int)-after).max() <= 3, 'adding shapes that do not touch changes no pixel'
    hidden = layer_with(base, dict(ring, visible=False, fill=dict(ring['fill'], on=False)))
    assert len(sg.combine(hidden, [0, 1], 0, kernel.shape_outlines)[0]['doc']['items'][0]['paths']) == 5
    assert len(sg.groups(joined['doc']['items'][0])) == 2, 'the whole ring is one path: 相减 takes all of it at once'


def test_the_one_click_looks_and_animations_still_work_on_a_shape_with_effects():
    item = layer_with(dict(paths=[BOX, DISC], ops=[op('merge')]))['doc']['items'][0]
    sp.apply_look(item, 'neon')
    sp.apply_anim(item, 'draw_on', 0, 1200)
    cleaned = cs.clean_item(item)
    assert cleaned['ops'] == item['ops'] and sp.anim_of(cleaned, 'draw_on') is not None


# ---------------------------------------------------------------- pictures

def test_the_same_document_gives_the_same_bytes(kernel):
    ops = [op('wiggle', seed=7.), op('repeater', copies=6., x=40., rotation=9., end_opacity=.3), op('zigzag', smooth=True), op('merge')]
    layer = layer_with(dict(paths=[STAR, BOX], ops=ops, stroke=dict(on=True, width=3.)))
    first = cs.frame_json(layer, 1234)
    assert bytes(kernel.render_shapes(first, 320, 180)) == bytes(kernel.render_shapes(cs.frame_json(cs.clean(layer), 1234), 320, 180))


def test_a_thousand_copies_do_not_hang(kernel):
    import time
    layer = layer_with(dict(paths=[dict(STAR, outer=20., inner=8.)], stroke=dict(on=True, width=2.),
                            ops=[op('repeater', copies=1000., x=.3), op('repeater', copies=1000., y=5.)]))
    started = time.perf_counter()
    assert drawn(kernel, layer)[..., 3].any()
    assert time.perf_counter()-started < 10


@pytest.mark.parametrize('extra', [False, True])
def test_an_effect_agrees_in_all_painters(kernel, tmp_path, monkeypatch, extra):
    """Paused monitor, playback, snapshot and the export routes draw the operators, a merge and a gradient alike."""
    from tests.layer_parity import FILM_PAINTERS, all_painters, assert_same, clip, graph_of, write_movie
    from twobyteasr.playback import content_layer
    content_layer.forget()
    movie = write_movie(tmp_path/'film.mkv')
    blank = tmp_path/'blank.png'
    from PIL import Image
    Image.new('RGBA', (160, 120), (0, 0, 0, 0)).save(blank)
    item = dict(paths=[dict(BOX, cx=60., cy=60., w=70., h=50.), dict(DISC, cx=85., cy=70., rx=28., ry=28.)],
                fill=dict(gradient=dict(type='linear', stops=[[0., '#ff2010', 1.], [1., '#2080ff', 1.]], angle=90.)),
                stroke=dict(on=True, width=3., color='#ffffff'),
                ops=[op('merge', mode='subtract'), op('round', radius=8.), op('repeater', copies=2., x=45., end_opacity=.6)])
    if extra:
        item['paint_order'] = 'stroke_first'
        item['ops'].extend([op('wave', wavelength=60., size=3., speed=1.), op('roughen', size=.6, detail=2.),
                            op('bend', amount=.1), op('mirror', center_x=10.), op('scatter', x=3., y=4.),
                            op('trim_op', end=.9)])
    layer = so.pack(layer_with(item, size=(160, 120)))
    graph = graph_of(movie, [clip('v'), clip('s', {cs.KEY: layer}, dict(scale=50.), asset_id='s')], pictures={'s': blank})
    pictures = all_painters(graph, 400, FILM_PAINTERS)
    assert_same(pictures)
    bare = graph_of(movie, [clip('v'), clip('s', {}, dict(scale=50.), asset_id='s')], pictures={'s': blank})
    changed = np.abs(pictures['exported']-all_painters(bare, 400, FILM_PAINTERS)['exported']).sum(-1) > 60
    assert changed.sum() > 500, 'the shape is there'


@pytest.mark.parametrize('reverse', [False, True])
def test_a_letters_line_and_ink_merge_and_split_without_losing_paint(kernel, reverse):
    paths = [BOX, dict(BOX, w=50, h=40, part=True, reverse=True)]
    line = dict(id='a', name='题 描边', paths=paths, stroke=dict(on=True, width=14, color='#000000'), fill=dict(on=False))
    ink = dict(id='b', name='题', paths=paths, fill=dict(on=True, color='#ffffff'))
    layer = layer_with(*([ink, line] if reverse else [line, ink]))
    joined, index = sg.combine(layer, [0, 1], 0, kernel.shape_outlines)
    joined = cs.clean(json.loads(json.dumps(joined)))
    item = joined['doc']['items'][index]
    assert len(item['paths']) == 2 and item['paint_order'] == 'stroke_first' and sg.can_split(item)
    image = drawn(kernel, joined)
    assert image[120, 121].tolist() == [255]*4 and image[120, 200, 3] == 0
    assert image[120, 115].tolist() == [0, 0, 0, 255]
    assert sg.split(joined, index) == (layer, 2)
    item['paths'][0]['cx'] += 3
    changed, _ = sg.split(joined, index)
    assert all(child['paths'][0]['cx'] == BOX['cx'] + 3 for child in changed['doc']['items'])


def test_new_operators_keep_order_and_keys_across_older_readers():
    ops = [op('round')]
    for kind in ('wave', 'bend', 'scatter', 'trim_op', 'roughen', 'mirror'):
        field = next(iter(so.NUMBERS[kind]))
        ops.extend([op(kind, keys={field: [[0, 0., 'linear'], [1000, 1., 'linear']]}), op('round')])
    layer = layer_with(dict(paths=[BOX], ops=ops))
    packed = so.pack(layer)
    assert all(row['type'] == 'round' for row in packed['doc']['items'][0]['ops'])
    assert cs.clean(json.loads(json.dumps(packed))) == layer and cs.key_times(layer) == [0, 1000]
    for row in told(layer, 500)['ops'][1::2]:
        assert row[next(iter(so.NUMBERS[row['type']]))] == pytest.approx(.5)
    assert cs.is_animated(layer_with(dict(paths=[BOX], ops=[op('wave', speed=-1)])))
