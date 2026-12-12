"""Shape layer documents: checking, one moment, path keys and morphing (2026-12-10, M1-4)."""
import json
import math

import pytest

from twobyteasr.timeline import content_shapes as cs


def square(size=100., x=0., y=0.):
    corners = [(x + size, y), (x + size, y + size), (x, y + size), (x, y)]
    return dict(closed=True, pts=[[cx, cy, cx, cy, cx, cy] for cx, cy in corners])


def layer_with(item, size=(1920, 1080)):
    return cs.clean(dict(kind='shape', doc=dict(version=1, size=list(size), items=[item])))


def cubic(curve, t):
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = curve
    u = 1 - t
    return (u**3*x0 + 3*u*u*t*x1 + 3*u*t*t*x2 + t**3*x3, u**3*y0 + 3*u*u*t*y1 + 3*u*t*t*y2 + t**3*y3)


def signed_area(points):
    return sum(a[0]*b[1] - b[0]*a[1] for a, b in zip(points, points[1:] + points[:1])) / 2


def test_new_layer_checks_and_draws_one_red_rectangle():
    layer = cs.new_layer(1920, 1080)
    assert layer == cs.clean(json.loads(json.dumps(layer)))
    frame = cs.frame_at(layer, 0)
    assert frame['size'] == [1920., 1080.]
    (item,) = frame['items']
    assert item['paths'][0]['type'] == 'rect'
    assert item['fill']['color'] == pytest.approx([0xe8/255, 0x50/255, 0x3c/255, 1.])
    assert item['stroke'] is None and item['trim'] is None
    assert not cs.is_animated(layer)


@pytest.mark.parametrize('bad', [
    dict(kind='shape', doc=dict(version=1, size=[0, 10], items=[])),
    dict(kind='shape', doc=dict(version=99, size=[10, 10], items=[])),
    dict(kind='text', doc=dict(version=1, size=[10, 10], items=[])),
    dict(kind='shape', doc=dict(version=1, size=[10, 10], items=[dict(paths=[dict(type='blob')])])),
    dict(kind='shape', doc=dict(version=1, size=[10, 10], items=[dict(paths=[], fill=dict(color='red'))])),
    dict(kind='shape', doc=dict(version=1, size=[10, 10], items=[dict(paths=[], keys={'fill.hue': []})])),
    dict(kind='shape', doc=dict(version=1, size=[10, 10], items=[dict(paths=[dict(type='path', pts=[[0, 0, 0, 0, 0, float('nan')]])])])),
    dict(kind='shape', doc=dict(version=1, size=[10, 10], items=[dict(paths=[dict(type='path', pts=[[0, 0, 0, 0, 0]])])])),
])
def test_bad_documents_are_refused_and_layer_of_answers_none(bad):
    with pytest.raises(ValueError):
        cs.clean(bad)
    assert cs.layer_of({cs.KEY: bad}) is None


def test_path_keys_with_different_vertex_counts_are_refused():
    two, three = square()['pts'][:2], square()['pts'][:3]
    bad = dict(type='path', closed=False, pts=two, keys=[[0, dict(pts=two), 'linear'], [100, dict(pts=three), 'linear']])
    with pytest.raises(ValueError, match='点数'):
        cs.clean_source(bad)


def test_keyed_numbers_follow_the_timeline_curves():
    item = dict(paths=[dict(type='ellipse', cx=50, cy=50, rx=20, ry=20)],
                stroke=dict(on=True, width=2),
                keys={'stroke.width': [[0, 2, 'linear'], [1000, 12, 'hold'], [2000, 30, 'linear']],
                      'trim.end': [[0, 0, 'ease-in-out'], [1000, 1, 'linear']]})
    layer = layer_with(item)
    assert cs.is_animated(layer) and cs.key_times(layer) == [0, 1000, 2000]
    at = {ms: cs.frame_at(layer, ms)['items'][0] for ms in (-50, 0, 250, 500, 1000, 1500, 2500)}
    assert at[-50]['stroke']['width'] == 2 and at[2500]['stroke']['width'] == 30
    assert at[500]['stroke']['width'] == pytest.approx(7)
    assert at[1500]['stroke']['width'] == 12                     # hold: the left key until the next one
    assert at[500]['trim']['end'] == pytest.approx(.5)          # ease-in-out is symmetric
    assert at[250]['trim']['end'] < .25
    assert at[1000]['trim'] is None                              # 0..1 is no trim


