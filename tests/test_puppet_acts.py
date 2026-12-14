"""What a puppet acts out (``puppet/acts.py``): faces and poses with a beginning and an end, and where things are on her
(``puppet/anatomy.py``). No Qt, no engine."""
from __future__ import annotations

import pytest

from twobyteasr.puppet import acts, anatomy, parameters, pose

END = 60_000


def param(name, low=-1., default=0., auto=None):
    return {'id': name, 'name': name, 'min': low, 'max': 1., 'default': default, 'group': '', 'auto': auto}


DOCUMENT = {
    'canvas': {'width': 100, 'height': 100}, 'stage': {'x': -25, 'y': -25, 'width': 150, 'height': 150},
    'parts': [{'id': 'p0', 'rect': [10, 10, 80, 80], 'tags': ['body'], 'visible': True, 'origin': [50, 50]},
              {'id': 'p1', 'rect': [30, 20, 10, 6], 'tags': ['eye_l'], 'visible': True, 'origin': [35, 23]},
              {'id': 'p2', 'rect': [55, 20, 10, 6], 'tags': ['eye_r'], 'visible': True, 'origin': [60, 23]},
              {'id': 'p3', 'rect': [42, 32, 12, 4], 'tags': ['mouth'], 'visible': True, 'origin': [48, 34]},
              {'id': 'p4', 'rect': [20, 0, 60, 30], 'tags': ['hair_front'], 'visible': True, 'origin': [50, 5]}],
    'meshes': [{'id': 'm0', 'part': 'p4', 'vertices': [], 'uvs': [], 'triangles': []}],
    'pins': [{'id': f'c0_{k}', 'mesh': 'm0', 'position': [30, 5 + 5 * k], 'kind': 'position'} for k in range(3)],
    'chains': [{'id': 'c0', 'nodes': ['c0_0', 'c0_1', 'c0_2'], 'preset': 'breeze', 'params': {}, 'seed': 0}],
    'bones': [{'id': 'arm', 'name': '手臂', 'parent': None, 'head': [60, 50], 'tail': [80, 50], 'tags': ['arm_l']}],
    'parameters': [param('head_x'), param('head_y'), param('eye_open', 0., 1., {'kind': 'blink', 'period_s': 4., 'amount': 1., 'seed': 1}),
                   param('mouth_open', 0.)],
    'keyforms': [], 'expressions': [{'id': 'happy', 'name': '开心', 'params': {'eye_open': .5, 'mouth_open': .6, 'gone': 1}},
                                    {'id': 'sad', 'name': '难过', 'params': {'head_y': .5, 'eye_open': .7}}]}
RECORD = {'id': 'p', 'doc': '0' * 64}


def at(record, name, ms):
    return parameters.value_at(DOCUMENT, record, name, ms)


def test_a_face_is_there_between_its_ends_and_goes_by_itself():
    record, name = acts.faced(DOCUMENT, RECORD, 1000, END, 'happy')
    assert 'acts' not in RECORD and acts.act_of(record, name)['end_ms'] == 1000 + acts.FACE_MS
    assert at(record, 'mouth_open', 700) == 0 < at(record, 'mouth_open', 900) < .6
    assert at(record, 'mouth_open', 1000) == at(record, 'mouth_open', 2999) == .6
    assert 0 < at(record, 'mouth_open', 3100) < .6 and at(record, 'mouth_open', 3300) == 0


def test_the_pose_says_what_the_parameters_say():
    record, _name = acts.faced(DOCUMENT, RECORD, 1000, END, 'happy')
    state = pose.Clip(DOCUMENT, record).state(1500)
    assert state.params == [at(record, item['id'], 1500) for item in DOCUMENT['parameters']]
    assert pose.Clip(DOCUMENT, RECORD).state(1500).params[3] == 0


