"""The rig of a layered puppet, from the document to the picture: bones, IK, parameters, animations, and the real engine.

One character (``character``): a body, an arm, a head, a lock of hair beside it and a mouth, each a layer of its own;
bones ``body`` > ``head`` and ``body`` > ``upper`` > ``lower``; the head and the hair hang on ``head``. The last tests
draw it with the engine built from this tree (``test_puppet_engine_parity``'s ``pack``; skipped without the app's Node).
"""
from __future__ import annotations

import copy
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PIL import Image

from tests.test_puppet_engine_parity import pack  # noqa: F401
from twobyteasr.puppet import document as documents, layers, parameters, physics, picture, pose, rig, skeleton, still, store

WIDTH, HEIGHT = 240, 280
BODY, ARM, HEAD, HAIR, MOUTH = (40, 60, 200, 255), (40, 170, 60, 255), (230, 190, 150, 255), (200, 40, 40, 255), (0, 0, 0, 255)
HAIR_BOX = 150, 40, 22, 130                     # x, y, width, height on the canvas
LAYERS = {'body': 'p0', 'arm': 'p1', 'hair': 'p2', 'head': 'p3', 'mouth': 'p4'}


def _box(colour, x, y, width, height, name):
    rgba = np.zeros((height, width, 4), np.uint8)
    rgba[:] = colour
    return layers.Layer(name, rgba, x, y)


def made():
    """The character's layers as an import gives them, nothing rigged."""
    return layers.document_from([_box(BODY, 80, 150, 80, 110, 'body'), _box(ARM, 160, 160, 60, 16, 'arm'),
                                 _box(HAIR, *HAIR_BOX, 'hair'), _box(HEAD, 70, 40, 80, 100, 'head'),
                                 _box(MOUTH, 95, 110, 30, 10, 'mouth')], '小人', (WIDTH, HEIGHT), puppet_id='p-core')


def character():
    document = made().document
    document, body = skeleton.add_bone(document, (120, 255), (120, 150), name='身体', tags=('body',))
    document, head = skeleton.add_bone(document, (120, 145), (120, 45), parent=body, name='头', tags=('head',))
    document, upper = skeleton.add_bone(document, (160, 168), (190, 168), parent=body, name='上臂')
    document, lower = skeleton.add_bone(document, (190, 168), (220, 168), parent=upper, name='前臂')
    for layer, bone in (('body', body), ('head', head), ('hair', head), ('mouth', head), ('arm', upper)):
        document = skeleton.attached(document, LAYERS[layer], bone)
    return documents.validate(document), SimpleNamespace(body=body, head=head, upper=upper, lower=lower)


def record(**more):
    return {'id': 'p-core', 'doc': 'a' * 64, 'fps': 30, **more}


# ---------------------------------------------------------------- bones

def test_two_bones_reach_a_place_and_the_rest_stays():
    document, bone = character()
    before = copy.deepcopy(document)
    reached = skeleton.bone_reached(document, record(), bone.lower, 400, (185, 205))
    shown = skeleton.bone_handles(document, reached, 400)
    assert shown[bone.lower]['tail'] == pytest.approx((185, 205), abs=.05)
    assert shown[bone.upper]['head'] == pytest.approx((160, 168), abs=1e-6)         # the shoulder holds
    assert math.dist(shown[bone.upper]['tail'], shown[bone.upper]['head']) == pytest.approx(30, abs=1e-6)
    assert {name.partition('.')[0] for name in reached['keys']} == {f'bone:{bone.upper}', f'bone:{bone.lower}'}
    far = skeleton.bone_handles(document, skeleton.bone_reached(document, record(), bone.lower, 400, (160, 400)), 400)
    assert far[bone.lower]['tail'] == pytest.approx((160, 228), abs=.05)            # as far as it goes, straight
    # The same through a constraint: the target leads, no keys on the limb.
    held, goal = skeleton.add_bone(document, (220, 168), (220, 168 + 10), name='手的目标')
    held['ik'] = [{'id': 'k', 'name': '手', 'bones': [bone.upper, bone.lower], 'target': goal, 'bend': 1, 'mix': 1}]
    led = skeleton.bone_reached(documents.validate(held), record(), bone.lower, 400, (185, 205))
    assert {name.partition('.')[0] for name in led['keys']} == {f'bone:{goal}'}
    assert skeleton.bone_handles(held, led, 400)[bone.lower]['tail'] == pytest.approx((185, 205), abs=.05)
    assert document == before


