"""Pins that follow a pin (``puppet/pose.py``): the sampled poses, the optional fields ``document.validate``
checks. With the real engine: test_puppet_rig_parity.py."""
from __future__ import annotations

import copy
import json
import math
import random

import pytest

from twobyteasr.puppet import physics, rig
from twobyteasr.puppet import pose as posing
from twobyteasr.puppet.document import PuppetDocumentError, canonical_bytes, digest, new_document, validate
from twobyteasr.puppet.engine_renderer import _line_length, _sim_line_length
from twobyteasr.puppet.pose import _pose_bound, _poses, pose_at

SIDE = 400
HEAD = (200., 120.)
HAIR = ((280., 130.), (290., 190.), (296., 250.), (300., 310.))
MESH = {'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
        'generator': {'kind': 'alpha_contour', 'threshold': 1, 'spacing': 14, 'simplify': 1}}


def document(*, follow='head', texture='a' * 64, preset='inertia', pins=(), **chain) -> dict:
    """The head (a bend pin) and a chain of four position pins that follows it."""
    doc = new_document(puppet_id='p', name='跟着', width=SIDE, height=SIDE, texture_sha=texture)
    doc['meshes'] = [copy.deepcopy(MESH)]
    doc['pins'] = [{'id': 'head', 'mesh': 'm0', 'position': list(HEAD), 'kind': 'bend'}]
    doc['pins'] += [{'id': f'h{k}', 'mesh': 'm0', 'position': list(at), 'kind': 'position'} for k, at in enumerate(HAIR)]
    doc['pins'] += [dict(pin, mesh='m0') for pin in pins]
    doc['chains'] = [{'id': 'hair', 'name': '头发', 'kind': 'pins', 'nodes': [f'h{k}' for k in range(4)],
                      'preset': preset, 'seed': 3, **chain}]
    if follow is not None:
        doc['chains'][0]['follow'] = follow
    return doc


def keyed(**channels) -> dict:
    """``pin__field=value`` (one key) or ``=[[ms, value, curve], ...]``; ``root__x`` the root's."""
    keys = {}
    for name, points in channels.items():
        pin, _, field = name.rpartition('__')
        keys[f'root.{field}' if pin == 'root' else f'pin:{pin}.{field}'] = (
            points if isinstance(points, list) else [[0, points, 'linear']])
    return {'id': 'p', 'doc': 'a' * 64, 'keys': keys}


def carried(point, rest, x, y, degrees, scale):
    """By hand: ``point`` gone with a pin from ``rest`` to (x, y), turned and scaled; clockwise on screen."""
    dx, dy = point[0] - rest[0], point[1] - rest[1]
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return x + scale * (c * dx - s * dy), y + scale * (s * dx + c * dy)


# ---------------------------------------------------------------- the sampled pose

def test_a_chain_goes_with_the_pin_it_follows():
    doc = validate(document())
    pose = pose_at(doc, keyed(head__x=210, head__y=100, head__rotation=30, head__scale=1.2), 0)
    assert set(pose['pins']) == {'head', 'h0', 'h1', 'h2', 'h3'}            # named without keys of their own
    for k, at in enumerate(HAIR):
        x, y = carried(at, HEAD, 210, 100, 30, 1.2)
        found = pose['pins'][f'h{k}']
        assert (found['x'], found['y']) == pytest.approx((x, y), abs=1e-9)
        assert found['rotation'] == pytest.approx(math.radians(30)) and found['scale'] == pytest.approx(1.2)
    quarter = pose_at(doc, keyed(head__rotation=90), 0)['pins']['h0']       # to the right of the head: below it now
    assert (quarter['x'], quarter['y']) == pytest.approx((190, 200), abs=1e-9)


def test_the_own_keys_come_first_and_are_carried():
    doc = document()
    pose = pose_at(doc, keyed(head__rotation=45, h2__x=300, h2__y=260, h2__rotation=10, h2__scale=.5), 0)['pins']['h2']
    assert (pose['x'], pose['y']) == pytest.approx(carried((300, 260), HEAD, *HEAD, 45, 1), abs=1e-9)
    assert pose['rotation'] == pytest.approx(math.radians(55)) and pose['scale'] == pytest.approx(.5)


