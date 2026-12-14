"""Text layer documents (``timeline/content_text``), their presets and the turn into shapes (2026-12-11, M2)."""
from __future__ import annotations

import copy
import json
import math

import pytest

from twobyteasr.timeline import content_shapes as cs
from twobyteasr.timeline import content_text as ct
from twobyteasr.timeline import text_presets as tp
from twobyteasr.timeline.text_to_shape import TooLarge, convert


def layer(text='兔白字幕', **doc):
    return ct.clean(dict(kind='text', doc=dict(dict(version=1, size=[1920, 1080], text=text), **doc)))


def key_of(font):
    return f'{font["family"]}/{font["style"]}'


def spans(value):
    return [(span['start'], span['end'], ct._look(span)) for span in value['doc']['spans']]


def test_a_new_layer_is_complete_and_cleaning_is_stable():
    made = ct.new_layer(1920, 1080)
    assert made['kind'] == 'text' and made['doc']['text'] and made['doc']['size'] == [1920., 1080.]
    assert ct.clean(copy.deepcopy(made)) == made
    assert json.loads(json.dumps(made)) == made, 'a project file holds it as it is'
    assert ct.layer_of({ct.KEY: made}) == made and ct.has_text({ct.KEY: made})
    assert cs.layer_of({ct.KEY: made}) is None, 'the shape reader leaves it alone'


@pytest.mark.parametrize('break_it', [
    lambda doc: doc.update(size=[0, 10]), lambda doc: doc.update(text=5), lambda doc: doc.update(text='字' * (ct.MAX_TEXT + 1)),
    lambda doc: doc.update(version=99), lambda doc: doc['para'].update(align='middle'),
    lambda doc: doc.update(spans=[dict(start=0, end=2, size=5), dict(start=1, end=3, size=6)]),
    lambda doc: doc['style'].update(size='big'), lambda doc: doc['style'].update(features={'toolong': 1}),
    lambda doc: doc['paint']['fill'].update(color='red'), lambda doc: doc['paint'].update(strokes=[{}] * 7),
    lambda doc: doc['paint']['fill'].update(gradient=dict(stops=[[0, '#ffffff', 1]])),
    lambda doc: doc.update(animators=[dict(range=dict(shape='wave'))]), lambda doc: doc.update(keys={'nothing': []}),
    lambda doc: doc.update(path=dict(source=dict(type='spiral'))), lambda doc: doc['style'].update(font=dict(family='')),
])
def test_bad_documents_are_refused_with_a_reason_and_never_crash(break_it):
    bad = copy.deepcopy(layer())
    break_it(bad['doc'])
    with pytest.raises(ValueError):
        ct.clean(bad)
    assert ct.layer_of({ct.KEY: bad}) is None


def test_text_is_tidied():
    assert layer('一\r\n二\r三\x00\x07四 五')['doc']['text'] == '一\n二\n三四\n五'
    assert layer('a\ud83db😀')['doc']['text'] == 'ab😀'


def test_styling_a_range_splits_joins_and_clears():
    one = ct.styled(layer(), 1, 3, dict(size=120.))
    assert spans(one) == [(1, 3, dict(size=120.))]
    two = ct.styled(one, 2, 4, dict(color='#ff0000'))
    assert spans(two) == [(1, 2, dict(size=120.)), (2, 3, dict(size=120., color='#ff0000', opacity=1.)),
                          (3, 4, dict(color='#ff0000', opacity=1.))]
    assert ct.style_at(two, 2)['size'] == 120. and ct.style_at(two, 2)['color'] == '#ff0000'
    assert ct.style_at(two, 0)['color'] == '#ffffff'
    assert spans(ct.styled(two, 0, 3, dict(size=None))) == [(2, 4, dict(color='#ff0000', opacity=1.))], 'equal runs join'
    whole = ct.styled(two, 0, 4, dict(size=50., color='#00ff00'))
    assert spans(whole) == [] and whole['doc']['style']['size'] == 50. and whole['doc']['paint']['fill']['color'] == '#00ff00'
    assert spans(one) == [(1, 3, dict(size=120.))], 'edits return new documents'