def test_bones_are_changed_like_parts_and_taken_away():
    document, bone = character()
    keys = skeleton.bone_rotated(document, record(), bone.head, 500, 20)
    keys = parameters.channels_keyed(keys, 900, {f'bone:{bone.head}.rotation': 0})
    listed = rig.parts(document, keys, rig.GROUPS)
    assert rig.parts(document, keys) == []                                          # a card that knows pins sees none
    assert [part.id for part in listed] == [f'bone:{name}' for name in (bone.body, bone.head, bone.upper, bone.lower)]
    head = listed[1]
    assert (head.kind, head.group, head.name, head.follow, head.pins, head.key_times) == (
        'bone', 'bone', '头', f'bone:{bone.body}', (), (500, 900))
    assert rig.part_of(document, rig.key_moved(keys, head, 500, 700), head.id).key_times == (700, 900)
    assert rig.part_of(document, rig.key_removed(keys, head, 500), head.id).key_times == (900,)
    assert rig.part_of(document, rig.cleared(document, keys, head.id), head.id).key_times == ()
    assert rig.part_of(rig.renamed(document, head.id, '脑袋'), keys, head.id).name == '脑袋'
    gone, left = rig.remove(document, keys, head.id)
    assert documents.validate(gone) and not left.get('keys')
    assert {part['name']: part.get('bone') for part in gone['parts']}['hair'] == bone.body    # what hung on it
    with pytest.raises(rig.RigError) as refused:
        rig.remove(document, keys, 'bone:nobody')
    assert refused.value.code == 'missing'


# ---------------------------------------------------------------- parameters

def turning():
    """The character with ``head_x``: the hair and the mouth shift, and the head bulges to one side."""
    document, bone = character()
    document, _param = parameters.add_parameter(document, param='head_x', name='转头')
    head = next(part for part in document['parts'] if part['id'] == LAYERS['head'])
    head['warp'] = {'cols': 1, 'rows': 1}
    document['keyforms'] = [
        {'param': 'head_x', 'target': f'part:{LAYERS["hair"]}', 'at': [{'value': 0}, {'value': 1, 'x': -8}]},
        {'param': 'head_x', 'target': f'part:{LAYERS["mouth"]}', 'at': [{'value': -1, 'x': -10, 'opacity': .5}, {'value': 0},
                                                                        {'value': 1, 'x': 10}]},
        {'param': 'head_x', 'target': f'part:{LAYERS["head"]}', 'at': [{'value': 0, 'warp': [0] * 8},
                                                                       {'value': 1, 'warp': [0, 0, 12, 0, 0, 0, 12, 0]}]}]
    return documents.validate(document), bone


def test_a_parameter_moves_parts_and_a_warp():
    document, _bone = turning()
    keys = parameters.param_keyed(document, record(), 'head_x', 0, 0)
    keys = parameters.param_keyed(document, keys, 'head_x', 1000, 1)
    half = pose.pose_at(document, keys, 500)['parts']
    assert half[LAYERS['hair']]['m'] == pytest.approx([1, 0, 0, 1, -4, 0])
    assert half[LAYERS['mouth']]['m'] == pytest.approx([1, 0, 0, 1, 5, 0])
    assert half[LAYERS['head']]['warp'] == pytest.approx([0, 0, 6, 0, 0, 0, 6, 0])
    assert pose.pose_at(document, record(), 500).get('parts', {}) == {}             # at rest nothing is said
    faded = pose.pose_at(document, parameters.param_keyed(document, record(), 'head_x', 0, -1), 0)['parts']
    assert faded[LAYERS['mouth']]['opacity'] == .5
    assert parameters.value_at(document, parameters.param_keyed(document, keys, 'head_x', 0, 99), 'head_x', 0) == 1
    part = rig.part_of(document, keys, 'param:head_x')
    assert (part.group, part.name, part.key_times) == ('param', '转头', (0, 1000))
    gone, left = rig.remove(document, keys, part.id)
    assert gone.get('keyforms', []) == [] and not left.get('keys') and documents.validate(gone)


