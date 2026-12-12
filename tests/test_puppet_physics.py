"""Sway chains on the Python side (``twobyteasr/puppet/physics.py``, no engine, no Qt): which chains a clip
simulates, frame times, and baking a chain's motion into the clip's keyframes; and the performance digest
that keys the engine's stored simulations covering ``baked``."""
from __future__ import annotations

import copy
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest

from twobyteasr.puppet import clip_binding, physics
from twobyteasr.puppet.engine_renderer import pose_at

ROOT = Path(__file__).resolve().parents[1]
PRESETS_TS = ROOT / 'puppet' / 'engine' / 'presets.ts'


def _document() -> dict:
    """Two visible parts and a hidden one; chains: 'tail' (pins, 3 nodes), 'rig' (bones), 'hidden' (pins on
    the hidden part), 'other' (pins, 2 nodes, fixed root)."""
    return {
        'parts': [{'id': 'p0', 'visible': True}, {'id': 'p1', 'visible': True}, {'id': 'p2', 'visible': False}],
        'meshes': [{'id': 'm0', 'part': 'p0'}, {'id': 'm1', 'part': 'p1'}, {'id': 'm2', 'part': 'p2'}],
        'pins': [{'id': 'top', 'mesh': 'm0', 'position': [32, 16], 'kind': 'position'},
                 {'id': 'n1', 'mesh': 'm0', 'position': [32, 31], 'kind': 'position'},
                 {'id': 'n2', 'mesh': 'm0', 'position': [32, 46], 'kind': 'bend'},
                 {'id': 'h0', 'mesh': 'm2', 'position': [5, 5], 'kind': 'position'},
                 {'id': 'h1', 'mesh': 'm2', 'position': [5, 25], 'kind': 'position'},
                 {'id': 'o0', 'mesh': 'm1', 'position': [70, 10], 'kind': 'fixed'},
                 {'id': 'o1', 'mesh': 'm1', 'position': [70, 30], 'kind': 'position'}],
        'chains': [{'id': 'tail', 'kind': 'pins', 'nodes': ['top', 'n1', 'n2'], 'preset': 'ahoge'},
                   {'id': 'rig', 'kind': 'bones', 'nodes': ['b0', 'b1']},
                   {'id': 'hidden', 'kind': 'pins', 'nodes': ['h0', 'h1'], 'preset': 'skirt'},
                   {'id': 'other', 'kind': 'pins', 'nodes': ['o0', 'o1'], 'preset': 'breeze'}],
    }


def test_the_constants_are_the_engines():
    text = PRESETS_TS.read_text(encoding='utf-8')
    ids = re.search(r"export const PRESET_IDS: readonly string\[\] = Object\.freeze\(\[([^\]]*)\]\)", text).group(1)
    assert physics.PRESET_IDS == tuple(re.findall(r"'([a-z_]+)'", ids))
    assert physics.MAX_CHAIN_NODES == int(re.search(r'export const MAX_CHAIN_NODES = (\d+);', text).group(1)) == 10


@pytest.mark.parametrize('fps', [30.0, 25.0, 24.0, 29.97, 59.94, 1.0, 240.0, 23.976])
def test_frame_ms_is_the_time_picture_gives_a_frame(fps):
    for frame in (0, 1, 2, 7, 45, 1799, 1800, 18000, 99_999_999):
        assert physics.frame_ms(frame, fps) == frame * 1000.0 / fps
        assert physics.frame_ms(frame, fps) == frame * 1000 / fps        # as picture.puppet_picture builds time_ms
    assert physics.frame_ms(45, 30) == 1500.0 and type(physics.frame_ms(0, 30)) is float


def test_active_chains_are_the_visible_pin_chains_not_baked_in_document_order():
    document = _document()
    assert physics.active_chains(document, {'id': 'p', 'doc': 'a' * 64}) == ['tail', 'other']
    assert physics.active_chains(document, {'baked': ['tail']}) == ['other']
    assert physics.active_chains(document, {'baked': ['other', 'tail', 'nope']}) == []
    assert physics.active_chains(document, {'baked': ['rig', 'hidden']}) == ['tail', 'other']
    document['chains'].reverse()
    assert physics.active_chains(document, {}) == ['other', 'tail']


