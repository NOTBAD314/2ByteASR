"""The parts of a puppet and the changes the tools make (``puppet/rig.py``): what each function returns and refuses,
that nothing handed in is changed, and that every document it makes is valid."""
from __future__ import annotations

import copy
import json
import math
import random
import re
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.puppet import physics, picture, rig
from twobyteasr.puppet.document import PIN_KINDS, digest, new_document, validate
from twobyteasr.puppet.pose import carried, pose_at
from twobyteasr.puppet.rig import RigError

ROOT = Path(__file__).resolve().parents[1]
SIDE = 1000
SPACING = 31.02                             # of a 1000 x 1000 picture's mesh: sqrt(2 * 1000 * 1000 / (sqrt(3) * 1200))
RECORD = {'id': 'p', 'doc': 'a' * 64, 'fps': 30.}
HAIR = [(700, 200), (700, 700)]


def bare(width=SIDE, height=SIDE) -> dict:
    return new_document(puppet_id='p', name='木偶', width=width, height=height, texture_sha='a' * 64)


def build(*steps, document=None):
    """(the document after the steps, their part ids); a step is (kind, at) or ('chain', stroke[, preset])."""
    out, ids = document or bare(), []
    for kind, at, *more in steps:
        if kind == 'chain':
            out, part = rig.add_chain(out, at, name='头发', preset=(more or ['breeze'])[0])
        else:
            out, part = rig.add_pin(out, kind, at, name=kind)
        ids.append(part)
        validate(out)
    return out, ids


def puppet():
    """A head that bends, hair that sways and follows it, an ear, a fixed foot far below."""
    return build(('bend', (500, 300)), ('chain', HAIR), ('position', (300, 250)), ('fixed', (500, 950)))


def by_id(document, record=None) -> dict:
    return {part.id: part for part in rig.parts(document, record or RECORD)}


