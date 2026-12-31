"""「AI 拆层…」 (puppet/ai_layers.py, puppet/ai_pose.py, studio/puppet_decompose.py): one picture becomes layers with bones.

The models are stand-ins: what SAM 2.1 would take a piece for is known from how the figure is drawn, DWPose's answer is
made of hand-written SimCC rows, LaMa's is one colour. The figure is a mannequin of plain shapes. Nothing is downloaded,
no model runs and the library is the test's own.
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PIL import Image, ImageDraw
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from tests.puppet_fakes import installed, quiet_hooks  # noqa: F401
from tests.studio_layers import planted, opened
from tests.test_puppet_entry import _clip_menu, _notices, _wait
from tests.test_puppet_make import Still, engine, picture_of, saved, staged  # noqa: F401
from tests.test_puppet_timeline_edit import library  # noqa: F401
from tests.layer_parity import write_movie
from twobyteasr.media import sam2_engine
from twobyteasr.projects.studio_project_controller import save_project
from twobyteasr.puppet import ai_layers, ai_pose, auto_rig, layers, store
from twobyteasr.puppet.document import validate
from twobyteasr.recognition import lama_inpaint
from twobyteasr.studio import puppet_decompose

ROOT = Path(__file__).resolve().parents[1]
SIZE = 300, 600
SPLIT = 'AI 拆层…'
SKIN, HAIR, SHIRT, TROUSERS = (246, 214, 190), (90, 60, 130), (60, 130, 200), (60, 60, 80)
SHAPES = {      # from back to front, as they cover each other in the picture
    'body': lambda draw, fill: draw.rounded_rectangle((105, 215, 195, 390), 18, fill=fill),
    'leg_l': lambda draw, fill: draw.rounded_rectangle((108, 370, 146, 585), 14, fill=fill),
    'leg_r': lambda draw, fill: draw.rounded_rectangle((154, 370, 192, 585), 14, fill=fill),
    'arm_l': lambda draw, fill: draw.line((112, 235, 50, 310, 40, 400), fill=fill, width=26, joint='curve'),
    'arm_r': lambda draw, fill: draw.line((188, 235, 250, 310, 260, 400), fill=fill, width=26, joint='curve'),
    'face': lambda draw, fill: draw.ellipse((98, 70, 202, 218), fill=fill),
    'hair_front': lambda draw, fill: draw.pieslice((85, 40, 215, 200), 180, 360, fill=fill)}
COLOURS = dict(body=SHIRT, leg_l=TROUSERS, leg_r=TROUSERS, arm_l=SKIN, arm_r=SKIN, face=SKIN, hair_front=HAIR)
JOINTS = {'head_top': [150, 42, 1], 'chin': [150, 216, 1], 'neck': [150, 225, 1], 'hip': [150, 380, 1],
          'hip_l': [127, 385, 1], 'hip_r': [173, 385, 1], 'knee_l': [127, 480, 1], 'knee_r': [173, 480, 1],
          'ankle_l': [127, 575, 1], 'ankle_r': [173, 575, 1], 'shoulder_l': [112, 235, 1], 'shoulder_r': [188, 235, 1],
          'elbow_l': [50, 310, 1], 'elbow_r': [250, 310, 1], 'wrist_l': [40, 400, 1], 'wrist_r': [260, 400, 1]}


def figure():
    """(the picture, {tag: what is seen of that piece})."""
    image, place = Image.new('RGBA', SIZE), np.zeros(SIZE[::-1], np.uint8)
    for number, (tag, shape) in enumerate(SHAPES.items(), 1):
        shape(ImageDraw.Draw(image), (*COLOURS[tag], 255))
        part = Image.new('L', SIZE)
        shape(ImageDraw.Draw(part), 255)
        place[np.asarray(part) > 0] = number
    return np.asarray(image).copy(), {tag: (place == number).astype(np.uint8)*255 for number, tag in enumerate(SHAPES, 1)}


@pytest.fixture
def sam(monkeypatch):
    """SAM 2.1's stand-in: the piece a point lies in, or the one that fills the frame best. Lists what it was asked."""
    seen, asked = figure()[1], []

    def answer(_rgb, _size, piece, _stopped):
        asked.append(piece)
        points = [point for point in piece.get('points') or () if point[2]]
        if points:
            return next((mask for mask in seen.values() if mask[int(points[-1][1]), int(points[-1][0])]), seen['body']*0)
        left, top, right, bottom = (int(value) for value in piece['box'])
        inside = {tag: np.count_nonzero(mask[top:bottom, left:right]) for tag, mask in seen.items()}
        return seen[max(inside, key=inside.get)]
    monkeypatch.setattr(sam2_engine, 'status', lambda *_args, **_kwargs: 'ready')
    monkeypatch.setattr(ai_layers, '_asked', answer)
    return asked


@pytest.fixture(autouse=True)
def no_models(monkeypatch):
    monkeypatch.setattr(lama_inpaint, 'status', lambda *_args, **_kwargs: 'no-model')
    monkeypatch.setattr(ai_pose, 'status', lambda: 'missing')


def wanted(*tags):
    return [dict(name=tag, tag=tag, points=[[0, 0, 1]]) for tag in tags]


# ---------------------------------------------------------------- the layers

def test_the_pieces_come_apart_and_together_they_are_the_picture():
    rgba, seen = figure()
    tags = ['body', 'arm_l', 'arm_r', 'face', 'hair_front']
    told = []
    made = ai_layers.decompose(rgba, wanted(*tags), masks=[seen[tag] for tag in tags], progress=lambda share, _words: told.append(share))
    assert [layer.tag for layer in made if layer.tag in tags] == tags and made.filled_by == 'opencv'
    assert len(made) == len(tags)+1, 'the legs nobody asked for are a layer of their own'
    assert told == sorted(told) and told[-1] == 1
    imported = layers.document_from(made, '人偶', SIZE)
    stage = imported.document['stage']
    flat = layers.flattened(imported.document, imported.textures, (stage['width'], stage['height']))
    flat = flat[-stage['y']:SIZE[1]-stage['y'], -stage['x']:SIZE[0]-stage['x']].astype(int)
    assert np.abs(flat[..., 3]-rgba[..., 3].astype(int)).max() <= 40
    opaque = rgba[..., 3] == 255
    assert np.abs(flat[..., :3]-rgba[..., :3].astype(int))[opaque].mean() < .5
    face = next(layer for layer in made if layer.tag == 'face')
    assert face.rgba[112-face.y, 150-face.x, 3] == 255, 'the face goes on under the hair'
    assert np.abs(face.rgba[112-face.y, 150-face.x, :3].astype(int)-SKIN).max() < 30
    rigged = validate(auto_rig.rigged(imported.document, layers.alphas(imported.document, imported.textures)))
    assert {'root', 'spine', 'head'} <= {bone['id'] for bone in rigged['bones']}


