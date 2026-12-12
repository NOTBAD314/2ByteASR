"""One-click looks and animations of shapes, and the stroke glow (2026-12-11, motion workbench M1 step 2)."""
import copy

import pytest

from twobyteasr.timeline import content_shapes as cs
from twobyteasr.timeline import shape_presets as sp


def layer_with(*items):
    return cs.clean(dict(kind='shape', doc=dict(version=1, size=[1920, 1080], items=list(items))))


def rect_item(**extra):
    return dict(id='r1', name='框', paths=[dict(type='rect', cx=960, cy=540, w=600, h=300, r=0)], **extra)


def item_of(**extra):
    return layer_with(rect_item(**extra))['doc']['items'][0]


def recleaned(item):
    """The item as the card writes it: through ``clean`` again (records and keys must still check out)."""
    return layer_with(item)['doc']['items'][0]


def test_a_glow_is_the_same_line_wider_and_faint_underneath():
    layer = layer_with(rect_item(fill=dict(on=False), stroke=dict(on=True, color='#a8e4ff', width=4, glow=14, opacity=.8)))
    glow, line = cs.frame_at(layer, 0)['items']
    assert glow['fill'] is None and line['stroke']['width'] == 4
    assert glow['stroke']['width'] == 18 and glow['stroke']['cap'] == 'round' and glow['stroke']['join'] == 'round'
    assert glow['stroke']['color'][3] == pytest.approx(.8 * cs.GLOW_OPACITY)
    assert glow['paths'] == line['paths']
    plain = layer_with(rect_item(stroke=dict(on=True, width=4)))
    assert len(cs.frame_at(plain, 0)['items']) == 1, 'no glow, no second line'
    assert cs.clean(layer)['doc']['items'][0]['stroke']['glow'] == 14


@pytest.mark.parametrize('anims', [
    [dict(kind='Draw On', start=0, end=500, curve='linear')],
    [dict(kind='draw_on', start=500, end=500, curve='linear')],
    [dict(kind='draw_on', start=0, end=500, curve='wobble')],
    [dict(kind='draw_on', start=0, end=500, curve='linear'), dict(kind='draw_on', start=600, end=900, curve='linear')],
    'draw_on',
])
def test_bad_animation_records_are_refused(anims):
    with pytest.raises(ValueError):
        layer_with(rect_item(anims=anims))


def test_every_look_is_lit_only_for_itself_and_survives_cleaning():
    for kind in sp.LOOK_ORDER:
        item = item_of()
        sp.apply_look(item, kind)
        item = recleaned(item)
        assert sp.look_matches(item, kind), kind
        lit = [other for other in sp.LOOK_ORDER if sp.look_matches(item, other)]
        assert lit == [kind], (kind, lit)
    tag = item_of()
    sp.apply_look(tag, 'tag')
    assert tag['paths'][0]['r'] == 150, '标签 rounds a rectangle into a pill'
    neon = item_of()
    sp.apply_look(neon, 'neon')
    assert len(cs.frame_at(layer_with(neon), 0)['items']) == 2, '霓虹 draws its glow'


def test_draw_on_keys_the_trim_end_and_can_be_retimed_and_taken_off():
    item = item_of(stroke=dict(on=True), trim=dict(start=.3, end=.9))
    start, end = sp.default_span('draw_on', 1000, 0, 5000)
    assert (start, end) == (1000, 2200)
    sp.apply_anim(item, 'draw_on', start, end)
    item = recleaned(item)
    assert item['keys']['trim.end'] == [[1000, 0., 'ease-out'], [2200, 1., 'linear']]
    assert item['trim']['start'] == 0 and 'trim.start' not in item['keys']
    assert item['anims'] == [dict(kind='draw_on', start=1000, end=2200, curve='ease-out')]
    assert sp.prune(layer_with(item))['doc']['items'][0]['anims'], 'untouched keys keep the record'
    sp.retime_anim(item, 'draw_on', end=3000, curve='linear')
    assert item['keys']['trim.end'] == [[1000, 0., 'linear'], [3000, 1., 'linear']]
    assert sp.anim_of(item, 'draw_on')['end'] == 3000
    sp.remove_anim(item, 'draw_on')
    assert 'trim.end' not in item['keys'] and item['trim']['end'] == 1 and item['anims'] == []