@pytest.mark.parametrize('start, end, text, words, runs', [
    (4, 4, '工', '兔白字幕工', [(1, 3)]),                   # behind everything
    (3, 3, '好', '兔白字好幕', [(1, 4)]),                   # right behind a run: part of it
    (1, 1, '大', '兔大白字幕', [(2, 4)]),                   # right before it: not
    (2, 2, '的', '兔白的字幕', [(1, 4)]),                   # inside
    (0, 0, '小', '小兔白字幕', [(2, 4)]),
    (1, 3, '猫', '兔猫幕', [(1, 2)]),                      # the run itself
    (0, 2, '', '字幕', [(0, 1)]),
    (2, 4, '黑', '兔白黑', [(1, 3)]),
    (0, 4, '', '', []),
    (0, 2, '三个字', '三个字字幕', [(3, 4)]),                 # takes the first replaced character's look
])
def test_typing_moves_the_runs(start, end, text, words, runs):
    edited = ct.replaced(ct.styled(layer(), 1, 3, dict(size=120.)), start, end, text)
    assert edited['doc']['text'] == words
    assert [(span['start'], span['end']) for span in edited['doc']['spans']] == runs


def test_one_moment_samples_every_key():
    made = layer(keys=dict(tracking=[[0, 0, 'linear'], [1000, 100, 'linear']], opacity=[[0, 1, 'hold'], [500, .5, 'linear']]),
                 animators=[dict(range=dict(shape='ramp_up'), props=dict(opacity=0, y=40),
                                 keys=dict(offset=[[0, -100, 'linear'], [1000, 100, 'linear']])),
                            dict(on=False), dict(wiggle=dict(rate=3))])
    assert ct.is_animated(made) and ct.key_times(made) == [0, 500, 1000]
    frame = ct.frame_at(made, 250, key_of, ('spare',))
    assert frame['style']['tracking'] == 25 and frame['paint']['opacity'] == 1. and frame['fallback'] == ['spare']
    assert frame['style']['font'] == 'Source Han Sans SC/Heavy' and frame['style']['color'] is None
    assert [item['range']['offset'] for item in frame['animators']] == [-50., 0.], 'one that is off is not sent'
    assert frame['animators'][0]['wiggle'] is None and frame['animators'][1]['wiggle']['time'] == .25
    assert ct.frame_json(made, 250, key_of) == ct.frame_json(copy.deepcopy(made), 250, key_of)
    assert not ct.is_animated(layer())


def test_layout_keys_with_unlimited_width_and_columns():
    made = layer()
    assert 'indent' not in made['doc']['para']
    for field, low, high in (('baseline', 0, 12), ('scale_x', 1, 2), ('scale_y', 1, 3),
                             ('para.space', 0, 16), ('para.indent', 0, 40), ('frame.w', 0, 300)):
        ct.set_key(made['doc']['keys'], field, 0, low)
        ct.set_key(made['doc']['keys'], field, 100, high)
    made = ct.clean(made)
    assert ct.frame_at(made, 0, key_of)['frame']['w'] is None
    sampled = ct.frame_at(made, 50, key_of)
    assert sampled['frame']['w'] == 150 and sampled['para']['space'] == 8 and sampled['para']['indent'] == 20
    assert [sampled['style'][name] for name in ('baseline', 'scale_x', 'scale_y')] == [6, 1.5, 2]
    upright = tp.set_direction(made, True)
    assert ct.frame_at(upright, 50, key_of)['frame']['h'] == 150
    assert tp.set_direction(upright, False)['doc']['keys'] == made['doc']['keys']


def test_parts_that_are_off_are_not_sent():
    frame = ct.frame_at(layer(paint=dict(fill=dict(on=False), strokes=[dict(on=False), dict(width=0), dict(width=5)],
                                        glow=dict(on=True))), 0, key_of)
    assert frame['paint']['fill'] is None and len(frame['paint']['strokes']) == 1
    assert frame['paint']['shadow'] is None and frame['paint']['plate'] is None and frame['paint']['glow']['blur'] == 24.