def test_keys_go_over_the_animation_where_there_are_any():
    document, bone = turning()
    channel = f'bone:{bone.head}.rotation'
    document['animations'] = [{'id': 'nod', 'name': '点头', 'duration_ms': 1000, 'tracks': {
        channel: [[0, 0, 'linear'], [500, 10, 'linear'], [1000, 0, 'linear']],
        'param:head_x': [[0, 1, 'linear']]}}]
    document = documents.validate(document)
    playing = parameters.with_animation(record(), 'nod', start_ms=200)

    def turned(data, ms):
        return skeleton.bone_values(document, data, bone.head, ms)['rotation']
    assert turned(playing, 700) == pytest.approx(10) and turned(playing, 1700) == pytest.approx(10)     # it loops
    assert parameters.value_at(document, playing, 'head_x', 700) == 1
    keyed = parameters.channels_keyed(playing, 700, {channel: -30})
    assert turned(keyed, 700) == pytest.approx(-30) and turned(keyed, 200) == pytest.approx(-30)        # the user's win
    assert parameters.value_at(document, keyed, 'head_x', 700) == 1                                     # the rest plays on
    assert 'animation' not in parameters.with_animation(playing, None)


def test_blinking_and_breathing_are_the_same_every_time():
    document, _bone = turning()
    document, _eye = parameters.add_parameter(document, param='eye_open', name='睁眼', low=0, high=1, default=1,
                                              auto={'kind': 'blink', 'period_s': 4, 'amount': 1, 'seed': 7})
    document, _breath = parameters.add_parameter(document, param='breath', name='呼吸', low=0, high=1, default=0,
                                                 auto={'kind': 'breath', 'period_s': 3.6, 'amount': 1, 'seed': 7})
    document = documents.validate(document)
    again = json.loads(json.dumps(document))                    # as another process reads it
    times = range(0, 20_000, 20)
    eyes = [parameters.value_at(document, record(), 'eye_open', ms) for ms in times]
    air = [parameters.value_at(document, record(), 'breath', ms) for ms in times]
    assert eyes == [parameters.value_at(again, record(), 'eye_open', ms) for ms in reversed(times)][::-1]
    assert min(eyes) < .2 and max(eyes) == 1 and 3 <= sum(a == 1 > b for a, b in zip(eyes, eyes[1:])) <= 7
    assert min(air) < .05 and max(air) > .95 and max(abs(a - b) for a, b in zip(air, air[1:])) < .03
    still_open = parameters.param_keyed(document, record(), 'eye_open', 0, 1)       # a key of the user's stops it
    assert {parameters.value_at(document, still_open, 'eye_open', ms) for ms in times} == {1}


# ---------------------------------------------------------------- pins on the layers, places

def haired(document):
    """A chain down the lock of hair, on its own layer."""
    return rig.add_chain(document, [(161, 48), (161, 100), (161, 162)], name='头发', layer=LAYERS['hair'])


