"""Paint layer documents: checking, when strokes show, the exposure sheet, onion skin (2026-12-11, M3)."""
import copy
import json

import pytest

from twobyteasr.timeline import content_paint as cp

SHA = 'a' * 64


def stroke(**over):
    samples = [[index * 640, 6400, 512, 0, 0, 0, 10 if index else 0] for index in range(11)]        # 100 ms
    return cp.clean_stroke(dict(dict(id='s1', samples=samples), **over))


def layer(strokes=(), **doc):
    value = cp.with_strokes(cp.new_layer(640, 360), 'd1', SHA if strokes else None, strokes)
    return cp.clean(dict(value, doc=dict(value['doc'], **doc)))


def shown(value, strokes, ms):
    return cp.frame_at(value, strokes, ms, lambda item: item['id'])['strokes']


def animation(cells, after='hold', start_ms=0., drawings=4):
    value = cp.new_layer(640, 360)
    for _ in range(drawings - 1):
        value, _id = cp.add_drawing(value)
    return cp.with_sheet(value, cells, start_ms, after)


def test_a_new_layer_checks_survives_json_and_stands_still():
    value = cp.new_layer(1920, 1080)
    assert value == cp.clean(json.loads(json.dumps(value))) == cp.layer_of({'contentLayer': value})
    assert value['doc']['fps'] == 12 and value['doc']['size'] == [1920, 1080]
    assert not cp.is_animated(value)
    assert cp.frame_at(value, (), 0, None) == {'v': 1, 'size': [1920, 1080], 'strokes': []}


@pytest.mark.parametrize('break_it', [
    lambda doc: doc.pop('size'), lambda doc: doc.update(size=[0, 10]), lambda doc: doc.update(version=2),
    lambda doc: doc.update(drawings=[{'id': 'd1'}, {'id': 'd1'}]), lambda doc: doc.update(drawings=[{'id': 'd1', 'strokes': 'x'}]),
    lambda doc: doc.update(drawings=5), lambda doc: doc.update(fps='x'), lambda doc: doc.update(fps=float('nan')),
    lambda doc: doc.update(sheet={'cells': [{'drawing': 'gone', 'frames': 1}]}), lambda doc: doc.update(sheet={'cells': [3]}),
    lambda doc: doc.update(sheet={'cells': [{'drawing': None, 'frames': 0}]}), lambda doc: doc.update(trims={'s': 4}),
    lambda doc: doc.update(trims={'s': {'keys': {'start': [[0, 1, 'wrong']]}}}), lambda doc: doc.update(trims=[1]),
])
def test_a_document_that_does_not_check_out_is_none_and_never_an_exception(break_it):
    value = copy.deepcopy(cp.new_layer(640, 360))
    break_it(value['doc'])
    assert cp.layer_of({'contentLayer': value}) is None
    with pytest.raises(ValueError):
        cp.clean(value)


def test_layer_of_leaves_other_layers_alone():
    for effects in (None, {}, {'contentLayer': None}, {'contentLayer': {'kind': 'shape'}}, {'contentLayer': {'kind': 'paint'}}):
        assert cp.layer_of(effects) is None


@pytest.mark.parametrize('over, reason', [
    (dict(tool='smudge'), '不认识'), (dict(tool='brush'), '预设'), (dict(color='red'), '颜色'), (dict(samples=[]), '采样'),
    (dict(samples=[[0] * 6]), '采样'), (dict(samples=[5]), '采样'), (dict(samples=[[0, 0, 2000, 0, 0, 0, 0]]), '采样'),
    (dict(samples=[[0., 0, 0, 0, 0, 0, 0]]), '采样'), (dict(size=float('inf')), '粗细'), (dict(seed=-1), '种子'),
    (dict(seed=1.5), '种子'), (dict(duration='later'), '持续'), (dict(blend='multiply'), '混合'), (dict(id='a b'), '编号'),
])
def test_a_bad_stroke_is_refused_with_a_reason(over, reason):
    with pytest.raises(ValueError, match=reason):
        stroke(**over)


def test_a_stroke_is_filled_in_and_its_name_is_what_it_looks_like():
    one = stroke()
    assert one['ink'] == cp.DEFAULT_INK and one['preset'] is None and cp.recorded_ms(one) == 100
    assert one == cp.clean_stroke(json.loads(json.dumps(one)))
    key, text = cp.kernel_stroke(one)
    assert set(json.loads(text)) == {'v', 'tool', 'color', 'size', 'opacity', 'blend', 'buildup', 'seed', 'ink', 'samples'}
    # When it shows does not change how it is painted, so neither the name.
    assert cp.kernel_stroke(stroke(duration='write_on', t0=500., speed=2., id='other', smooth={'filter': 'none'}))[0] == key
    for other in (dict(seed=1), dict(color='#ff0000'), dict(size=13), dict(opacity=.5), dict(buildup=True), dict(ink={'taper_in': 5})):
        assert cp.kernel_stroke(stroke(**other))[0] != key


