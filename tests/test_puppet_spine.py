"""Spine and DragonBones projects come in as puppets and go out as Spine projects (block 4 of the puppet plan).

The projects are written by hand in ``puppet_skeleton_files`` (no sample file of either program is at hand), so this
shows that the readers do what the formats' descriptions say, not that every file in the world is like that. Places
are worked out here from the figure's numbers; the pictures are drawn by the engine built from this tree.
"""
from __future__ import annotations

import cmath
import copy
import json
import math

import numpy as np
import pytest

from tests import puppet_rig_cases
from tests import puppet_skeleton_files as files
from tests import test_puppet_engine_parity as parity
from tests.puppet_chain_cases import chain
from tests.puppet_fakes import quiet_hooks  # noqa: F401
from tests.test_puppet_engine_parity import pack  # noqa: F401
from twobyteasr.puppet import document as documents
from twobyteasr.puppet import parameters, picture, skeleton, spine_export, spine_import, store
from twobyteasr.puppet.engine_renderer import EngineRenderer
from twobyteasr.puppet.layers import CannotImport, Imported

MAKERS = {'json 3.8': lambda folder: files.spine(folder, '3.8'), 'json 4.1': files.spine,
          'skel 3.8': lambda folder: files.skel(folder, '3.8'), 'skel 4.0': lambda folder: files.skel(folder, '4.0'),
          'skel 4.1': files.skel, 'skel 4.2': lambda folder: files.skel(folder, '4.2'),
          'dragonbones': files.dragonbones, 'dragonbones, old frames': lambda folder: files.dragonbones(folder, old=True)}


@pytest.fixture(scope='module')
def engine(pack):  # noqa: F811
    renderer = EngineRenderer('export')
    renderer.warm()
    yield renderer
    renderer.close()


def record_of(imported, name='idle') -> dict:
    for png in imported.textures.values():
        store.put_texture(png)
    record = {'id': imported.document['id'], 'doc': store.put_document(imported.document), 'fps': 30}
    found = next((item['id'] for item in imported.document.get('animations', ()) if item['name'] == name), None)
    return record if found is None else parameters.with_animation(record, found)


def drawn(engine, imported, record, ms, scale=1) -> np.ndarray:
    stage = imported.document['stage']
    size = stage['height'] * scale, stage['width'] * scale, 4
    frame = engine.render(picture.PuppetFrame(record, round(ms * 30 / 1000), 30., ms, np.zeros(size, np.uint8), 'export'))
    assert frame is not None
    return frame[:, :, [2, 1, 0, 3]].astype(int)


def seen_at(imported, shown, at) -> tuple:
    """The pixel at a place told in the figure's own numbers, y up."""
    stage = imported.document['stage']
    x, y = at.real + 35 - stage['x'], 174 - at.imag - stage['y']        # the canvas's corner is (-35, 174) there
    return tuple(shown[int(y), int(x)])


def near(pixel, colour, alpha=255) -> bool:
    return abs(pixel[3] - alpha) <= 4 and all(abs(a - b) <= 6 for a, b in zip(pixel, colour))


def turned(degrees) -> complex:
    return cmath.exp(1j * math.radians(degrees))