def test_pins_go_with_the_layer_they_are_on():
    document, bone = character()
    document, chain = haired(document)
    nodes = document['pins']
    mesh = next(mesh for mesh in document['meshes'] if mesh['id'] == nodes[0]['mesh'])
    assert mesh['part'] == LAYERS['hair'] and {pin['mesh'] for pin in nodes} == {mesh['id']}
    turned = skeleton.bone_rotated(document, record(), bone.head, 0, 30)
    m = skeleton.about((120, 145), 30)
    shown = rig.handles(document, turned, 0)
    for pin in nodes:
        assert shown[pin['id']][:2] == pytest.approx(skeleton.moved(m, pin['position']), abs=1e-3)
    top = nodes[0]['id']
    to = shown[top][0] + 7, shown[top][1] - 4
    dragged = rig.dragged(document, turned, chain, 0, pin=top, to=to)
    assert rig.handles(document, dragged, 0)[top][:2] == pytest.approx(to, abs=1e-2)            # it stays in the hand
    # What lies under the pointer, and where that is in the picture at rest.
    place = skeleton.moved(m, (161, 50))
    assert rig.layer_at(document, turned, 0, place) == LAYERS['hair'] != rig.layer_at(document, record(), 0, place)
    assert rig.resting_place(document, turned, 0, LAYERS['hair'], place) == pytest.approx((161, 50), abs=1e-6)
    assert rig.layer_at(document, turned, 0, (5, 5)) is None


def test_the_halves_of_a_cut_clip_play_on():
    from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
    from twobyteasr.puppet.clip_binding import binding
    from twobyteasr.timeline.studio_clip_edit import _split
    document, bone = character()
    document['animations'] = [{'id': 'nod', 'name': '点头', 'duration_ms': 1000, 'tracks': {
        f'bone:{bone.head}.rotation': [[0, 0, 'linear'], [500, 10, 'linear'], [1000, 0, 'linear']]}}]
    data = parameters.with_animation(record(), 'nod', start_ms=300)
    data['speech'] = {'speaker': '', 'cues': 'x', 'settings': {}, 'span': [0, 4000], 'channels': ['param:mouth_open']}
    project = SubtitleProject(media=StudioMedia(''), media_pool=[MediaAsset('a', 'x.png')])
    clip = VideoClip(id='one', asset_id='a', source_in_ms=0, source_out_ms=5000, timeline_in_ms=1000, timeline_out_ms=6000,
                     effects={'puppet': data})
    track = VideoTrack(id='above', name='above', clips=[clip])
    project.video_tracks.append(track)
    whole = [pose.pose_at(document, binding(clip.effects), ms) for ms in (2600, 2900)]
    right = _split(project, track, clip, 3000)
    assert (right.source_in_ms, clip.source_out_ms) == (2000, 2000)
    assert right.effects['puppet'] == clip.effects['puppet'] == data and right.effects['puppet'] is not data
    assert [pose.pose_at(document, binding(right.effects), ms) for ms in (2600, 2900)] == whole


# ---------------------------------------------------------------- the real engine

@pytest.fixture(scope='module')
def filed(pack):  # noqa: F811
    for png in made().textures.values():
        store.put_texture(png)
    return pack


def drawn(document, data, ms):
    """The frame the export painter draws, at the still's size: (H, W, 4) BGRA."""
    pad = still.sheet(document)
    source = np.zeros((pad.shown[1], pad.shown[0], 4), np.uint8)
    out = picture.puppet_picture(source, {'puppet': dict(data, doc=store.put_document(document))}, ms, purpose='export')
    assert out is not source, picture.lane_state('export')
    return out


def centre(frame, colour):
    """Where the pixels of a colour lie on the canvas, (x, y) on average, and how many there are."""
    blue, green, red = colour[2], colour[1], colour[0]
    ys, xs = np.nonzero((np.abs(frame[..., :3].astype(int) - (blue, green, red)).max(axis=2) < 12) & (frame[..., 3] > 200))
    return xs.mean() - WIDTH / 4, ys.mean() - HEIGHT / 4, len(xs)