def test_another_face_inside_an_act_and_the_plain_one():
    record, name = acts.faced(DOCUMENT, RECORD, 1000, END, 'happy')
    record, same = acts.posed(DOCUMENT, record, 1500, END, {'param:head_x': .4, 'param:eye_open': .9})
    assert same == name and at(record, 'head_x', 1500) == pytest.approx(.4)
    record, same = acts.faced(DOCUMENT, record, 1500, END, 'sad')
    assert same == name and acts.act_of(record, name)['values'] == {'param:head_x': .4}
    record, left = acts.faced(DOCUMENT, record, 1500, END, None)
    assert left == name and at(record, 'head_y', 1500) == 0 and at(record, 'head_x', 1500) == pytest.approx(.4)
    record, left = acts.faced(DOCUMENT, record, 1500, END, None)
    assert left is None and record == RECORD


def test_two_that_touch_do_not_pass_through_rest():
    record, _name = acts.posed(DOCUMENT, RECORD, 1000, END, {'param:head_x': .8})
    record, second = acts.posed(DOCUMENT, record, 2500, END, {'param:head_x': .8})
    assert acts.act_of(record, second)['start_ms'] == 2500
    assert min(at(record, 'head_x', ms) for ms in range(1000, 4000, 20)) == pytest.approx(.8)


def test_a_new_one_stops_at_the_next_and_at_the_end():
    record, _later = acts.faced(DOCUMENT, RECORD, 2000, END, 'happy')
    record, name = acts.faced(DOCUMENT, record, 1400, END, 'sad')
    assert acts.act_of(record, name)['end_ms'] == 2000
    record, name = acts.faced(DOCUMENT, RECORD, 1000, 1700, 'sad')
    assert acts.act_of(record, name)['end_ms'] == 1700


def test_moving_and_dragging_the_ends():
    record, first = acts.faced(DOCUMENT, RECORD, 1000, END, 'happy')
    record, second = acts.faced(DOCUMENT, record, 4000, END, 'sad')
    moved = acts.act_of(acts.timed(record, first, 5000, 7000, 0, END), first)
    assert (moved['start_ms'], moved['end_ms']) == (2000, 4000)         # as far as the next one
    longer = acts.act_of(acts.timed(record, first, 1000, 9000, 0, END), first)
    assert (longer['start_ms'], longer['end_ms']) == (1000, 4000)
    short = acts.act_of(acts.timed(record, second, 5990, 6000, 0, END), second)
    assert (short['start_ms'], short['end_ms']) == (6000 - acts.LEAST_MS, 6000)
    assert acts.removed(acts.removed(record, first), second) == RECORD


def test_the_eyes_go_on_blinking_under_a_face():
    record, _name = acts.faced(DOCUMENT, RECORD, 1000, END, 'happy')
    record = acts.timed(record, 'a1', 1000, 11_000, 0, END)
    values = [at(record, 'eye_open', ms) for ms in range(1000, 11_000, 10)]
    assert max(values) == pytest.approx(.5) and min(values) == 0
    assert acts.own_value(DOCUMENT, record, 'param:eye_open', 1500) == pytest.approx(.5)


def test_keys_of_the_users_are_taken_over_and_come_back():
    record = parameters.param_keyed(DOCUMENT, RECORD, 'head_x', 0, -.5)
    record, _name = acts.posed(DOCUMENT, record, 1000, END, {'param:head_x': .5})
    assert at(record, 'head_x', 0) == -.5 and at(record, 'head_x', 1500) == pytest.approx(.5) and at(record, 'head_x', 5000) == -.5


def test_speech_keeps_the_mouth_and_nods_round_the_pose():
    record = {**RECORD, 'keys': {'param:mouth_open': [[1000, 0, 'linear'], [1100, .9, 'linear'], [1200, 0, 'linear'], [5000, 0, 'linear']],
                                 'param:head_y': [[0, .1, 'linear'], [9000, .1, 'linear']]},
              'speech': {'channels': ['param:mouth_open', 'param:head_y']}}
    record, _name = acts.faced(DOCUMENT, record, 1000, END, 'happy')
    record, _name = acts.posed(DOCUMENT, record, 1000, END, {'param:head_y': .5})
    record = acts.timed(record, 'a1', 1000, 4000, 0, END)
    assert at(record, 'mouth_open', 1100) == pytest.approx(.9) and at(record, 'mouth_open', 1200) == pytest.approx(0)
    assert at(record, 'mouth_open', 3000) == pytest.approx(.6)          # nothing is being said
    assert at(record, 'head_y', 1100) == pytest.approx(.6)              # the nod goes on round the pose
    assert at(record, 'eye_open', 3000) == pytest.approx(.5)