@pytest.mark.parametrize('baked, expected', [
    (['b', 'a', 'b'], ['b', 'a', 'b']), (('a',), ['a']), ([], []), (None, []), ('ab', []), (5, []), ({'a': 1}, []),
    ([1], []), (['a', None], []), (['a', 2.5], [])])
def test_baked_is_a_list_of_strings_or_nothing(baked, expected):
    assert physics.baked({'id': 'p', 'baked': baked}) == expected
    assert physics.baked({'id': 'p'}) == [] and physics.baked(None) == [] and physics.baked('x') == []
    binding = {'baked': ['a']}
    physics.baked(binding).append('z')
    assert binding == {'baked': ['a']}                                    # a copy


JUNK_DOCUMENTS = [None, 5, 'doc', [], {}, {'chains': None}, {'chains': 'x'}, {'chains': [None, 5, 'c', []]},
                  {'chains': [{'kind': 'pins', 'nodes': ['a', 'b']}, {'id': '', 'kind': 'pins'}, {'id': 3, 'kind': 'pins'}]},
                  {'chains': [{'id': 'c', 'kind': 'pins', 'nodes': 'ab'}]},
                  {'chains': [{'id': 'c', 'kind': 'pins', 'nodes': []}]},
                  {'chains': [{'id': 'c', 'kind': 'pins', 'nodes': [['a']]}], 'pins': [{'id': 'a'}]},
                  dict(_document(), pins=None), dict(_document(), meshes=[None, {'id': []}]), dict(_document(), parts=7)]


def test_active_chains_never_raises():
    for document in JUNK_DOCUMENTS:
        for binding in (None, 5, 'x', [], {}, {'baked': None}, {'baked': [None]}, {'baked': 'tail'}):
            assert physics.active_chains(document, binding) == [], (document, binding)
    assert physics.active_chains(_document(), {'baked': 'tail'}) == ['tail', 'other']     # baked unreadable: none


def _positions(frames: int) -> dict:
    """Simulated positions of n1, n2 and o1 for frames 0..frames - 1: distinct, non-round numbers."""
    out = {}
    for k, pin in enumerate(('n1', 'n2', 'o1')):
        out[pin] = [value for n in range(frames) for value in (10 * k + n / 3, 100 + 7 * k - n / 7)]
    return out


BINDING = {'id': 'p', 'doc': 'a' * 64, 'fps': 25.0, 'physics': {'note': 'kept'},
           'keys': {'root.x': [[0, 0, 'linear'], [1000, 40, 'ease-in']], 'pin:n1.x': [[0, 1, 'linear']],
                    'pin:n1.rotation': [[0, 15, 'linear']], 'pin:top.x': [[0, 30, 'linear']]},
           'baked': ['zz-old']}


def test_bake_writes_one_linear_key_per_frame_for_each_simulated_pin():
    document, binding, positions = _document(), copy.deepcopy(BINDING), _positions(8)
    before = (copy.deepcopy(document), copy.deepcopy(binding), copy.deepcopy(positions))
    out = physics.bake(document, binding, positions, 2, 6)
    assert (document, binding, positions) == before                    # nothing given was changed
    assert out is not binding and out['keys'] is not binding['keys']
    assert out['baked'] == ['other', 'tail', 'zz-old']
    assert {key: out[key] for key in ('id', 'doc', 'fps', 'physics')} == {key: binding[key] for key in ('id', 'doc', 'fps', 'physics')}
    for pin in ('n1', 'n2', 'o1'):
        values = positions[pin]
        for field, offset in (('x', 0), ('y', 1)):
            keys = out['keys'][f'pin:{pin}.{field}']
            assert keys == [[n * 1000.0 / 25.0, values[2 * n + offset], 'linear'] for n in range(2, 7)]
            assert all(type(key[0]) is float and type(key[1]) is float for key in keys)
    for kept in ('root.x', 'pin:n1.rotation', 'pin:top.x'):                 # not a simulated pin's x / y
        assert out['keys'][kept] == binding['keys'][kept]
    assert 'pin:o0.x' not in out['keys'] and 'pin:top.y' not in out['keys']
    assert set(out) == set(binding)