def test_without_the_model_the_error_says_how_to_get_it(monkeypatch):
    monkeypatch.setattr(sam2_engine, 'shared', lambda: None)
    monkeypatch.setattr(sam2_engine, 'status', lambda *_args, **_kwargs: 'no-model')
    with pytest.raises(ai_layers.ModelMissing, match='SAM 2.1') as caught:
        ai_layers.decompose(figure()[0], wanted('face'))
    assert caught.value.state == 'no-model'


def _fake_lama(monkeypatch):
    """LaMa as installed, painting everything it is given in light and dark green stripes a row each; lists the models it
    was run with."""
    models = []

    def erase(orders, *, cancel, progress, model=None):
        models.append(Path(model).name)
        for picture, hole, output in orders:
            assert Image.open(picture).size == Image.open(hole).size
            width, height = Image.open(picture).size
            stripes = np.full((height, width, 3), (20, 120, 20), np.uint8)
            stripes[::2] = (20, 160, 20)
            Image.fromarray(stripes).save(output)
        return [output for _picture, _hole, output in orders]
    monkeypatch.setattr(lama_inpaint, 'status', lambda *_args, **_kwargs: 'ready')
    monkeypatch.setattr(lama_inpaint, 'erase_frames', erase)
    return models


def test_lama_remakes_only_the_seam_next_to_what_is_seen(monkeypatch):
    models = _fake_lama(monkeypatch)
    rgba, seen = figure()
    made = ai_layers.decompose(rgba, wanted('face', 'hair_front'), masks=[seen['face'], seen['hair_front']])
    face = next(layer for layer in made if layer.tag == 'face')
    top = int(np.flatnonzero(seen['face'][:, 150] & ~seen['hair_front'][:, 150]).min())    # where the face is seen from
    assert made.filled_by == 'manga' and set(models) == {'lama-manga.onnx'}, 'the anime model first'
    seam = face.rgba[top-3-face.y:top-face.y, 150-face.x, :3].astype(int)
    assert np.abs(np.diff(seam[:, 1])).min() > 25, 'the seam has LaMa\'s grain'
    assert np.abs(seam.mean(axis=0)-SKIN).max() < 25, 'on the face\'s own colour, not LaMa\'s'
    assert tuple(face.rgba[top-9-face.y, 150-face.x, :3]) == SKIN, 'farther in, the face\'s own skin, flat'
    assert tuple(face.rgba[180-face.y, 150-face.x, :3]) == SKIN, 'what is seen stays the picture'
    flat = ai_layers.decompose(rgba, wanted('face', 'hair_front'), masks=[seen['face'], seen['hair_front']], seams=False)
    assert flat.filled_by == 'opencv' and len(models) == 1, 'without seams LaMa is not run'


RED, DARK = (230, 40, 60), (40, 30, 50)
FACE = {        # back to front
    'hair_back': lambda draw, fill: draw.ellipse((40, 30, 260, 250), fill=fill),
    'face': lambda draw, fill: draw.ellipse((60, 60, 240, 260), fill=fill),
    'eye_l': lambda draw, fill: draw.ellipse((95, 140, 135, 190), fill=fill),
    'eye_r': lambda draw, fill: draw.ellipse((165, 140, 205, 190), fill=fill),
    'lash_l': lambda draw, fill: draw.rectangle((78, 132, 150, 150), fill=fill),
    'hair_side': lambda draw, fill: draw.rectangle((186, 120, 230, 260), fill=fill),
    'hair_front': lambda draw, fill: draw.pieslice((50, 20, 250, 220), 180, 360, fill=fill)}
FACE_COLOURS = dict(hair_back=HAIR, face=SKIN, eye_l=RED, eye_r=RED, lash_l=DARK, hair_side=HAIR, hair_front=HAIR)


def face_picture():
    image, place = Image.new('RGBA', (300, 300)), np.zeros((300, 300), np.uint8)
    for number, (tag, shape) in enumerate(FACE.items(), 1):
        shape(ImageDraw.Draw(image), (*FACE_COLOURS[tag], 255))
        part = Image.new('L', (300, 300))
        shape(ImageDraw.Draw(part), 255)
        place[np.asarray(part) > 0] = number
    whole = {}
    for tag, shape in FACE.items():
        part = Image.new('L', (300, 300))
        shape(ImageDraw.Draw(part), 255)
        whole[tag] = np.asarray(part) > 0
    return np.asarray(image).copy(), {tag: (place == number).astype(np.uint8)*255 for number, tag in enumerate(FACE, 1)}, whole


def at(layer, x, y):
    inside = 0 <= y-layer.y < layer.rgba.shape[0] and 0 <= x-layer.x < layer.rgba.shape[1]
    return tuple(layer.rgba[y-layer.y, x-layer.x]) if inside else (0, 0, 0, 0)


def test_a_piece_that_is_one_thing_is_painted_whole_in_its_own_colours():
    rgba, seen, whole = face_picture()
    tags = list(FACE)
    made = {layer.tag: layer for layer in ai_layers.decompose(rgba, wanted(*tags), masks=[seen[tag] for tag in tags])}
    assert made['face'].tag == 'face'
    for x, y in ((115, 165), (185, 165), (150, 75)):
        assert at(made['face'], x, y) == (*SKIN, 255), 'the face goes on under the eyes and the fringe, in its skin'
    assert at(made['hair_back'], 150, 200) == (*HAIR, 255), 'the back hair fills the back of the head'
    assert at(made['eye_l'], 115, 145)[3] == 255 and at(made['eye_l'], 115, 145)[:3] == RED, 'the eye under its lashes'
    eye = made['eye_l']
    rows, columns = np.nonzero(eye.rgba[..., 3] > 0)
    grown = np.zeros((300, 300), bool)
    grown[140-5:190+6, 95-5:135+6] = True
    assert not np.any(~grown[rows+eye.y, columns+eye.x]), 'and no farther than its own shape'