def test_hidden_items_and_items_with_nothing_to_paint_are_left_out():
    layer = cs.clean(dict(kind='shape', doc=dict(version=1, size=[100, 100], items=[
        dict(paths=[dict(type='rect', cx=5, cy=5, w=4, h=4)], visible=False),
        dict(paths=[dict(type='rect', cx=5, cy=5, w=4, h=4)], fill=dict(on=False)),
        dict(paths=[dict(type='rect', cx=5, cy=5, w=4, h=4)], fill=dict(opacity=0)),
        dict(paths=[]),
        dict(paths=[dict(type='rect', cx=5, cy=5, w=4, h=4, reverse=True)], fill=dict(rule='evenodd')),
    ])))
    (item,) = cs.frame_at(layer, 0)['items']
    assert item['paths'][0]['reverse'] is True and item['fill']['rule'] == 'evenodd'


def test_one_moment_is_the_same_text_every_time():
    item = dict(paths=[dict(type='path', closed=True, pts=square()['pts'],
                            keys=[[0, square(), 'linear'], [900, square(300., 40., 10.), 'bezier:0.3,0,0.2,1']])],
                stroke=dict(on=True, dash=[4, 2], dash_offset=1))
    layer = layer_with(item)
    assert cs.frame_json(layer, 333) == cs.frame_json(cs.clean(json.loads(json.dumps(layer))), 333)
    assert cs.digest(layer) == cs.digest(cs.clean(json.loads(json.dumps(layer))))
    changed = json.loads(json.dumps(layer))
    changed['doc']['items'][0]['stroke']['width'] = 9
    assert cs.digest(cs.clean(changed)) != cs.digest(layer)


def test_equal_counts_interpolate_vertex_by_vertex():
    first, second = square(), square(200., 100., 50.)
    middle = cs.interpolate(first, second, .25)
    for a, b, m in zip(first['pts'], second['pts'], middle['pts']):
        assert m == pytest.approx([p + (q - p) * .25 for p, q in zip(a, b)])
    assert cs.interpolate(first, second, 0)['pts'] == first['pts']
    assert cs.interpolate(first, second, 1)['pts'] == second['pts']


def test_open_and_closed_keys_switch_at_the_second_key():
    closed, opened = square(), dict(square(), closed=False)
    assert cs.interpolate(closed, opened, .99)['closed'] is True
    assert cs.interpolate(closed, opened, 1)['closed'] is False
    assert cs.interpolate(opened, closed, .5)['closed'] is False


def test_splitting_a_segment_keeps_the_shape():
    path = dict(closed=True, pts=[[0, 0, -30, 10, 40, -20], [100, 50, 80, 0, 120, 90], [30, 120, 60, 130, 0, 100]])
    for index in range(3):
        split = cs.split_segment(path, index, .5)
        assert len(split['pts']) == 4
        original = cs._segment(path['pts'], index, True)
        halves = cs._segment(split['pts'], index, True), cs._segment(split['pts'], index + 1, True)
        for step in range(21):
            t = step / 20
            want = cubic(original, t)
            got = cubic(halves[0], t * 2) if t < .5 else cubic(halves[1], t * 2 - 1)
            assert got == pytest.approx(want, abs=1e-3)
        others = [row for n, row in enumerate(path['pts']) if n not in (index, (index + 1) % 3)]
        for row in others:
            assert row in split['pts']