def test_a_pin_that_follows_a_pin_that_follows_is_carried_by_both():
    """The document lists them in the order that would go wrong when applied as listed."""
    doc = document(follow='head', pins=[{'id': 'body', 'position': [200, 300], 'kind': 'bend'},
                                        {'id': 'ear', 'position': [150, 60], 'kind': 'position', 'follow': 'head'}])
    doc['pins'][0]['follow'] = 'body'
    doc = validate(doc)
    keys = keyed(body__rotation=20, body__x=205, head__rotation=15, head__scale=1.1)
    pose = pose_at(doc, keys, 0)['pins']
    head = carried(HEAD, (200, 300), 205, 300, 20, 1)
    assert (pose['head']['x'], pose['head']['y']) == pytest.approx(head, abs=1e-9)
    assert pose['head']['rotation'] == pytest.approx(math.radians(35)) and pose['head']['scale'] == pytest.approx(1.1)
    for name, at in (('ear', (150, 60)), ('h3', HAIR[3])):
        assert (pose[name]['x'], pose[name]['y']) == pytest.approx(carried(at, HEAD, *head, 35, 1.1), abs=1e-9), name
    only_body = pose_at(doc, keyed(body__rotation=20), 0)['pins']           # the pin between has no key at all
    assert {'head', 'ear', 'h0', 'h3'} <= set(only_body)
    assert (only_body['ear']['x'], only_body['ear']['y']) == pytest.approx(
        carried((150, 60), (200, 300), 200, 300, 20, 1), abs=1e-9)


@pytest.mark.parametrize('keys', [
    keyed(), {'id': 'p', 'doc': 'a' * 64}, keyed(h1__x=12.5, h1__y=-3, root__x=4, root__rotation=20),
    keyed(head__x=HEAD[0], head__y=HEAD[1], head__rotation=0, head__scale=1, h2__x=301),
    keyed(head__rotation=[[0, 0, 'linear'], [400, 0, 'linear'], [900, 30, 'linear']], h2__x=301)],
    ids=['no-keys', 'no-keys-at-all', 'others-keyed', 'keyed-at-rest', 'at-rest-so-far'])
def test_nothing_is_touched_while_the_followed_pin_is_at_rest(keys):
    plain, followed = pose_at(document(follow=None), keys, 333.), pose_at(document(), keys, 333.)
    assert json.dumps(followed) == json.dumps(plain)                        # the same bits, the same order


def test_a_baked_chain_follows_like_any_other():
    """Its nodes' keys say where they are before following, so whatever moves the head moves the whole chain."""
    doc, keys = document(), keyed(head__rotation=30, h1__x=281.5, h1__y=192.25)
    assert pose_at(doc, dict(keys, baked=['hair', 'gone']), 0) == pose_at(doc, keys, 0)


# ---------------------------------------------------------------- positions taken back, for baking

def swaying(doc, binding, fps, last, names=('h1', 'h2', 'h3')) -> dict:
    """Positions shaped as the engine gives them, a swing around where each frame's pose has the pins."""
    out = {name: [] for name in names}
    for n in range(last + 1):
        pose = pose_at(doc, binding, physics.frame_ms(n, fps))['pins']
        for k, name in enumerate(names):
            at = pose.get(name) or dict(zip('xy', next(pin['position'] for pin in doc['pins'] if pin['id'] == name)))
            out[name] += [at['x'] + 9 * math.sin(n / 3 + k), at['y'] + 4 * math.cos(n / 5 + k)]
    return out


def two_links(**keys):
    """Hair on a head on a body, and what moves them: turned, scaled and shifted."""
    doc = document(pins=[{'id': 'body', 'position': [200, 300], 'kind': 'bend'}])
    doc['pins'][0]['follow'] = 'body'
    return validate(doc), keyed(**{**dict(
        body__rotation=[[0, -20, 'linear'], [900, 250, 'ease-in']], body__y=[[0, 300, 'linear'], [700, 260, 'linear']],
        head__rotation=[[100, 0, 'linear'], [600, 75, 'ease-out']], head__scale=[[0, .4, 'linear'], [1000, 2.5, 'linear']],
        head__x=[[0, 200, 'linear'], [500, 190, 'linear']]), **keys})