PINK = (240, 190, 200)
EARS = {        # back to front
    'ear_l': lambda draw, fill: draw.rounded_rectangle((95, 20, 125, 140), 12, fill=fill),
    'ear_r': lambda draw, fill: draw.rounded_rectangle((175, 20, 205, 140), 12, fill=fill),
    'face': lambda draw, fill: draw.ellipse((90, 120, 210, 260), fill=fill),
    'hair_front': lambda draw, fill: draw.rectangle((185, 10, 230, 150), fill=fill)}


def test_an_ear_mostly_hidden_takes_its_twins_mirrored_shape():
    image, place = Image.new('RGBA', (300, 300)), np.zeros((300, 300), np.uint8)
    for number, (tag, shape) in enumerate(EARS.items(), 1):
        shape(ImageDraw.Draw(image), (*dict(ear_l=PINK, ear_r=PINK, face=SKIN, hair_front=HAIR)[tag], 255))
        part = Image.new('L', (300, 300))
        shape(ImageDraw.Draw(part), 255)
        place[np.asarray(part) > 0] = number
    seen = [(place == number).astype(np.uint8)*255 for number in range(1, len(EARS)+1)]
    made = {layer.tag: layer for layer in ai_layers.decompose(np.asarray(image).copy(), wanted(*EARS), masks=seen)}
    far = [(x, y) for x in range(196, 204) for y in range(40, 110, 7)]     # beyond what is seen of it and its reach
    assert all(at(made['ear_r'], x, y) == (*PINK, 255) for x, y in far)
    assert at(made['ear_l'], 110, 60) == (*PINK, 255) and at(made['ear_l'], 140, 60)[3] == 0


def test_a_long_piece_goes_on_along_its_length_under_what_covers_it():
    """The sample bunny's ears are white inside a pink rim; painted in their commonest colour, the roots under her hair
    came out all white. The colours go on along the ear instead, as far as half its seen length."""
    from twobyteasr.puppet import ai_fill
    white = (250, 250, 250)
    rgb = np.zeros((240, 80, 3), np.uint8)
    rgb[:, 20:60], rgb[:, 28:52] = PINK, white
    rgb[150:] = (0, 255, 0)                 # what the artist drew under the hair is not known to the painter
    own = np.zeros((240, 80), bool)
    own[10:150, 20:60] = True
    under = np.zeros_like(own)
    under[150:240, 20:60] = True
    out = ai_fill.flat_paint(rgb, own, under, 'ear_l').astype(int)
    assert np.abs(out[185, 40]-white).max() <= 6 and np.abs(out[185, 23]-PINK).max() <= 6, 'white inside, pink round it'
    assert np.abs(out[235, 23]-white).max() <= 6, 'past half its length, its commonest colour'


def test_the_lama_worker_erases_what_a_mask_covers_and_nothing_else():
    worker = _script('lama_inpaint_worker')

    class Session:
        def get_inputs(self):
            return [SimpleNamespace(name='image'), SimpleNamespace(name='mask')]

        def run(self, _outputs, given):
            assert given['image'].shape == (1, 3, 512, 512) and given['mask'].shape == (1, 1, 512, 512)
            return [np.where(given['mask'] > 0, np.float32(200), given['image']*255)]
    hole = np.zeros((300, 200), np.uint8)
    hole[100:150, 60:120] = 255
    out, count = worker.erase_mask(Session(), Image.new('RGB', (200, 300), (50, 50, 50)), Image.fromarray(hole), 512)
    out = np.asarray(out)[..., 0].astype(int)
    assert count == 1 and np.all(out[hole == 0] == 50) and np.abs(out[105:145, 65:115]-200).max() <= 2


# ---------------------------------------------------------------- the joints

def _script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'scripts'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_simcc_rows_are_read_back_as_places_of_the_picture():
    """One peak per joint: 2 steps of a row are one pixel of the 288 x 384 window that shows the person's box."""
    worker = _script('puppet_pose_worker')
    seen = worker.window([100, 50, 400, 650])
    left, top, wide, high = seen
    assert left < 100 and top < 50 and left+wide > 400 and top+high > 650 and wide/high == pytest.approx(288/384)
    places = [(150., 80.), (399., 649.), (250., 350.)]
    across, down = np.zeros((1, 3, 576), np.float32), np.zeros((1, 3, 768), np.float32)
    for index, (x, y) in enumerate(places):
        across[0, index, round((x-left)/wide*576)] = .9
        down[0, index, round((y-top)/high*768)] = .7
    points = np.asarray(worker.decoded(across, down, seen), float)
    assert np.abs(points[:, :2]-places).max() <= wide/576+.01
    assert points[:, 2] == pytest.approx([.7]*3)
    assert worker.prepared(Image.new('RGB', (500, 700), (124, 116, 104)), seen).shape == (1, 3, 384, 288)


def test_the_133_points_get_the_names_of_the_side_they_are_seen_on():
    points = [[0., 0., 0.]]*133
    for index, place in {0: (150, 130), 5: (190, 235), 6: (110, 235), 7: (250, 310), 8: (50, 310), 9: (260, 400), 10: (40, 400),
                         11: (173, 385), 12: (127, 385), 13: (173, 480), 14: (127, 480), 15: (173, 575), 16: (127, 575)}.items():
        points[index] = [*map(float, place), .9]
    found = ai_pose.named(points)
    assert found['wrist_l'][:2] == [40, 400] and found['wrist_r'][:2] == [260, 400]
    assert found['ankle_l'][0] < found['ankle_r'][0] and found['neck'][0] == pytest.approx(150)