def test_strength_goes_from_rest_and_a_handle_means_what_is_seen():
    record, name = acts.faced(DOCUMENT, RECORD, 1000, END, 'happy')
    half = acts.strengthened(record, name, .5)
    assert at(half, 'mouth_open', 1500) == pytest.approx(.3) and acts.own_value(DOCUMENT, half, 'param:eye_open', 1500) == pytest.approx(.75)
    posed, _name = acts.posed(DOCUMENT, half, 1500, END, {'param:head_x': .4})
    assert at(posed, 'head_x', 1500) == pytest.approx(.4)


def test_a_place_is_taken_out_of_an_act():
    record, name = acts.faced(DOCUMENT, RECORD, 1000, END, 'happy')
    record, name = acts.posed(DOCUMENT, record, 1000, END, {'param:head_x': .4})
    out = acts.without(DOCUMENT, record, 1500, ['param:mouth_open'])
    assert at(out, 'mouth_open', 1500) == 0 and acts.own_value(DOCUMENT, out, 'param:eye_open', 1500) == pytest.approx(.5)
    out = acts.without(DOCUMENT, out, 1500, ['param:eye_open', 'param:head_x'])
    assert out == RECORD


def test_a_bone_is_posed_and_a_removed_one_is_let_go():
    from twobyteasr.puppet import skeleton
    record, _name = acts.posed(DOCUMENT, RECORD, 1000, END, {'bone:arm.rotation': 30.})
    handles = skeleton.bone_handles(DOCUMENT, record, 1500)['arm']
    assert handles['rotation'] == pytest.approx(skeleton.bone_handles(DOCUMENT, RECORD, 1500)['arm']['rotation'] + 30)
    assert acts.title(DOCUMENT, acts.listed(record)[0]) == '手臂'
    assert parameters.param_removed(DOCUMENT, acts.posed(DOCUMENT, RECORD, 0, END, {'param:head_x': 1})[0], 'head_x')[1] == RECORD


@pytest.mark.parametrize('rubbish', [7, 'x', [1], [{'id': 'a'}], [{'id': 'a', 'start_ms': 5, 'end_ms': 5}],
                                     [{'id': 'a', 'start_ms': 0, 'end_ms': float('nan')}],
                                     [{'id': 'a', 'start_ms': 0, 'end_ms': 9, 'values': {'param:head_x': 'x', 4: 1}}]])
def test_what_cannot_be_read_is_not_there(rubbish):
    record = {**RECORD, 'acts': rubbish}
    assert pose.Clip(DOCUMENT, record).state(5).params == pose.Clip(DOCUMENT, RECORD).state(5).params


def test_where_things_are_on_her():
    found = {place.kind: place for place in anatomy.places(DOCUMENT)}
    assert list(found) == ['hair', 'head', 'eyes', 'mouth', 'hands'] and len(found['eyes'].boxes) == 2
    assert found['hair'].chains == ('c0',) and found['hands'].bones == ('arm',) and found['head'].params == ('head_x', 'head_y')
    assert anatomy.place_at(DOCUMENT, found.values(), (35, 23)) == 'eyes'
    assert anatomy.place_at(DOCUMENT, found.values(), (22, 2)) == 'hair' and anatomy.place_at(DOCUMENT, found.values(), (5, 99)) is None
    left, top, right, bottom = anatomy.face_box(DOCUMENT)
    assert left < 30 and right > 65 and top < 20 and bottom > 36
    assert anatomy.places({'canvas': {'width': 1, 'height': 1}}) == []