@pytest.mark.parametrize('fps', [30., 29.97, 12.5])
def test_a_baked_chain_is_drawn_where_it_was_simulated(fps):
    doc, binding = two_links(h2__rotation=[[0, 5, 'linear']], h1__x=[[0, 270, 'linear'], [800, 300, 'linear']])
    positions = swaying(doc, binding, fps, 40)
    kept = copy.deepcopy((doc, binding, positions))
    own = posing.unfollowed(doc, binding, positions, 3, 40, fps)
    assert (doc, binding, positions) == kept
    assert set(own) == set(positions) and all(len(own[name]) == len(positions[name]) for name in own)
    baked = physics.bake(doc, dict(binding, fps=fps), own, 3, 40)
    for n in range(3, 41):
        pose = pose_at(doc, baked, physics.frame_ms(n, fps))['pins']
        for name, at in positions.items():
            assert (pose[name]['x'], pose[name]['y']) == pytest.approx(at[2 * n:2 * n + 2], abs=1e-6), (n, name)
    turned = dict(baked, keys={**baked['keys'], 'pin:body.rotation': [[0, 90, 'linear']]})      # changed afterwards
    for n in (3, 17, 40):
        ms = physics.frame_ms(n, fps)
        before, after = pose_at(doc, baked, ms)['pins'], pose_at(doc, turned, ms)['pins']
        apart = [math.dist(*[(pose[name]['x'], pose[name]['y']) for name in pair]) for pose in (before, after)
                 for pair in (('h0', 'h1'), ('h1', 'h2'), ('h2', 'h3'), ('h3', 'head'))]
        assert apart[:4] == pytest.approx(apart[4:], abs=1e-6)                                  # nothing tears


def test_pins_that_are_not_carried_come_back_as_they_are():
    doc, binding = two_links()
    doc['pins'].append({'id': 'lone', 'mesh': 'm0', 'position': [20, 20], 'kind': 'position'})
    positions = swaying(doc, binding, 30., 10, ('h1', 'lone'))
    own = posing.unfollowed(doc, binding, positions, 4, 9, 30.)
    assert own['lone'] is positions['lone'] and own['h1'] is not positions['h1']
    assert own['h1'][:8] == positions['h1'][:8] and own['h1'][20:] == positions['h1'][20:]      # frames not asked for
    for still in ({}, keyed(), keyed(h2__x=5)):                                                 # the head stays at rest
        assert posing.unfollowed(doc, still, positions, 0, 10, 30.) == positions


def test_a_chain_that_follows_a_node_baked_with_it():
    """The node's simulated place carries it, as it will once both are baked."""
    doc, binding = two_links()
    doc['pins'] += [{'id': f'b{k}', 'mesh': 'm0', 'position': [320 + 20 * k, 330], 'kind': 'position'} for k in range(3)]
    doc['pins'][4]['kind'] = 'bend'                             # h3: of a chain's nodes only a bend pin is followed
    doc['chains'].append({'id': 'bow', 'name': '', 'kind': 'pins', 'nodes': ['b0', 'b1', 'b2'], 'preset': 'inertia',
                          'seed': 1, 'follow': 'h3'})
    positions = swaying(validate(doc), binding, 30., 20, ('b1', 'h1', 'b2', 'h2', 'h3'))
    baked = physics.bake(doc, dict(binding, fps=30.), posing.unfollowed(doc, binding, positions, 0, 20, 30.), 0, 20)
    for n in range(21):
        pose = pose_at(doc, baked, physics.frame_ms(n, 30.))['pins']
        for name, at in positions.items():
            assert (pose[name]['x'], pose[name]['y']) == pytest.approx(at[2 * n:2 * n + 2], abs=1e-6), (n, name)


def test_taking_back_never_gives_what_is_no_number():
    doc, _binding = two_links()
    for keys in (keyed(head__scale=5e-324), keyed(head__x=1.7e308, head__scale=1e300, head__rotation=45),
                 keyed(head__rotation='junk', head__x=[[0, 1]]), {'keys': 7}, None):
        own = posing.unfollowed(doc, keys, {'h1': [1., 2., 3., 4.]}, 0, 1, 30.)
        assert all(map(math.isfinite, own['h1'])) and len(own['h1']) == 4


@pytest.mark.parametrize('spoil', [
    lambda doc: doc['pins'].pop(0), lambda doc: doc['chains'][0].update(follow=7),
    lambda doc: doc['chains'][0].update(follow='h2'), lambda doc: doc['pins'][0].update(follow='head'),
    lambda doc: doc['chains'][0].update(nodes=None), lambda doc: doc.update(chains='junk')],
    ids=['gone', 'number', 'own-node', 'itself', 'no-nodes', 'no-chains'])