def test_the_duration_modes_show_in_their_own_time():
    """M3-5. The layer runs at 12 frames a second, so a frame is 83.33 ms."""
    strokes = [stroke(id='always'), stroke(id='later', t0=500.), stroke(id='one', duration='single_frame', t0=1000.),
               stroke(id='span', duration='custom', t0=250., t1=750.), stroke(id='open', duration='custom', t0=1500.)]
    value = layer(strokes)
    assert value['doc']['drawings'][0]['end_ms'] == 1500. and cp.is_animated(value)

    def visible(ms):
        return shown(value, strokes, ms)
    assert visible(0) == ['always']
    assert visible(249) == ['always'] and visible(250) == ['always', 'span']
    assert visible(500) == ['always', 'later', 'span']
    assert visible(749) == ['always', 'later', 'span'] and visible(750) == ['always', 'later']
    assert visible(999) == ['always', 'later']
    assert visible(1000) == visible(1082) == ['always', 'later', 'one']
    assert visible(1083.4) == ['always', 'later']
    assert visible(1500) == visible(9e9) == ['always', 'later', 'open']


def test_write_on_runs_at_the_recorded_speed_times_the_factor():
    one = stroke(duration='write_on', t0=1000.)
    assert shown(layer([one]), [one], 999) == []
    assert shown(layer([one]), [one], 1000) == [{'key': 's1', 'until': 0}]
    assert shown(layer([one]), [one], 1040) == [{'key': 's1', 'until': 40}]
    assert shown(layer([one]), [one], 2000) == [{'key': 's1', 'until': 1000}]
    fast = stroke(duration='write_on', t0=1000., speed=2.)
    assert shown(layer([fast]), [fast], 1040) == [{'key': 's1', 'until': 80}]
    assert cp.stroke_end(one) == 1101. and cp.stroke_end(fast) == 1051.
    slow = stroke(duration='write_on', speed=.5)
    assert cp.stroke_end(slow) == 201. and layer([slow])['doc']['drawings'][0]['end_ms'] == 201.


def test_keyed_trim_takes_over_from_the_recorded_writing():
    one = stroke(duration='write_on', t0=100.)
    keys = {'end': [[100, 0, 'linear'], [300, 1, 'linear']], 'start': [[200, 0, 'hold'], [400, .5, 'hold']]}
    value = cp.with_trim(layer([one]), 's1', {'keys': keys})
    assert value == cp.clean(json.loads(json.dumps(value))) and cp.is_animated(value)
    assert cp.key_times(value) == [100, 200, 300, 400]
    assert shown(value, [one], 50) == [] and shown(value, [one], 100) == []
    assert shown(value, [one], 150) == [{'key': 's1', 'start': 0, 'end': .25}]
    assert shown(value, [one], 300) == ['s1']
    assert shown(value, [one], 400) == [{'key': 's1', 'start': .5, 'end': 1}]
    assert cp.with_trim(value, 's1', None)['doc']['trims'] == {}
    still = cp.with_trim(layer([stroke()]), 's1', {'end': .3})
    assert shown(still, [stroke()], 0) == [{'key': 's1', 'start': 0, 'end': .3}] and not cp.is_animated(still)


def test_the_exposure_sheet_holds_blanks_and_ends():
    """M3-6, the data half: twelve frames, held frames, a blank."""
    cells = [('d1', 1), ('d2', 2), (None, 1), ('d3', 3), ('d1', 1), ('d4', 4)]
    value = animation(cells)
    order = ['d1', 'd2', 'd2', None, 'd3', 'd3', 'd3', 'd1', 'd4', 'd4', 'd4', 'd4']

    def at(value, ms):
        drawing = cp.drawing_at(value, ms)
        return drawing and drawing['id']
    frames = [frame * 1000 / 12 for frame in range(24)]
    assert [at(value, ms) for ms in frames[:12]] == order
    assert [at(value, ms + 80) for ms in frames[:12]] == order
    # What the player asks for is rounded to whole milliseconds: 83 is frame 1 already.
    assert [at(value, round(ms)) for ms in frames[:12]] == order
    assert at(value, 1000) == at(value, 50_000) == 'd4'
    assert at(animation(cells, 'blank'), 1000) is None
    assert [at(animation(cells, 'loop'), ms) for ms in frames] == order * 2
    late = animation(cells, start_ms=1000.)
    assert at(late, 990) is None and [at(late, ms) for ms in frames[12:]] == order
    assert cp.is_animated(value) and not cp.is_animated(animation([('d1', 5)])) and cp.is_animated(animation([('d1', 5)], 'blank'))


