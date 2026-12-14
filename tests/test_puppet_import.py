"""「导入分层角色…」: a PSD read (``puppet/psd.py``), rigged (``puppet/auto_rig.py``) and placed (``studio/puppet_import.py``).

``write_psd`` writes what a drawing program does, from Adobe's published format, and the character in it is a mannequin of
plain shapes with the layer names See-Through gives. In the page the clip is drawn by the real engine, from the pack
``test_puppet_engine_parity`` builds of this tree (skipped without the app's own Node). Nothing is downloaded and the
library is the test's own.
"""
from __future__ import annotations

import json
import os
import struct
import zlib
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np
import pytest
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QFileDialog, QMenu

from tests import puppet_skeleton_files as files
from tests.layer_parity import FPS, SIZE, exported_film, write_movie
from tests.puppet_fakes import quiet_hooks  # noqa: F401
from tests.studio_layers import opened
from tests.test_puppet_engine_parity import pack  # noqa: F401
from tests.test_puppet_entry import _clip_menu, _notices, _wait
from tests.test_puppet_timeline_edit import graph_at, machine
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_project_controller import load_project, save_project
from twobyteasr.puppet import auto_rig, layers, psd
from twobyteasr.puppet.clip_binding import KEY
from twobyteasr.puppet.document import validate
from twobyteasr.puppet.pose import pose_at
from twobyteasr.studio import puppet_entry

IMPORT = '导入分层角色…'


# ---------------------------------------------------------------- a file as a drawing program writes it

def packed(row) -> bytes:
    """PackBits of one row."""
    out, at, row = bytearray(), 0, bytes(row)
    while at < len(row):
        run = 1
        while run < 128 and at+run < len(row) and row[at+run] == row[at]:
            run += 1
        if run > 1:
            out += bytes([257-run, row[at]])
        else:
            while run < 128 and at+run < len(row) and row[at+run] != row[at+run-1]:
                run += 1
            out += bytes([run-1])+row[at:at+run]
        at += run
    return bytes(out)