def test_text_on_an_animated_path():
    line = dict(closed=False, pts=[[0, 0, 0, 0, 0, 0], [100, 0, 100, 0, 100, 0]])
    low = dict(closed=False, pts=[[0, 50, 0, 50, 0, 50], [100, 50, 100, 50, 100, 50]])
    made = layer(path=dict(source=dict(type='path', **line, keys=[[0, line, 'linear'], [1000, low, 'linear']])),
                 keys={'path.offset': [[0, 0, 'linear'], [1000, 40, 'linear']]})
    frame = ct.frame_at(made, 500, key_of)
    assert frame['path']['source'] == dict(type='path', closed=False, pts=[[0, 25, 0, 25, 0, 25], [100, 25, 100, 25, 100, 25]])
    assert frame['path']['offset'] == 20. and ct.is_animated(made)
    assert 'path.offset' not in layer(keys={'path.offset': [[0, 1, 'linear']]})['doc']['keys'], 'no path, no path keys'


def test_the_digest_follows_the_document_and_the_font_bytes():
    made = layer()
    assert ct.digest(made, key_of) == ct.digest(copy.deepcopy(made), key_of)
    assert len({ct.digest(made, key_of), ct.digest(layer('兔白'), key_of), ct.digest(made, lambda font: 'newer bytes'),
                ct.digest(made, key_of, ('spare',))}) == 4


def test_keys_are_set_and_taken_off():
    keys = {}
    ct.set_key(keys, 'size', 100, 10)
    ct.set_key(keys, 'size', 50, 20, 'ease-in')
    ct.set_key(keys, 'size', 50, 30)
    assert keys == {'size': [[50, 30., 'ease-in'], [100, 10., 'linear']]}
    ct.remove_key(keys, 'size', 50)
    ct.remove_key(keys, 'size', 100)
    assert keys == {}


# ---------------------------------------------------------------- presets

@pytest.mark.parametrize('kind', tp.LOOK_ORDER)
def test_every_look_applies_and_is_recognised_at_any_size(kind):
    for size in (40., 160.):
        base = ct.styled(layer(), 0, 4, dict(size=size))
        looked = tp.apply_look(base, kind)
        assert tp.look_of(looked) == kind
        assert looked['doc']['text'] == '兔白字幕' and looked['doc']['style'] == base['doc']['style']


@pytest.mark.parametrize('out', [False, True])
@pytest.mark.parametrize('kind', tp.ANIM_ORDER)
def test_every_animation_goes_on_retimes_and_comes_off(kind, out):
    base = layer('春眠不觉晓\n处处闻啼鸟')
    start, end = tp.default_span(base, kind, 1000, 0, 5000, out=out)
    assert 0 <= start < end <= 5000
    made = tp.apply_anim(base, kind, start, end, out=out and kind not in tp.LOOPS)
    out = out and kind not in tp.LOOPS
    item = tp.animator_of(made, kind, out)
    assert item is not None and ct.is_animated(made) and tp.prune(made) == made
    if kind not in tp.LOOPS:
        assert ct.key_times(made) == [start, end]
        moved = tp.retime_anim(made, kind, end=end + 300, out=out)
        assert ct.key_times(moved) == [start, end + 300] and tp.prune(moved) == moved
        by_hand = copy.deepcopy(moved)
        next(iter(by_hand['doc']['animators'][0]['keys'].values()))[0][0] += 40
        assert tp.prune(by_hand)['doc']['animators'][0]['preset'] is None, 'changed by hand: an ordinary animator'
        with pytest.raises(ValueError):
            tp.retime_anim(made, kind, start=end, out=out)
    assert tp.remove_anim(made, kind, out) == base


