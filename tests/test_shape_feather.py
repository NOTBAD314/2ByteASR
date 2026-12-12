"""The soft edge of shape layers (可变宽羽化): the document, what editing a path does to the widths of
its vertices, the frame the kernel gets, and the picture it makes of it."""
import copy
import json

import numpy as np
import pytest

from twobyteasr.timeline import content_shapes as cs

BOX = [(60, 60), (140, 60), (140, 140), (60, 140)]


def path(shares=None, points=BOX, **more):
    value = dict(closed=True, pts=[[x, y]*3 for x, y in points], **more)
    return dict(value, feather=shares) if shares is not None else value


def layer(source, width=40., keys=(), **item):
    made = dict(cs.new_item(dict(type='path', **path())), paths=[source], feather=dict(width=width, keys=list(keys)), **item)
    return cs.clean(dict(kind='shape', doc=dict(version=1, size=[200, 200], items=[made])))


def source(shares=None, **more):
    return cs.clean_source(dict(type='path', **path(shares), **more))


def test_only_documents_with_a_feather_have_the_field():
    plain = cs.new_layer(200, 200)
    assert 'feather' not in plain['doc']['items'][0] and 'feather' not in json.dumps(cs.frame_at(plain, 0))
    none = copy.deepcopy(plain)
    none['doc']['items'][0]['feather'] = dict(width=0, keys=[])
    assert cs.digest(cs.clean(none)) == cs.digest(plain)
    assert 'feather' not in source([1, 1, 1, 1]) and source([1, .5, 1, 1])['feather'] == [1, .5, 1, 1]
    assert 'feather' not in source([1, .5])            # does not match the vertices
    for bad in (dict(width='x'), dict(width=float('nan')), [1], dict(width=1, keys=[[0, 1]])):
        with pytest.raises(ValueError):
            cs.clean_item(dict(plain['doc']['items'][0], feather=bad))
        broken = copy.deepcopy(plain)
        broken['doc']['items'][0]['feather'] = bad
        assert cs.layer_of({cs.KEY: broken}) is None


def test_the_width_is_keyed_and_the_shares_follow():
    soft = layer(source([1, .5, 0, 2]), keys=[[0, 0, 'linear'], [1000, 80, 'linear']])
    assert cs.is_animated(soft) and cs.key_times(soft) == [0, 1000]
    first, half = (cs.frame_at(soft, ms)['items'][0] for ms in (0, 500))
    assert 'feather' not in first and 'feather' not in first['paths'][0]
    assert half['feather'] == 40 and half['paths'][0]['feather'] == [1, .5, 0, 2]


def test_shares_blend_between_two_keys_of_a_path():
    moved = path([0, 0, 1, 1], [(x+20, y) for x, y in BOX])
    keyed = cs.set_path_key(cs.set_path_key(source([1, 1, 0, 0]), 0, path([1, 1, 0, 0])), 1000, moved)
    assert cs.sample_path(keyed, 500)['feather'] == [.5]*4
    assert cs.sample_path(keyed, 1000)['feather'] == [0, 0, 1, 1]
    # A key without shares of its own is 1 everywhere.
    plain = cs.set_path_key(source(), 0, path())
    assert 'feather' not in cs.sample_path(plain, 0)
    both = cs.set_path_key(plain, 1000, path([0, 1, 1, 1]))
    assert cs.sample_path(both, 500)['feather'] == [.5, 1, 1, 1]


@pytest.mark.parametrize('keyed', [False, True])
def test_moving_vertices_keeps_their_widths(keyed):
    start = source([1, .5, .2, 2])
    if keyed:
        start = cs.set_path_key(start, 0, cs.sample_path(start, 0))
    pts = [[value+3 for value in row] for row in path()['pts']]
    moved = cs.edit_path(start, 0, dict(closed=True, pts=pts))          # an editor that knows nothing of the feather
    assert cs.sample_path(moved, 0)['feather'] == [1, .5, .2, 2]
    reset = cs.set_feather(moved, 0, [1, 1, 1, 1])
    assert 'feather' not in cs.sample_path(reset, 0)