def test_a_picture_in_one_piece_gets_bones_that_bend_it():
    rgba, _seen = figure()
    one = layers.document_from([layers.Layer('人偶', rgba, 0, 0)], '人偶', SIZE)
    made = ai_pose.pose_bones(one.document, JOINTS, layers.alphas(one.document, one.textures))
    bones = {bone['id']: bone for bone in made['bones']}
    assert {'root', 'hip', 'spine', 'neck', 'head', 'arm_l', 'forearm_l', 'arm_r', 'forearm_r', 'leg_l', 'shin_l', 'leg_r',
            'shin_r'} <= set(bones)
    assert bones['forearm_l']['parent'] == 'arm_l' and bones['arm_l']['parent'] == 'spine'
    mesh, = made['meshes']
    names, data, held, at = mesh['weights']['bones'], mesh['weights']['data'], [], 0
    while at < len(data):
        pairs = data[at+1:at+1+2*data[at]]
        held.append({names[int(bone)]: weight for bone, weight in zip(pairs[::2], pairs[1::2])})
        at += 1+2*data[at]
    points = np.reshape(mesh['vertices'], (-1, 2))
    assert len(held) == len(points)
    near = held[int(np.argmin(np.hypot(*(points-(42, 390)).T)))]
    assert max(near, key=near.get) == 'forearm_l'
    assert {'breath', 'head_x', 'head_y', 'head_tilt', 'body_x'} == {item['id'] for item in made['parameters']}


def test_an_opaque_picture_is_cut_out_with_a_box_round_the_figure_and_never_as_its_ground(monkeypatch):
    """The user's full-body 兔白 on a light grey ground: a box round the whole picture had SAM 2.1 answer with the
    ground, and 「抠出主体并拆层」 made a puppet of the background."""
    pixels = np.full((200, 120, 4), [242, 241, 242, 255], np.uint8)
    pixels[30:180, 40:80] = [90, 60, 140, 255]
    figure = np.zeros((200, 120), np.uint8)
    figure[30:180, 40:80] = 255
    asked, answer = [], {'mask': figure}
    monkeypatch.setattr(ai_layers, 'piece_mask', lambda rgba, piece, **_named: (asked.append(piece), answer['mask'])[1])
    cut = ai_layers.foreground(pixels, {})
    left, top, right, bottom = asked[-1]['box']
    assert (left, top, right, bottom) == (36, 26, 84, 184)          # what is not the ground, 2% of 200 round it
    assert np.array_equal(cut[..., 3], figure) and np.array_equal(cut[..., :3], pixels[..., :3])
    answer['mask'] = 255-figure
    with pytest.raises(ai_layers.CannotDecompose):
        ai_layers.foreground(pixels, {})
    body = next(piece for piece in ai_layers.proposals(pixels) if piece['tag'] == 'body')
    assert body['box'] == [36, 26, 84, 184], 'the body the window proposes is boxed round the figure too, not the ground'
    busy = np.random.default_rng(1).integers(0, 256, (200, 120, 4), dtype=np.uint8)
    busy[..., 3] = 255
    joints = {'neck': [60, 50, .9], 'hip': [60, 110, .8], 'knee_l': [50, 140, .8], 'knee_r': [70, 140, .8],
              'head': [60, 35, .9], 'wrist_l': [5, 195, .1]}
    answer['mask'] = figure
    ai_layers.foreground(busy, joints)
    assert [round(value, 1) for value in asked[-1]['box']] == [40.4, 19.0, 79.6, 146.0]   # the sure joints, not the unsure wrist
    ai_layers.foreground(busy, {})
    assert asked[-1]['box'] == [3.0, 2.0, 117.0, 198.0]


def test_dwpose_is_used_where_it_is_sure_and_a_chibi_it_cannot_read_gets_the_outline(monkeypatch):
    """A chibi gives DWPose nothing it knows (the sample bunny: no point above .25): its head and hip would land anywhere."""
    from twobyteasr.studio import puppet_decompose
    rgba, _seen = figure()
    guess = ai_pose.template_joints(rgba)
    lost = {name: [x+40, y-90, .1] for name, (x, y, _sure) in JOINTS.items()}
    assert ai_pose.trusted(lost, guess) == (guess, False)
    seen = {name: [x, y, .9] for name, (x, y, _sure) in JOINTS.items()}
    seen['hip'], seen['elbow_l'] = [10., 10., .1], [12., 12., .1]
    seen.pop('wrist_l')
    joints, saw = ai_pose.trusted(seen, guess)
    assert saw and joints['neck'] == seen['neck'] and joints['shoulder_l'] == seen['shoulder_l']
    assert joints['hip'] == guess['hip'], 'an unsure place bones are put on comes from the outline'
    assert joints['elbow_l'] == guess['elbow_l'] and joints['wrist_l'] == guess['wrist_l']
    monkeypatch.setattr(ai_pose, 'installed', lambda: True)
    monkeypatch.setattr(ai_pose, 'joints', lambda picture, stopped=None: lost)
    joints, note = puppet_decompose.found_joints(rgba)
    assert joints == guess and '认不出这个角色的关节' in note
    monkeypatch.setattr(ai_pose, 'joints', lambda picture, stopped=None: {name: [x, y, .9] for name, (x, y, _s) in JOINTS.items()})
    joints, note = puppet_decompose.found_joints(rgba)
    assert note == '' and joints['knee_l'][:2] == JOINTS['knee_l'][:2]


def test_the_outline_stands_in_for_the_model():
    """No download: head, trunk and limbs are found roughly by the silhouette, and the default pieces by them."""
    rgba, _seen = figure()
    joints = ai_pose.template_joints(rgba)
    for name in ('head_top', 'chin', 'neck', 'hip_l', 'ankle_r'):
        assert np.hypot(joints[name][0]-JOINTS[name][0], joints[name][1]-JOINTS[name][1]) < 60, name
    assert {'head', 'spine', 'leg_l', 'leg_r'} <= {bone['id'] for bone in ai_pose.bones_of(joints, SIZE)}
    pieces = ai_layers.proposals(rgba, joints)
    assert {'face', 'hair_front', 'body'} <= {piece['tag'] for piece in pieces} and all(piece['auto'] for piece in pieces)