def test_a_second_entrance_replaces_the_first_but_not_the_exit_or_the_shake():
    made = tp.apply_anim(layer(), 'fade', 0, 600)
    made = tp.apply_anim(made, 'fade', 3000, 3600, out=True)
    made = tp.apply_anim(made, 'shake', 0, 5000)
    made = tp.apply_anim(made, 'rise', 0, 600)
    assert sorted((item['preset']['kind'], item['preset']['out']) for item in made['doc']['animators']) == [
        ('fade', True), ('rise', False), ('shake', False)]


# ---------------------------------------------------------------- into shapes

SQUARE = [[0, 0, 0, 0, 0, 0], [10, 0, 10, 0, 10, 0], [10, 10, 10, 10, 10, 10], [0, 10, 0, 10, 0, 10]]


def outlines(words, color=None):
    return dict(clusters=[dict(start=at, end=at + 1, word=0, line=0, color=color,
                               paths=[] if char == ' ' else [dict(closed=True, pts=SQUARE)]) for at, char in enumerate(words)])


def test_text_becomes_one_shape_per_character_with_its_lines_behind():
    made = layer('兔 白', paint=dict(fill=dict(color='#112233'), opacity=.5, strokes=[dict(width=4, color='#ff0000'), dict(width=6)],
                                  shadow=dict(on=True), plate=dict(on=True, r=100)))
    shape, lost = convert(made, json.dumps(outlines('兔 白')), [[0, 0, 40, 20]])
    items = shape['doc']['items']
    assert [item['name'] for item in items] == ['背景框', '兔 描边 2', '白 描边 2', '兔 描边 1', '白 描边 1', '兔', '白']
    assert items[0]['paths'][0]['r'] == 10. and not items[1]['fill']['on']
    assert [items[at]['stroke']['width'] for at in (1, 3)] == [20., 8.], 'lines are centred on the edge, so twice the reach'
    assert items[-1]['fill'] == dict(on=True, color='#112233', opacity=.5, rule='nonzero') and not items[-1]['stroke']['on']
    assert items[-1]['paths'][0]['pts'] == [[float(v) for v in row] for row in SQUARE]
    assert 'part' not in items[-1]['paths'][0]
    assert lost == ['阴影'] and cs.clean(shape) == shape


def test_what_a_shape_layer_cannot_hold_is_said():
    made = tp.apply_anim(tp.apply_look(layer('兔'), 'gold'), 'fade', 0, 500)
    shape, lost = convert(made, outlines('兔', [1., 0., 0., 1.]))
    assert shape['doc']['items'][-1]['fill']['color'] == '#ff0000', 'a character keeps its own colour'
    assert len(lost) == 3 and lost[0] == '阴影', 'this answer is from a kernel that tells no boxes: one colour'
    with pytest.raises(TooLarge):
        convert(layer('字' * 300), outlines('字' * 300))
    with pytest.raises(ValueError):
        convert(layer(' '), outlines(' '))