def test_a_key_moved_by_hand_ends_the_record_but_a_changed_value_does_not():
    item = item_of(stroke=dict(on=True))
    sp.apply_anim(item, 'fade_in', 0, 600)
    item = recleaned(item)
    changed = copy.deepcopy(item)
    changed['keys']['fill.opacity'][-1][1] = .8                     # 淡入 to 80 %
    assert sp.prune(layer_with(changed))['doc']['items'][0]['anims'], 'a changed value keeps it'
    added = copy.deepcopy(item)
    added['keys']['fill.opacity'].insert(1, [300, .5, 'linear'])
    pruned = sp.prune(layer_with(added))['doc']['items'][0]
    assert pruned['anims'] == [] and len(pruned['keys']['fill.opacity']) == 3, 'the keys stay, now ordinary ones'
    same = layer_with(item)
    assert sp.prune(same) is same


def test_an_animation_on_the_same_values_replaces_the_one_before():
    item = item_of(fill=dict(opacity=.6), stroke=dict(on=True))
    sp.apply_anim(item, 'fade_in', 0, 600)
    sp.apply_anim(item, 'blink', 1000, 1600)
    assert [anim['kind'] for anim in item['anims']] == ['blink']
    assert item['keys']['fill.opacity'] == [[1000, .6, 'linear'], [1300, pytest.approx(.6 * sp.DIM), 'linear'], [1600, .6, 'linear']]
    sp.apply_anim(item, 'draw_on', 0, 1200)
    assert {anim['kind'] for anim in item['anims']} == {'blink', 'draw_on'}, 'different values: both stay'
    sp.remove_anim(item, 'blink')
    assert item['fill']['opacity'] == .6 and 'fill.opacity' not in item['keys']


def test_dash_flow_runs_the_whole_clip_and_keeps_its_speed():
    item = item_of(fill=dict(on=False))
    assert sp.default_span('dash_flow', 2500, 0, 5000) == (0, 5000)
    sp.apply_anim(item, 'dash_flow', 0, 5000)
    item = recleaned(item)
    assert item['stroke']['on'] and item['stroke']['dash'] == [24., 16.]
    assert item['keys']['stroke.dash_offset'] == [[0, 0., 'linear'], [5000, -400., 'linear']]
    sp.retime_anim(item, 'dash_flow', end=2500)
    assert item['keys']['stroke.dash_offset'] == [[0, 0., 'linear'], [2500, -200., 'linear']]


def test_morph_turns_the_shape_into_a_pen_path_with_two_keys_to_drag():
    item = item_of()
    sp.apply_anim(item, 'morph', 0, 1000)
    item = recleaned(item)
    (source,) = item['paths']
    assert source['type'] == 'path' and [row[0] for row in source['keys']] == [0, 1000]
    end_shape = copy.deepcopy(source['keys'][1][1])
    end_shape['pts'][0][0] += 200
    source.update(cs.edit_path(source, 1000, end_shape))
    assert sp.prune(layer_with(item))['doc']['items'][0]['anims'], 'reshaping the end key is what it is for'
    middle = copy.deepcopy(item)
    middle['paths'][0] = cs.edit_path(middle['paths'][0], 500, cs.sample_path(middle['paths'][0], 500))
    assert sp.prune(layer_with(middle))['doc']['items'][0]['anims'] == []
    start_shape = copy.deepcopy(source['keys'][0][1])
    sp.remove_anim(item, 'morph')
    assert 'keys' not in item['paths'][0] and item['paths'][0]['pts'] == start_shape['pts']


def test_spans_stay_inside_the_clip():
    assert sp.default_span('draw_on', 4800, 0, 5000) == (3800, 5000)
    assert sp.default_span('draw_on', -50, 200, 5000) == (200, 1400)
    assert sp.default_span('fade_in', 300, 0, 400) == (0, 400)
    with pytest.raises(ValueError):
        sp.apply_anim(item_of(), 'fade_in', 0, 50)


def test_morphing_keeps_a_hole_with_its_outline():
    """``part`` says a contour belongs to the one before it; merging would cut shapes with holes wrongly without it."""
    item = item_of()
    item['paths'] = [item['paths'][0], dict(item['paths'][0], part=True)]
    sp.apply_anim(item, 'morph', 0, 1000)
    assert [source.get('part', False) for source in recleaned(item)['paths']] == [False, True]