def test_path_keys_with_different_counts_are_brought_to_the_same_count_without_changing_shape():
    triangle = dict(closed=True, pts=[[0, 0, 0, 0, 0, 0], [100, 0, 100, 0, 100, 0], [50, 80, 50, 80, 50, 80]])
    source = dict(type='path', closed=True, pts=triangle['pts'])
    source = cs.set_path_key(source, 0, triangle)
    source = cs.set_path_key(source, 1000, square(), 'ease-out')
    counts = {len(row[1]['pts']) for row in source['keys']} | {len(source['pts'])}
    assert counts == {4}
    grown = source['keys'][0][1]
    corners = [row[:2] for row in grown['pts']]
    for corner in ([0, 0], [100, 0], [50, 80]):
        assert corner in corners
    added = next(row for row in grown['pts'] if row[:2] not in ([0, 0], [100, 0], [50, 80]))
    on_edges = [abs((b[0]-a[0])*(added[1]-a[1]) - (b[1]-a[1])*(added[0]-a[0])) < 1e-2
                for a, b in ((triangle['pts'][0][:2], triangle['pts'][1][:2]), (triangle['pts'][1][:2], triangle['pts'][2][:2]),
                             (triangle['pts'][2][:2], triangle['pts'][0][:2]))]
    assert any(on_edges)                                    # the new vertex lies on an old edge: same outline
    layer = layer_with(dict(paths=[source]))
    halfway = cs.frame_at(layer, 500)['items'][0]['paths'][0]
    assert len(halfway['pts']) == 4
    assert cs.clean(json.loads(json.dumps(layer))) == layer
    removed = cs.remove_path_key(cs.remove_path_key(source, 0), 1000)
    assert 'keys' not in removed


def test_first_vertex_and_reversal_keep_the_outline():
    path = square()
    moved = cs.set_first_vertex(path, 2)
    assert moved['pts'][0] == path['pts'][2] and sorted(map(tuple, moved['pts'])) == sorted(map(tuple, path['pts']))
    with pytest.raises(ValueError):
        cs.set_first_vertex(dict(path, closed=False), 1)
    curved = dict(closed=True, pts=[[0, 0, -5, 3, 5, -3], [10, 0, 7, -4, 13, 4], [5, 9, 9, 9, 1, 9]])
    back = cs.reversed_path(curved)
    assert back['pts'][0][:2] == [0, 0] and back['pts'][1][:2] == [5, 9]
    assert back['pts'][0][2:] == [5, -3, -5, 3]               # handles swap
    assert cs.reversed_path(back) == curved
    assert signed_area([row[:2] for row in back['pts']]) == -signed_area([row[:2] for row in curved['pts']])


@pytest.mark.parametrize('source', [
    dict(type='rect', cx=50, cy=40, w=60, h=30, r=0),
    dict(type='rect', cx=50, cy=40, w=60, h=30, r=8),
    dict(type='ellipse', cx=50, cy=40, rx=30, ry=20),
    dict(type='star', cx=50, cy=40, points=5, outer=30, inner=12, outer_round=0, inner_round=0, rotation=0, polygon=False),
    dict(type='star', cx=50, cy=40, points=6, outer=30, inner=0, outer_round=.3, inner_round=0, rotation=0, polygon=True),
])
def test_parametric_shapes_start_where_lottie_starts_and_run_clockwise(source):
    path = cs.source_to_path(cs.clean_source(source))
    points = [row[:2] for row in path['pts']]
    assert signed_area(points) > 0                          # y down: positive is clockwise on screen
    first = points[0]
    if source['type'] == 'rect':
        right, top = source['cx'] + source['w'] / 2, source['cy'] - source['h'] / 2
        assert first == pytest.approx([right, top + source['r']])
    elif source['type'] == 'ellipse':
        assert first == pytest.approx([source['cx'], source['cy'] - source['ry']])
    else:
        assert first == pytest.approx([source['cx'], source['cy'] - source['outer']])
        assert len(points) == source['points'] * (1 if source['polygon'] else 2)


def test_trim_and_dash_values_reach_the_frame():
    layer = layer_with(dict(paths=[dict(type='ellipse', cx=5, cy=5, rx=4, ry=4)], fill=dict(on=False),
                            stroke=dict(on=True, width=3, cap='round', join='bevel', miter=2, dash=[5, 3], dash_offset=2),
                            trim=dict(start=.2, end=.7, offset=.1, mode='individual')))
    (item,) = cs.frame_at(layer, 0)['items']
    assert item['fill'] is None
    assert item['stroke'] == dict(color=[1., 1., 1., 1.], width=3., cap='round', join='bevel', miter=2., dash=[5., 3.],
                                  dash_offset=2.)
    assert item['trim'] == dict(start=.2, end=.7, offset=.1, mode='individual')
    assert math.isclose(sum(item['stroke']['dash']), 8)