def test_gradients_go_along_into_the_shapes():
    """``outline_text`` tells the boxes: of all the text, of a line, of a character (turned on a path)."""
    ramp = dict(stops=[[0, '#ff0000', 1], [1, '#0000ff', 1]], angle=30)
    answer = outlines('兔白')
    answer.update(block=[0, 0, 80, 40], lines=[[0, 0, 80, 20], [0, 20, 80, 20]])
    for at, cluster in enumerate(answer['clusters']):
        cluster.update(line=at, box=[10 * at, 0, 20, 10], turn=90. * at, paths=cluster['paths'] * 2)

    def gradients(space, **paint):
        made = layer('兔白', paint=dict(dict(fill=dict(gradient=dict(ramp, space=space))), **paint))
        shape, lost = convert(made, answer)
        assert not lost and cs.clean(shape) == shape
        return [item['stroke' if item['stroke']['on'] else 'fill'].get('gradient') for item in shape['doc']['items']], shape
    (one, two), shape = gradients('block')
    assert one == two == dict(type='linear', stops=ramp['stops'], angle=120., box=[0., 0., 80., 40.])
    assert shape['doc']['items'][0]['fill']['color'] in ('#ff0000', '#0000ff'), 'what an older program shows'
    assert [path.get('part') for path in shape['doc']['items'][0]['paths']] == [None, True], 'a hole belongs to its letter'
    assert [each['box'] for each in gradients('line')[0]] == [[0., 0., 80., 20.], [0., 20., 80., 20.]]
    straight, turned = gradients('char')[0]
    assert straight['box'] == [0., 0., 20., 10.] and turned['angle'] == 210.
    x, y, width, height = turned['box']
    assert (x + width / 2, y + height / 2) == pytest.approx((20., 5.)), 'around the same middle'
    reach = lambda w, h, angle: abs(w * math.sin(math.radians(angle))) + abs(h * math.cos(math.radians(angle)))
    assert reach(width, height, 210) == pytest.approx(reach(20, 10, 120)), 'and as long'
    lines, combined = gradients('block', strokes=[dict(width=4, gradient=dict(ramp, space='line'))])
    assert len(lines) == 2 and [line['box'] for line in lines] == [[0., 0., 80., 20.], [0., 20., 80., 20.]]
    for item in combined['doc']['items']:
        assert item['paint_order'] == 'stroke_first' and item['stroke']['width'] == 8.
        assert item['fill']['gradient']['box'] == [0., 0., 80., 40.]

    fading = layer('兔', paint=dict(fill=dict(gradient=dict(stops=[[0, '#ff0000', 1], [1, '#0000ff', 0]], space='block'))))
    stops = convert(fading, answer)[0]['doc']['items'][0]['fill']['gradient']['stops']
    assert len(stops) == 16 and {stop[1] for stop in stops[:-1]} == {'#ff0000'}, 'text mixes by opacity: nothing of a clear blue shows'
    _shape, lost = convert(layer('兔', paint=dict(fill=dict(on=False), strokes=[dict(width=4)])), answer)
    assert len(lost) == 1, 'a hollow letter shows the inner half of its line'


# ---------------------------------------------------------------- vertical text

def test_vertical_text_adds_fields_only_when_it_is_not_the_usual():
    plain = layer('第12回')
    assert set(plain['doc']['para']) == set(ct.DEFAULT_PARA), 'a horizontal document is the bytes it was'
    assert layer('第12回', para=dict(dir='horizontal', tcy=2)) == plain
    upright = layer('第12回', para=dict(dir='vertical'))
    assert upright['doc']['para'] == dict(ct.DEFAULT_PARA, dir='vertical') and ct.is_vertical(upright)
    assert layer(para=dict(dir='vertical', tcy=0))['doc']['para']['tcy'] == 0
    assert ct.digest(upright, key_of) != ct.digest(plain, key_of)
    assert ct.frame_at(upright, 0, key_of)['para']['dir'] == 'vertical' and 'dir' not in ct.frame_at(plain, 0, key_of)['para']
    for bad in (dict(dir='up'), dict(tcy=1), dict(tcy='two')):
        with pytest.raises(ValueError):
            layer(para=bad)
    on_path = layer('字', para=dict(dir='vertical'), path=dict(source=dict(type='ellipse', cx=1, cy=1, rx=1, ry=1)))
    assert not ct.is_vertical(on_path), 'a path has its own direction'


def test_digits_are_put_into_one_cell_by_hand():
    made = ct.styled(layer('共1234人', para=dict(dir='vertical')), 1, 5, dict(tcy=True))
    assert spans(made) == [(1, 5, {'tcy': True})] and ct.style_at(made, 2)['tcy'] is True
    assert ct.frame_at(made, 0, key_of)['spans'] == [dict(start=1, end=5, tcy=True)]
    assert spans(ct.styled(made, 1, 5, dict(tcy=None))) == [], 'as the paragraph says again'
    whole = ct.styled(layer('12'), 0, 2, dict(tcy=False))
    assert whole['doc']['style']['tcy'] is False
    assert ct.styled(whole, 0, 2, dict(tcy=None)) == layer('12')