def test_a_document_nobody_checked_never_raises(spoil):
    doc = document()
    spoil(doc)
    pose = pose_at(doc, keyed(h1__x=10, h1__y=20, head__rotation=10), 0)
    assert pose['pins'].get('h1', {}).get('x') == 10                        # what cannot be followed is not
    assert 'root' in pose


def test_poses_beyond_numbers_keep_the_own_values():
    doc = document()
    pose = pose_at(doc, keyed(head__x=1.7e308, head__scale=1e300, head__rotation=45), 0)['pins']
    assert all(math.isfinite(value) for pin in pose.values() for value in pin.values())


def test_the_request_bound_counts_the_pins_that_are_carried():
    doc = document(pins=[{'id': '长长的名字' * 9, 'position': [100, 100], 'kind': 'position', 'follow': 'head'}])
    binding = keyed(head__x=[[0, -1.2345678901234567e-30, 'linear'], [1000, 1.2345678901234567e30, 'ease-in']],
                    head__rotation=[[0, -359.123456789, 'linear'], [1000, 1 / 3, 'linear']], head__scale=1.0000000001)
    poses = _poses(doc, binding, 29.97, 0, 40)
    assert len(poses[7]['pins']) == 6
    params = {'doc': 'a' * 64, 'sim': {'key': 'k', 'fps': 29.97, 'frame': 40, 'from': 0, 'poses': poses}}
    assert _sim_line_length(params, _pose_bound(doc, binding)) >= _line_length(params)


# ---------------------------------------------------------------- what a document may say

def test_documents_without_the_new_fields_keep_their_sha():
    plain = document(follow=None)
    assert digest(validate(plain)) == digest(plain)
    text = canonical_bytes(validate(new_document(puppet_id='p', name='n', width=64, height=48, texture_sha='b' * 64)))
    assert not any(word in text for word in (b'follow', b'"off"'))


def test_the_new_fields_are_kept():
    doc = document(off=True, follow_by='user', pins=[
        {'id': 'ear', 'position': [150, 60], 'kind': 'position', 'name': '耳朵', 'follow': 'head', 'off': True},
        {'id': 'nose', 'position': [200, 160], 'kind': 'position', 'follow': 'ear', 'follow_by': 'user'},
        {'id': 'foot', 'position': [200, 390], 'kind': 'fixed', 'name': ''},
        {'id': 'alone', 'position': [50, 60], 'kind': 'position', 'follow_by': 'user'}])
    assert validate(doc) == doc


def _pin(pin_id, **fields):
    def change(doc):
        next(pin for pin in doc['pins'] if pin['id'] == pin_id).update(fields)
    return change


def _chain(**fields):
    return lambda doc: doc['chains'][0].update(fields)


def _ring(doc):
    _pin('head', follow='nose')(doc)
    _pin('nose', follow='head')(doc)


def _through_a_chain(doc):
    """A bend pin that is a node of the chain, and the chain follows a pin that follows that node."""
    _pin('h2', kind='bend')(doc)
    _pin('head', follow='h2')(doc)


def test_what_passed_before_these_fields_had_a_meaning_still_does():
    """A name that is no text reads as none, ``off: false`` as absent; the document is kept to the letter."""
    doc = document(name=['头发'], off=False, pins=[{'id': 'nose', 'position': [200, 160], 'kind': 'position',
                                                  'name': 5, 'off': False}])
    assert json.dumps(validate(doc)) == json.dumps(doc)
    assert [(part.name, part.off) for part in rig.parts(doc, {'id': 'p'})] == [('', False)] * 3
    assert rig.drawn_document(doc)['pins'][-1]['id'] == 'nose' and len(rig.drawn_document(doc)['chains']) == 1