@pytest.mark.parametrize('make', MAKERS.values(), ids=MAKERS)
def test_a_project_comes_in_and_moves_as_written(make, tmp_path, engine):
    imported = spine_import.load_any(make(tmp_path))
    document = imported.document
    assert imported.notes == []
    assert document['canvas'] == {'width': 195, 'height': 164}
    assert [item['name'] for item in document['animations']] == ['idle', 'walk']        # the one to start with first
    record = record_of(imported)
    bones = 'dragonbones' in document['provenance']['source']
    # ms: the angles of the two arm bones, which mouth shows, how clear the flag is, the head's move and growth
    moments = {0: (0, 0, files.WHITE, 1., 0), 500: (20, 25, files.ORANGE, .75, .5), 1000: (40, 50, files.ORANGE, .5, 1),
               1600: (16 if bones else 40, 20, files.WHITE, .8, .4)}
    for ms, (upper, lower, mouth, alpha, grown) in moments.items():
        shown = drawn(engine, imported, record, ms)
        elbow = 110j + 80 * turned(upper)
        along = turned(upper + lower)
        for far, colour in ((20, files.PURPLE), (70, files.PURPLE)):
            for side in (-11, 11):
                assert near(seen_at(imported, shown, elbow + along * (far + side * 1j)), colour), (ms, far, side)
            assert seen_at(imported, shown, elbow + along * (far + 18j))[3] == 0, (ms, far)
        assert near(seen_at(imported, shown, 110j + turned(upper) * (45 - 8j)), files.YELLOW)
        # The head's bone points up: x 8 moves it up, y -6 to the right.
        head = 110j + grown * (6 + 8j)
        wide, high = 1 - .1 * grown, 1 + .2 * grown
        assert near(seen_at(imported, shown, head + complex(-21 * wide, 51 * high)), files.GREEN), ms
        assert near(seen_at(imported, shown, head + complex(20 * wide, 51 * high)), files.RED), ms
        assert near(seen_at(imported, shown, head + complex(-6 * wide, 35 * high)), mouth), ms
        flag = seen_at(imported, shown, -27 + 60j)
        assert near(flag, files.GREEN, 255 * alpha), (ms, flag)
        assert near(seen_at(imported, shown, -5 + 15j), files.BLUE) and (ms or near(seen_at(imported, shown, -15 + 105j), files.WHITE))
    walked = drawn(engine, imported, record_of(imported, 'walk'), 600)
    assert near(seen_at(imported, walked, 24 + 12j), files.BLUE)


def test_what_hangs_on_a_mirrored_bone_turns_the_other_way(tmp_path):
    document = spine_import.load(files.spine(tmp_path)).document
    tip = next(bone['id'] for bone in document['bones'] if bone['name'] == 'tip')
    tracks = document['animations'][0]['tracks']
    assert tracks[f'bone:{tip}.rotation'][1][1] == pytest.approx(30)      # +30 in Spine, and clockwise on the canvas
    flag = next(shape for shape in document['shapes'])
    assert flag['offsets'][:4] == [0, -20, 0, -20]


def constrained(folder, change) -> dict:
    data = files.figure()
    change(data)
    files.write_atlas(folder, 'figure', files.pictures())
    path = folder / 'figure.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return spine_import.load(path)


def ends(document, name, ms, *, animation=0):
    """(head, tail) of a bone in the figure's numbers."""
    record = parameters.with_animation({'id': 'x', 'doc': '0' * 64}, document['animations'][animation]['id'], loop=False)
    bone = next(bone['id'] for bone in document['bones'] if bone['name'] == name)
    found = skeleton.bone_handles(document, record, ms)[bone]
    ground = next(bone['head'] for bone in document['bones'] if bone['name'] == 'root')
    return tuple(complex(x - ground[0], ground[1] - y) for x, y in (found['head'], found['tail']))


def test_constraints(tmp_path):
    reaching = {'bones': {'goal': {'translate': [{}, {'time': 1, 'x': -60, 'y': 40}]}}}

    def two(data):
        data['ik'] = [{'name': 'arm', 'bones': ['upper', 'lower'], 'target': 'goal', 'bendPositive': False}]
        data['animations'] = {'reach': reaching}
    imported = constrained(tmp_path, two)
    assert [item['bend'] for item in imported.document['ik']] == [1] and not imported.notes
    for ms, goal in ((0, 160 + 110j), (500, 130 + 130j), (1000, 100 + 150j)):
        joint, tip = ends(imported.document, 'lower', ms)
        assert abs(tip - goal) < .1
        if ms:                                                          # bent clockwise: the elbow lies above the line
            assert ((joint - 110j) / (goal - 110j)).imag > .1

    def one(data):                                                      # worked out frame by frame
        data['ik'] = [{'name': 'look', 'bones': ['lower'], 'target': 'goal', 'mix': .5}]
        data['transform'] = [{'name': 'carry', 'order': 1, 'bones': ['head'], 'target': 'goal', 'mixRotate': 0, 'mixX': 1, 'mixY': 0,
                              'mixScaleX': 0, 'mixShearY': 0}]
        data['animations'] = {'reach': reaching}
        data['path'] = [{'name': 'way', 'bones': ['tip'], 'target': 'arm'}]
        data['slots'][0]['blend'] = 'additive'
        data['skins'] += [{'name': 'small', 'attachments': {'flag': {'flag': {'width': 3, 'height': 2}}}},
                          {'name': 'big', 'attachments': {'mouth': {'mouth_c': {'path': 'mouth_a'}, 'mouth_d': {'path': 'mouth_a'}}}}]
    imported = constrained(tmp_path, one)
    assert 'ik' not in imported.document
    assert len(imported.notes) == 3 and 'big' in imported.notes[0]
    joint, tip = ends(imported.document, 'lower', 1000)
    assert math.degrees(cmath.phase(tip - joint)) == pytest.approx(.5 * math.degrees(cmath.phase(100 + 150j - (80 + 110j))), abs=.05)
    assert ends(imported.document, 'head', 500)[0] == pytest.approx(130 + 110j, abs=.05)