def test_a_baked_binding_samples_back_to_the_simulated_positions_at_each_frame():
    document, positions = _document(), _positions(11)
    out = physics.bake(document, BINDING, positions, 0, 10)
    for n in range(11):
        pose = pose_at(document, out, physics.frame_ms(n, 25.0))
        for pin in ('n1', 'n2', 'o1'):
            assert (pose['pins'][pin]['x'], pose['pins'][pin]['y']) == (positions[pin][2 * n], positions[pin][2 * n + 1])
        assert pose['pins']['n1']['rotation'] == pytest.approx(math.radians(15))   # the bend key is kept


def test_bake_some_chains_and_the_default_frame_rate():
    document, positions = _document(), _positions(4)
    out = physics.bake(document, {'id': 'p', 'doc': 'a' * 64}, positions, 0, 3, chains=['other'])
    assert out['baked'] == ['other'] and sorted(out['keys']) == ['pin:o1.x', 'pin:o1.y']
    assert [key[0] for key in out['keys']['pin:o1.x']] == [0.0, 1000 / 30, 2000 / 30, 100.0]
    again = physics.bake(document, dict(out, keys={**out['keys'], 'pin:o1.x': 'junk'}), positions, 1, 1,
                         chains=['other', 'other'])
    assert again['baked'] == ['other'] and again['keys']['pin:o1.x'] == [[1000 / 30, positions['o1'][2], 'linear']]
    only = physics.bake(document, {'keys': None, 'baked': 'junk'}, positions, 0, 0, chains=['tail'])
    assert only['baked'] == ['tail'] and sorted(only['keys']) == ['pin:n1.x', 'pin:n1.y', 'pin:n2.x', 'pin:n2.y']


def test_baking_nothing_gives_the_binding_as_it_was():
    """Task 3 review: a bake that bakes no chain writes no empty ``baked`` (which would change the
    performance digest of a clip whose performance did not change)."""
    document, positions = _document(), _positions(4)
    assert physics.bake(document, {'keys': 5}, positions, 0, 0, chains=[]) == {'keys': 5}
    plain = {'id': 'p', 'doc': 'a' * 64, 'keys': {'root.x': [[0, 1, 'linear']]}}
    out = physics.bake(document, plain, positions, 0, 3, chains=[])
    assert out == plain and out is not plain
    assert clip_binding.performance_digest(out) == clip_binding.performance_digest(plain)
    done = {'id': 'p', 'baked': ['other', 'tail']}                            # no active chain left: the default bakes none
    assert physics.bake(document, done, positions, 0, 3) == done
    junk = {'id': 'p', 'baked': 'junk'}
    assert physics.bake(document, junk, positions, 0, 3, chains=[]) == junk