def write_psd(path, size, rows, *, depth=8, how='rle', large=False):
    """``rows``, the bottom one first: dicts of name, rgba, x, y and any of opacity, visible, clipped, blend and mask
    (the layer's shape), or of group (its name), layers, visible and opacity."""
    long, records, planes = '>Q' if large else '>I', [], []

    def plane(values):
        wide = (values.astype('>u2')*257 if depth == 16 else values).astype('>u2' if depth == 16 else 'u1')
        if how == 'raw':
            return struct.pack('>H', 0)+wide.tobytes()
        if how == 'zip':
            steps = np.diff(wide, axis=1, prepend=wide.dtype.type(0)).astype(wide.dtype)
            return struct.pack('>H', 3)+zlib.compress(steps.tobytes())
        lines = [packed(line.tobytes()) for line in wide]
        return struct.pack('>H', 1)+b''.join(struct.pack('>I' if large else '>H', len(line)) for line in lines)+b''.join(lines)

    def block(key, data):
        data += b'\0'*(len(data) % 2)
        return b'8BIM'+key+struct.pack('>I', len(data))+data

    def add(name, box, channels, row, *, blend=b'norm', divider=None):
        short = name.encode('ascii', 'replace')
        title = bytes([len(short)])+short
        title += b'\0'*(-len(title) % 4)
        extra = struct.pack('>I4iBBxx', 20, *box, 0, 0) if 'mask' in row else struct.pack('>I', 0)
        extra += struct.pack('>I', 0)+title+block(b'luni', struct.pack('>I', len(name))+name.encode('utf-16-be'))
        if divider:
            extra += block(b'lsct', struct.pack('>I', divider))
        records.append(struct.pack('>4iH', *box, len(channels))+b''.join(
            struct.pack('>h', number)+struct.pack(long, len(data)) for number, data in channels)
            + b'8BIM'+row.get('blend', blend)+struct.pack('>BBBxI', round(row.get('opacity', 1.)*255), row.get('clipped', False),
                                                          0 if row.get('visible', True) else 2, len(extra))+extra)
        planes.extend(data for _number, data in channels)

    def walk(rows):
        for row in rows:
            if 'group' in row:
                none = [(number, struct.pack('>H', 0)) for number in (-1, 0, 1, 2)]
                add('</Layer group>', (0, 0, 0, 0), none, {}, divider=3)
                walk(row['layers'])
                add(row['group'], (0, 0, 0, 0), none, row, blend=b'pass', divider=1)
                continue
            rgba = row['rgba']
            channels = [(number, plane(rgba[..., number])) for number in (-1, 0, 1, 2)]
            if 'mask' in row:
                channels.append((-2, plane(row['mask'])))
            add(row['name'], (row['y'], row['x'], row['y']+rgba.shape[0], row['x']+rgba.shape[1]), channels, row)
    walk(rows)
    info = struct.pack('>h', len(records))+b''.join(records)+b''.join(planes)
    info += b'\0'*(-len(info) % 4)
    if depth == 16:             # 16 bit files keep their layers in a block of their own
        section = struct.pack(long, 0)+struct.pack('>I', 0)+b'8BIMLr16'+struct.pack(long, len(info))+info
    else:
        section = struct.pack(long, len(info))+info+struct.pack('>I', 0)
    path.write_bytes(b'8BPS'+struct.pack('>H6xHIIHHII', 2 if large else 1, 3, size[1], size[0], depth, 3, 0, 0)
                     + struct.pack(long, len(section))+section+struct.pack('>H', 0)+bytes(3*size[0]*size[1]*depth//8))
    return path


# ---------------------------------------------------------------- a character

CANVAS = 250, 450
SKIN, HAIR, CLOTH, RED = (250, 220, 200), (90, 120, 170), (230, 230, 240), (190, 80, 90)


def drawn(name, *shapes, **more):
    """A layer of polygons and ellipses: (colour, its points) or (colour, its box as one tuple)."""
    image = Image.new('RGBA', CANVAS)
    pen = ImageDraw.Draw(image)
    for colour, *points in shapes:
        if len(points) == 1:
            pen.ellipse(points[0], fill=(*colour, 255))
        else:
            pen.polygon(points, fill=(*colour, 255))
    left, top, right, bottom = image.getbbox()
    return dict(name=name, rgba=np.asarray(image.crop((left, top, right, bottom))), x=left, y=top, **more)


def pair(colour, *points):
    """The shape and its mirror picture, left one first."""
    if len(points) == 1:
        left, top, right, bottom = points[0]
        return (colour, points[0]), (colour, (250-right, top, 250-left, bottom))
    return (colour, *points), (colour, *((250-x, y) for x, y in points))


def mannequin():
    return [
        drawn('tail', (HAIR, (140, 262), (200, 250), (225, 205), (235, 215), (215, 270), (145, 280))),
        drawn('back hair', (HAIR, (80, 40), (170, 40), (175, 220), (75, 220))),
        drawn('legwear', *pair((80, 80, 100), (98, 270), (120, 270), (120, 405), (98, 405))),
        drawn('footwear', *pair(RED, (90, 395, 122, 420))),
        drawn('neck', (SKIN, (114, 130), (136, 130), (136, 170), (114, 170))),
        drawn('topwear', (CLOTH, (95, 160), (155, 160), (160, 205), (150, 270), (100, 270), (90, 205))),
        drawn('bottomwear', (RED, (99, 255), (151, 255), (175, 320), (75, 320))),
        drawn('handwear', *pair(CLOTH, (70, 165), (92, 165), (92, 280), (70, 280))),
        dict(group='五官', layers=[
            drawn('face', (SKIN, (88, 55, 162, 145))),
            drawn('ears', *pair(SKIN, (81, 95, 93, 112))),
            drawn('eyewhite', *pair((255, 255, 255), (100, 92, 120, 110))),
            drawn('irides', *pair((60, 90, 160), (104, 90, 116, 112)), clipped=True),
            drawn('高光点', *pair((255, 255, 255), (107, 94, 111, 98)), clipped=True),
            drawn('eyelash', *pair((30, 20, 30), (98, 95), (110, 87), (122, 95), (110, 92))),
            drawn('eyebrow', *pair((60, 50, 90), (101, 80), (119, 80), (119, 83), (101, 83))),
            drawn('mouth', ((180, 60, 70), (118, 125), (132, 125), (132, 128), (118, 128)))]),
        drawn('front hair', (HAIR, (85, 105), (87, 55), (125, 32), (163, 55), (165, 105), (152, 82), (140, 90), (125, 75),
                             (110, 90), (98, 82)))]


@pytest.fixture
def character(tmp_path):
    return write_psd(tmp_path/'小人.psd', CANVAS, mannequin())


# ---------------------------------------------------------------- reading

@pytest.mark.parametrize('depth, how, large', [(8, 'rle', False), (8, 'raw', True), (16, 'zip', False), (16, 'rle', True)])
def test_layers_come_in_as_they_were_drawn(tmp_path, depth, how, large):
    ramp = np.zeros((20, 30, 4), np.uint8)
    ramp[..., 0], ramp[..., 1], ramp[..., 3] = np.arange(30)*8, np.arange(20)[:, None]*12, 255
    plain = np.full((20, 30, 4), (200, 100, 50, 255), np.uint8)
    holed = np.full((20, 30), 255, np.uint8)
    holed[:, :10] = 0
    found = psd.read(write_psd(tmp_path/'a.psd', (80, 60), [
        dict(name='纸', rgba=np.full((60, 80, 4), 255, np.uint8), x=0, y=0),
        dict(group='头', opacity=.5, layers=[
            dict(name='渐变', rgba=ramp, x=5, y=7),
            dict(name='阴影', rgba=plain, x=15, y=7, clipped=True, blend=b'mul ')]),
        dict(group='草稿', visible=False, layers=[dict(name='线稿', rgba=plain, x=0, y=0)]),
        dict(name='蒙版', rgba=plain, x=40, y=30, mask=holed, blend=b'over')], depth=depth, how=how, large=large))
    assert found.canvas == (80, 60)
    assert [(item.name, item.group, item.visible, (item.x, item.y)) for item in found.layers] == [
        ('纸', '', False, (0, 0)), ('渐变', '头', True, (5, 7)), ('线稿', '草稿', False, (0, 0)), ('蒙版', '', True, (40, 30))]
    _paper, shaded, _sketch, masked = found.layers
    assert shaded.opacity == pytest.approx(.5, abs=.01)
    assert np.array_equal(shaded.rgba[:, :10], ramp[:, :10]) and np.array_equal(shaded.rgba[..., 3], ramp[..., 3])
    wanted = ramp[:, 10:, :3]/255*np.array((200, 100, 50))
    assert np.abs(shaded.rgba[:, 10:, :3]-wanted).max() <= 1, 'the shadow is painted in, multiplied'
    assert np.array_equal(masked.rgba[..., 3], holed)
    assert any('蒙版' in note for note in found.notes) and any('纸' in note for note in found.notes)


def test_a_file_that_cannot_be_read_says_why(tmp_path, character):
    whole, file = character.read_bytes(), tmp_path/'b.psd'
    listed = len(whole)-2-3*CANVAS[0]*CANVAS[1]         # what follows is the picture of all layers together
    for cut in (0, 3, 20, 40, 300, listed//2, listed-9):
        file.write_bytes(whole[:cut])
        with pytest.raises(layers.CannotImport, match='PSD'):
            psd.load(file)
    cmyk = bytearray(whole)
    cmyk[25] = 4
    file.write_bytes(cmyk)
    with pytest.raises(layers.CannotImport, match='RGB'):
        psd.load(file)
    rng = np.random.default_rng(5)
    for _ in range(40):                         # whatever is wrong with it: a character or a sentence
        broken = bytearray(whole)
        for at in rng.integers(26, listed, 12):
            broken[at] = int(rng.integers(256))
        file.write_bytes(broken)
        try:
            psd.load(file)
        except layers.CannotImport:
            pass


# ---------------------------------------------------------------- what the layers are, and the rig

@pytest.mark.parametrize('kind, names', [
    ('hair_front', '刘海 前髪 前发 front_hair FrontHair Bangs 呆毛'), ('hair_back', '后发 後ろ髪 back_hair ponytail 马尾'),
    ('hair_side', '鬓角左 sidelocks 双马尾'), ('hair', '头发 左发 髪 hair'), ('iris', '瞳孔 黒目 irides 眼珠 眼睛高光'),
    ('eyewhite', '眼白 白目 eyewhite'), ('lash', '睫毛 まつげ eyelash 上眼皮'), ('brow', '眉毛 eyebrows L_brow'),
    ('eye', '眼睛 左目 Eye_L'), ('eye_shut', '闭眼 eyes_closed'), ('mouth', '嘴 口 Mouth 嘴唇'), ('mouth_open', '张嘴 mouth_open 舌头 teeth'),
    ('ear', '左耳 耳朵 ears'), ('accessory', '眼镜 耳环 髪飾り 帽子 neckwear headwear earring'), ('face', '6脸 顔 face'),
    ('body', '身体 上衣 topwear 体 dress'), ('skirt', '裙子 bottomwear スカート'), ('arm', '左手臂 右腕 sleeve'), ('hand', '双手 手 handwear'),
    ('leg', '腿 legwear 裤子'), ('foot', '脚 鞋子 footwear'), ('tail', '尾巴 しっぽ tail'), ('neck', '脖子 首 neck'),
    ('', 'Layer_12 图层3 线稿 レイヤー')])
def test_names_say_what_a_layer_is(kind, names):
    assert {name: auto_rig.tag_of(name) for name in names.split()} == {name: kind for name in names.split()}


def posed(document, **parameters):
    """The pose with these parameters held, {part: (its matrix, its opacity)}."""
    still = {'eye_open': 1, 'breath': 0, **parameters}
    pose = pose_at(document, {'id': document['id'], 'keys': {f'param:{key}': [[0, value, 'linear']] for key, value in still.items()
                                                            if any(item['id'] == key for item in document['parameters'])}}, 0)
    return {part['id']: pose.get('parts', {}).get(part['id'], {}) for part in document['parts']}


def test_a_character_gets_bones_parameters_and_sway(character):
    imported = psd.load(character)
    document = auto_rig.rigged(imported.document, layers.alphas(imported.document, imported.textures))
    assert validate(document) == document
    of = {tag: part for part in document['parts'] for tag in part['tags']}
    assert {'tail', 'hair_back', 'hair_front', 'leg_l', 'leg_r', 'foot_l', 'neck', 'body', 'skirt', 'arm_l', 'arm_r', 'face', 'ear_l',
            'eyewhite_l', 'eyewhite_r', 'iris_l', 'iris_r', 'lash_l', 'brow_r', 'mouth'} <= of.keys()
    assert of['iris_l']['rect'][0] < of['iris_r']['rect'][0] and of['iris_l']['tags'][-1] == 'group:五官'
    assert {'root', 'hip', 'spine', 'neck', 'head', 'arm_l', 'forearm_l', 'leg_r', 'shin_r'} <= {bone['id'] for bone in document['bones']}
    assert [of[tag]['bone'] for tag in ('face', 'iris_l', 'hair_back', 'skirt', 'foot_l')] == ['head', 'head', 'head', 'hip', 'foot_l']
    weighted = {mesh['part'] for mesh in document['meshes'] if mesh.get('weights')}
    assert {of['body']['id'], of['arm_l']['id'], of['leg_r']['id']} <= weighted, 'what is in one piece bends'
    auto = {item['id']: (item['auto'] or {}).get('kind') for item in document['parameters']}
    assert auto.keys() >= {'breath', 'eye_open', 'eye_x', 'brow_y', 'mouth_open', 'mouth_form', 'head_x', 'head_y', 'head_tilt', 'body_x'}
    assert auto['breath'] == 'breath' and auto['eye_open'] == 'blink'
    swaying = {next(mesh['part'] for mesh in document['meshes'] if mesh['id'] == pin['mesh'])
               for pin in document['pins'] if any(pin['id'] in chain['nodes'] for chain in document['chains'])}
    assert swaying == {of[tag]['id'] for tag in ('tail', 'hair_back', 'hair_front', 'skirt')}

    def matrix(tag, **parameters):
        return np.array(posed(document, **parameters)[of[tag]['id']].get('m', (1, 0, 0, 1, 0, 0)))

    def across(tag):
        rest, turned = matrix(tag), matrix(tag, head_x=1)
        x, y = of[tag]['origin']
        return (turned[0]-rest[0])*x+(turned[2]-rest[2])*y+turned[4]-rest[4]
    assert across('mouth') > across('ear_l') > across('hair_back'), 'what is in front moves farther'
    assert matrix('iris_l', eye_open=.2)[3] < .3 < matrix('lash_l', eye_open=.2)[3], 'the eye shuts, its lashes stay'
    assert posed(document, eye_open=0)[of['eyewhite_l']['id']]['opacity'] == 0
    again = auto_rig.rigged(document, layers.alphas(document, imported.textures))
    assert (again['bones'], again['parameters'], len(again['chains'])) == (
        document['bones'], document['parameters'], len(document['chains'])), 'rigging twice is rigging once'


def test_a_picture_nobody_named_breathes_and_sways():
    imported = layers.document_from([layers.Layer('图层 1', drawn('x', (RED, (40, 40, 200, 400)))['rgba'], 40, 40)], 'x', CANVAS)
    document = auto_rig.rigged(imported.document, layers.alphas(imported.document, imported.textures))
    assert {item['id']: item['auto']['kind'] for item in document['parameters']} == {'breath': 'breath', 'body_x': 'sway'}
    assert {form['param'] for form in document['keyforms']} == {'breath', 'body_x'}


# ---------------------------------------------------------------- in the page

@pytest.fixture
def page(tmp_path, monkeypatch, pack):  # noqa: F811
    """A Studio page on a film of one second and nothing above it; the puppets are drawn by the engine."""
    machine(tmp_path, monkeypatch, 'data')
    movie = write_movie(tmp_path/'film.mkv')
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, 'film', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 900, '分层角色')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    puppet_entry.forget_entry_visibility()
    with opened(save_project(project, tmp_path/'film.2byteproj'), monkeypatch) as opened_page:
        yield opened_page
    puppet_entry.forget_entry_visibility()


def content(project):
    payload = project.to_dict()
    return json.dumps([payload['video_tracks'], payload['audio_tracks'], [item['asset_id'] for item in payload['media_pool']]],
                      sort_keys=True)


def entry(page, monkeypatch):
    track = page.project.video_tracks[0]
    return next((action for action in _clip_menu(page, monkeypatch, track, SimpleNamespace(id='')) if action.text() == IMPORT), None)


def brought(page, monkeypatch, path):
    """The menu entry, this file picked, and the wait for what comes of it."""
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *_args, **_options: (str(path), ''))
    entry(page, monkeypatch).trigger()
    _wait(lambda: not getattr(page, puppet_entry.RUNNING, False))


def test_a_psd_becomes_a_moving_clip_that_survives_saving(page, monkeypatch, character, tmp_path):
    told, before, plain = _notices(monkeypatch), content(page.project), exported_film(graph_at(page.project, 0), 0)
    brought(page, monkeypatch, character)
    assert told == [], told
    _film, above = page.project.video_tracks
    clip, = above.clips
    assert page.save_state.text() == '已导入角色' and clip.timeline_in_ms == 0
    assert [page.undo_stack.text(index) for index in range(page.undo_stack.count())] == ['导入分层角色', '自动绑定骨骼']
    assert next(item for item in page.project.media_pool if item.asset_id == clip.asset_id).display_name == '小人'

    def canvas(project):
        return exported_film(graph_at(project, 0), 0)
    clip.effects[KEY]['keys'] = {'param:breath': [[0, 0, 'linear']], 'param:eye_open': [[0, 1, 'linear']]}
    shown = canvas(page.project)
    assert np.abs(shown-plain).mean() > 2, 'the character is on the canvas'
    clip.effects[KEY]['keys']['param:head_tilt'] = [[0, 1, 'linear']]
    assert np.abs(canvas(page.project)-shown).mean() > .3, 'and the engine moves it'
    reopened = load_project(save_project(page.project, tmp_path/'saved.2byteproj'))
    assert content(reopened) == content(page.project) and np.abs(canvas(reopened)-canvas(page.project)).max() <= 1
    clip.effects[KEY].pop('keys')

    after = content(page.project)
    page.undo_stack.undo()                      # the rig alone: the plain layers stay
    assert page.project.video_tracks[1].clips[0].effects[KEY]['doc'] != json.loads(after)[0][1]['clips'][0]['effects'][KEY]['doc']
    page.undo_stack.undo()
    assert content(page.project) == before
    page.undo_stack.redo()
    page.undo_stack.redo()
    assert content(page.project) == after


@pytest.mark.parametrize('make', [files.spine, files.dragonbones])
def test_a_skeleton_project_plays_its_animation(page, monkeypatch, tmp_path, make):
    told, before = _notices(monkeypatch), content(page.project)
    brought(page, monkeypatch, make(tmp_path))
    assert [item['heading'] for item in told] == ['已导入角色']*len(told), told
    clip, = page.project.video_tracks[1].clips
    assert page.undo_stack.count() == 1 and clip.effects[KEY]['animation']['loop'] is True
    early, late = (exported_film(graph_at(page.project, ms), ms) for ms in (0, 480))
    clip.enabled = False
    film = exported_film(graph_at(page.project, 480), 480)
    assert np.abs(late-film).mean() > 1 and np.abs(late-early).mean() > .5
    clip.enabled = True
    page.undo_stack.undo()
    assert content(page.project) == before


def test_a_file_that_is_no_character_changes_nothing(page, monkeypatch, tmp_path):
    told, before = _notices(monkeypatch), content(page.project)
    for name, data in (('a.psd', b'8BPS\0\1'), ('b.json', b'{"v": "5.7"}'), ('c.psd', b'')):
        (tmp_path/name).write_bytes(data)
        brought(page, monkeypatch, tmp_path/name)
    assert [item['heading'] for item in told] == ['没有导入角色']*3 and 'Spine' in told[1]['detail']
    assert content(page.project) == before and page.undo_stack.count() == 0


def test_the_entry_is_there_while_the_pack_can_be_had(page, monkeypatch):
    def pooled():
        menu = QMenu()
        page.media_pool_panel._add_new_actions(menu)
        return IMPORT in [action.text() for action in menu.actions()]
    assert entry(page, monkeypatch).isEnabled() and pooled()
    monkeypatch.setattr(puppet_entry, 'entry_visible', lambda: False)
    assert entry(page, monkeypatch) is None and not pooled()