def test_bones_that_do_not_inherit_everything(tmp_path):
    def change(data):
        data['bones'][4]['transform'] = 'onlyTranslation'               # lower keeps its own direction
        data['bones'][2].update(shearX=0, scaleX=2)                     # the head's bone is stretched, and turns a child
        data['bones'].append({'name': 'hat', 'parent': 'head', 'x': 10, 'rotation': 30, 'length': 10})
        data['animations'] = {'turn': {'bones': {'upper': {'rotate': [{}, {'time': 1, 'value': 60}]}, 'hat': {'rotate': [{}, {'time': 1, 'value': 60}]}}}}
    document = constrained(tmp_path, change).document
    joint, tip = ends(document, 'lower', 1000)
    assert joint == pytest.approx(110j + 80 * turned(60), abs=.02)
    assert (tip - joint) / abs(tip - joint) == pytest.approx(1, abs=1e-3)
    for ms, way in ((0, -.5 + 3 ** .5 * 1j), (500, -.75 ** .5 + 1j), (1000, -1)):
        start, end = ends(document, 'hat', ms)
        assert start == pytest.approx(130j, abs=.02)                    # 10 along a bone that is twice as long
        assert (end - start) / abs(end - start) == pytest.approx(way / abs(way), abs=2e-3)


def test_files_that_cannot_be_read_say_so(tmp_path):
    path = files.spine(tmp_path)
    data = json.loads(path.read_text())
    for name, text in (('a.json', 'no json'), ('b.json', '{"a": 1}'), ('c.json', json.dumps({**data, 'skeleton': {'spine': '2.1'}})),
                       ('d.json', json.dumps({**data, 'bones': [{'name': 'x', 'parent': 'y'}, {'parent': 3}]}))):
        (tmp_path / name).write_text(text, encoding='utf-8')
        with pytest.raises(CannotImport):
            spine_import.load_any(tmp_path / name)
    raw = files.skel(tmp_path).read_bytes()
    for end in (5, 60, 300):
        (tmp_path / 'cut.skel').write_bytes(raw[:end])
        with pytest.raises(CannotImport):
            spine_import.load_any(tmp_path / 'cut.skel')
    (tmp_path / 'figure.png').unlink()
    with pytest.raises(CannotImport, match='figure.png'):
        spine_import.load(path)


# ---------------------------------------------------------------- out again

def pins_and_sway() -> tuple[Imported, dict, None]:
    """One picture with a mesh the engine makes, a bend pin, pins that are dragged and a chain that sways."""
    png = parity.texture_png()
    document = parity.puppet_document('sway', store.put_texture(png), [
        {'id': 'a0', 'position': [20, 36], 'kind': 'fixed'}, {'id': 'a1', 'position': [34, 36], 'kind': 'position'},
        {'id': 'a2', 'position': [48, 36], 'kind': 'position'}, {'id': 'a3', 'position': [62, 36], 'kind': 'position'},
        {'id': 'b', 'position': [76, 52], 'kind': 'bend'}])
    document['chains'] = [chain(('a1', 'a2', 'a3'), preset='gale')]
    keys = {'pin:a1.y': [[0, 36, 'linear'], [400, 24, 'linear'], [900, 42, 'linear']], 'pin:b.rotation': [[0, 0, 'linear'], [900, 40, 'linear']],
            'root.rotation': [[0, 0, 'linear'], [900, 15, 'linear']]}
    return Imported(documents.validate(document), {'t0': png}, '摆动'), keys, None