def test_a_moment_stands_for_every_time_with_the_same_picture():
    timed = stroke(duration='write_on', t0=100.)
    cases = [animation([('d1', 1), ('d2', 2), (None, 1), ('d3', 3)], after) for after in cp.AFTER]
    cases += [animation([('d1', 1), ('d2', 5)], start_ms=77.), layer([timed]), layer([stroke(t0=200.)]), layer([]),
              cp.with_trim(layer([stroke()]), 's1', {'keys': {'end': [[0, 0, 'linear'], [900, 1, 'linear']]}})]
    cases.append(cp.with_strokes(animation([('d1', 3), ('d2', 2), ('d1', 3)], 'loop'), 'd1', SHA, [timed]))

    def seen(value, ms):
        drawing = cp.drawing_at(value, ms)
        strokes = [timed] if drawing and drawing['count'] else []
        return drawing, [part if isinstance(part, str) or part.get('until', 0) < 100 else 'all' for part in shown(value, strokes, ms)]
    for value in cases:
        moments = set()
        for ms in range(0, 2500, 7):
            at = cp.moment(value, ms)
            moments.add(at)
            assert seen(value, at) == seen(value, ms), (value['doc']['sheet'], ms, at)
        if not any(item['end_ms'] for item in value['doc']['drawings']) and not value['doc']['trims']:
            assert len(moments) <= 5


def test_sheet_edits_return_new_layers():
    value = animation([('d1', 1), ('d2', 1)])
    before = copy.deepcopy(value)
    grown = cp.insert_cell(value, 1, None, 2)
    assert [(cell['drawing'], cell['frames']) for cell in grown['doc']['sheet']['cells']] == [('d1', 1), (None, 2), ('d2', 1)]
    held = cp.set_cell(grown, 0, frames=4)
    assert held['doc']['sheet']['cells'][0] == {'drawing': 'd1', 'frames': 4}
    assert len(cp.remove_cell(held, 1)['doc']['sheet']['cells']) == 2
    gone = cp.remove_drawing(held, 'd1')
    assert [cell['drawing'] for cell in gone['doc']['sheet']['cells']] == [None, None, 'd2'] and cp.clean(gone) == gone
    again, new = cp.add_drawing(gone, like='d2')
    assert new not in {'d2', 'd3', 'd4'} and cp.clean(again) == again
    assert cp.with_sheet(value, None)['doc']['sheet'] is None
    assert cp.rename_drawing(value, 'd2', '眨眼')['doc']['drawings'][1]['name'] == '眨眼'
    assert value == before
    with pytest.raises(ValueError):
        cp.insert_cell(value, 0, 'gone')


def test_onion_skin_takes_three_each_way_with_evenly_falling_opacity():
    """M3-6, the data half."""
    value = animation([(f'd{number}', 1) for number in range(1, 10)], drawings=9)
    skins = cp.onion(value, 4 * 1000 / 12, opacity=.6)
    by_drawing = {skin['drawing']: skin for skin in skins}
    assert set(by_drawing) == {'d2', 'd3', 'd4', 'd6', 'd7', 'd8'}
    assert [round(by_drawing[name]['opacity'], 6) for name in ('d4', 'd3', 'd2')] == [.6, .4, .2]
    assert [round(by_drawing[name]['opacity'], 6) for name in ('d6', 'd7', 'd8')] == [.6, .4, .2]
    assert by_drawing['d4']['tint'] != by_drawing['d6']['tint'] and by_drawing['d4']['tint'] == by_drawing['d2']['tint']
    assert {skins[-1]['drawing'], skins[-2]['drawing']} == {'d4', 'd6'}            # the nearest on top
    assert [skin['drawing'] for skin in cp.onion(value, 0, before=2, after=1)] == ['d2']
    assert cp.onion(value, 0, before=0, after=0) == []


def test_onion_skin_passes_over_blanks_and_held_drawings():
    value = animation([('d1', 1), (None, 1), ('d2', 3), ('d1', 1), ('d3', 2), ('d2', 1), ('d4', 1)])
    assert cp.neighbours(value, 2.5 * 1000 / 12, 3, -1) == ['d1']
    assert cp.neighbours(value, 2.5 * 1000 / 12, 3, 1) == ['d1', 'd3', 'd4']
    assert cp.neighbours(value, 1.5 * 1000 / 12, 1, 1) == ['d2']                     # on the blank itself
    assert cp.neighbours(animation(None), 0, 3, 1) == ['d2', 'd3', 'd4']


def test_what_is_drawn_never_says_anything_about_neighbours():
    value = animation([('d1', 1), ('d2', 1)])
    assert set(cp.frame_at(value, (), 0, None)) == {'v', 'size', 'strokes'}


def test_the_digest_follows_the_picture_and_not_the_names():
    value = layer([stroke()])
    assert cp.digest(value) == cp.digest(cp.rename_drawing(value, 'd1', 'x'))
    others = [layer([stroke()], fps=24), cp.with_trim(value, 's1', {'end': .5}), cp.with_strokes(value, 'd1', 'b' * 64, [stroke()]),
              cp.with_sheet(value, [('d1', 1)], after='blank')]
    assert len({cp.digest(item) for item in (value, *others)}) == 5