def test_the_engine_turns_the_head_and_the_hair_sways(filed):
    document, bone = turning()
    document, chain = haired(document)
    document = documents.validate(document)
    data = record()
    for ms, degrees in ((0, 0), (300, 0), (500, 30), (1500, 30)):
        data = skeleton.bone_rotated(document, data, bone.head, ms, degrees)
    rest, turning_, later = (drawn(document, data, ms) for ms in (100, 500, 8000))
    m = skeleton.about((120, 145), 30)
    feet = HEIGHT//4 + 200
    assert np.array_equal(rest[feet:], later[feet:])                                # only what hangs on the head moves
    assert centre(rest, MOUTH)[:2] == pytest.approx((109.5, 114.5), abs=.6)
    assert centre(later, MOUTH)[:2] == pytest.approx(skeleton.moved(m, (110, 115)), abs=1)
    # The lock lags behind the turn and comes to rest with it; switched off it is simply turned.
    stiff = rig.switched(document, chain, True)
    lag = np.abs(turning_.astype(int) - drawn(stiff, data, 500)).sum(axis=2) > 60
    assert lag.sum() > 150, lag.sum()
    assert centre(drawn(stiff, data, 500), HAIR)[:2] == pytest.approx(
        centre(drawn(stiff, data, 8000), HAIR)[:2], abs=.05)
    tips = [centre(frame[feet - 24:feet - 16], HAIR)[0] for frame in (turning_, drawn(stiff, data, 500), later)]
    assert tips[0] - tips[1] > 5 and abs(tips[2] - tips[1]) < 3, tips
    # Asked for again, and out of order, it is the same picture; and so it is once the sway is baked into keys.
    assert np.array_equal(drawn(document, data, 500), turning_)
    with ThreadPoolExecutor(1) as worker:
        swung = worker.submit(picture.simulate, {'puppet': dict(data, doc=store.put_document(document))}, 20).result(60)
    baked = physics.bake(document, data, swung, 0, 20)
    assert physics.active_chains(document, baked) == [] != physics.active_chains(document, data)
    off = np.abs(drawn(document, baked, 500).astype(int) - turning_).max(axis=2)
    assert (off > 8).sum() <= 4, (off > 8).sum()


def test_a_clip_without_a_key_moves_by_its_parameters_and_animation(filed):
    document, bone = turning()
    document = parameters.with_auto(document, 'head_x', {'kind': 'sway', 'period_s': 2, 'amount': 1, 'seed': 3})
    document['animations'] = [{'id': 'wave', 'name': '挥手', 'duration_ms': 1000, 'tracks': {
        f'bone:{bone.upper}.rotation': [[0, 0, 'linear'], [500, 60, 'linear'], [1000, 0, 'linear']]}}]
    document = documents.validate(document)
    frames = [drawn(document, record(), ms) for ms in (0, 600, 1300)]
    assert all(not np.array_equal(a, b) for a, b in zip(frames, frames[1:]))
    waving = parameters.with_animation(record(), 'wave')
    assert centre(drawn(document, waving, 500), ARM)[1] - centre(drawn(document, record(), 500), ARM)[1] > 15
    swaying = {'puppet': dict(record(), doc=store.put_document(haired(document)[0]))}
    with ThreadPoolExecutor(1) as worker:
        simulated = worker.submit(picture.simulate, swaying, 30).result(60)
    assert simulated and all(len(values) == 62 for values in simulated.values())


def test_the_still_of_a_layered_puppet_is_the_engines_picture_at_rest(filed, tmp_path):
    document, _bone = turning()
    document['parts'][0]['opacity'] = .5
    document['parts'][1]['visible'] = False
    path = still.write_still(document, tmp_path)
    stamp = path.stat().st_mtime_ns
    assert still.write_still(json.loads(json.dumps(document)), tmp_path) == path and path.stat().st_mtime_ns == stamp
    with Image.open(path) as image:
        shown = np.asarray(image.convert('RGBA')).astype(int)
    engine = drawn(document, record(), 0)[..., [2, 1, 0, 3]].astype(int)
    assert shown.shape == engine.shape
    off = np.abs(shown - engine).max(axis=2)
    assert (off > 3).mean() < .002, (off > 3).mean()
    assert np.count_nonzero(shown[..., 3]) > 10_000
    document['parts'][1]['visible'] = True
    assert still.write_still(document, tmp_path) != path