def test_limbs_hands_and_feet_are_asked_for_in_boxes_round_their_joints(monkeypatch):
    """The user's full-body 兔白 in a long coat: a point on a sleeve had SAM 2.1 answer with the whole coat (97% of her),
    two on a trouser leg with both legs, one on the mouth with her face from the nose down; a box round wrist and
    knuckles, with the hand the coat's cuff strap."""
    rgba, _seen = figure()
    joints = {name: [x, y, .9] for name, (x, y, _sure) in JOINTS.items()}
    joints.update(hand_l=[36, 425, .9], hand_r=[264, 425, .9], toe_l=[120, 592, .9], toe_r=[180, 592, .9],
                  eye_l=[135, 120, .9], eye_r=[165, 120, .9], mouth=[150, 175, .9])
    pieces = {piece['tag']: piece for piece in ai_layers.proposals(rgba, joints)}
    assert {'arm_l', 'arm_r', 'leg_l', 'leg_r', 'hand_l', 'hand_r', 'foot_l', 'foot_r', 'eye_l', 'mouth'} <= set(pieces)
    left, top, right, bottom = pieces['leg_l']['box']
    assert left < 127 < right < 173 and top < 385 and bottom > 575, 'round its hip, knee and ankle, short of the other leg'
    assert [point[:2] for point in pieces['leg_l']['points'] if not point[2]] == \
        [point[:2] for point in pieces['leg_r']['points'] if point[2]], 'told the other leg is not it'
    left, top, right, bottom = pieces['arm_l']['box']
    assert left < 40 and right > 112 and top < 235 and bottom > 400
    for tag, (x, y) in (('hand_l', (36, 425)), ('foot_r', (180, 592)), ('mouth', (150, 175))):
        left, top, right, bottom = pieces[tag]['box']
        assert left < x < right and top < y < bottom and right-left < 80, tag
    assert pieces['mouth']['box'][3]-pieces['mouth']['box'][1] < 30, 'the mouth, not the chin'
    assert pieces['hand_l']['box'][1] > 400, 'not back over the wrist, where a sleeve\'s cuff is'

    # What the model gives far outside a guessed box is another piece; a box the user drew is kept as the model answers.
    from twobyteasr.media import sam2_engine
    everything = np.full((600, 300), 255, np.uint8)

    class Engine:
        def segment(self, rgb, points=(), box=None, *, candidates=False):
            return everything
    monkeypatch.setattr(sam2_engine, 'shared', lambda: Engine())
    monkeypatch.setattr(sam2_engine, 'lease', lambda **_named: contextlib.nullcontext())
    mouth = ai_layers._asked(rgba[..., :3], (600, 300), pieces['mouth'], lambda: False) > 127
    rows, columns = np.nonzero(mouth)
    left, top, right, bottom = pieces['mouth']['box']
    assert rows.min() >= top-.25*(bottom-top)-1 and rows.max() <= bottom+.25*(bottom-top)+1
    assert columns.min() >= left-.25*(right-left)-1 and columns.max() <= right+.25*(right-left)+1
    drawn = dict(pieces['mouth'], auto=False)
    assert ai_layers._asked(rgba[..., :3], (600, 300), drawn, lambda: False).all()


# ---------------------------------------------------------------- the window

def content(project):
    """The clips and the media, without what the page notes for itself."""
    found = json.loads(saved(project))
    return found['video_tracks'], found['media_pool']


@pytest.fixture
def page(tmp_path, monkeypatch, engine, sam):     # noqa: F811
    Image.fromarray(figure()[0]).save(tmp_path/'figure.png')
    path = save_project(staged(write_movie(tmp_path/'film.mkv', frames=50), tmp_path/'figure.png',
                               transform=dict(position_x=.4, scale_x=.8, scale_y=.8)), tmp_path/'ai.2byteproj')
    with installed(lambda _purpose: Still()), opened(path, monkeypatch) as opened_page:
        yield opened_page


def window(page, monkeypatch):
    """Open it from the picture's menu and wait until it has looked at the picture."""
    track = next(track for track in page.project.video_tracks if track.id == 'V2')
    action, = [action for action in _clip_menu(page, monkeypatch, track, track.clips[0]) if action.text() == SPLIT]
    action.trigger()
    dialog = getattr(page, puppet_decompose.OPEN)
    _wait(lambda: dialog.rgba is not None and all(piece.get('overlay') is not None for piece in dialog.pieces))
    return dialog


def spot(dialog, x, y):
    area = dialog.canvas.area()
    share = area.width()/dialog.canvas.size_of[0]
    return QPoint(round(area.x()+x*share), round(area.y()+y*share))


def test_a_picture_is_split_in_the_window_in_one_undo_step(page, monkeypatch, sam):
    notices, before = _notices(monkeypatch), content(page.project)
    dialog = window(page, monkeypatch)
    assert {'face', 'hair_front', 'body'} <= {piece['tag'] for piece in dialog.pieces}
    assert page.undo_stack.count() == 0 and content(page.project) == before
    for piece in [piece for piece in dialog.pieces if piece['tag'] not in ('face', 'hair_front', 'body')]:
        dialog.choose(dialog.pieces.index(piece))
        dialog.remove.click()
    dialog.add_piece('左手臂', 'arm_l')
    QTest.mouseClick(dialog.canvas, Qt.MouseButton.LeftButton, pos=spot(dialog, 45, 350))
    piece = dialog.pieces[-1]
    _wait(lambda: piece.get('overlay') is not None)
    (x, y, inside), = piece['points']
    assert abs(x-45) < 3 and abs(y-350) < 3 and inside == 1 and sam[-1]['points'] == piece['points']
    asked = len(sam)
    dialog.go.click()
    assert dialog.busy is not None and not dialog.go.isEnabled()
    _wait(lambda: page.undo_stack.count() == 1)
    assert len(sam) == asked, 'what was shown is what is cut out'
    assert getattr(page, puppet_decompose.OPEN) is None and notices == []
    clip = picture_of(page.project)
    made = store.get_document(clip.effects['puppet']['doc'])
    assert {'body', 'arm_l', 'face', 'hair_front'} <= {tag for part in made['parts'] for tag in part['tags']}
    assert made['bones'] and made['parameters'] and page.undo_stack.undoText() == 'AI 拆层'
    page.undo_stack.undo()
    assert content(page.project) == before


def test_a_picture_kept_whole_gets_bones_and_is_split_afterwards(page, monkeypatch):
    _notices(monkeypatch)                           # a guessed piece that is not there is only mentioned
    dialog = window(page, monkeypatch)
    dialog.whole.click()
    _wait(lambda: page.undo_stack.count() == 1)
    first = picture_of(page.project).effects['puppet']
    document = store.get_document(first['doc'])
    assert len(document['parts']) == 1 and document['meshes'][0]['weights'] and page.undo_stack.undoText() == '自动绑骨'
    still = picture_of(page.project).asset_id
    dialog = window(page, monkeypatch)              # the menu of the puppet it is now
    dialog.go.click()
    _wait(lambda: page.undo_stack.count() == 2)
    clip = picture_of(page.project)
    assert clip.effects['puppet']['id'] == first['id'] and clip.asset_id == still
    assert len(store.get_document(clip.effects['puppet']['doc'])['parts']) > 2
    page.undo_stack.undo()
    assert picture_of(page.project).effects['puppet'] == first