@pytest.mark.parametrize('fps', [29.97, 23.976, 30000 / 1001, 24000 / 1001])
def test_a_bake_at_a_fractional_frame_rate_samples_back_exactly_also_after_json(fps):
    """Task 3 review: at 29.97 and 23.976 fps (and the exact NTSC rates) each key falls on the very time
    ``picture.puppet_picture`` gives its frame, before and after the record goes through JSON (a project
    saved and opened): the pose at a baked frame is the simulated position, bit for bit. Frames before the
    first baked one hold its position; frames after the last, the last."""
    import json
    from twobyteasr.puppet.engine_renderer import _sampled
    document, first, last = _document(), 17_990, 18_000
    positions = _positions(last + 1)
    binding = {'id': 'p', 'doc': 'a' * 64, 'fps': fps, 'keys': {'root.x': [[0, 0, 'linear'], [1000, 40, 'ease-in']]}}
    out = physics.bake(document, binding, positions, first, last)
    back = json.loads(json.dumps(out))
    assert back == out
    for record in (out, back):
        for n in range(first, last + 1):
            at = n * 1000 / fps                                             # as picture.puppet_picture builds time_ms
            assert at == physics.frame_ms(n, fps)
            pose = pose_at(document, record, at)
            for pin in ('n1', 'n2', 'o1'):
                assert (pose['pins'][pin]['x'], pose['pins'][pin]['y']) == (positions[pin][2 * n], positions[pin][2 * n + 1])
                assert _sampled(record['keys'][f'pin:{pin}.x'], at) == positions[pin][2 * n]
        for n, held in ((0, first), (first - 1, first), (last + 1, last), (last + 900, last)):
            pose = pose_at(document, record, physics.frame_ms(n, fps))
            assert pose['pins']['n2']['y'] == positions['n2'][2 * held + 1], n


@pytest.mark.parametrize('change, words', [
    (dict(chains=['nope']), 'nope'),
    (dict(chains=['rig']), 'rig'),                                          # a bones chain simulates no pin
    (dict(chains=['hidden']), 'hidden'),                                    # on a hidden part: not simulated
    (dict(positions={'n1': [0.0] * 20, 'o1': [0.0] * 20}), 'n2'),
    (dict(positions=dict(_positions(10), n2=[1.0] * 19)), 'n2'),
    (dict(last=10), 'n1'),                                                  # positions hold frames 0..9 only
    (dict(positions=dict(_positions(10), o1='0' * 20)), 'o1'),
    (dict(positions=dict(_positions(10), o1=[float('nan')] * 20)), 'o1'),
    (dict(positions=dict(_positions(10), o1=[True] * 20)), 'o1'),
    (dict(positions=None), 'positions'),
    (dict(first=-1), '-1'), (dict(first=5, last=4), '5'), (dict(first=1.0), '1.0'), (dict(last='9'), '9'),
    (dict(first=True), 'True'), (dict(chains='tail'), 'tail'),
])
def test_bake_refuses_with_a_readable_message(change, words):
    arguments = dict(positions=_positions(10), first=0, last=9, chains=None)
    arguments.update(change)
    with pytest.raises(ValueError) as caught:
        physics.bake(_document(), BINDING, arguments['positions'], arguments['first'], arguments['last'],
                     chains=arguments['chains'])
    assert words in str(caught.value)


def test_performance_digest_covers_baked_and_leaves_bindings_without_it_alone():
    plain = {'id': 'p', 'doc': 'a' * 64, 'fps': 30.0}
    keyed = dict(plain, keys={'root.x': [[0, 1, 'linear']]})
    assert clip_binding.performance_digest(plain) is None
    # Pinned: the digest of a binding without baked is what it always was (SHA-256 of its sorted JSON).
    assert clip_binding.performance_digest(keyed) == 'fd150000ab6467af29323da04269a0f54130049faa3e42bf278caf882fcffe9c'
    baked = dict(keyed, baked=['tail'])
    assert clip_binding.performance_digest(baked) not in (None, clip_binding.performance_digest(keyed))
    assert clip_binding.performance_digest(dict(keyed, baked=['other'])) != clip_binding.performance_digest(baked)
    assert clip_binding.performance_digest(dict(plain, baked=['tail'])) is not None


def test_importing_physics_loads_nothing_heavy():
    code = ('import sys; import twobyteasr.puppet.physics; '
            'print(sorted(m for m in sys.modules if m.startswith(("numpy", "PySide6", "twobyteasr."))))')
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code], cwd=ROOT, capture_output=True, text=True,
                          timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() in ("['twobyteasr.puppet', 'twobyteasr.puppet.physics']",
                                   "['twobyteasr.puppet', 'twobyteasr.puppet.physics', 'twobyteasr.test_isolation']")