def test_animations_come_from_the_same_side_of_the_line():
    size = ct.DEFAULT_STYLE['size']
    flat, upright = layer('床前明月光'), layer('床前明月光', para=dict(dir='vertical'))
    move = lambda made: (round(made['props']['x'] / size, 3), round(made['props']['y'] / size, 3))
    assert move(tp.make(flat, 'rise', 0, 900)) == (0., .6) and move(tp.make(upright, 'rise', 0, 900)) == (-.6, 0.)
    assert move(tp.make(flat, 'lines', 0, 900)) == (-1.2, 0.) and move(tp.make(upright, 'lines', 0, 900)) == (0., -1.2)
    assert move(tp.make(upright, 'shake', 0, 900)) == move(tp.make(flat, 'shake', 0, 900)), 'trembling has no side'
    moving = tp.apply_anim(tp.apply_anim(tp.apply_look(flat, 'plate'), 'rise', 0, 900), 'lines', 3000, 4000, out=True)
    moving['doc']['animators'].append(ct.clean_animator(dict(id='own', name='我的', props=dict(y=9.))))
    turned = tp.set_direction(moving, True)
    assert [move(item) for item in turned['doc']['animators']] == [(-.6, 0.), (0., -1.2), (0., round(9 / size, 3))], 'a hand-made one stays'
    assert turned['doc']['animators'][0]['name'] == tp.anim_name(turned, 'rise') != tp.ANIMS['rise'][0]
    assert turned['doc']['paint']['plate']['pad_y'] > turned['doc']['paint']['plate']['pad_x'], 'the long margin at the ends'
    assert tp.prune(turned) == turned and tp.look_of(turned) == 'plate'
    assert tp.set_direction(turned, False) == moving and tp.set_direction(moving, False) == moving


def test_a_box_keeps_its_length_and_the_words_their_place():
    made = tp.set_direction(layer('字', frame=dict(x=200, y=500, w=800, h=None)), True)
    assert (made['doc']['frame']['w'], made['doc']['frame']['h']) == (None, 800.)
    back = tp.set_direction(made, False)['doc']['frame']
    assert (back['w'], back['h']) == (800., None)
    long = tp.set_direction(layer('字', frame=dict(x=100, y=540, w=1700, h=None)), True)['doc']['frame']
    assert long['h'] == pytest.approx(972.), 'not longer than the picture has room'
    both = layer('字', frame=dict(x=10, y=20, w=300, h=400))
    assert tp.set_direction(both, True)['doc']['frame'] == both['doc']['frame'], 'a whole box stays the box'
    # A block of 100 x 800 whose corner is at 0, 0: its middle goes to 960, 540, and not out of the picture.
    here = dict(x=50., y=0.)
    move = lambda middle: tuple(tp.moved_to(layer('字', frame=here), (0, 0, 100, 800), middle)['doc']['frame'][side] for side in 'xy')
    assert move((960, 540)) == (960., 140.)
    assert move((960, 1000)) == (960., 280.) and move((0, 540)) == (50., 140.)
    assert tuple(tp.moved_to(layer('字', frame=here), (0, 0, 100, 2000), (960, 1000))['doc']['frame'][side] for side in 'xy') == (960., 0.)


def test_an_exit_eases_the_other_way_round():
    """With an entrance's ease-out an exit was over long before the end of its bar."""
    layer = ct.new_layer(960, 300)
    for kind in tp.ANIM_ORDER:
        if kind in tp.LOOPS:
            continue
        come, go = (tp.make(layer, kind, 0, 900, out=out)['preset']['curve'] for out in (False, True))
        assert go == {'ease-out': 'ease-in'}.get(come, come)
    assert tp.make(layer, 'lines', 0, 900, out=True)['preset']['curve'] == 'ease-in'
    assert tp.make(layer, 'lines', 0, 900, out=True, curve='ease-out')['preset']['curve'] == 'ease-out'