def test_pins_stay_with_bones_and_the_window_says_that_they_go_with_layers(page, monkeypatch):
    from twobyteasr.puppet import rig
    from twobyteasr.studio.puppet_commands import set_puppet_command
    dialog = window(page, monkeypatch)
    dialog.whole.click()
    _wait(lambda: page.undo_stack.count() == 1)
    record = picture_of(page.project).effects['puppet']
    document, _pin = rig.add_pin(store.get_document(record['doc']), 'position', (150, 300), name='肚子')
    record = {**record, 'doc': store.put_document(document), 'keys': {'pin:x.x': [[0, 1, 'linear']], 'root.y': [[0, 5, 'linear']]}}
    page.undo_stack.push(set_puppet_command(page.project, 'V2', picture_of(page.project).id, record, '图钉'))
    dialog = window(page, monkeypatch)
    assert '图钉' in dialog.findChild(QLabel, 'puppetDecomposeLost').text()
    closed = []
    dialog.finished.connect(closed.append)
    dialog.whole.click()
    _wait(lambda: closed)                           # the same rig again: the writer keeps no step for it
    kept = picture_of(page.project).effects['puppet']
    assert store.get_document(kept['doc'])['pins'] == document['pins'] and kept['keys'] == record['keys']
    _notices(monkeypatch)
    steps = page.undo_stack.count()
    window(page, monkeypatch).go.click()
    _wait(lambda: page.undo_stack.count() == steps+1)
    assert picture_of(page.project).effects['puppet']['keys'] == {'root.y': [[0, 5, 'linear']]}


def test_cancelled_or_closed_nothing_happens(page, monkeypatch):
    before = content(page.project)
    dialog = window(page, monkeypatch)
    dialog.go.click()
    dialog.cancel.click()
    assert dialog.busy is None and dialog.go.isEnabled()
    dialog.go.click()
    dialog.close()
    assert getattr(page, puppet_decompose.OPEN) is None and not getattr(page, puppet_decompose.puppet_entry.RUNNING)
    QTest.qWait(400)
    assert page.undo_stack.count() == 0 and content(page.project) == before


def test_without_sam_the_window_offers_it_and_bones_still_work(page, monkeypatch):
    monkeypatch.setattr(sam2_engine, 'status', lambda *_args, **_kwargs: 'no-model')
    monkeypatch.setattr(lama_inpaint, 'status', lambda kind='lama': 'no-model')
    track = next(track for track in page.project.video_tracks if track.id == 'V2')
    puppet_decompose.open_dialog(page, track.clips[0].id)
    dialog = getattr(page, puppet_decompose.OPEN)
    _wait(lambda: dialog.rgba is not None)
    for key, words in (('sam', ('SAM 2.1', '309 MB')), ('pose', ('DWPose', 'yzd-v/DWPose', 'MB')),
                       ('lama', ('动漫版 LaMa', 'Apache-2.0', 'MB'))):
        row, label, button = dialog.offers[key]
        assert row.isVisibleTo(dialog) and button.isEnabled() and all(word in label.text() for word in words)
    dialog.go.click()
    assert dialog.busy is None and 'SAM 2.1' in dialog.words.text()
    dialog.whole.click()
    _wait(lambda: page.undo_stack.count() == 1)


def split_shown(dialog):
    _wait(lambda: dialog.found is not None and not dialog.stale and dialog.trying is None)
    return dialog.found


def test_the_window_shows_the_layers_it_will_put_in_and_puts_in_those(page, monkeypatch, sam):
    _notices(monkeypatch)
    dialog = window(page, monkeypatch)
    found = split_shown(dialog)
    shown = [layer['name'] for layer in found['layers']]
    assert dialog.grid.layers is found['layers'] and {'face', 'hair_front', 'body'} <= {layer['tag'] for layer in found['layers']}
    assert found['bones'] and all(layer['thumb'].shape[2] == 4 and 0 <= layer['filled'] <= 1 for layer in found['layers'])
    assert abs(sum(layer['share'] for layer in found['layers'])-1) < .02, 'each drawn pixel is in front in one layer'
    face = next(layer for layer in found['layers'] if layer['tag'] == 'face')
    assert face['filled'] > 0, 'the face goes on under the hair'
    assert page.undo_stack.count() == 0 and sam
    cut = []
    real = ai_layers.decompose
    monkeypatch.setattr(ai_layers, 'decompose', lambda *args, **kwargs: cut.append(1) or real(*args, **kwargs))
    dialog.go.click()
    _wait(lambda: page.undo_stack.count() == 1)
    assert cut == [], 'what was shown is what goes in'
    made = store.get_document(picture_of(page.project).effects['puppet']['doc'])
    assert [part['name'] for part in made['parts']] == shown and made['bones']


def test_the_window_shows_the_flat_paint_first_and_lama_s_seams_when_they_come(page, monkeypatch, sam):
    models, seen = _fake_lama(monkeypatch), []
    real = puppet_decompose.DecomposeDialog._tried
    monkeypatch.setattr(puppet_decompose.DecomposeDialog, '_tried', lambda self, state, answer: (
        seen.append(answer['filled_by'] if isinstance(answer, dict) else repr(answer)), real(self, state, answer)))
    dialog = window(page, monkeypatch)
    _wait(lambda: len(seen) >= 2 and dialog.trying is None)
    assert seen[:2] == ['opencv', 'manga'] and models == ['lama-manga.onnx'], 'the flat paint first, the seams after it'
    assert dialog.found['filled_by'] == 'manga' and not dialog.stale and '动漫版 LaMa' in dialog.words.text()


def test_the_kind_box_says_foot_for_a_foot_after_the_language_pass(page, monkeypatch, sam):
    """The pass looked 左脚 up backwards among every language's words and found 左腿 (Japanese for it is 左脚)."""
    from twobyteasr.i18n import apply_ui_language
    dialog = window(page, monkeypatch)
    apply_ui_language(dialog)
    said = {dialog.kind.itemData(index): dialog.kind.itemText(index) for index in range(dialog.kind.count())}
    assert (said['foot_l'], said['leg_l'], said['hand_l'], said['arm_l']) == ('左脚', '左腿', '左手', '左手臂')