def test_editing_a_keyed_path_writes_a_key_and_removing_a_vertex_reaches_every_key():
    source = cs.clean_source(dict(type='path', closed=True, pts=square()['pts']))
    assert cs.edit_path(source, 500, square(50.))['pts'] == square(50.)['pts'] and 'keys' not in cs.edit_path(source, 500, square(50.))
    keyed = cs.set_path_key(source, 0, square())
    keyed = cs.edit_path(keyed, 800, square(50.))
    assert [row[0] for row in keyed['keys']] == [0, 800]
    fewer = cs.remove_vertex(keyed, 1)
    assert len(fewer['pts']) == 3 and all(len(path['pts']) == 3 for _ms, path, _curve in fewer['keys'])
    assert fewer['closed'] is True
    assert cs.remove_vertex(dict(type='path', closed=True, pts=square()['pts'][:3]), 0)['closed'] is False


def test_nearest_point_on_a_segment():
    path = dict(closed=False, pts=[[0, 0, 0, 0, 0, 0], [100, 0, 100, 0, 100, 0]])
    t, distance = cs.nearest_on_segment(path, 0, 25, 7)       # corner handles: t is not the length fraction
    assert distance == pytest.approx(7, abs=1e-2)
    assert cs.cubic_point(cs._segment(path['pts'], 0, False), t) == pytest.approx((25, 0), abs=1e-2)


def test_a_document_from_before_path_effects_is_read_and_drawn_as_it_was():
    """The numbers are what the program of 2026-12-11 12:44 makes of this document: the cleaned value, its
    digest (which names cached pictures and nest renders) and what the kernel is told at three moments."""
    import hashlib
    layer = cs.clean(dict(kind='shape', doc=dict(version=1, size=[640, 360], items=[
        dict(id='a', name='框', paths=[dict(type='rect', cx=200, cy=120, w=160, h=100, r=12), dict(type='ellipse', cx=200, cy=120, rx=30, ry=20, reverse=True)],
             fill=dict(color='#E8503C', opacity=.8), stroke=dict(on=True, width=6, color='#ffffff', dash=[12, 8], glow=14.),
             trim=dict(start=.1, end=.9, offset=.25, mode='individual'),
             keys={'stroke.width': [[0, 2., 'ease-out'], [1000, 9., 'linear']], 'trim.end': [[0, 0., 'linear'], [1500, 1., 'linear']]}),
        dict(id='b', name='线', paths=[dict(type='path', closed=False, pts=[[10, 20, 10, 20, 60, 5], [90, 80, 70, 90, 90, 80]],
                                           keys=[[0, dict(closed=False, pts=[[10, 20, 10, 20, 60, 5], [90, 80, 70, 90, 90, 80]]), 'linear'],
                                                 [2000, dict(closed=False, pts=[[30, 20, 30, 20, 60, 50], [90, 10, 70, 90, 90, 10]]), 'linear']])],
             fill=dict(on=False), stroke=dict(on=True, width=3, color='#7fd3ff', cap='round', join='round')),
        dict(id='c', name='星', paths=[dict(type='star', cx=420, cy=180, points=5, outer=80, inner=35, outer_round=.2, inner_round=0, rotation=15, polygon=False)],
             fill=dict(color='#ffd25a', rule='evenodd'))])))
    text = json.dumps(layer, sort_keys=True, ensure_ascii=False) + ''.join(cs.frame_json(layer, ms) for ms in (0, 700, 5000))
    assert cs.digest(layer) == '6fbe37852fa697207c2f8cf3c9959f36'
    assert hashlib.sha256(text.encode()).hexdigest() == '0cd52e7d6a62c2284d3c43eb97df99a4a9ae6bcaa4818968becbf491188da6a9'