def frozen(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


@pytest.fixture(autouse=True)
def nothing_given_is_changed(monkeypatch):
    """Every function of the module is watched: what goes in must come out of the call as it was."""
    for name in ('parts', 'drawn_document', 'min_gap', 'check_spot', 'add_pin', 'add_chain', 'remove', 'renamed',
                 'switched', 'following', 'with_preset', 'feel', 'with_feel', 'handles', 'dragged', 'root_dragged',
                 'key_moved', 'key_removed', 'cleared', 'keyed', 'own_values', 'unrooted', 'part_of'):
        def watched(*args, _call=getattr(rig, name), _name=name, **kwargs):
            given = [value for value in (*args, *kwargs.values()) if isinstance(value, (dict, list))]
            before = [frozen(value) for value in given]
            try:
                return _call(*args, **kwargs)
            finally:
                assert [frozen(value) for value in given] == before, f'{_name} changed what it was given'
        monkeypatch.setattr(rig, name, watched)


def refused(code, call, *args, **kwargs):
    with pytest.raises(RigError) as caught:
        call(*args, **kwargs)
    assert caught.value.code == code


# ---------------------------------------------------------------- parts

def test_the_parts_of_a_puppet_in_the_order_they_were_added():
    document, (head, hair, ear, foot) = puppet()
    assert (head, hair, ear, foot) == ('pin:q0', 'chain:c1', 'pin:q2', 'pin:q3')
    found = rig.parts(document, RECORD)
    assert [(part.id, part.kind, part.name, part.colour) for part in found] == [
        (head, 'bend', 'bend', 0), (hair, 'chain', '头发', 1), (ear, 'position', 'position', 2),
        (foot, 'fixed', 'fixed', 3)]
    assert found[1].pins == ('c1_0', 'c1_1', 'c1_2') and found[0].pins == ('q0',)
    assert (found[1].preset, found[1].changed, found[1].baked, found[1].off) == ('breeze', False, False, False)
    assert found[0].preset is None and not found[0].changed
    assert [part.follow for part in found] == [None, head, head, None]
    assert all(part.key_times == () for part in found)


def test_colours_stay_when_a_part_goes_and_new_ones_do_not_take_an_id_in_use():
    document, ids = build(*[('position', (60 + 90 * k, 500)) for k in range(10)])
    assert [part.colour for part in rig.parts(document, RECORD)] == [0, 1, 2, 3, 4, 5, 6, 7, 0, 1]
    less, _record = rig.remove(document, RECORD, ids[3])
    assert [part.colour for part in rig.parts(less, RECORD)] == [0, 1, 2, 4, 5, 6, 7, 0, 1]
    _more, new = rig.add_pin(less, 'position', (500, 100), name='')
    assert new == 'pin:q10'


def test_documents_made_elsewhere_have_parts_too():
    document = bare()
    document['meshes'] = [{'id': 'body', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                           'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 20, 'simplify': 1}}]
    document['pins'] = [{'id': name, 'mesh': 'body', 'position': [100 * k, 100], 'kind': 'position'}
                        for k, name in enumerate(('root', 'tip', 'alone'), 1)]
    document['chains'] = [{'id': 'bones', 'name': 'b', 'kind': 'bones', 'nodes': ['x', 'y']},
                          {'id': 'sway', 'name': 's', 'kind': 'pins', 'nodes': ['root', 'tip'], 'preset': 'skirt',
                           'seed': 1}]
    document = validate(document)
    assert [(part.id, part.colour) for part in rig.parts(document, RECORD)] == [('chain:sway', 0), ('pin:alone', 1)]
    assert rig.min_gap(document, 'position') == pytest.approx(20 * rig.RING)
    out, part = rig.add_pin(document, 'bend', (500, 500), name='')
    assert part == 'pin:q0' and out['pins'][-1]['mesh'] == 'body' and len(out['meshes']) == 1
    stored = copy.deepcopy(document)                            # a mesh kept with its vertices instead
    stored['meshes'][0].update(vertices=[0, 0, 30, 0, 0, 40], uvs=[0, 0, 1, 0, 0, 1], triangles=[0, 1, 2])
    assert rig.min_gap(validate(stored), 'bend') == pytest.approx(40 * rig.RINGS)


def test_key_times_are_the_parts_own_and_not_the_baked_ones():
    document, (head, hair, _ear, _foot) = puppet()
    record = dict(RECORD, keys={'pin:q0.rotation': [[40, 3, 'linear'], [10, 1, 'linear']], 'pin:q0.x': [[40, 500, 'linear']],
                                'pin:c1_0.x': [[0, 700, 'linear']], 'pin:c1_2.x': [[33, 1, 'linear'], [67, 2, 'linear']],
                                'root.x': [[999, 1, 'linear']]})
    parts = by_id(document, record)
    assert parts[head].key_times == (10, 40) and parts[hair].key_times == (0, 33, 67)
    parts = by_id(document, dict(record, baked=['c1']))
    assert parts[hair].baked and parts[hair].key_times == (0,) and not parts[head].baked


# ---------------------------------------------------------------- adding

@pytest.mark.parametrize('width, height, spacing, simplify', [
    (1000, 1000, SPACING, 1), (16, 16, 4, 1), (4096, 4096, 127.06, 2), (4096, 64, 15.88, 2)])
def test_the_first_part_makes_the_mesh(width, height, spacing, simplify):
    document = bare(width, height)
    out, _part = rig.add_pin(document, 'position', (width / 2, height / 2), name='一')
    assert out['meshes'] == [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [], 'generator': {
        'kind': 'alpha_contour', 'threshold': 1, 'spacing': spacing, 'simplify': simplify}}]
    assert out['pins'] == [{'id': 'q0', 'mesh': 'm0', 'position': [width / 2, height / 2], 'kind': 'position', 'name': '一'}]
    assert document['meshes'] == []


def disc(**specks) -> np.ndarray:
    """A round picture, 1000 x 1000, and single pixels around it: ``share`` of them, alpha ``low`` to ``high``."""
    y, x = np.mgrid[0:SIDE, 0:SIDE]
    alpha = np.where(np.hypot(x - 500, y - 500) < 350, 255, 0)
    if specks:
        rnd = np.random.default_rng(1)
        stray = rnd.random(alpha.shape) < specks['share']
        alpha = np.maximum(alpha, stray * rnd.integers(specks['low'], specks['high'] + 1, alpha.shape))
    return alpha.astype(np.uint8)


def threshold(document) -> int:
    return document['meshes'][0]['generator']['threshold']


@pytest.mark.parametrize('share, low, high, expected', [
    (.001, 1, 5, 1), (.01, 1, 5, 8), (.05, 1, 5, 8), (.01, 1, 2, 4), (.01, 20, 20, 32), (.0005, 255, 255, 1)])
def test_stray_pixels_raise_the_threshold_as_far_as_they_must(share, low, high, expected):
    alpha = disc(share=share, low=low, high=high)
    pinned, _part = rig.add_pin(bare(), 'bend', (500, 500), name='', alpha=alpha)
    chained, _part = rig.add_chain(bare(), [(400, 500), (600, 500)], name='', alpha=alpha)
    assert threshold(pinned) == threshold(chained) == expected


def test_an_ordinary_picture_is_meshed_down_to_the_faintest_pixel():
    image = np.full((SIDE, SIDE, 4), disc()[..., None])         # alpha as a view into a picture
    image[480:520, 840:960] = np.linspace(255, 0, 120, dtype=np.uint8)[:, None]
    made = [rig.add_pin(bare(), 'bend', (500, 500), name='', alpha=alpha)[0] for alpha in (None, image[..., 3])]
    assert frozen(made[0]) == frozen(made[1]) and threshold(made[0]) == 1


@pytest.mark.parametrize('alpha', [255, 40, 3])
def test_a_picture_in_too_many_pieces_takes_no_part(alpha):
    stars = np.zeros((SIDE, SIDE), np.uint8)
    stars[::10, ::10] = alpha
    refused('scattered', rig.check_spot, bare(), 'bend', (500, 500), stars)
    refused('scattered', rig.add_pin, bare(), 'bend', (500, 500), name='', alpha=stars)
    refused('scattered', rig.add_chain, bare(), [(400, 500), (600, 500)], name='', alpha=stars)
    refused('outside', rig.add_pin, bare(), 'bend', (500, 500), name='', alpha=np.zeros_like(stars))


def test_the_very_first_pin_sits_where_its_own_mesh_will_be():
    """A speck the threshold leaves out is no place for a pin, before the mesh is there and after."""
    alpha = disc(share=.01, low=1, high=5)
    row, column = np.argwhere(alpha[:100, :100])[0]
    first, _part = rig.add_pin(bare(), 'bend', (500, 500), name='', alpha=alpha)
    for document in (bare(), first):
        refused('outside', rig.check_spot, document, 'position', (column + .5, row + .5), alpha)
        assert rig.check_spot(document, 'position', (140, 500.5), alpha) == (151.5, 500.5)
        chained, _part = rig.add_chain(document, [(140, 500.5), (300, 500.5)], name='', alpha=alpha)
        assert chained['pins'][-3]['position'] == [151.5, 500.5]


def test_the_threshold_is_chosen_once():
    speckled, clean = disc(share=.01, low=1, high=5), disc()
    for first, then, expected in ((speckled, clean, 8), (clean, speckled, 1)):
        document, _part = rig.add_pin(bare(), 'bend', (500, 500), name='', alpha=first)
        document, _part = rig.add_pin(document, 'bend', (300, 500), name='', alpha=then)
        assert threshold(document) == expected and len(document['meshes']) == 1


def test_one_alpha_is_counted_once_however_often_a_tool_asks(monkeypatch):
    stars = np.zeros((SIDE, SIDE), np.uint8)
    stars[::10, ::10] = 255
    calls, count = [], rig._lowest_threshold
    monkeypatch.setattr(rig, '_lowest_threshold', lambda *args: calls.append(1) or count(*args))
    alpha = disc(share=.01, low=1, high=5)
    for x in range(400, 600, 10):
        assert rig.check_spot(bare(), 'bend', (x, 500), alpha) == (x, 500)
    assert len(calls) == 1
    for _again in range(3):
        refused('scattered', rig.check_spot, bare(), 'bend', (500, 500), stars)
    assert len(calls) == 2
    assert threshold(rig.add_pin(bare(), 'bend', (500, 500), name='', alpha=alpha.copy())[0]) == 8 and len(calls) == 3


def test_a_chain_is_the_stroke_in_equal_steps():
    document, (hair,) = build(('chain', [(100, 100), (100, 500), (400, 500)]))          # an L, 700 long
    chain, = document['chains']
    assert chain == {'id': 'c0', 'name': '头发', 'kind': 'pins', 'nodes': [f'c0_{k}' for k in range(4)],
                     'preset': 'breeze', 'seed': 0}
    assert hair == 'chain:c0' and {pin['kind'] for pin in document['pins']} == {'position'}
    assert [pin['position'] for pin in document['pins']] == [
        [100, 100], pytest.approx([100, 333.333], abs=1e-3), pytest.approx([166.667, 500], abs=1e-3), [400, 500]]


@pytest.mark.parametrize('length, nodes', [(60, 3), (400, 3), (600, 4), (850, 5), (960, 6)])
def test_longer_strokes_have_more_nodes(length, nodes):
    document, _ids = build(('chain', [(20, 500), (20 + length, 500)]))
    assert len(document['chains'][0]['nodes']) == nodes == min(6, max(3, round(length / (.12 * math.hypot(1000, 1000)))))


def test_a_short_stroke_has_two_nodes_and_a_shorter_one_none():
    gap = rig.min_gap(bare(), 'chain', 'position')
    assert gap == pytest.approx(SPACING / 2)
    document, _ids = build(('chain', [(500, 500), (500 + 1.5 * gap, 500)]))
    assert len(document['chains'][0]['nodes']) == 2
    refused('too_short', rig.add_chain, bare(), [(500, 500), (500 + .9 * gap, 500)], name='')
    back_and_forth = [(500, 500), (500 + .9 * gap, 500), (500, 500)]
    refused('too_short', rig.add_chain, bare(), back_and_forth, name='')
    for stroke in ([], [(500, 500)], [(500, 500)] * 5, [(0, 0), (math.inf, 0)], [(math.nan, 0), (9, 9)]):
        refused('too_short', rig.add_chain, bare(), stroke, name='')


def test_kinds_and_presets_that_do_not_exist():
    with pytest.raises(ValueError, match='chain'):
        rig.add_pin(bare(), 'chain', (5, 5), name='')
    with pytest.raises(ValueError, match='storm'):
        rig.add_chain(bare(), HAIR, name='', preset='storm')


@pytest.mark.parametrize('first', [*PIN_KINDS, 'chain'])
@pytest.mark.parametrize('second', [*PIN_KINDS, 'chain'])
def test_pins_keep_their_distance(first, second):
    """Just inside the least distance it is refused, just outside it fits."""
    document, _ids = build((first, (300, 300)) if first != 'chain' else ('chain', [(300, 300), (200, 300)]))
    gap = rig.min_gap(document, second, 'position' if first == 'chain' else first)
    bends = [first, second].count('bend')
    assert gap == pytest.approx(SPACING * (rig.APART, rig.RING, rig.RINGS)[bends])
    assert gap <= rig.min_gap(document, second)                 # without the other kind: the most it can be
    for distance, fits in ((gap - .01, False), (gap + .01, True)):
        at = 300 + distance, 300
        call = ((lambda: rig.add_chain(document, [at, (at[0] + 100, 300)], name='')) if second == 'chain'
                else (lambda: rig.add_pin(document, second, at, name='')))
        if fits:
            validate(call()[0])
        else:
            refused('too_close', call)
            refused('too_close', rig.check_spot, document, second, at)


def test_a_switched_off_pin_still_takes_its_place():
    document, (head,) = build(('bend', (300, 300)))
    refused('too_close', rig.add_pin, rig.switched(document, head, True), 'bend', (330, 300), name='')


def test_a_spot_beside_the_picture_goes_to_the_nearest_visible_pixel():
    alpha = np.zeros((SIDE, SIDE), np.uint8)
    alpha[200:400, 300:500] = 255
    alpha[200, 300] = 1                                         # hardly visible is visible: the mesh covers it
    check = rig.check_spot
    assert check(bare(), 'position', (350.25, 250.5), alpha) == (350.25, 250.5)
    assert check(bare(), 'position', (290, 300.5), alpha) == (300.5, 300.5)
    assert check(bare(), 'position', (295, 195), alpha) == (300.5, 200.5)
    assert check(bare(), 'position', (499.99, 399.99), alpha) == (499.99, 399.99)
    assert check(bare(), 'position', (523, 300.5), alpha) == (499.5, 300.5)             # 23.5 away
    refused('outside', check, bare(), 'position', (525, 300.5), alpha)                  # 25.5
    refused('outside', check, bare(), 'position', (900, 900), alpha)
    refused('outside', check, bare(), 'position', (math.nan, 5), alpha)
    refused('outside', check, bare(), 'position', (9e9, 5), alpha)
    refused('outside', rig.add_chain, bare(), [(310, 300), (900, 300)], name='', alpha=alpha)
    out, _part = rig.add_chain(bare(), [(310, 300), (515, 300)], name='', alpha=alpha)
    assert out['pins'][-1]['position'] == [499.5, 299.5]


def test_the_reach_grows_with_a_large_picture():
    alpha = np.zeros((4000, 4000), np.uint8)
    alpha[:, :1000] = 9
    assert rig.check_spot(bare(4000, 4000), 'fixed', (1058, 2000), alpha)[0] == 999.5   # 1.5 % of 4000 is 60
    refused('outside', rig.check_spot, bare(4000, 4000), 'fixed', (1061, 2000), alpha)


def test_a_picture_without_alpha_is_visible_up_to_its_edge():
    assert rig.check_spot(bare(), 'position', (0, 1000)) == (0, 1000)
    assert rig.check_spot(bare(), 'position', (-20, 500)) == (0, 500)
    refused('outside', rig.check_spot, bare(), 'position', (-25, 500))


def test_an_alpha_of_another_size_is_scaled_and_its_edge_not_trusted():
    small = np.zeros((100, 250), np.uint8)                      # 4 canvas px a column, 10 a row
    small[20:40, 100:150] = 255
    assert rig.check_spot(bare(), 'position', (500, 300), small) == (500, 300)
    assert rig.check_spot(bare(), 'position', (401, 303), small) == (406, 305)          # the second visible column
    assert rig.check_spot(bare(), 'position', (2, 2), np.full((7, 9), 1, np.uint8)) == (2, 2)
    refused('outside', rig.check_spot, bare(), 'position', (2, 2), np.zeros((7, 9), np.uint8))


# ---------------------------------------------------------------- following

def test_what_is_added_goes_with_the_nearest_bend_pin():
    document, (head, hair, ear, foot) = puppet()
    parts = by_id(document)
    assert (parts[hair].follow, parts[ear].follow, parts[head].follow, parts[foot].follow) == (head, head, None, None)
    assert document['chains'][0]['follow'] == 'q0' and not any('follow_by' in item for item in
                                                               document['pins'] + document['chains'])


def test_a_nearer_fixed_pin_means_nothing_is_followed():
    document, (_head, _foot, sock) = build(('bend', (500, 100)), ('fixed', (500, 900)), ('position', (600, 800)))
    assert by_id(document)[sock].follow is None and 'follow' not in document['pins'][-1]


def test_what_follows_something_keeps_it_when_a_nearer_pin_comes():
    document, (head, hair, ear, _foot) = puppet()
    more, neck = rig.add_pin(document, 'bend', (700, 350), name='')             # nearer to the hair than the head
    more, _nail = rig.add_pin(more, 'fixed', (300, 400), name='')               # nearer to the ear
    more, bow = rig.add_pin(more, 'position', (800, 380), name='')
    parts = by_id(validate(more))
    assert (parts[hair].follow, parts[ear].follow, parts[bow].follow) == (head, head, neck)
    for part in (head, neck):                                                   # switching changes nobody's
        off = rig.switched(more, part, True)
        assert [found.follow for found in by_id(off).values()] == [found.follow for found in parts.values()]
        assert digest(rig.switched(off, part, False)) == digest(more)


def test_followers_of_a_pin_that_is_removed_choose_again():
    document, (head, hair, ear, _foot) = puppet()
    document, neck = rig.add_pin(document, 'bend', (640, 360), name='')
    document, knee = rig.add_pin(document, 'bend', (650, 900), name='')
    document, sock = rig.add_pin(document, 'position', (760, 900), name='')
    assert by_id(document)[sock].follow == knee
    gone, _record = rig.remove(document, RECORD, head)
    parts = by_id(validate(gone))
    assert (parts[hair].follow, parts[ear].follow, parts[sock].follow) == (neck, neck, knee)
    pinned, _nail = rig.add_pin(document, 'fixed', (300, 400), name='')
    gone, _record = rig.remove(pinned, RECORD, head)                            # the nail is the nearest now
    assert by_id(validate(gone))[ear].follow is None
    for part in (neck, knee):
        gone, _record = rig.remove(gone, RECORD, part)
    assert {part.follow for part in by_id(validate(gone)).values()} == {None}


def test_what_follows_nothing_yet_takes_to_a_new_bend_pin_if_it_is_the_nearest():
    document, (ear, hair, nail) = build(('position', (300, 250)), ('chain', HAIR), ('fixed', (760, 240)))
    document = rig.following(document, ear, None)
    document, sock = rig.add_pin(document, 'position', (500, 900), name='')
    document, head = rig.add_pin(document, 'bend', (500, 500), name='')
    parts = by_id(validate(document))
    assert parts[sock].follow == head                           # nothing was there for it to follow
    assert parts[ear].follow is None and parts[hair].follow is None             # a person's word; a nearer nail
    without, _record = rig.remove(document, RECORD, nail)
    without, _knee = rig.add_pin(without, 'bend', (500, 750), name='')
    assert by_id(without)[hair].follow is None                  # the head is nearer than the new pin: it may have moved


def test_adding_a_part_never_moves_the_picture():
    """Random puppets in motion, with pins switched off, removed and followed by hand: every pin there was has the
    same pose at any time, to the last bit, once a part is added."""
    rnd, added, followed = random.Random(5), 0, 0
    for _round in range(120):
        document, record = bare(), dict(RECORD)
        for _step in range(14):
            known = [part.id for part in rig.parts(document, record)]
            what = rnd.choice(('add', 'add', 'add', 'remove', 'switch', 'follow')) if known else 'add'
            at = [(rnd.uniform(0, SIDE), rnd.uniform(0, SIDE)) for _k in range(3)]
            before = document
            try:
                if what == 'add':
                    kind = rnd.choice((*PIN_KINDS, 'bend', 'chain'))
                    document = (rig.add_chain(document, at, name='') if kind == 'chain' else
                                rig.add_pin(document, kind, at[0], name=''))[0]
                elif what == 'remove':
                    document, record = rig.remove(document, record, rnd.choice(known))
                elif what == 'switch':
                    document = rig.switched(document, rnd.choice(known), rnd.random() < .6)
                else:
                    document = rig.following(document, rnd.choice(known), rnd.choice([None, *known]))
            except RigError:
                continue
            if what == 'add':
                added += 1
                followed += sum(a != b for a, b in zip(before['pins'] + before['chains'],
                                                       document['pins'][:len(before['pins'])] + document['chains']))
                for ms in (0, 333, 900):
                    was, now = (pose_at(rig.drawn_document(doc), record, ms)['pins'] for doc in (before, document))
                    assert {pin['id']: now.get(pin['id']) for pin in before['pins']} == {
                        pin['id']: was.get(pin['id']) for pin in before['pins']}
            for part in rig.parts(document, record):
                if not part.off and part.kind != 'fixed' and rnd.random() < .5:
                    turn = {'rotation': rnd.uniform(-90, 90)} if part.kind == 'bend' else {}
                    record = rig.dragged(document, record, part.id, rnd.randrange(900), to=at[1], **turn)
    assert added > 500 and followed > 20, (added, followed)


def test_what_a_person_chose_stays():
    document, (head, hair, ear, foot) = puppet()
    nobody = rig.following(document, ear, None)
    assert 'follow' not in nobody['pins'][-2] and nobody['pins'][-2]['follow_by'] == 'user'
    nobody, neck = rig.add_pin(nobody, 'bend', (300, 400), name='')
    assert by_id(nobody)[ear].follow is None and by_id(nobody)[hair].follow == head
    chosen = rig.following(document, hair, ear)
    chosen, neck = rig.add_pin(chosen, 'bend', (700, 350), name='')
    assert by_id(chosen)[hair].follow == ear
    chain = chosen['chains'][0]
    assert (chain['follow'], chain['follow_by']) == ('q2', 'user')
    without, _record = rig.remove(chosen, RECORD, ear)          # the pin chosen is gone: automatic again
    assert by_id(without)[hair].follow == neck and 'follow_by' not in without['chains'][0]
    validate(rig.following(chosen, hair, None))


def test_what_cannot_be_followed():
    document, (head, hair, ear, foot) = puppet()
    refused('cycle', rig.following, document, head, ear)        # the ear goes with the head
    refused('cycle', rig.following, document, ear, ear)
    refused('unfollowable', rig.following, document, ear, foot)
    refused('unfollowable', rig.following, document, foot, head)
    refused('unfollowable', rig.following, document, ear, hair)
    refused('missing', rig.following, document, ear, 'pin:c1_1')
    refused('missing', rig.following, document, ear, 'pin:nobody')
    refused('missing', rig.following, document, 'pin:c1_0', head)
    assert validate(rig.following(document, foot, None))


def test_following_chosen_by_hand_never_makes_the_automatic_one_lead_round():
    """The head is made to follow a free ear; the hair and the ear must not follow the head in return."""
    document, (head, neck, ear) = build(('bend', (500, 300)), ('bend', (350, 400)), ('position', (270, 380)))
    document = rig.following(document, head, ear)
    assert (by_id(document)[ear].follow, by_id(document)[head].follow) == (neck, ear)
    document, _record = rig.remove(document, RECORD, neck)      # the ear chooses again, and the head is all there is
    assert by_id(validate(document))[ear].follow is None and by_id(document)[head].follow == ear


# ---------------------------------------------------------------- the list's other actions

def test_removing_takes_the_keys_and_the_baked_mark_along():
    document, (head, hair, ear, _foot) = puppet()
    keys = {f'pin:{pin}.{field}': [[0, 1, 'linear']] for pin in ('q0', 'c1_0', 'c1_2', 'q2') for field in ('x', 'rotation')}
    record = dict(RECORD, keys={**keys, 'root.x': [[0, 1, 'linear']]}, baked=['c1', 'other'])
    less, left = rig.remove(document, record, hair)
    assert less['chains'] == [] and [pin['id'] for pin in less['pins']] == ['q0', 'q2', 'q3']
    assert set(left['keys']) == {'pin:q0.x', 'pin:q0.rotation', 'pin:q2.x', 'pin:q2.rotation', 'root.x'}
    assert left['baked'] == ['other'] and left['id'] == 'p'
    _less, left = rig.remove(document, dict(record, keys=keys, baked=['c1']), hair)
    assert 'baked' not in left
    alone, part = rig.add_pin(bare(), 'bend', (500, 500), name='')
    empty, left = rig.remove(alone, dict(RECORD, keys={'pin:q0.x': [[0, 1, 'linear']]}), part)
    assert left == RECORD and empty['pins'] == [] and empty['meshes'] == alone['meshes']
    for call in (rig.remove, rig.part_of, rig.cleared):
        refused('missing', call, document, record, 'pin:nobody')
    refused('missing', rig.remove, document, record, 'pin:c1_1')


def test_renaming_and_switching():
    document, (head, hair, _ear, _foot) = puppet()
    assert by_id(rig.renamed(document, hair, '刘海'))[hair].name == '刘海'
    assert by_id(rig.renamed(document, head, '头'))[head].name == '头'
    off = rig.switched(document, hair, True)
    assert off['chains'][0]['off'] is True and by_id(off)[hair].off
    assert digest(validate(rig.switched(off, hair, False))) == digest(validate(document))
    for part in ('chain:c9', 'pin:c1_0', 'nonsense', ''):
        refused('missing', rig.renamed, document, part, 'x')
        refused('missing', rig.switched, document, part, True)


def test_what_is_drawn():
    document, (head, hair, ear, _foot) = puppet()
    assert rig.drawn_document(document) is document
    bald = rig.drawn_document(rig.switched(document, hair, True))
    assert bald['chains'] == [] and [pin['id'] for pin in bald['pins']] == ['q0', 'q2', 'q3']
    headless = rig.drawn_document(rig.switched(rig.following(document, hair, head), head, True))
    assert [pin['id'] for pin in headless['pins']] == ['c1_0', 'c1_1', 'c1_2', 'q2', 'q3']
    assert 'follow' not in headless['chains'][0] and 'follow_by' not in headless['chains'][0]
    for made in (bald, headless):
        validate(made)
        assert rig.drawn_document(made) is made
    shared = copy.deepcopy(document)                            # two chains from one root, as an import may have
    shared['chains'].append({**shared['chains'][0], 'id': 'c7', 'nodes': ['c1_0', 'q2'], 'seed': 7})
    shared['pins'][4].pop('follow')
    assert [pin['id'] for pin in rig.drawn_document(validate(rig.switched(shared, hair, True)))['pins']] == [
        'q0', 'c1_0', 'q2', 'q3']


# ---------------------------------------------------------------- how a chain sways

def test_the_presets_are_the_engines():
    text = (ROOT / 'puppet' / 'engine' / 'presets.ts').read_text(encoding='utf-8')
    table = re.search(r'export const PRESETS: .*?\{\n(.*?)\n\}\);', text, re.S)[1]
    rows = {name: json.loads(f'[{numbers}]') for name, numbers in re.findall(r'(\w+): preset\((.*?)\),', table)}
    assert tuple(rows) == physics.PRESET_IDS == tuple(rig.PRESETS)
    for name, (stiffness, damping, wind, breath, stretch, falloff, settle_s) in rows.items():
        assert rig.PRESETS[name] == {
            'stiffness': stiffness, 'damping': damping, 'gravity': 0,
            'wind': dict(zip(('strength', 'direction', 'frequency', 'gust'), wind)),
            'breath': dict(zip(('period_s', 'amplitude'), breath)),
            'stretch': stretch, 'falloff': falloff, 'settle_s': settle_s}, name
    assert re.search(r'gravity: 0\b', text)


def test_a_chain_with_only_a_preset_shows_the_presets_numbers():
    document, (_head, hair, ear, _foot) = puppet()
    shown = rig.feel(document, hair)
    assert shown == {'soft': pytest.approx(math.log(120 / 2000) / math.log(.01)),
                     'bounce': pytest.approx((1.2 - 16 / (2 * math.sqrt(120))) / 1.1),
                     'wind': pytest.approx(math.sqrt(4 / 40)), 'wind_left': False}
    breath = rig.feel(rig.with_preset(document, hair, 'breath'), hair)
    assert set(breath) == {'soft', 'bounce', 'depth', 'period'} and (breath['depth'], breath['period']) == (.03, 4)
    for preset in physics.PRESET_IDS:
        assert 0 <= rig.feel(rig.with_preset(document, hair, preset), hair)['bounce'] <= 1
    refused('missing', rig.feel, document, ear)
    refused('missing', rig.with_feel, document, ear, soft=1)
    refused('missing', rig.with_preset, document, ear, 'gale')
    with pytest.raises(ValueError, match='storm'):
        rig.with_preset(document, hair, 'storm')
    with pytest.raises(ValueError, match='speed'):
        rig.with_feel(document, hair, speed=1)


def test_the_feel_and_the_numbers_are_exact_both_ways():
    document, (_head, hair, *_rest) = puppet()
    rnd = random.Random(5)
    for _round in range(200):
        want = {'soft': rnd.uniform(.1, 1), 'bounce': rnd.random(), 'wind': rnd.random(), 'wind_left': rnd.random() < .5}
        made = rig.with_feel(document, hair, **want)
        params = validate(made)['chains'][0]['params']
        assert params['stiffness'] == pytest.approx(2000 * .01 ** want['soft'], rel=1e-9)
        assert params['damping'] == pytest.approx(
            min(100, max(.1, 2 * (1.2 - 1.1 * want['bounce']) * math.sqrt(params['stiffness']))), rel=1e-9)
        assert params['wind']['strength'] == pytest.approx(40 * want['wind'] ** 2, rel=1e-9)
        if params['damping'] < 100:
            assert rig.feel(made, hair) == pytest.approx(want, abs=1e-9)
    ends = [rig.with_feel(document, hair, soft=soft)['chains'][0]['params']['stiffness'] for soft in (-1, 0, 1, 2)]
    assert ends == pytest.approx([2000, 2000, 20, 20])


def test_softer_keeps_the_bounce_shown():
    document, (_head, hair, *_rest) = puppet()
    for preset in ('breeze', 'ahoge', 'breath'):
        chosen = rig.with_preset(document, hair, preset)
        bounce = rig.feel(chosen, hair)['bounce']
        for soft in (.3, .6, 1):
            made = rig.with_feel(chosen, hair, soft=soft)
            assert rig.feel(made, hair)['bounce'] == pytest.approx(bounce, abs=1e-9)
            assert rig.feel(made, hair)['soft'] == pytest.approx(soft, abs=1e-9)
            assert set(made['chains'][0]['params']) == {'stiffness', 'damping'}          # nothing else was touched


def test_wind_and_breath():
    document, (_head, hair, *_rest) = puppet()
    calm = rig.with_preset(document, hair, 'long_hair')
    windy = validate(rig.with_feel(calm, hair, wind=.5))
    assert windy['chains'][0]['params'] == {'wind': {'strength': 10, 'frequency': .7, 'gust': .7}}
    left = rig.with_feel(windy, hair, wind_left=True)
    assert rig.feel(left, hair)['wind_left'] and left['chains'][0]['params']['wind']['direction'] == math.pi
    assert not rig.feel(rig.with_feel(left, hair, wind_left=False), hair)['wind_left']
    assert rig.with_feel(document, hair, wind=.5)['chains'][0]['params'] == {'wind': {'strength': 10}}
    breath = validate(rig.with_feel(rig.with_preset(document, hair, 'breath'), hair, depth=.9, period=.1))
    assert breath['chains'][0]['params'] == {'breath': {'amplitude': .5, 'period_s': .5}}
    assert rig.feel(breath, hair)['depth'] == .5


def test_a_chain_says_when_it_left_its_preset():
    document, (_head, hair, *_rest) = puppet()
    def changed(made):
        return by_id(made)[hair].changed
    softer = rig.with_feel(document, hair, soft=.9)
    assert changed(softer) and not changed(document)
    back = rig.with_preset(softer, hair, 'breeze')
    assert not changed(back) and digest(validate(back)) == digest(validate(document))
    shown = rig.feel(document, hair)
    assert not changed(rig.with_feel(softer, hair, soft=shown['soft'], bounce=shown['bounce']))     # dragged back
    calm = rig.with_preset(document, hair, 'ahoge')
    assert not changed(rig.with_feel(rig.with_feel(calm, hair, wind=.5), hair, wind=0))
    assert not changed(rig.with_feel(calm, hair, wind_left=True))                       # no wind, so no direction
    assert changed(rig.with_feel(document, hair, wind_left=True))


# ---------------------------------------------------------------- handles and dragging

KEYS = {'pin:q0.rotation': [[0, 0, 'linear'], [1000, 40, 'ease-in']], 'pin:q0.scale': [[0, 1.3, 'linear']],
        'pin:q0.x': [[500, 480, 'linear']], 'pin:c1_1.x': [[0, 690, 'linear']],
        'root.x': [[0, 12, 'linear']], 'root.y': [[0, -30, 'linear']], 'root.rotation': [[0, -25, 'linear']],
        'root.scale': [[0, .8, 'linear'], [900, 1.5, 'linear']]}


def test_handles_at_rest_are_the_rest_positions():
    document, _ids = puppet()
    found = rig.handles(document, RECORD, 0)
    assert found['root'] == (500, 500, 0, 1)
    assert {name: at for name, at in found.items() if name != 'root'} == {
        pin['id']: (*pin['position'], 0, 1) for pin in document['pins']}


def test_handles_are_followed_and_then_moved_with_the_whole_puppet():
    document, _ids = puppet()
    record = dict(RECORD, keys=KEYS)
    pose = pose_at(document, record, 700)
    found = rig.handles(document, record, 700)
    root = pose['root']
    moved = {'x': 500 + root['x'], 'y': 500 + root['y'], 'rotation': root['rotation'], 'scale': root['scale']}
    assert found['root'] == pytest.approx((moved['x'], moved['y'], -25, root['scale']))
    for name in ('q0', 'c1_0', 'c1_1', 'q2'):                   # p -> c + s R(r) (p - c) + (x, y), about the centre
        own = pose['pins'][name]
        assert found[name][:2] == pytest.approx(carried(moved, (500, 500), (own['x'], own['y'])))
        assert found[name][2] == pytest.approx(math.degrees(own['rotation']) - 25)
        assert found[name][3] == pytest.approx(own['scale'] * root['scale'])
    assert found['q3'][:2] == pytest.approx(carried(moved, (500, 500), (500, 950)))     # fixed in the puppet, not on screen
    assert rig.unrooted(document, record, 700, found['q3'][:2]) == pytest.approx((500, 950))
    off = rig.switched(document, 'pin:q2', True)
    assert set(rig.handles(off, record, 0)) == set(found) - {'q2'}


def test_a_dragged_pin_lands_where_it_is_let_go():
    """200 random puppets in motion: the handle is at ``to`` with the turn and scale asked, keys on that moment only."""
    rnd = random.Random(8)
    document, (head, _hair, ear, _foot) = puppet()
    for _round in range(200):
        keys = copy.deepcopy(KEYS)
        for rows in keys.values():
            for row in rows:
                row[1] *= rnd.uniform(.6, 1.4)
        record, ms, pin = dict(RECORD, keys=keys), rnd.randrange(1200), rnd.choice((head, ear))
        want = rnd.uniform(0, 1000), rnd.uniform(0, 1000), rnd.uniform(-300, 300), rnd.uniform(.2, 3)
        made = rig.dragged(document, record, pin, ms, to=want[:2], rotation=want[2], scale=want[3])
        name = pin.partition(':')[2]
        assert rig.handles(document, made, ms)[name] == pytest.approx(want, abs=1e-6)
        assert all([row[0] for row in made['keys'][f'pin:{name}.{field}']].count(ms) == 1 for field in
                   ('x', 'y', 'rotation', 'scale'))
        others = {key: rows for key, rows in made['keys'].items() if not key.startswith(f'pin:{name}.')}
        assert others == {key: rows for key, rows in keys.items() if not key.startswith(f'pin:{name}.')}


def test_dragging_writes_only_what_was_dragged():
    document, (head, _hair, ear, _foot) = puppet()
    made = rig.dragged(document, RECORD, head, 250.4, rotation=15)
    assert made == dict(RECORD, keys={'pin:q0.rotation': [[250, 15, 'linear']]})
    made = rig.dragged(document, made, ear, 250, to=(310, 240))
    assert set(made['keys']) == {'pin:q0.rotation', 'pin:q2.x', 'pin:q2.y'}
    assert type(made['keys']['pin:q2.x'][0][0]) is int


def test_a_key_already_there_keeps_its_curve():
    document, (head, *_rest) = puppet()
    record = dict(RECORD, keys={'pin:q0.x': [[0, 500, 'ease-in'], [400, 520, 'bezier:0.1,0.2,0.3,0.4']]})
    made = rig.dragged(document, record, head, 400, to=(530, 310))
    assert made['keys']['pin:q0.x'] == [[0, 500, 'ease-in'], [400, pytest.approx(530), 'bezier:0.1,0.2,0.3,0.4']]
    assert made['keys']['pin:q0.y'] == [[400, 310, 'linear']]
    made = rig.dragged(document, made, head, 200, to=(1, 2))
    assert [row[0] for row in made['keys']['pin:q0.x']] == [0, 200, 400]


def test_a_chain_is_dragged_whole_by_its_root_and_a_node_alone():
    document, (_head, hair, *_rest) = puppet()
    record = dict(RECORD, keys=KEYS)
    before = rig.handles(document, record, 600)
    to = before['c1_0'][0] + 40, before['c1_0'][1] - 25
    for pin in (None, 'c1_0'):
        after = rig.handles(document, rig.dragged(document, record, hair, 600, pin=pin, to=to), 600)
        for name in ('c1_0', 'c1_1', 'c1_2'):
            assert after[name][:2] == pytest.approx((before[name][0] + 40, before[name][1] - 25))
        assert after['q0'] == before['q0'] and after['q2'] == before['q2']
    after = rig.handles(document, rig.dragged(document, record, hair, 600, pin='c1_2', to=(5, 6)), 600)
    assert after['c1_2'][:2] == pytest.approx((5, 6)) and after['c1_0'] == before['c1_0'] and after['c1_1'] == before['c1_1']


def test_what_cannot_be_dragged():
    document, (head, hair, ear, foot) = puppet()
    refused('baked', rig.dragged, document, dict(RECORD, baked=['c1']), hair, 0, to=(1, 1))
    refused('missing', rig.dragged, document, RECORD, hair, 0, pin='q0', to=(1, 1))
    refused('missing', rig.dragged, document, RECORD, 'pin:c1_0', 0, to=(1, 1))
    refused('missing', rig.dragged, rig.switched(document, ear, True), RECORD, ear, 0, to=(1, 1))
    assert rig.dragged(document, RECORD, foot, 0, to=(1, 1), rotation=5) is RECORD
    with pytest.raises(ValueError, match='旋转'):
        rig.dragged(document, RECORD, hair, 0, rotation=5)
    with pytest.raises(ValueError):
        rig.dragged(document, RECORD, head, 0, to=(math.nan, 1))
    made = rig.dragged(document, RECORD, head, 0, scale=-4)
    assert rig.handles(document, made, 0)['q0'][3] == rig.LEAST_SCALE


def test_the_whole_puppet():
    document, _ids = puppet()
    made = rig.root_dragged(dict(RECORD, keys=KEYS), 300, x=50, rotation=10, scale=2)
    assert rig.handles(document, made, 300)['root'] == pytest.approx((550, 470, 10, 2))
    assert made['keys']['root.x'] == [[0, 12, 'linear'], [300, 50, 'linear']] and made['keys']['root.y'] == KEYS['root.y']
    assert rig.own_values(document, made, None, 300) == pytest.approx({'x': 50, 'y': -30, 'rotation': 10, 'scale': 2})


def test_own_values_are_the_stored_ones():
    document, _ids = puppet()
    record = dict(RECORD, keys=KEYS)
    assert rig.own_values(document, record, 'q2', 700) == {'x': 300, 'y': 250, 'rotation': 0, 'scale': 1}
    assert rig.own_values(document, record, 'q0', 1000) == pytest.approx({'x': 480, 'y': 300, 'rotation': 40, 'scale': 1.3})
    made = rig.keyed(record, 'q2', 700, rotation=12.5)
    assert rig.own_values(document, made, 'q2', 700)['rotation'] == pytest.approx(12.5)
    assert rig.own_values(document, RECORD, None, 0) == {'x': 0, 'y': 0, 'rotation': 0, 'scale': 1}
    refused('missing', rig.own_values, document, record, 'nobody', 0)
    with pytest.raises(ValueError, match='opacity'):
        rig.keyed(RECORD, 'q2', 0, opacity=1)


@pytest.mark.parametrize('fps', [24., 25., 29.97, 30., 60., 12.5])
def test_a_key_goes_where_the_frame_that_is_drawn_takes_it_from(fps):
    record = dict(RECORD, fps=fps)
    for ms in range(0, 3000, 7):
        drawn = physics.frame_ms(picture.frame_index(ms, fps), fps)
        found = rig.frame_time(record, ms)
        assert type(found) is int and drawn - 1 < found <= drawn                # never after the moment drawn
        assert rig.frame_time(record, found) == found and abs(found - ms) <= 500 / fps + 1
    assert rig.frame_time(RECORD, -50) == 0 and rig.frame_time({'id': 'p'}, 34) == 33


DAMAGED = [5, None, 'junk', {}, [], [None], [5], [[0, 1]], [[0, 1, 2]], [[None, 1, 'linear']], [['0', 1, 'linear']],
           [[0, 700, 'linear'], None, [400, 720, 'linear']], [[math.nan, 1, 'linear'], [200, 500, 'ease-in']]]


@pytest.mark.parametrize('rows', DAMAGED, ids=repr)
def test_damaged_keys_do_not_stop_the_tools(rows):
    """As ``pose_at`` passes over what it cannot read: the parts are listed, and a dragged pin lands."""
    document, (head, hair, _ear, _foot) = puppet()
    record = dict(RECORD, keys={'pin:q0.x': rows, 'pin:q0.rotation': [[100, 5, 'linear']], 'pin:c1_0.x': rows, 'root.x': rows})
    good = {row[0] for row in rows if isinstance(row, list) and len(row) == 3 and isinstance(row[0], int)
            and row[2] != 2} if isinstance(rows, list) else set()
    assert by_id(document, record)[head].key_times == tuple(sorted(good | {100}))
    for ms in (0, 300):
        assert rig.handles(document, record, ms)
        made = rig.dragged(document, record, head, ms, to=(410, 290), rotation=12)
        assert rig.handles(document, made, ms)['q0'] == pytest.approx((410, 290, 12, 1))
        made = rig.dragged(document, record, hair, ms, to=(600, 210))
        assert rig.handles(document, made, ms)['c1_0'][:2] == pytest.approx((600, 210))
        assert rig.root_dragged(record, ms, x=5)['keys']['root.x'][-1][0] >= ms
    assert rig.key_moved(record, ('q0',), 100, 250)['keys']['pin:q0.rotation'] == [[250, 5, 'linear']]
    assert 'pin:q0.rotation' not in rig.key_removed(record, ('q0',), 100)['keys']
    assert not any(name.startswith('pin:q0') for name in rig.cleared(document, record, head)['keys'])


@pytest.mark.parametrize('keys', [5, None, [], [['pin:q0.x', 1]], 'junk'], ids=repr)
def test_a_record_whose_keys_are_no_mapping(keys):
    document, (head, hair, _ear, _foot) = puppet()
    record = dict(RECORD, keys=keys)
    assert {part.key_times for part in rig.parts(document, record)} == {()}
    made = rig.dragged(document, record, head, 0, to=(410, 290))
    assert set(made['keys']) == {'pin:q0.x', 'pin:q0.y'} and rig.handles(document, made, 0)['q0'][:2] == (410, 290)
    assert rig.key_moved(record, ('q0',), 0, 5) == rig.cleared(document, record, hair) == RECORD
    assert rig.remove(document, record, head)[1] == RECORD


# ---------------------------------------------------------------- keys on the line

ROWS = {'pin:a.x': [[0, 1, 'linear'], [100, 2, 'ease-in'], [200, 3, 'linear']], 'pin:a.scale': [[100, 1.5, 'ease-out']],
        'pin:b.x': [[100, 9, 'linear']], 'root.x': [[100, 7, 'linear']]}


def test_moving_a_key_moves_every_channel_of_these_pins():
    record = dict(RECORD, keys=ROWS)
    made = rig.key_moved(record, ('a',), 100, 150)['keys']
    assert made == {**ROWS, 'pin:a.x': [[0, 1, 'linear'], [150, 2, 'ease-in'], [200, 3, 'linear']],
                    'pin:a.scale': [[150, 1.5, 'ease-out']]}
    onto = rig.key_moved(record, ['a', 'b'], 100, 200)['keys']
    assert onto['pin:a.x'] == [[0, 1, 'linear'], [200, 2, 'ease-in']] and onto['pin:b.x'] == [[200, 9, 'linear']]
    assert rig.key_moved(record, ('a',), 100, 250.6)['keys']['pin:a.x'][-1] == [251, 2, 'ease-in']
    assert rig.key_moved(record, ('a',), 100, -5)['keys']['pin:a.x'] == [[0, 2, 'ease-in'], [200, 3, 'linear']]
    for same in (rig.key_moved(record, ('a',), 55, 60), rig.key_moved(record, ('a',), 100, 100),
                 rig.key_moved(record, (), 100, 5)):
        assert same == record


def test_removing_a_key_and_clearing_a_part():
    record = dict(RECORD, keys=ROWS)
    made = rig.key_removed(record, ('a',), 100)['keys']
    assert made == {'pin:a.x': [[0, 1, 'linear'], [200, 3, 'linear']], 'pin:b.x': ROWS['pin:b.x'], 'root.x': ROWS['root.x']}
    assert rig.key_removed(dict(RECORD, keys={'pin:b.x': ROWS['pin:b.x']}), ('b',), 100) == RECORD
    document, (head, hair, *_rest) = puppet()
    moved = rig.dragged(document, rig.dragged(document, RECORD, head, 5, rotation=9), hair, 5, to=(600, 200))
    assert rig.cleared(document, rig.cleared(document, moved, hair), head) == RECORD


def test_keys_of_a_baked_chain():
    """Its own keys (the root's) move and go; those baking wrote stay until the part is cleared."""
    document, (_head, hair, *_rest) = puppet()
    record = dict(RECORD, keys={'pin:c1_0.x': [[100, 1, 'linear']], 'pin:c1_1.x': [[100, 2, 'linear'], [133, 3, 'linear']]},
                  baked=['c1'])
    part = rig.part_of(document, record, hair)
    assert part.key_times == (100,)
    moved = rig.key_moved(record, part, 100, 120)['keys']
    assert moved == {**record['keys'], 'pin:c1_0.x': [[120, 1, 'linear']]}
    assert set(rig.key_removed(record, part, 100)['keys']) == {'pin:c1_1.x'}
    assert rig.cleared(document, record, hair) == RECORD


# ---------------------------------------------------------------- at random

def test_random_puppets_stay_valid():
    """Anything in any order: every document is valid and everything told apart by its id stays so."""
    rnd = random.Random(21)
    done = dict.fromkeys(('add', 'remove', 'switch', 'follow', 'feel'), 0)
    for _round in range(60):
        size = rnd.choice(((1000, 1000), (400, 1600), (90, 60)))
        document, record = bare(*size), dict(RECORD)
        for _step in range(14):
            known = [part.id for part in rig.parts(document, record)]
            what = rnd.choice(('add', 'add', 'add', 'remove', 'switch', 'follow', 'feel')) if known else 'add'
            at = [(rnd.uniform(0, size[0]), rnd.uniform(0, size[1])) for _k in range(3)]
            try:
                if what == 'add':
                    kind = rnd.choice((*PIN_KINDS, 'chain'))
                    document = (rig.add_chain(document, at, name='') if kind == 'chain' else
                                rig.add_pin(document, kind, at[0], name=''))[0]
                elif what == 'remove':
                    document, record = rig.remove(document, record, rnd.choice(known))
                elif what == 'switch':
                    document = rig.switched(document, rnd.choice(known), rnd.random() < .6)
                elif what == 'follow':
                    document = rig.following(document, rnd.choice(known), rnd.choice([None, *known]))
                else:
                    document = rig.with_feel(document, rnd.choice(known), soft=rnd.random(), wind=rnd.random())
            except RigError as exc:
                assert exc.code in ('too_close', 'too_short', 'missing', 'unfollowable', 'cycle')
                continue
            done[what] += 1
            assert validate(document) == document
            validate(rig.drawn_document(document))
            parts = rig.parts(document, record)
            assert len({part.id for part in parts}) == len(parts)
            for part in parts:
                if not (part.off or part.kind == 'fixed' or part.baked) and rnd.random() < .5:
                    record = rig.dragged(document, record, part.id, rnd.randrange(900), to=at[1])
    assert min(done.values()) > 10, done