def test_each_change_on_the_left_is_one_step_back_and_the_layers_follow(page, monkeypatch, sam):
    dialog = window(page, monkeypatch)
    first = split_shown(dialog)
    face = next(index for index, piece in enumerate(dialog.pieces) if piece['tag'] == 'face')
    dialog.choose(face)
    assert dialog.grid.chosen == next(index for index, layer in enumerate(first['layers']) if layer['piece'] == face)
    before = dialog.pieces[face]['mask'].copy()
    dialog.canvas.set_tool('erase')
    dialog.canvas.erased.emit([(110., 150.), (190., 150.)], 9.)
    erased = np.count_nonzero(dialog.pieces[face]['mask'] > 127)
    assert erased < np.count_nonzero(before > 127) and dialog.stale and dialog.pieces[face]['points'] == []
    dialog.undo()
    assert np.array_equal(dialog.pieces[face]['mask'], before) and dialog.redone
    dialog.redo()
    assert np.count_nonzero(dialog.pieces[face]['mask'] > 127) == erased
    again = split_shown(dialog)
    assert again is not first
    dialog.canvas.moved.emit(face, 45., 350.)                   # its label's dot dropped on the left arm
    assert sam[-1]['points'] == [[45.0, 350.0, 1]]
    split_shown(dialog)
    layers_now, count = dialog.found['layers'], len(dialog.pieces)
    behind = next(index for index in range(1, len(layers_now))
                  if layers_now[index]['piece'] is not None and layers_now[index-1]['piece'] is not None)
    front_mask = dialog.pieces[layers_now[behind]['piece']]['mask'] > 127
    back_name = layers_now[behind-1]['name']
    dialog._card(behind)
    dialog.merge.click()
    merged = next(piece for piece in dialog.pieces if piece['name'] == back_name)
    assert len(dialog.pieces) == count-1 and np.all(merged['mask'][front_mask] > 127)
    dialog.undo()
    assert len(dialog.pieces) == count
    dialog.lasso([(0, 0), (60, 0), (60, 60), (0, 60)])
    assert np.all(dialog.chosen()['mask'][:59, :59] == 255), 'what a ring takes is added'


def test_a_picture_on_a_ground_is_cut_out_when_the_window_opens(monkeypatch, sam):
    cut = figure()[0]
    drawn = cut.copy()
    drawn[drawn[..., 3] == 0] = [242, 242, 242, 255]
    monkeypatch.setattr(puppet_decompose, 'picture', lambda _source, _stopped: drawn)
    monkeypatch.setattr(ai_layers, 'foreground', lambda _pixels, _joints, stopped=None: cut)
    split, _joints, pieces, _note, original = puppet_decompose._first_look('drawn.png', None, lambda: False)
    assert split is cut and original is drawn and pieces

    def refused(*_args, **_kwargs):
        raise ai_layers.CannotDecompose('没有分出主体')
    monkeypatch.setattr(ai_layers, 'foreground', refused)
    split, _joints, pieces, note, original = puppet_decompose._first_look('drawn.png', None, lambda: False)
    assert split is drawn and original is None and pieces and '框选' in note
    transparent = puppet_decompose._first_look
    monkeypatch.setattr(puppet_decompose, 'picture', lambda _source, _stopped: cut)
    assert transparent('figure.png', None, lambda: False)[4] is None


def test_subject_alpha_and_split_islands_preserve_order_and_pixels(monkeypatch):
    from twobyteasr.puppet import layer_split
    pixels = np.zeros((80, 120, 4), np.uint8)
    pixels[15:36, 5:24] = [245, 240, 19, 255]
    pixels[21:35, 60:95] = [60, 12, 200, 164]
    mask = pixels[..., 3].copy()
    opaque = pixels.copy()
    opaque[..., 3] = 255
    monkeypatch.setattr(ai_layers, 'piece_mask', lambda *args, **kwargs: mask)
    assert np.array_equal(ai_layers.foreground(opaque, {}), pixels)
    made = layers.document_from([layers.Layer('body', pixels, 5, 12), layers.Layer('eyes', pixels, 10, 15)], 'bunny', (145, 125))
    monkeypatch.setattr(layers, 'stored_textures', lambda doc: dict(made.textures))
    part = made.document['parts'][1]
    texture = layers.pixels(made.textures[part['texture']])
    after = layer_split.divided(made.document, part['id'], texture, layer_split.islands(texture, 'eyes'))
    assert len(after.document['parts']) == 3 and after.document['parts'][0] == made.document['parts'][0]
    assert np.array_equal(layers.flattened(after.document, after.textures), layers.flattened(made.document, made.textures))


def test_plain_picture_with_protrusions_gets_physics_and_preserves_its_pose():
    rgba = np.zeros((360, 300, 4), np.uint8)
    rgba[130:315, 50:250] = 255
    rgba[18:135, 80:94] = 255
    rgba[20:137, 197:215] = 255
    made = puppet_decompose._whole(rgba, 'ears')
    alpha = layers.alphas(made.document, made.textures)
    rig = ai_pose.with_sway(made.document, {}, alpha)
    assert rig['chains'] and any(pin['kind'] == 'fixed' for pin in rig['pins'])
    assert ai_pose.with_sway(rig, {}, alpha) == rig
    assert not made.document['chains']


def test_layer_lasso_preserves_other_parts_and_undoes(page, monkeypatch):
    _notices(monkeypatch)
    dialog = window(page, monkeypatch)
    dialog.go.click()
    _wait(lambda: page.undo_stack.count() == 1)
    clip = picture_of(page.project)
    previous = clip.effects['puppet']
    doc = store.get_document(previous['doc'])
    from twobyteasr.puppet import layer_split
    allowed = [p for p in doc['parts'] if not layer_split.refusal(doc, p['id'], previous)]
    target = max(allowed, key=lambda part: part['rect'][2] * part['rect'][3])
    puppet_decompose.open_dialog(page, clip.id, layer_id=target['id'])
    split = getattr(page, puppet_decompose.OPEN)
    _wait(lambda: split.rgba is not None)
    h, w = split.rgba.shape[:2]
    split.lasso([(0, 0), (w/2, 0), (w/2, h), (0, h)])
    assert split.chosen()['mask'].any()
    split.go.click()
    _wait(lambda: not split.busy)
    assert page.undo_stack.count() == 2
    changed = store.get_document(picture_of(page.project).effects['puppet']['doc'])
    assert len(changed['parts']) > len(doc['parts'])
    assert changed['bones'] == doc['bones'] and changed['chains'] == doc['chains']
    page.undo_stack.undo()
    assert picture_of(page.project).effects['puppet'] == previous