def test_adding_removing_and_reordering_vertices():
    start = cs.set_path_key(source([1, 0, .5, 2]), 0, path([0, 1, .5, 2]))
    added = cs.insert_vertex(start, 0, .5)
    assert added['feather'] == [1, .5, 0, .5, 2] and cs.sample_path(added, 0)['feather'] == [0, .5, 1, .5, 2]
    assert cs.remove_vertex(added, 1)['feather'] == [1, 0, .5, 2]
    assert cs.sample_path(cs.remove_vertex(added, 1), 0)['feather'] == [0, 1, .5, 2]
    one = cs.sample_path(source([1, 0, .5, 2]), 0)
    assert cs.set_first_vertex(one, 1)['feather'] == [0, .5, 2, 1]
    assert cs.reversed_path(one)['feather'] == [1, 2, .5, 0]
    assert cs.reversed_path(dict(one, closed=False))['feather'] == [2, .5, 0, 1]
    grown = cs.set_path_key(source([1, 0, .5, 2]), 0, dict(path([1]*5), pts=[[x, y]*3 for x, y in [*BOX, (50, 100)]], feather=[1, 0, 0, 0, 1]))
    assert len(grown['feather']) == len(grown['pts']) == 5
    assert cs.clean_source(json.loads(json.dumps(grown))) == grown
    # The last vertex' neighbour across the end, on a closing segment.
    assert cs.insert_vertex(source([0, 0, 0, 1]), 3, .5)['feather'] == [0, 0, 0, 1, .5]


def test_a_gone_vertex_can_leave_one_width():
    assert 'feather' not in cs.remove_vertex(source([1, 1, 0, 1]), 2)


# ---------------------------------------------------------------- the picture

@pytest.fixture(scope='module')
def kernel():
    from twobyteasr.playback import gpu_engine
    found = gpu_engine.module()
    if not getattr(found, 'SHAPE_MAX_FEATHER', None):
        pytest.skip('this drawing kernel has no soft edges')
    return found


def alpha(kernel, made, ms=0, size=(200, 200)):
    data = kernel.render_shapes(cs.frame_json(made, ms), *size, 'bgra_straight')
    return np.frombuffer(bytes(data), np.uint8).reshape(size[1], size[0], 4)[..., 3]


def test_limits_match_the_kernel(kernel):
    assert kernel.SHAPE_MAX_FEATHER == cs.MAX_FEATHER
    alpha(kernel, layer(source([1000, 0, 1, 1]), width=2000))


def test_full_strength_to_the_edge_then_fading(kernel):
    found = alpha(kernel, layer(source(), width=40)).astype(int)
    assert found[60:140, 60:140].min() == 255
    row = found[100, 140:185]
    assert row[0] > 250 and (np.diff(row) <= 0).all() and abs(row[20]-125) < 6 and row[41] == 0


def test_a_vertex_has_its_own_width(kernel):
    found = alpha(kernel, layer(source([1, 0, 0, 1]), width=40)).astype(int)         # soft on the left, hard on the right
    assert found[100, 40] > 100 and found[100, 141] == 0


def test_adding_a_vertex_hardly_changes_the_picture(kernel):
    start = source([1, .2, .6, 0])
    before, after = (alpha(kernel, layer(shape)).astype(int) for shape in (start, cs.insert_vertex(start, 0, .5)))
    assert np.abs(before-after).mean() < 1.5


@pytest.mark.parametrize('what', ['stroke', 'trim', 'ops', 'gradient', 'glow'])
def test_together_with_the_rest_of_the_look(kernel, what):
    from twobyteasr.timeline import shape_operators as so
    item = cs.new_item(source([1, .5, .2, 1]))
    if what in ('stroke', 'glow'):
        item['stroke'].update(on=True, width=6, glow=10. if what == 'glow' else 0.)
    if what == 'trim':
        item['trim'].update(end=.6)
    if what == 'ops':
        item['ops'] = [so.new_op('zigzag', (60, 60, 140, 140))]
    if what == 'gradient':
        item['fill']['gradient'] = so.new_gradient('#ff0000')
    item['feather'] = dict(width=0, keys=[])
    hard = alpha(kernel, cs.clean(dict(kind='shape', doc=dict(version=1, size=[200, 200], items=[item])))).astype(int)
    item['feather'] = dict(width=30, keys=[])
    soft = alpha(kernel, cs.clean(dict(kind='shape', doc=dict(version=1, size=[200, 200], items=[item])))).astype(int)
    assert (soft >= hard-1).all() and ((soft > hard+10).sum() > 500)