def a_rig() -> tuple[Imported, dict, None]:
    """Bones, constraints, weights, a part that parameters move, bend and fade, shapes, a named animation."""
    png = parity.texture_png()
    document = puppet_rig_cases.document(store.put_texture(png))
    document['shapes'][0]['offsets'] = [0, 0, 8, 0, 0, 9, -7, 0]
    document['keyforms'][0]['at'][0]['warp'] = [1.5, -8, 6, 5, -4, 3, 2, 1, 9, -5, 4, 6]
    document['keyforms'][1]['at'] = [{'value': -1, 'rotation': -20, 'scale_x': 1.2, 'scale_y': 1.2, 'x': 5}, {'value': 0}, {'value': 1, 'opacity': .2}]
    del document['animations'][0]['tracks']['root.x']
    document['animations'][0]['tracks']['shape:s0'] = [[0, 0, 'linear'], [700, 1, 'linear']]
    keys = {'param:head_x': [[0, -1, 'linear'], [900, 1, 'linear']], 'bone:arm.rotation': [[0, 0, 'ease-in-out'], [900, 35, 'linear']],
            'bone:goal.x': [[0, 0, 'linear'], [900, 25, 'linear']], 'bone:hand.scale_x': [[0, 1, 'linear'], [600, 1.4, 'linear']],
            'root.scale': [[0, 1, 'linear'], [900, .8, 'linear']], 'root.x': [[0, 0, 'linear'], [900, 9, 'linear']]}
    return Imported(documents.validate(document), {'t0': png}, '骨架'), keys, None


def an_import(folder) -> tuple[Imported, dict, str]:
    """What came from a Spine project, playing one of its animations."""
    imported = spine_import.load(files.spine(folder))
    return imported, {'root.x': [[0, 0, 'linear'], [1000, 12, 'linear']]}, 'idle'


@pytest.mark.parametrize('make', [pins_and_sway, a_rig, an_import])
def test_an_exported_puppet_is_the_same_picture_again(make, tmp_path, engine):
    ours, keys, playing = make(tmp_path) if make is an_import else make()
    record = {**record_of(ours, playing), 'keys': keys}
    out = spine_export.export(ours.document, ours.textures, tmp_path / 'out', '木偶', record=record, span=(0., 1000.), engine=engine)
    assert not out.notes and all(path.is_file() for path in out.files)
    assert {path.suffix for path in out.files} == {'.json', '.atlas', '.png'}
    told = json.loads(out.files[0].read_text(encoding='utf-8'))
    assert told['skeleton']['spine'].startswith('4.1.')
    theirs = spine_import.load(out.files[0])
    assert (theirs.document['canvas'], theirs.document['stage']) == (ours.document['canvas'], ours.document['stage'])
    named = [item['name'] for item in ours.document.get('animations', ())]
    assert sorted(told['animations']) == sorted(['clip', *named])
    for name in ['clip', *named]:
        mine = record if name == 'clip' else record_of(ours, name)
        again = record_of(theirs, name)
        for ms in (0, 100, 500, 700, 29000 / 30):
            first, second = drawn(engine, ours, mine, ms, 2), drawn(engine, theirs, again, ms, 2)
            first[:, :, :3] = first[:, :, :3] * first[:, :, 3:] // 255      # colours under clear pixels mean nothing
            second[:, :, :3] = second[:, :, :3] * second[:, :, 3:] // 255
            assert first[:, :, 3].any()
            assert np.abs(first - second).mean() < .5, (name, ms)     # a slot's alpha is one of 255 there
        if name == 'clip':
            assert np.abs(drawn(engine, ours, mine, 0, 2) - drawn(engine, ours, mine, 700, 2)).mean() > 1