@pytest.mark.parametrize('change, code, words', [
    (_pin('nose', off=1), 'bad_value', ('pins', 'nose', 'off')),
    (_chain(off='yes'), 'bad_value', ('chains', 'hair', 'off')),
    (_pin('h1', off=True), 'bad_value', ('pins', 'h1', 'off')),
    (_pin('nose', follow_by='me'), 'bad_value', ('pins', 'nose', 'follow_by')),
    (_chain(follow_by=None), 'bad_value', ('chains', 'hair', 'follow_by')),
    (_pin('nose', follow='nobody'), 'bad_reference', ('pins', 'nose', 'nobody')),
    (_chain(follow=['head']), 'bad_reference', ('chains', 'hair', 'follow')),
    (_pin('nose', follow=None), 'bad_reference', ('pins', 'nose', 'follow')),
    (_pin('nose', follow='foot'), 'bad_value', ('pins', 'nose', 'foot')),
    (_pin('nose', follow='h1'), 'bad_value', ('pins', 'nose', 'h1')),
    (_pin('foot', follow='head'), 'bad_value', ('pins', 'foot', 'follow')),
    (_pin('h1', follow='head'), 'bad_value', ('pins', 'h1', 'follow')),
    (_pin('nose', follow='nose'), 'bad_value', ('pins', 'nose')),
    (_ring, 'bad_value', ('follow',)),
    (_through_a_chain, 'bad_value', ('follow',)),
])
def test_what_is_refused(change, code, words):
    doc = document(pins=[{'id': 'nose', 'position': [200, 160], 'kind': 'position'},
                         {'id': 'foot', 'position': [200, 390], 'kind': 'fixed'}])
    validate(doc)
    change(doc)
    with pytest.raises(PuppetDocumentError) as caught:
        validate(doc)
    assert caught.value.code == code, str(caught.value)
    assert all(word in str(caught.value) for word in words), str(caught.value)


# ---------------------------------------------------------------- at random, and the links alone

def test_random_documents_are_followed_as_the_formula_says():
    """Trees of pins following pins, against the formula applied one link at a time from the top."""
    rnd = random.Random(11)
    for _round in range(200):
        count = rnd.randint(2, 8)
        pins, parent = [], {}
        for k in range(count):
            pins.append({'id': f'q{k}', 'position': [rnd.uniform(0, SIDE), rnd.uniform(0, SIDE)], 'kind': 'bend'})
            if k and rnd.random() < .7:
                parent[f'q{k}'] = pins[-1]['follow'] = f'q{rnd.randrange(k)}'
        rest = {pin['id']: pin['position'] for pin in pins}
        own = {name: dict(x=at[0], y=at[1], rotation=0., scale=1.) for name, at in rest.items()}
        channels = {}
        for name in rest:
            for field, value in (('x', rest[name][0] + rnd.uniform(-9, 9)), ('rotation', rnd.uniform(-180, 180)),
                                 ('scale', rnd.uniform(.5, 2))):
                if rnd.random() < .4:
                    channels[f'{name}__{field}'] = own[name][field] = value
        rnd.shuffle(pins)
        doc = document(follow=None)
        doc['chains'], doc['pins'] = [], [dict(pin, mesh='m0') for pin in pins]
        pose = pose_at(validate(doc), keyed(**channels), 0)['pins']

        def expected(name):
            if name not in parent:
                return own[name]
            up, mine = expected(parent[name]), own[name]
            if [up['x'], up['y'], up['rotation'], up['scale']] == [*rest[parent[name]], 0, 1]:
                return mine
            x, y = carried((mine['x'], mine['y']), rest[parent[name]], up['x'], up['y'], up['rotation'], up['scale'])
            return dict(x=x, y=y, rotation=mine['rotation'] + up['rotation'], scale=mine['scale'] * up['scale'])
        for name in rest:
            found, wanted = pose.get(name), expected(name)
            if found is None:
                assert wanted == dict(x=rest[name][0], y=rest[name][1], rotation=0., scale=1.)
                continue
            assert (found['x'], found['y'], math.degrees(found['rotation']), found['scale']) == pytest.approx(
                (wanted['x'], wanted['y'], wanted['rotation'], wanted['scale']), rel=1e-9, abs=1e-6)


def test_a_bones_chain_is_not_looked_into():
    """``validate`` does not either: whatever it says of following moves nothing."""
    doc = document(follow=None)
    doc['chains'][0] = {'id': 'bones', 'kind': 'bones', 'nodes': ['h0', 'h1'], 'follow': 'head'}
    keys = keyed(head__rotation=30)
    assert posing.links(validate(doc)) == {} and set(pose_at(doc, keys, 0)['pins']) == {'head'}


def test_links_names_what_goes_with_what():
    doc = document(pins=[{'id': 'foot', 'position': [200, 390], 'kind': 'fixed'},
                         {'id': 'ear', 'position': [150, 60], 'kind': 'position', 'follow': 'head'}])
    assert posing.links(doc) == {'h0': 'head', 'h1': 'head', 'h2': 'head', 'h3': 'head', 'ear': 'head'}
    assert posing.links(document(follow=None)) == {}