def test_video_frame_creates_a_new_character_at_capture_time(page, monkeypatch):
    _notices(monkeypatch)
    from twobyteasr.studio import puppet_video
    clip = page.project.video_tracks[0].clips[0]
    old = content(page.project)
    seen = []
    monkeypatch.setattr(puppet_video, 'read_frame', lambda source, stop: seen.append(source) or figure()[0])
    page.timeline.playhead_ms = 400
    puppet_decompose.open_dialog(page, clip.id)
    dialog = getattr(page, puppet_decompose.OPEN)
    _wait(lambda: dialog.rgba is not None)
    assert seen[0][1] == 400
    page.timeline.playhead_ms = 800
    dialog.go.click()
    _wait(lambda: page.undo_stack.count() == 1)
    added, = [item for track in page.project.video_tracks for item in track.clips if 'puppet' in item.effects]
    assert added.timeline_in_ms == 400 and page.project.video_tracks[0].clips[0].id == clip.id
    page.undo_stack.undo()
    assert content(page.project) == old


def test_missing_binding_cannot_be_replaced(page, monkeypatch):
    clip = picture_of(page.project)
    clip.effects['puppet'] = {'id': 'missing', 'doc': '0'*64}
    messages = []
    monkeypatch.setattr(page, '_show_studio_hint', messages.append)
    puppet_decompose.open_dialog(page, clip.id, auto_rig=True)
    assert messages and not getattr(page, puppet_decompose.OPEN, None)
    assert clip.effects['puppet']['doc'] == '0'*64 and not page.undo_stack.count()
    planted(page)


def test_split_allows_pins_but_refuses_warp_or_animated_opacity():
    from twobyteasr.puppet import layer_split, rig
    made = puppet_decompose._whole(figure()[0], 'body')
    doc = made.document
    part = doc['parts'][0]['id']
    pinned, _ = rig.add_pin(doc, 'position', (150, 300), name='belly')
    assert not layer_split.refusal(pinned, part)
    assert layer_split.refusal(dict(doc, parts=[dict(doc['parts'][0], warp={'cols': 2})]), part)
    assert layer_split.refusal(doc, part, {'keys': {f'part:{part}.opacity': [[0, 1, 'linear']]}})


def test_unnamed_layer_reuses_unweighted_mesh_and_preserves_weighted_layer():
    from twobyteasr.acceptance.mp13_layers import unnamed
    from twobyteasr.puppet import layer_split
    made = unnamed()
    alpha = layers.alphas(made.document, made.textures)
    rigged = auto_rig.rigged(made.document, alpha)
    pins, chains = layer_split.controls(rigged, 'p2')
    assert pins and chains and any(p['kind'] == 'fixed' for p in rigged['pins'])
    assert rigged['bones'] and any(mesh.get('weights') for mesh in rigged['meshes'])
    assert auto_rig.with_sway(rigged, alpha) == rigged
    bare = dict(rigged, chains=[], pins=[])
    restored = ai_pose.with_sway(bare, {}, alpha)
    assert restored['meshes'] == rigged['meshes'] and restored['bones'] == rigged['bones']
    assert restored['chains'] and not bare['chains']
    assert all(p['mesh'] == next(m['id'] for m in rigged['meshes'] if m['part'] == 'p2')
               for p in restored['pins'])


def test_chain_split_cleans_only_its_own_keys(page, monkeypatch):
    from twobyteasr.acceptance import mp13_layers
    from twobyteasr.puppet import engine_process, layer_split
    from twobyteasr.studio import puppet_import
    node = engine_process.node_binary()
    if not node:
        pytest.skip('needs Node for the real mesh and render checks')
    root = ROOT / 'puppet'
    monkeypatch.setattr(engine_process, 'start', lambda **kw: engine_process.Engine._launch(node, root/'engine'/'index.ts', root))
    _notices(monkeypatch)
    puppet_import._put(page, puppet_import.filed(mp13_layers.unnamed()), 'Layer 1..3')
    card = page.puppet_card
    _wait(lambda: card.ready, seconds=6)
    card.rig_button.click()
    _wait(lambda: bool(card.session.document().get('chains')), seconds=7)
    document = card.session.document()
    pins, chains = layer_split.controls(document, 'p2')
    assert pins and chains and mp13_layers.render(document)
    key = [[0, .5, 'linear']]
    channel = 'chain:' + next(iter(chains))
    keys = {'pin:'+next(iter(pins))+'.x': key, channel+'.wind': key, channel+'.depth': key,
            'root.y': key, 'chain:c100.wind': key}
    card.session.edit('keys', lambda doc, rec: (doc, dict(rec, keys=keys, baked=sorted(chains))))
    for how in ('islands', 'lasso'):
        before = card.session.record()
        index = page.undo_stack.index()
        clip = card.session.clip()
        puppet_decompose.open_dialog(page, clip.id, layer_id='p2')
        dialog = getattr(page, puppet_decompose.OPEN)
        _wait(lambda: dialog.rgba is not None)
        assert dialog.findChild(QLabel, 'puppetDecomposeLost').isVisibleTo(dialog)
        if how == 'lasso':
            h, w = dialog.rgba.shape[:2]
            dialog.lasso([(0, 0), (w/2, 0), (w/2, h), (0, h)])
            dialog.go.click()
        else:
            dialog.subject.click()
        _wait(lambda: page.undo_stack.index() == index + 1, seconds=8)
        after = card.session.record()
        assert after['keys'] == {'root.y': key, 'chain:c100.wind': key} and 'baked' not in after
        now = card.session.document()
        assert now['bones'] == document['bones'] and not now['chains'] and not now['pins']
        assert len(now['parts']) == 4 and mp13_layers.render(now)
        assert now['parts'][:2] == document['parts'][:2]
        page.undo_stack.undo()
        assert card.session.record() == before and card.session.document() == document
