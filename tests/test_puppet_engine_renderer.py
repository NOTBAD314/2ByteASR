"""The app's puppet painter (M1.2 task 5, 2026-12-10): ``engine_renderer.pose_at``, ``EngineRenderer``
against a stand-in engine (no process), and the default painter factory of ``puppet/picture.py`` drawing
with the real engine of a core pack built from this tree and installed through a lock override.

Expected poses are written out by hand (degrees to radians, easing at simple fractions); expected frames
come from a direct ``Engine.call_frame`` of another engine process with a pose written out by hand. The
tests that start an engine check that no Node process they started is left running. Without the app's
own Node (tools/node) those tests are skipped, saying so. The last three (M1.2 task 5b) update and remove
the installed core pack while both lanes' engines run.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import logging
import math
import os
import random
import struct
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr import runtime_paths
from twobyteasr.local_models import optional_components as oc
from twobyteasr.puppet import engine_process as ep
from twobyteasr.puppet import pose as puppet_pose
from twobyteasr.puppet import clip_binding, engine_renderer, physics, picture, store
from twobyteasr.puppet.document import digest, new_document, validate
from twobyteasr.puppet.engine_renderer import EngineRenderer, pose_at
from twobyteasr.timeline import video_keyframes

ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = ROOT / 'scripts' / 'build_puppet_pack.py'
CORE = 'puppet-core-pack'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LOGGER = 'twobyteasr.puppet.engine_renderer'
PICTURE_LOGGER = 'twobyteasr.puppet.picture'
NAN, INF = float('nan'), float('inf')

REST_ROOT = {'x': 0.0, 'y': 0.0, 'rotation': 0.0, 'scale': 1.0}
REST = {'root': REST_ROOT, 'pins': {}}
POSE_DOC = {'pins': [{'id': 'hand', 'mesh': 'm0', 'position': [40, 30], 'kind': 'position'},
                     {'id': 'head', 'mesh': 'm0', 'position': [20.5, 10], 'kind': 'bend'},
                     {'id': 'arm.l', 'mesh': 'm0', 'position': [5, 6], 'kind': 'position'}]}


def _keys(channels: dict) -> dict:
    """A binding with these keyframe channels."""
    return {'id': 'p', 'doc': 'a' * 64, 'keys': channels}


# ---------------------------------------------------------------- pose_at

def test_a_binding_without_keys_gives_the_rest_pose():
    for binding in ({'id': 'p', 'doc': 'a' * 64}, {'keys': {}}, {'keys': None}, {'keys': []}, {'keys': 'root.x'}):
        pose = pose_at(POSE_DOC, binding, 500)
        assert pose == REST
        assert all(type(value) is float for value in pose['root'].values())


def test_the_root_channels():
    pose = pose_at(POSE_DOC, _keys({'root.x': [[0, 10, 'linear'], [1000, 20, 'linear']], 'root.y': [[0, -4, 'linear']],
                                    'root.rotation': [[0, 90, 'linear']], 'root.scale': [[0, 2, 'linear']]}), 500)
    assert pose == {'root': {'x': 15.0, 'y': -4.0, 'rotation': math.pi / 2, 'scale': 2.0}, 'pins': {}}
    assert all(type(value) is float for value in pose['root'].values())


def test_pin_channels_default_to_the_pins_rest_position():
    pose = pose_at(POSE_DOC, _keys({'pin:hand.x': [[0, 50, 'linear']], 'pin:head.rotation': [[0, 30, 'linear']],
                                    'pin:head.scale': [[0, 1.5, 'linear']]}), 0)
    pose_dotted = pose_at(POSE_DOC, {'keys': {'pin:arm.l.y': [[0, 9, 'linear']]}}, 0)
    assert pose == {'root': REST_ROOT,
                    'pins': {'hand': {'x': 50.0, 'y': 30.0, 'rotation': 0.0, 'scale': 1.0},
                             'head': {'x': 20.5, 'y': 10.0, 'rotation': pytest.approx(math.pi / 6), 'scale': 1.5}}}
    assert pose_dotted == {'root': REST_ROOT, 'pins': {'arm.l': {'x': 5.0, 'y': 9.0, 'rotation': 0.0, 'scale': 1.0}}}
    assert all(type(value) is float for pin in pose['pins'].values() for value in pin.values())


@pytest.mark.parametrize('degrees, radians', [(180, math.pi), (-90, -math.pi / 2), (720, 4 * math.pi), (45, math.pi / 4)])
def test_rotations_are_degrees_clockwise_turned_into_radians(degrees, radians):
    pose = pose_at(POSE_DOC, _keys({'root.rotation': [[0, degrees, 'linear']],
                                    'pin:head.rotation': [[0, degrees, 'linear']]}), 0)
    assert pose['root']['rotation'] == pytest.approx(radians, abs=1e-12)
    assert pose['pins']['head']['rotation'] == pytest.approx(radians, abs=1e-12)


@pytest.mark.parametrize('curve, at, expected', [
    ('linear', 500, 50.0), ('ease-in', 500, 25.0), ('ease-in', 250, 6.25), ('ease-out', 250, 43.75),
    ('ease-in-out', 250, 12.5), ('ease-in-out', 750, 87.5), ('hold', 999, 0.0), ('no-such-curve', 250, 25.0)])
def test_a_segment_eases_by_the_curve_of_the_key_it_leaves(curve, at, expected):
    pose = pose_at(POSE_DOC, _keys({'root.x': [[0, 0, curve], [1000, 100, 'ease-in']]}), at)
    assert pose['root']['x'] == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize('at', [0, 120, 333.3, 500, 870, 1000, 1500])
def test_a_bezier_segment_samples_as_the_video_keyframes_do(at):
    points = [[0, -20, 'bezier:0.25,0.1,0.25,1'], [1000, 80, 'bezier:0.4,-0.6,0.6,1.6'], [2000, 10, 'linear']]
    expected = video_keyframes.sample(points, at, None)
    assert pose_at(POSE_DOC, _keys({'root.y': points}), at)['root']['y'] == pytest.approx(expected, abs=1e-12)


def test_before_the_first_key_and_after_the_last():
    points = [[100, 5, 'linear'], [200, 7, 'linear']]
    assert pose_at(POSE_DOC, _keys({'root.x': points}), 0)['root']['x'] == 5.0
    assert pose_at(POSE_DOC, _keys({'root.x': points}), 300)['root']['x'] == 7.0


BAD_CHANNELS = {
    'number': 5, 'text': '0,1,linear', 'mapping': {'0': 1}, 'none': None, 'empty': [],
    'point-number': [5], 'point-text': ['abc'], 'point-mapping': [{'ms': 0}],
    'short-point': [[0, 1]], 'long-point': [[0, 1, 'linear', 'x']],
    'nan-ms': [[NAN, 1, 'linear']], 'inf-ms': [[INF, 1, 'linear']], 'text-ms': [['0', 1, 'linear']],
    'bool-ms': [[True, 1, 'linear']], 'huge-int-ms': [[10 ** 400, 1, 'linear']],
    'nan-value': [[0, NAN, 'linear']], 'inf-value': [[0, -INF, 'linear']], 'text-value': [[0, '1', 'linear']],
    'bool-value': [[0, True, 'linear']], 'none-value': [[0, None, 'linear']], 'huge-int-value': [[0, 10 ** 400, 'linear']],
    'curve-none': [[0, 1, None]], 'curve-number': [[0, 1, 3]],
    'descending': [[100, 1, 'linear'], [0, 2, 'linear']], 'same-time-twice': [[0, 1, 'linear'], [0, 2, 'linear']],
    'one-bad-point': [[0, 1, 'linear'], [400, NAN, 'linear'], [900, 3, 'linear']],
    'samples-to-infinity': [[0, -1e308, 'linear'], [1000, 1e308, 'linear']],
}


@pytest.mark.parametrize('points', list(BAD_CHANNELS.values()), ids=list(BAD_CHANNELS))
def test_a_malformed_channel_is_ignored_as_a_whole(points):
    pose = pose_at(POSE_DOC, _keys({'root.x': points, 'root.y': [[0, 3, 'linear']], 'pin:hand.x': points,
                                    'pin:head.rotation': points}), 500)
    assert pose == {'root': {'x': 0.0, 'y': 3.0, 'rotation': 0.0, 'scale': 1.0}, 'pins': {}}


@pytest.mark.parametrize('value', [0, -1, -0.0, -1e-300])
def test_a_scale_not_above_zero_stays_one(value):
    pose = pose_at(POSE_DOC, _keys({'root.scale': [[0, value, 'linear']], 'pin:head.scale': [[0, value, 'linear']],
                                    'pin:head.x': [[0, 1, 'linear']]}), 0)
    assert pose['root']['scale'] == 1.0
    assert pose['pins'] == {'head': {'x': 1.0, 'y': 10.0, 'rotation': 0.0, 'scale': 1.0}}
    sliding = _keys({'root.scale': [[0, 1, 'linear'], [1000, -1, 'linear']]})
    assert pose_at(POSE_DOC, sliding, 500)['root']['scale'] == 1.0          # samples to 0 here
    assert pose_at(POSE_DOC, sliding, 250)['root']['scale'] == 0.5


def test_unknown_channels_are_ignored():
    points = [[0, 7, 'linear']]
    keys = {name: points for name in ('param:mouth', 'bone:arm.rotation', 'pin:nope.x', 'pin:hand.z', 'root.z', 'root',
                                      'pin:hand', 'pin:.x', '', 'Root.x', 'pin:hand.x.y', 'pins:hand.x', ' root.x')}
    keys.update({1: points, None: points, ('root', 'x'): points})
    assert pose_at(POSE_DOC, {'keys': keys}, 0) == REST


JUNK_DOCUMENTS = [None, 5, 'doc', [], {}, {'pins': None}, {'pins': 'x'},
                  {'pins': [None, 5, 'pin', {'id': 3, 'position': [0, 0]}, {'id': 'a'}, {'id': 'b', 'position': 'xy'},
                            {'id': 'c', 'position': [NAN, 0]}, {'id': 'd', 'position': [1]}, {'id': 'e', 'position': [True, 0]},
                            {'id': 'f', 'position': [10 ** 400, 0]}]}]
JUNK_BINDINGS = [None, 5, 'x', [], {'keys': 5}, {'keys': [[0, 1, 'linear']]},
                 {'keys': {f'pin:{pin}.x': [[0, 1, 'linear']] for pin in 'abcdef'}},
                 {'keys': {'root.x': [[0, 1, 'linear'], [1000, 2, 'linear']]}}]
JUNK_TIMES = [NAN, INF, -INF, None, 'x', 10 ** 400, -5]


def test_junk_never_raises():
    for document in JUNK_DOCUMENTS:
        for binding in JUNK_BINDINGS:
            for at in JUNK_TIMES:
                pose = pose_at(document, binding, at)
                assert set(pose) == {'root', 'pins'} and set(pose['root']) == set(REST_ROOT)
                assert all(math.isfinite(value) for value in pose['root'].values())
                assert pose['pins'] == {}, (document, binding, at)            # no pin of these is usable
    assert pose_at(POSE_DOC, {'keys': {'pin:hand.x': [[0, 1, 'linear']]}}, None) == REST


# ---------------------------------------------------------------- a stand-in engine

def _remote(code: str) -> ep.EngineUnavailable:
    return ep.EngineUnavailable('remote', f'引擎报告错误 {code}：stand-in', remote_code=code, remote_message='stand-in')


def _frame(width: int, height: int) -> bytes:
    """Pixel (x, y) is B = x, G = y, R = x + y, A = 255 (each mod 256), rows top first."""
    xs, ys = np.meshgrid(np.arange(width), np.arange(height))
    pixels = np.stack([xs, ys, xs + ys, np.full_like(xs, 255)], axis=-1) % 256
    return pixels.astype(np.uint8).tobytes()


def _need(start) -> ep.EngineUnavailable:
    return ep.EngineUnavailable('remote', '引擎报告错误 need_poses：stand-in', remote_code='need_poses',
                                remote_message='stand-in', remote_detail={'from': start})


def _position(pin: str, frame: int) -> tuple[float, float]:
    """Where the stand-in's simulate says ``pin`` is drawn at ``frame``."""
    return frame + len(pin) / 8, 100 - frame / 4


class StandIn:
    """Plays ``engine_process.Engine``: hello, open, render (``_frame``), step, simulate, close. ``fail[op]`` lists
    errors the next calls of that op raise; ``need`` lists the ``from`` of the need_poses that the next renders
    and steps with ``sim`` answer; ``simulated`` the pins simulate reports (at ``_position``); ``wrong`` makes
    render announce or send the wrong size, ``reply`` replaces simulate's reply."""

    def __init__(self):
        self.calls, self.opened, self.closed, self.fail, self.frames, self.wrong = [], set(), 0, {}, [], None
        self.need, self.simulated, self.reply = [], [], None

    def _raise_planned(self, op):
        planned = self.fail.get(op)
        if planned:
            raise planned.pop(0)

    def call(self, op, *, timeout=5.0, **params):
        assert op != 'render'
        self.calls.append((op, timeout, params))
        self._raise_planned(op)
        if op == 'hello':
            return {'engine': '0.5.0', 'protocol': 4, 'formats': [1]}
        if op == 'open':
            self.opened.add(params['doc'])
            return {'doc': params['doc'], 'meshes': 1, 'vertices': 40, 'triangles': 60, 'pins': 3}
        if op == 'close':
            return {'doc': params['doc'], 'closed': self.opened.discard(params['doc']) is None}
        if op in ('step', 'simulate'):
            if params['doc'] not in self.opened:
                raise _remote('unknown_doc')
            sim = params['sim']
            if op == 'step':
                if self.need:
                    raise _need(self.need.pop(0))
                return {'frame': sim['frame']}
            if self.reply is not None:
                return self.reply
            frames = range(sim['from'], sim['frame'] + 1)
            return {'from': sim['from'], 'frame': sim['frame'],
                    'nodes': {pin: [value for n in frames for value in _position(pin, n)] for pin in self.simulated}}
        raise AssertionError(f'unexpected op {op}')

    def call_frame(self, op, *, timeout=5.0, **params):
        assert op == 'render'
        self.calls.append((op, timeout, params))
        self._raise_planned(op)
        if params['doc'] not in self.opened:
            raise _remote('unknown_doc')
        if 'sim' in params and self.need:
            raise _need(self.need.pop(0))
        width, height = params['width'], params['height']
        frame = bytearray(_frame(width, height))            # as the engine's reader hands it over: writable
        if self.wrong == 'short':
            frame = frame[:-4]
        self.frames.append(frame)
        announced = {'width': width + (self.wrong == 'width'), 'height': height, 'format': 'bgra8', 'bytes': len(frame)}
        return announced, frame

    def close(self):
        self.closed += 1

    def ops(self) -> list[str]:
        return [op for op, _timeout, _params in self.calls]


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A puppet document library of this test's own."""
    root = tmp_path / 'data'
    monkeypatch.setattr('twobyteasr.projects.studio_project.studio_data_root', lambda: root)
    monkeypatch.setattr(store, '_TEXTURE_CHECKS', {})
    return root / 'puppet-docs'


@pytest.fixture(autouse=True)
def fresh_painter_state(monkeypatch):
    """No refusal or log line remembered from another test."""
    monkeypatch.setattr(engine_renderer, '_logged', set())
    monkeypatch.setattr(engine_renderer, '_refused', {})


@pytest.fixture
def engines(monkeypatch):
    """``engine_process.start`` makes stand-ins; the list holds (stand-in, the timeout it was started with)."""
    made = []

    def start(*, timeout=10.0):
        engine = StandIn()
        made.append((engine, timeout))
        return engine
    monkeypatch.setattr(ep, 'start', start)
    return made


def _png(width: int, height: int, pixel) -> bytes:
    """An 8-bit RGBA PNG, every row with filter 0."""
    rows = b''.join(b'\x00' + b''.join(bytes(pixel(x, y)) for x in range(width)) for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def _marked_pixel(x: int, y: int) -> tuple[int, int, int, int]:
    """64 x 64: a transparent 4 px border, grey inside, a red 8 x 8 block centred on (32, 32)."""
    if x < 4 or y < 4 or x > 59 or y > 59:
        return (0, 0, 0, 0)
    return (255, 0, 0, 255) if 28 <= x < 36 and 28 <= y < 36 else (128, 128, 128, 255)


PNG = _png(64, 64, _marked_pixel)
TEXTURE_SHA = hashlib.sha256(PNG).hexdigest()


def _document(puppet_id: str = 'p-task5', texture_sha: str = TEXTURE_SHA) -> dict:
    """The task 4 test puppet: one part with a generated mesh, a position pin in the middle of the red block
    and two fixed pins at the bottom corners; the stage is canvas [-16, 80] on both axes."""
    document = new_document(puppet_id=puppet_id, name='立绘', width=64, height=64, texture_sha=texture_sha)
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                           'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 6, 'simplify': 1}}]
    document['pins'] = [{'id': 'drag', 'mesh': 'm0', 'position': [32, 32], 'kind': 'position'},
                        {'id': 'left', 'mesh': 'm0', 'position': [10, 54], 'kind': 'fixed'},
                        {'id': 'right', 'mesh': 'm0', 'position': [54, 54], 'kind': 'fixed'}]
    return document


def _stored(puppet_id: str = 'p-task5') -> str:
    store.put_texture(PNG)
    return store.put_document(_document(puppet_id))


def _request(doc: str, *, keys=None, width=32, height=18, time_ms=0.0, purpose='preview') -> picture.PuppetFrame:
    pixels = np.zeros((height, width, 4), np.uint8)
    pixels.flags.writeable = False
    binding = {'id': 'p', 'doc': doc} if keys is None else {'id': 'p', 'doc': doc, 'keys': keys}
    return picture.PuppetFrame(binding, 0, 30.0, time_ms, pixels, purpose)


def _counted(monkeypatch, name: str) -> list:
    """Wrap ``store.<name>``; returns the list of the shas it was asked for."""
    asked, original = [], getattr(store, name)

    def counting(sha, *args, **kwargs):
        asked.append(sha)
        return original(sha, *args, **kwargs)
    monkeypatch.setattr(store, name, counting)
    return asked


def _records(caplog, level=None) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == LOGGER and (level is None or record.levelno == level)]


def test_making_a_painter_starts_and_reads_nothing(engines, monkeypatch):
    def no_store(*_args, **_kwargs):
        raise AssertionError('the store was read')
    monkeypatch.setattr(store, 'get_document', no_store)
    monkeypatch.setattr(store, 'texture_path', no_store)
    EngineRenderer('preview')
    EngineRenderer('export')
    assert engines == []


@pytest.mark.parametrize('purpose', ['preview', 'export'])
def test_warm_starts_one_engine_and_only_says_hello_when_warmed_again(engines, purpose):
    painter = EngineRenderer(purpose)
    painter.warm()
    [(engine, timeout)] = engines
    assert timeout == picture.START_TIMEOUT_S[purpose] - 1.0           # inside the lane's warm-up bound
    painter.warm()
    assert len(engines) == 1 and engine.ops() == ['hello']
    assert engine.calls[0][1] <= timeout


def test_render_opens_a_document_once_then_draws_at_the_requested_size(engines, library):
    doc = _stored()
    painter = EngineRenderer('preview')
    out = painter.render(_request(doc, width=32, height=18))              # starts the engine if it has none
    [(engine, _timeout)] = engines
    assert engine.ops() == ['open', 'render']
    _op, _timeout, opened = engine.calls[0]
    assert opened['doc'] == doc and opened['document'] == store.get_document(doc)
    [texture] = opened['textures']
    assert texture['id'] == 't0' and texture['sha256'] == TEXTURE_SHA and Path(texture['path']).is_absolute()
    assert hashlib.sha256(Path(texture['path']).read_bytes()).hexdigest() == TEXTURE_SHA
    _op, _timeout, rendered = engine.calls[1]
    assert rendered == {'doc': doc, 'width': 32, 'height': 18, 'pose': REST, 'deform': 'arap'}
    assert out.shape == (18, 32, 4) and out.dtype == np.uint8
    assert tuple(out[5, 7]) == (7, 5, 12, 255) and tuple(out[17, 31]) == (31, 17, 48, 255)   # B, G, R, A
    assert out.flags.writeable is False                                     # a read-only view of the frame
    assert np.shares_memory(out, np.frombuffer(engine.frames[-1], np.uint8)), 'the frame was copied'
    moved = painter.render(_request(doc, keys={'pin:drag.x': [[0, 40, 'linear']]}, width=8, height=8))
    assert engine.ops() == ['open', 'render', 'render'] and moved.shape == (8, 8, 4)
    assert engine.calls[2][2]['pose'] == {'root': REST_ROOT, 'pins': {'drag': {'x': 40.0, 'y': 32.0, 'rotation': 0.0,
                                                                                'scale': 1.0}}}
    assert len(engines) == 1


@pytest.mark.parametrize('purpose', ['preview', 'export'])
def test_each_engine_call_fits_inside_the_lanes_wait(engines, library, purpose):
    doc = _stored()
    painter = EngineRenderer(purpose)
    painter.render(_request(doc, purpose=purpose))
    [(engine, started)] = engines
    timeouts = {op: timeout for op, timeout, _params in engine.calls}
    assert started == picture.START_TIMEOUT_S[purpose] - 1.0
    assert timeouts['open'] == picture.START_TIMEOUT_S[purpose] - 1.0     # a document's start-up, like the engine's
    # Final review C7: the frame's engine timeout ends 0.3 s after the lane's wait, never at the same time, so
    # the lane alone decides that a frame timed out and the engine is ended only for a frame that never comes.
    assert timeouts['render'] == pytest.approx(picture.TIMEOUT_S[purpose] + 0.3)


def test_the_preview_painter_hands_back_its_last_frame_when_asked_for_it_again(engines, library, identity):
    """Final review C11: a paused or repainted preview asks for the same frame again; the preview painter
    keeps the last frame drawn of each document (size, pose, deform, core pack) and asks the engine once.
    Another pose, size or core pack, an engine ended or the document opened again draws anew; export never
    keeps one (task 3 review: a frame per document, test_the_preview_memory_keeps_a_frame_per_document)."""
    doc = _stored()
    keys = {'root.x': [[0, 0, 'linear'], [1000, 10, 'linear']]}
    painter = EngineRenderer('preview')
    first = painter.render(_request(doc, keys=keys))
    [(engine, _)] = engines
    assert painter.render(_request(doc, keys=keys)) is first and engine.ops() == ['open', 'render']
    assert painter.render(_request(doc, keys=keys, time_ms=500)) is not first                  # another pose
    assert engine.ops() == ['open', 'render', 'render']
    moved = painter.render(_request(doc, keys=keys, time_ms=500))
    assert painter.render(_request(doc, keys=keys, time_ms=500, width=40)) is not moved       # another size
    assert engine.ops().count('render') == 3
    other = _stored('p-other')
    for _ in range(3):
        painter.render(_request(other))
    assert engine.ops() == ['open', 'render', 'render', 'render', 'open', 'render']           # opened, drawn, kept
    painter.close()
    painter.render(_request(other))                                                            # a new engine
    assert engines[-1][0].ops() == ['open', 'render']
    identity[0] = '0.5.1:bbbbbbbbbbbbbbbb'
    with pytest.raises(picture.Unavailable):
        painter.render(_request(_stored('p-other')))                                           # the pack changed
    painter.warm()
    painter.render(_request(_stored('p-other')))
    assert engines[-1][0].ops() == ['open', 'render']
    exporter = EngineRenderer('export')
    exporter.render(_request(doc, purpose='export'))
    exporter.render(_request(doc, purpose='export'))
    assert engines[-1][0].ops() == ['open', 'render', 'render']


# root.x moves 1 px a millisecond: a request at another time is another pose, which the preview painter's
# last frame (final review C11) does not answer.
MOVING = {'root.x': [[0, 0, 'linear'], [1000, 1000, 'linear']]}


def test_a_document_the_engine_let_go_is_opened_again_once(engines, library):
    doc = _stored()
    painter = EngineRenderer('preview')
    painter.render(_request(doc, keys=MOVING, time_ms=1))
    [(engine, _timeout)] = engines
    engine.opened.clear()                                                   # dropped from the engine's 8
    out = painter.render(_request(doc, keys=MOVING, time_ms=2))
    assert out is not None and engine.ops() == ['open', 'render', 'render', 'open', 'render']
    engine.fail['render'] = [_remote('unknown_doc'), _remote('unknown_doc')]
    with pytest.raises(ep.EngineUnavailable) as caught:
        painter.render(_request(doc, keys=MOVING, time_ms=3))
    assert caught.value.remote_code == 'unknown_doc'
    assert engine.ops()[5:] == ['render', 'open', 'render']                 # once again, not more


@pytest.mark.parametrize('code', ['too_large', 'bad_document', 'bad_pose', 'bad_texture', 'newer_document',
                                  'bad_request', 'internal'])
def test_a_frame_the_engine_refuses_shows_the_source_and_is_logged_once(engines, library, caplog, code):
    caplog.set_level(logging.INFO, logger=LOGGER)
    doc = _stored()
    painter = EngineRenderer('preview')
    painter.render(_request(doc, keys=MOVING, time_ms=1))
    [(engine, _timeout)] = engines
    engine.fail['render'] = [_remote(code) for _ in range(3)]
    assert [painter.render(_request(doc, keys=MOVING, time_ms=2 + k)) for k in range(3)] == [None, None, None]
    [record] = _records(caplog)
    assert doc in record.getMessage() and code in record.getMessage()
    assert painter.render(_request(doc, keys=MOVING, time_ms=5)) is not None    # not a failure of the engine
    assert len(engines) == 1 and engine.closed == 0


@pytest.mark.parametrize('code', ['bad_document', 'newer_document', 'too_large', 'bad_request'])
def test_a_document_the_engine_cannot_open_is_not_sent_again(engines, library, caplog, code):
    caplog.set_level(logging.INFO, logger=LOGGER)
    doc = _stored()
    painter = EngineRenderer('preview')
    painter.warm()
    [(engine, _timeout)] = engines
    engine.fail['open'] = [_remote(code)]
    assert [painter.render(_request(doc)) for _ in range(4)] == [None] * 4
    assert engine.ops() == ['open']
    [record] = _records(caplog)
    assert doc in record.getMessage() and code in record.getMessage()
    assert engine.closed == 0


@pytest.fixture
def clock(monkeypatch):
    """engine_renderer's clock, moved on only by ``clock.advance(seconds)``: RECHECK_S without sleeping, so a
    slow machine cannot make "not asked again so soon" late (final review C10)."""
    now = [1000.0]
    clock = SimpleNamespace(monotonic=lambda: now[0], advance=lambda seconds: now.__setitem__(0, now[0] + seconds))
    monkeypatch.setattr(engine_renderer, 'time', clock)
    return clock


@pytest.mark.parametrize('code', ['bad_texture', 'internal'])
def test_a_document_that_failed_to_open_for_now_is_tried_again_later(engines, library, caplog, monkeypatch, clock,
                                                                      code):
    caplog.set_level(logging.INFO, logger=LOGGER)
    doc = _stored()
    asked = _counted(monkeypatch, 'get_document')
    painter = EngineRenderer('preview')
    painter.warm()
    [(engine, _timeout)] = engines
    engine.fail['open'] = [_remote(code), _remote(code)]
    assert [painter.render(_request(doc)) for _ in range(3)] == [None] * 3
    assert engine.ops() == ['open'] and asked == [doc]
    clock.advance(engine_renderer.RECHECK_S - 0.01)
    assert painter.render(_request(doc)) is None and engine.ops() == ['open']   # not yet
    clock.advance(0.01)
    assert painter.render(_request(doc)) is None
    assert engine.ops() == ['open', 'open'] and asked == [doc, doc]        # the store is asked again too
    clock.advance(engine_renderer.RECHECK_S)
    assert painter.render(_request(doc)) is not None
    assert len(_records(caplog)) == 1


@pytest.mark.parametrize('code', ['crashed', 'timeout', 'protocol_mismatch', 'remote:unknown_op', 'remote:no_such_code'])
@pytest.mark.parametrize('op', ['open', 'render'])
def test_engine_trouble_raises_and_the_next_warm_up_starts_another_engine(engines, library, code, op):
    doc = _stored()
    painter = EngineRenderer('preview')
    painter.warm()
    [(first, _timeout)] = engines
    trouble = _remote(code.split(':')[1]) if code.startswith('remote:') else ep.EngineUnavailable(code, 'stand-in trouble')
    first.fail[op] = [trouble]
    with pytest.raises(ep.EngineUnavailable):
        painter.render(_request(doc))
    assert first.closed == 1                                                # the engine is let go
    painter.warm()
    assert len(engines) == 2
    second = engines[1][0]
    assert painter.render(_request(doc)) is not None
    assert second.ops() == ['open', 'render']                              # opened again in the new engine


def _engine_down(painter, engines, doc, op, code):
    """Warm the painter with a new stand-in and have its next ``op`` end the engine with ``code``."""
    painter.close()
    painter.warm()
    engines[-1][0].fail[op] = [ep.EngineUnavailable(code, 'stand-in trouble')]
    with pytest.raises(ep.EngineUnavailable):
        painter.render(_request(doc))


@pytest.mark.parametrize('code', ['timeout', 'crashed'])
@pytest.mark.parametrize('op', ['open', 'render'])
def test_a_document_that_takes_the_engine_down_twice_in_a_row_is_not_sent_again(engines, library, caplog, op, code):
    """Final review A3: one document that ends the engine every time (an open or a frame that times out or
    kills it) would take the lane down every rest. After the second time in a row this painter shows the
    source for it without sending it again, says so once, and other documents still draw."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    doc, other = _stored(), _stored('p-other')
    painter = EngineRenderer('preview')
    _engine_down(painter, engines, doc, op, code)
    assert _records(caplog, logging.WARNING) == []                          # once is not yet a pattern
    _engine_down(painter, engines, doc, op, code)
    [record] = _records(caplog, logging.WARNING)
    assert doc in record.getMessage() and code in record.getMessage()
    painter.warm()
    engine = engines[-1][0]
    assert [painter.render(_request(doc)) for _ in range(3)] == [None] * 3
    assert engine.ops() == []                                               # nothing sent for it
    assert painter.render(_request(other)) is not None
    assert len(_records(caplog, logging.WARNING)) == 1


def test_a_document_drawn_in_between_is_not_counted_against(engines, library, caplog):
    """The count is of times in a row: an open that succeeds clears the opens' count, a frame drawn clears
    the frames' count. A frame that ends the engine after a good open still counts with the frame before."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    doc = _stored()
    painter = EngineRenderer('preview')
    _engine_down(painter, engines, doc, 'open', 'timeout')
    painter.warm()
    assert painter.render(_request(doc)) is not None                        # opened and drawn
    _engine_down(painter, engines, doc, 'open', 'timeout')
    painter.warm()
    assert painter.render(_request(doc)) is not None                        # still sent: not twice in a row
    _engine_down(painter, engines, doc, 'render', 'crashed')
    painter.warm()
    assert painter.render(_request(doc)) is not None                        # a frame drawn clears it
    _engine_down(painter, engines, doc, 'render', 'crashed')
    _engine_down(painter, engines, doc, 'render', 'crashed')                 # opened fine in between, still twice
    painter.warm()
    assert painter.render(_request(doc)) is None and engines[-1][0].ops() == []
    assert len(_records(caplog, logging.WARNING)) == 1


@pytest.mark.parametrize('wrong', ['short', 'width'])
def test_a_frame_of_the_wrong_size_is_engine_trouble(engines, library, wrong):
    doc = _stored()
    painter = EngineRenderer('preview')
    painter.warm()
    [(engine, _timeout)] = engines
    engine.wrong = wrong
    with pytest.raises(ep.EngineUnavailable):
        painter.render(_request(doc))
    assert engine.closed == 1


def test_the_document_cache_is_bounded(engines, library, monkeypatch):
    shas = [_stored(f'p-{index}') for index in range(engine_renderer.DOCUMENTS + 2)]
    asked = _counted(monkeypatch, 'get_document')
    paths = _counted(monkeypatch, 'texture_path')
    painter = EngineRenderer('preview')
    for sha in shas:
        assert painter.render(_request(sha)) is not None
    assert asked == shas and len(paths) == len(shas)
    painter.render(_request(shas[-1]))
    assert asked == shas                                                    # kept
    painter.render(_request(shas[0]))
    assert asked == shas + [shas[0]]                                        # the oldest was let go


def test_a_missing_document_is_asked_for_again_later_but_not_every_frame(engines, library, caplog, monkeypatch, clock):
    caplog.set_level(logging.INFO, logger=LOGGER)
    doc = digest(validate(_document('p-later')))                            # its sha, not stored yet
    asked = _counted(monkeypatch, 'get_document')
    painter = EngineRenderer('preview')
    assert [painter.render(_request(doc)) for _ in range(5)] == [None] * 5
    assert asked == [doc]
    [record] = _records(caplog, logging.WARNING)
    assert doc in record.getMessage()
    clock.advance(engine_renderer.RECHECK_S)
    assert painter.render(_request(doc)) is None
    assert asked == [doc, doc] and engines == []                            # nothing to draw: no engine yet
    assert _stored('p-later') == doc
    clock.advance(engine_renderer.RECHECK_S - 0.01)
    assert painter.render(_request(doc)) is None                            # not asked again so soon
    clock.advance(0.01)
    assert painter.render(_request(doc)) is not None
    assert asked == [doc, doc, doc] and len(_records(caplog)) == 1
    [(engine, _timeout)] = engines
    assert engine.ops() == ['open', 'render']


def test_a_missing_texture_is_like_a_missing_document(engines, library, caplog, monkeypatch, clock):
    caplog.set_level(logging.INFO, logger=LOGGER)
    doc = store.put_document(_document('p-no-texture'))                     # the texture was never stored
    painter = EngineRenderer('preview')
    assert [painter.render(_request(doc)) for _ in range(3)] == [None] * 3
    [record] = _records(caplog, logging.WARNING)
    assert doc in record.getMessage() and TEXTURE_SHA in record.getMessage()
    store.put_texture(PNG)
    clock.advance(engine_renderer.RECHECK_S)
    assert painter.render(_request(doc)) is not None
    assert len(_records(caplog)) == 1


def test_a_request_longer_than_the_engine_reads_is_never_sent(engines, library, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger=LOGGER)
    monkeypatch.setattr(engine_renderer, '_REQUEST_LIMIT', 4000)
    store.put_texture(PNG)
    document = _document('p-huge')
    vertices = [float(value % 64) for value in range(2000)]
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': vertices, 'uvs': vertices,
                           'triangles': list(range(3 * 300))}]
    doc = store.put_document(document)
    painter = EngineRenderer('preview')
    painter.warm()
    [(engine, _timeout)] = engines
    assert [painter.render(_request(doc)) for _ in range(3)] == [None] * 3
    assert 'open' not in engine.ops()
    [record] = _records(caplog)
    assert doc in record.getMessage()
    assert painter.render(_request(_stored())) is not None                  # other puppets still draw


def test_close_ends_the_engine_and_may_be_called_twice(engines, library):
    EngineRenderer('preview').close()                                      # never warmed: nothing to end
    painter = EngineRenderer('preview')
    painter.warm()
    [(engine, _timeout)] = engines
    painter.close()
    painter.close()
    assert engine.closed == 1


def test_an_engine_that_speaks_another_protocol_is_started_once_per_pack(monkeypatch):
    """An installed pack whose engine answers another protocol (the 0.1.0 pack is protocol 1): one engine
    is started and refused, then none again for that pack in this process, whichever lane asks."""
    started = []

    def start(*, timeout=10.0):
        started.append(timeout)
        raise ep.EngineUnavailable('protocol_mismatch', 'the engine speaks protocol 1')
    monkeypatch.setattr(ep, 'start', start)
    monkeypatch.setattr(picture, 'renderer_identity', lambda: '0.1.0:0123456789abcdef')
    for purpose in ('preview', 'export', 'preview'):
        with pytest.raises(picture.Unavailable) as caught:
            EngineRenderer(purpose).warm()
        assert caught.value.reason == 'protocol_mismatch'
    assert len(started) == 1
    monkeypatch.setattr(picture, 'renderer_identity', lambda: '0.3.0:fedcba9876543210')    # the pack was updated
    with pytest.raises(picture.Unavailable):
        EngineRenderer('preview').warm()
    assert len(started) == 2


@pytest.mark.parametrize('code', ['not_installed', 'outdated', 'entry_tampered', 'node_missing'])
def test_a_refusal_before_any_process_is_unavailable(monkeypatch, code):
    started = []

    def start(*, timeout=10.0):
        started.append(timeout)
        raise ep.EngineUnavailable(code, 'refused before starting')
    monkeypatch.setattr(ep, 'start', start)
    for _round in range(2):
        with pytest.raises(picture.Unavailable) as caught:
            EngineRenderer('preview').warm()
        assert caught.value.reason == code
    assert len(started) == 2                                                # cheap: not remembered


@pytest.mark.parametrize('code', ['crashed', 'timeout', 'start_failed'])
def test_an_engine_that_failed_to_start_raises_its_error(monkeypatch, code):
    def start(*, timeout=10.0):
        raise ep.EngineUnavailable(code, 'it fell over')
    monkeypatch.setattr(ep, 'start', start)
    with pytest.raises(ep.EngineUnavailable) as caught:
        EngineRenderer('preview').warm()
    assert caught.value.code == code


@pytest.fixture
def identity(monkeypatch):
    """``picture.renderer_identity`` answers ``identity[0]``; a test changes it to update the core pack."""
    current = ['0.3.0:aaaaaaaaaaaaaaaa']
    monkeypatch.setattr(picture, 'renderer_identity', lambda: current[0])
    return current


def test_a_frame_after_the_core_pack_changed_ends_the_engine_before_it_draws(engines, library, identity):
    """Review r1 finding 1: the engine of the old core pack draws nothing once the installed pack is
    another; the frame raises ``Unavailable`` so the lane warms the painter up again, with a new engine."""
    doc = _stored()
    painter = EngineRenderer('preview')
    painter.warm()
    assert painter.render(_request(doc)) is not None
    [(old, _timeout)] = engines
    identity[0] = '0.5.1:bbbbbbbbbbbbbbbb'
    with pytest.raises(picture.Unavailable) as caught:
        painter.render(_request(doc))
    assert caught.value.reason == 'core_pack_changed'
    assert old.closed == 1 and old.ops() == ['open', 'render']             # nothing more asked of it
    painter.warm()
    [_, (new, _timeout)] = engines
    assert painter.render(_request(doc)) is not None
    assert new.ops() == ['open', 'render'] and old.closed == 1
    painter.close()


def test_a_warm_up_after_the_core_pack_changed_starts_a_new_engine(engines, identity):
    painter = EngineRenderer('export')
    painter.warm()
    identity[0] = '0.5.1:bbbbbbbbbbbbbbbb'
    painter.warm()
    [(old, _), (new, _)] = engines
    assert old.closed == 1 and old.ops() == []                             # not even asked for hello
    painter.warm()
    assert len(engines) == 2 and new.ops() == ['hello']                    # the same pack: kept


def test_an_engine_started_while_the_core_pack_became_busy_is_ended_before_warm_returns(engines, identity,
                                                                                         monkeypatch):
    """Final review C9: the default factory looks at the busy mark before it makes the painter, but the install
    or removal may begin while warm() is starting the engine in the pack's folder. warm() looks again before
    and after the start: an engine started meanwhile is ended at once and the lane rests as for a busy pack."""
    painter = EngineRenderer('preview')
    started = ep.start

    def start_then_busy(**options):
        engine = started(**options)
        monkeypatch.setattr(picture, '_core_pack_busy', True)              # the install began meanwhile
        return engine
    monkeypatch.setattr(ep, 'start', start_then_busy)
    with pytest.raises(picture.Unavailable) as caught:
        painter.warm()
    [(engine, _)] = engines
    assert caught.value.reason == 'core_pack_busy' and engine.closed == 1
    with pytest.raises(picture.Unavailable):
        painter.warm()                                                      # still busy: nothing started
    assert len(engines) == 1
    monkeypatch.setattr(picture, '_core_pack_busy', False)
    monkeypatch.setattr(ep, 'start', started)
    painter.warm()
    assert len(engines) == 2 and engines[1][0].closed == 0


def test_a_document_the_old_engine_would_not_open_is_sent_to_the_new_one(engines, library, identity):
    doc = _stored()
    painter = EngineRenderer('preview')
    painter.warm()
    [(old, _)] = engines
    old.fail['open'] = [_remote('newer_document')]
    assert painter.render(_request(doc)) is None
    assert painter.render(_request(doc)) is None and old.ops() == ['open']
    identity[0] = '0.5.1:bbbbbbbbbbbbbbbb'                                  # the update that reads it
    with pytest.raises(picture.Unavailable):
        painter.render(_request(doc))
    painter.warm()
    assert painter.render(_request(doc)) is not None
    [_, (new, _)] = engines
    assert new.ops() == ['open', 'render']


# ---------------------------------------------------------------- sway chains, against the stand-in

def _chained_document(puppet_id: str = 'p-chains', hide=False) -> dict:
    """``_document`` with two more position pins under 'drag' and one at the top left; chains 'tail' (drag, n1,
    n2), 'other' (the fixed 'left', o1) and the bones chain 'rig'. ``hide``: the part is hidden."""
    document = _document(puppet_id)
    document['parts'][0]['visible'] = not hide
    document['pins'] += [{'id': 'n1', 'mesh': 'm0', 'position': [32, 42], 'kind': 'position'},
                         {'id': 'n2', 'mesh': 'm0', 'position': [32, 50], 'kind': 'bend'},
                         {'id': 'o1', 'mesh': 'm0', 'position': [14, 14], 'kind': 'position'}]
    document['chains'] = [{'id': 'tail', 'kind': 'pins', 'nodes': ['drag', 'n1', 'n2'], 'preset': 'ahoge'},
                          {'id': 'other', 'kind': 'pins', 'nodes': ['left', 'o1'], 'preset': 'skirt', 'seed': 2},
                          {'id': 'rig', 'kind': 'bones', 'nodes': []}]
    return document


def test_dynamic_drive_is_sampled_by_real_engine_and_cached_by_key(tmp_path):
    from twobyteasr.puppet import clip_binding, engine_process, pose, rig
    doc = _chained_document()
    doc['chains'][0].update(preset='long_hair', params={'gravity': 0, 'wind': {'strength': 0}})
    doc['chains'][1].update(preset='breath')
    record = {'keys': {'chain:tail.wind': [[0, 0., 'linear'], [480, 0., 'linear'], [520, 1., 'linear']],
                       'chain:other.depth': [[0, 0., 'linear'], [1000, .2, 'linear']]}}
    poses = pose._poses(doc, record, 25., 0, 25)
    assert 'chains' not in pose_at(doc, {}, 500)
    assert poses[12]['chains']['tail']['wind'] == 0 and poses[13]['chains']['tail']['wind'] == 1
    assert pose_at(doc, record, 500)['chains'] == {'tail': {'wind': .5}, 'other': {'depth': .1}}
    assert max(len(json.dumps(p, separators=(',', ':')).encode()) for p in poses) <= pose._pose_bound(doc, record)
    part = rig.part_of(doc, record, 'chain:tail')
    assert part.key_times == (0, 480, 520)
    broken = {'keys': {'chain:tail.wind': [[], [0, .3, 'linear'], None]}}
    assert not rig.toggle_drive(doc, broken, [part.id], 'wind', 0).get('keys')
    moved = rig.key_moved(record, part, 520, 720)
    assert rig.feel_at(doc, moved, part.id, 600)['wind'] == .5
    assert clip_binding.performance_digest(moved) != clip_binding.performance_digest(record)
    assert rig.key_removed(moved, part, 720)['keys']['chain:tail.wind'] == record['keys']['chain:tail.wind'][:2]
    assert 'chain:tail.wind' not in rig.remove(doc, record, part.id)[1]['keys']
    node = engine_process.node_binary()
    if not node:
        pytest.skip('requires Node')
    texture = tmp_path/'poster.png'
    texture.write_bytes(PNG)
    folder = ROOT/'puppet'
    with engine_process.Engine._launch(node, folder/'engine'/'index.ts', folder) as engine:
        assert engine.call('hello')['chainKeys']
        engine.call('open', doc='d', document=doc,
                    textures=[{'id': 't0', 'path': str(texture), 'sha256': TEXTURE_SHA}])
        def track(rows, key):
            sim = dict(key=key, fps=25., frame=25, poses=rows, **{'from': 0})
            return engine.call('simulate', doc='d', sim=sim)['nodes']['n2']
        tip = track(poses, 'animated')
        static = track(pose._poses(doc, {}, 25., 0, 25), 'static')
        assert tip[:26] == static[:26] == [32, 50] * 13
        assert max(abs(x-32.) for x in tip[26::2]) > 1
        assert tip == track(poses, 'animated')


def _stored_chained(puppet_id: str = 'p-chains', hide=False) -> str:
    store.put_texture(PNG)
    return store.put_document(_chained_document(puppet_id, hide))


SWAY_KEYS = {'root.x': [[0, 0, 'linear'], [1000, 30, 'ease-in']], 'pin:drag.y': [[0, 32, 'linear'], [2000, 20, 'linear']]}


def _clip(doc: str, frame: int, *, keys=SWAY_KEYS, baked=None, fps=25.0, time_ms=None, width=32, height=18,
          purpose='preview') -> picture.PuppetFrame:
    """A request for ``frame`` of a clip at ``fps``; ``time_ms`` defaults to the frame's time, as picture gives it."""
    pixels = np.zeros((height, width, 4), np.uint8)
    pixels.flags.writeable = False
    binding = {'id': 'p', 'doc': doc, 'fps': fps}
    if keys is not None:
        binding['keys'] = keys
    if baked is not None:
        binding['baked'] = baked
    return picture.PuppetFrame(binding, frame, fps, frame * 1000 / fps if time_ms is None else time_ms, pixels, purpose)


def _sent(engine, op=None) -> list[dict]:
    return [params for name, _timeout, params in engine.calls if op is None or name == op]


def _poses(doc: str, request, first: int, last: int) -> list[dict]:
    document = store.get_document(doc)
    return [pose_at(document, request.binding, physics.frame_ms(n, request.fps)) for n in range(first, last + 1)]


def test_a_document_with_an_active_chain_is_asked_with_sim(engines, library):
    """Test 1: the frame by its number, from itself, with its one pose sampled at frame_ms (time_ms is not read),
    the clip's performance digest as the key, its fps, and off = its baked chains the document has."""
    doc = _stored_chained()
    painter = EngineRenderer('preview')
    request = _clip(doc, 40, baked=['other', 'gone', 'rig', 'other'], time_ms=123456.0)
    assert painter.render(request) is not None
    [(engine, _timeout)] = engines
    assert engine.ops() == ['open', 'render']
    rendered = _sent(engine, 'render')[0]
    assert sorted(rendered) == ['deform', 'doc', 'height', 'sim', 'width'] and rendered['deform'] == 'arap'
    assert rendered['sim'] == {'key': clip_binding.performance_digest(request.binding), 'fps': 25.0, 'frame': 40,
                               'from': 40, 'off': ['other', 'rig'], 'poses': _poses(doc, request, 40, 40)}
    assert rendered['sim']['poses'][0] == pose_at(store.get_document(doc), request.binding, 1600.0)
    assert rendered['sim']['poses'][0] != pose_at(store.get_document(doc), request.binding, 123456.0)
    plain = _clip(doc, 7, keys=None, fps=30.0)                              # no performance data: key '-'
    painter.render(plain)
    assert _sent(engine, 'render')[1]['sim'] == {'key': '-', 'fps': 30.0, 'frame': 7, 'from': 7, 'off': [],
                                                 'poses': [REST]}


@pytest.mark.parametrize('how', ['no chains', 'all baked', 'hidden part'])
def test_a_document_without_an_active_chain_is_asked_with_a_pose_as_before(engines, library, how):
    doc = {'no chains': _stored, 'all baked': _stored_chained,
           'hidden part': lambda: _stored_chained('p-hidden', hide=True)}[how]()
    painter = EngineRenderer('export')
    request = _clip(doc, 40, baked=['tail', 'other'] if how == 'all baked' else None, time_ms=900.0, purpose='export')
    assert painter.render(request) is not None
    [(engine, _timeout)] = engines
    rendered = _sent(engine, 'render')[0]
    assert rendered == {'doc': doc, 'width': 32, 'height': 18, 'deform': 'arap',
                        'pose': pose_at(store.get_document(doc), request.binding, 900.0)}   # time_ms, as before


def test_need_poses_brings_the_poses_from_that_frame_and_a_second_one_is_engine_trouble(engines, library):
    """Test 2: need_poses from S: once more, with exactly the poses S..frame; a second need_poses raises."""
    doc = _stored_chained()
    painter = EngineRenderer('preview')
    painter.warm()
    [(engine, started)] = engines
    engine.need = [7]
    request = _clip(doc, 12)
    assert painter.render(request) is not None
    first, again = _sent(engine, 'render')
    assert first['sim']['from'] == 12 and len(first['sim']['poses']) == 1
    assert again['sim']['from'] == 7 and again['sim']['frame'] == 12 and again['sim']['poses'] == _poses(doc, request, 7, 12)
    assert {key: again['sim'][key] for key in ('key', 'fps', 'off')} == {key: first['sim'][key] for key in ('key', 'fps', 'off')}
    timeouts = [timeout for op, timeout, _params in engine.calls if op == 'render']
    assert timeouts == [pytest.approx(picture.TIMEOUT_S['preview'] + 0.3), started]   # catching up: as an open
    engine.need = [3, 3]
    with pytest.raises(ep.EngineUnavailable) as caught:
        painter.render(_clip(doc, 13))
    assert caught.value.code == 'protocol_mismatch' and engine.closed == 1     # not looped: let go
    assert engine.ops()[-2:] == ['render', 'render']


@pytest.mark.parametrize('start', [None, -1, 13, 2.5, '3', True])
def test_a_need_poses_without_a_sane_frame_is_engine_trouble(engines, library, start):
    doc = _stored_chained()
    painter = EngineRenderer('preview')
    painter.warm()
    [(engine, _)] = engines
    engine.fail['render'] = [ep.EngineUnavailable('remote', 'x', remote_code='need_poses', remote_message='x',
                                                  remote_detail={} if start is None else {'from': start})]
    with pytest.raises(ep.EngineUnavailable):
        painter.render(_clip(doc, 12))
    assert engine.closed == 1 and engine.ops() == ['open', 'render']


@pytest.mark.parametrize('frame, steps', [(9000, [(0, 4095), (4096, 8191)]), (8191, [(0, 4095)]), (4095, []),
                                          (4096, [(0, 4095)])])
def test_a_far_jump_steps_in_chunks_of_4096_then_renders_the_rest(engines, library, frame, steps):
    """Test 2: more than 4096 poses: step requests of 4096 each from S, then the render with the rest; every
    pose S..frame sent once, in order."""
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, started)] = engines
    engine.need = [0]
    request = _clip(doc, frame, purpose='export')
    assert painter.render(request) is not None
    sent = [(op, params['sim']) for op, _timeout, params in engine.calls if op in ('step', 'render')]
    assert [op for op, _sim in sent] == ['render'] + ['step'] * len(steps) + ['render']
    assert [(sim['from'], sim['frame']) for op, sim in sent[1:-1]] == steps
    assert sent[-1][1]['frame'] == frame and sent[-1][1]['from'] == (steps[-1][1] + 1 if steps else 0)
    poses = [pose for _op, sim in sent[1:] for pose in sim['poses']]
    assert poses == _poses(doc, request, 0, frame)
    assert all(len(sim['poses']) <= 4096 and len(sim['poses']) == sim['frame'] - sim['from'] + 1 for _op, sim in sent)
    assert all(timeout == started for op, timeout, _params in engine.calls[2:])      # catching up: as an open


def test_a_step_that_answers_need_poses_is_engine_trouble(engines, library):
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, _)] = engines
    engine.need = [0, 4]
    with pytest.raises(ep.EngineUnavailable):
        painter.render(_clip(doc, 5000, purpose='export'))
    assert engine.closed == 1 and engine.ops()[-1] == 'step'


def test_a_simulated_document_the_engine_let_go_is_opened_again_and_caught_up(engines, library):
    doc = _stored_chained()
    painter = EngineRenderer('preview')
    request = _clip(doc, 20)
    painter.render(request)
    [(engine, _)] = engines
    engine.opened.clear()                                                   # dropped from the engine's 8
    engine.need = [0]                                                       # and its simulations with it
    assert painter.render(_clip(doc, 21)) is not None
    assert engine.ops() == ['open', 'render', 'render', 'open', 'render', 'render']
    assert _sent(engine, 'render')[-1]['sim']['poses'] == _poses(doc, request, 0, 21)


def _asked(engine) -> list[tuple]:
    """(frame, from, how many poses) of every render with ``sim`` the stand-in was sent."""
    return [(sent['sim']['frame'], sent['sim']['from'], len(sent['sim']['poses'])) for sent in _sent(engine, 'render')]


def test_frames_the_player_skipped_go_in_the_first_request(engines, library):
    """Final review Minor 4: the painter remembers, per (document, simulation key, fps), the last frame it got
    drawn or stepped; a frame up to 30 after it is asked with the poses from the frame after that one in the
    first request, so a skipped frame costs no need_poses round trip. A jump back, one more than 30 frames
    ahead, the same frame again and another simulation are asked from the frame itself, as before."""
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, _)] = engines
    for frame, fps in ((10, 25.0), (13, 25.0), (43, 25.0), (74, 25.0), (74, 25.0), (60, 25.0), (61, 30.0),
                       (62, 25.0)):
        assert painter.render(_clip(doc, frame, fps=fps, purpose='export')) is not None
    assert _asked(engine) == [(10, 10, 1), (13, 11, 3), (43, 14, 30), (74, 74, 1), (74, 74, 1), (60, 60, 1),
                              (61, 61, 1), (62, 61, 2)]
    request = _clip(doc, 13, purpose='export')
    assert _sent(engine, 'render')[1]['sim']['poses'] == _poses(doc, request, 11, 13)
    assert _sent(engine, 'render')[2]['sim']['poses'] == _poses(doc, request, 14, 43)
    assert engine.ops().count('render') == 8                                # not one need_poses


def test_a_skip_the_engine_cannot_go_on_from_falls_back_to_need_poses(engines, library):
    """Final review Minor 4: the poses of skipped frames are a guess that the engine still holds the state; when
    it does not (its simulation was let go), need_poses is answered as before. After a step, the frame after
    the step is the one remembered; after the engine is let go, or the document opened again (unknown_doc),
    nothing is remembered and the frame is asked from itself."""
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, _)] = engines
    painter.render(_clip(doc, 10, purpose='export'))
    engine.need = [5]                                                       # its simulation was let go
    assert painter.render(_clip(doc, 12, purpose='export')) is not None
    assert _asked(engine)[1:] == [(12, 11, 2), (12, 5, 8)]
    engine.need = [0]
    assert painter.render(_clip(doc, 4200, purpose='export')) is not None  # a step of 4096, then the render
    assert painter.render(_clip(doc, 4203, purpose='export')) is not None
    assert _asked(engine)[-1] == (4203, 4201, 3)
    engine.opened.clear()                                                   # the engine let the document go
    engine.need = [0]
    assert painter.render(_clip(doc, 4205, purpose='export')) is not None
    assert engine.ops()[-5:] == ['render', 'open', 'render', 'step', 'render'] and _asked(engine)[-3:] == [
        (4205, 4204, 2), (4205, 4205, 1), (4205, 4096, 110)]
    engine.fail['render'] = [ep.EngineUnavailable('crashed', 'stand-in died')]
    with pytest.raises(ep.EngineUnavailable):
        painter.render(_clip(doc, 4206, purpose='export'))
    painter.warm()
    second = engines[-1][0]
    second.need = [0]
    assert painter.render(_clip(doc, 4207, purpose='export')) is not None
    assert second.ops() == ['open', 'render', 'step', 'render'] and _asked(second)[0] == (4207, 4207, 1)


def test_a_catch_up_works_each_table_out_once_and_writes_no_request_out_itself(engines, library, monkeypatch):
    """Final review Minor 5: a fresh painter's jump to frame 9000 (steps of 4096 and 4096, then a render of 809
    poses) reads the document's rest positions once per sampling call, not once per pose; its length checks
    write none of the poses out (the engine process writes each request once); and over 30 more frames the
    clip's chain tables are worked out once, not at every frame."""
    doc = _stored_chained()
    rests, chains, written = [], [], []
    rest_positions, active_chains, dumps = puppet_pose._rest_positions, physics.active_chains, json.dumps
    monkeypatch.setattr(puppet_pose, '_rest_positions', lambda document: rests.append(1) or rest_positions(document))
    monkeypatch.setattr(physics, 'active_chains', lambda *args: chains.append(1) or active_chains(*args))

    def counted_dumps(*args, **kwargs):
        text = dumps(*args, **kwargs)
        written.append(text)
        return text
    monkeypatch.setattr(engine_renderer, 'json', SimpleNamespace(dumps=counted_dumps))
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, _)] = engines
    engine.need = [0]
    request = _clip(doc, 9000, purpose='export')
    assert painter.render(request) is not None
    sent = [(sim['from'], sim['frame']) for sim in (params['sim'] for _op, _t, params in engine.calls if 'sim' in params)]
    assert sent == [(9000, 9000), (0, 4095), (4096, 8191), (8192, 9000)]
    assert sum(len(params['sim']['poses']) for _op, _t, params in engine.calls[2:]) == 9001
    assert 1 <= len(rests) <= 5, len(rests)                                # 9,002 before
    assert written and not [text for text in written if '"poses":[{' in text], len(written)
    for frame in range(9001, 9031):
        assert painter.render(_clip(doc, frame, purpose='export')) is not None
    assert len(chains) == 1, len(chains)


def test_the_length_check_never_counts_fewer_bytes_than_are_written():
    """Final review Minor 5: the painter checks a request's length without writing its poses out, by a bound:
    never below the bytes engine_process writes, for poses with extreme numbers and pin names JSON escapes."""
    names = ['a', '头发', 'q"uote', 'back\\slash', 'ctl\x01\x1f', 'x' * 200, '😀' * 30]
    extremes = [-1.2345678901234567e-308, 1.7976931348623157e308, -0.0, 5e-324, -123456789012345.67, 1 / 3]
    document = {'pins': [{'id': name, 'position': [extremes[n % 6], extremes[(n + 1) % 6]]}
                         for n, name in enumerate(names)]}
    keys = {f'pin:{name}.{field}': [[0, extremes[n % 6], 'linear'], [1000, extremes[(n + 2) % 6], 'ease-in']]
            for n, name in enumerate(names) for field in ('x', 'y', 'rotation', 'scale')}
    keys.update({'root.x': [[0, -1e300, 'linear'], [900, 1e300, 'linear']], 'root.rotation': [[0, 7e307, 'linear']]})
    binding = {'id': 'p', 'doc': 'a' * 64, 'keys': keys}
    poses = engine_renderer._poses(document, binding, 29.97, 0, 40)
    assert len(poses[3]['pins']) == len(names)
    sim = {'key': 'k' * 64, 'fps': 29.97, 'off': ['tail', '尾巴'], 'frame': 40, 'from': 0, 'poses': poses}
    params = {'doc': 'a' * 64, 'width': 1920, 'height': 1080, 'sim': sim, 'deform': 'arap'}
    bound = engine_renderer._pose_bound(document, binding)
    for some in (poses, poses[:1], []):
        asked = dict(params, sim=dict(sim, poses=some))
        assert engine_renderer._sim_line_length(asked, bound) >= engine_renderer._line_length(asked), len(some)
    assert engine_renderer._sim_line_length(params, bound) < 3 * engine_renderer._line_length(params)


def test_the_preview_memo_keys_on_the_simulation_too(engines, library):
    """Test 3: the same frame asked twice is handed back; the same pose at another frame of a simulated clip is
    asked of the engine (the chain may be elsewhere); a chain-less clip's same pose is the memo's, as before."""
    doc, plain = _stored_chained(), _stored()
    painter = EngineRenderer('preview')
    still = dict(keys=None)                                                 # nothing keyed: every frame's pose is REST
    first = painter.render(_clip(doc, 30, **still))
    [(engine, _)] = engines
    assert painter.render(_clip(doc, 30, **still)) is first
    assert engine.ops() == ['open', 'render']
    assert painter.render(_clip(doc, 31, **still)) is not first             # the same pose, another frame
    assert painter.render(_clip(doc, 31, fps=30.0, **still)) is not None    # another fps: another simulation
    assert painter.render(_clip(doc, 31, baked=['other'], **still)) is not None      # another key and off
    assert engine.ops().count('render') == 4
    shown = painter.render(_clip(plain, 30, **still))
    assert painter.render(_clip(plain, 31, **still)) is shown and engine.ops().count('render') == 5


def test_a_request_longer_than_the_engine_reads_is_not_sent_and_logged_once(engines, library, caplog, monkeypatch):
    """Test 4: catching up 600 frames would be a request line over the engine's limit (made small here): not
    sent, the source picture, one line in the log; a frame that needs no catching up is still drawn."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    doc = _stored_chained()
    entry = engine_renderer._Document(store.get_document(doc), [])
    monkeypatch.setattr(engine_renderer, '_REQUEST_LIMIT', engine_renderer._request_length(doc, entry) + 20_000)
    painter = EngineRenderer('preview')
    painter.warm()
    [(engine, _)] = engines
    engine.need = [0, 0, 0]
    assert painter.render(_clip(doc, 599)) is None
    assert painter.render(_clip(doc, 598)) is None
    assert engine.ops() == ['open', 'render', 'render']                    # the catch-ups were never sent
    [record] = _records(caplog)
    assert doc in record.getMessage() and str(engine_renderer._REQUEST_LIMIT) in record.getMessage()
    engine.need = [596]
    assert painter.render(_clip(doc, 597)) is not None                      # two poses fit
    assert engine.ops()[-2:] == ['render', 'render'] and engine.closed == 0
    far = _clip(doc, 9000)
    engine.need = [0]
    assert painter.render(far) is None and engine.ops()[-1] == 'render'     # a step of 4096 does not fit either
    assert len(_records(caplog)) == 1
    # Task 3 review: what did not fit is remembered, so it is not sampled and written again at later frames.
    sampled, real = [], engine_renderer._poses
    monkeypatch.setattr(engine_renderer, '_poses', lambda *args: sampled.append(args[3:]) or real(*args))
    for frame in (9000, 9001, 598, 4000):
        engine.need = [0]
        assert painter.render(_clip(doc, frame)) is None
    assert sampled == [] and engine.ops()[-4:] == ['render'] * 4
    engine.need = [500]
    assert painter.render(_clip(doc, 520)) is not None and sampled == [(500, 519)]     # 21 poses still fit


def test_the_engine_dying_between_a_step_and_the_render_lets_it_go_and_counts_a_frame(engines, library):
    """Task 3 review: the catch-up's step went through, the render after it ends the engine: the painter lets
    it go, the error is raised, and it counts as a frame that took the engine down: twice, and the document
    is not sent again."""
    doc = _stored_chained()
    painter = EngineRenderer('export')
    for death in range(2):
        painter.warm()
        engine = engines[-1][0]
        real, renders = engine.call_frame, []

        def dying(op, real=real, renders=renders, **params):
            renders.append(op)
            if len(renders) == 2:
                raise ep.EngineUnavailable('crashed', 'stand-in died')
            return real(op, **params)
        engine.call_frame = dying
        engine.need = [0]
        with pytest.raises(ep.EngineUnavailable) as caught:
            painter.render(_clip(doc, 5000, purpose='export'))
        assert caught.value.code == 'crashed' and renders == ['render', 'render']
        assert engine.ops() == ['open', 'render', 'step']                   # the step went through, then it died
        assert engine.closed == 1 and painter._engine is None and painter._downs[(doc, 'render')] == death + 1
        assert (doc in painter._unopenable) == (death == 1)
    assert painter._unopenable[doc] == 'engine_down'
    assert painter.render(_clip(doc, 5000, purpose='export')) is None and len(engines) == 2


def test_the_preview_memory_keeps_the_last_frames_by_document_and_lookup(engines, library):
    """Task 3 review and final review Minor 3: the last MEMORY_FRAMES frames drawn are handed back, each kept
    by its document and what it was asked with, the least recently drawn let go first. Never a frame of
    another size, time, data, simulation state or fps: each of those is asked of the engine, and kept beside
    the frames of the same document asked before."""
    painter = EngineRenderer('preview')
    count = engine_renderer.MEMORY_FRAMES
    assert count == 4
    docs = [_stored(f'p-memory-{n}') for n in range(count + 1)]
    first = {doc: painter.render(_request(doc, keys=MOVING, time_ms=100)) for doc in docs[:count]}
    [(engine, _)] = engines
    for doc in docs[:count]:
        assert painter.render(_request(doc, keys=MOVING, time_ms=100)) is first[doc]
    assert engine.ops().count('render') == count
    painter.render(_request(docs[count], keys=MOVING, time_ms=100))         # docs[0] was drawn longest ago
    assert painter.render(_request(docs[0], keys=MOVING, time_ms=100)) is not first[docs[0]]
    assert painter.render(_request(docs[2], keys=MOVING, time_ms=100)) is first[docs[2]]
    assert engine.ops().count('render') == count + 2
    doc = _stored_chained()
    original = _clip(doc, 30)
    shown = painter.render(original)
    asked = engine.ops().count('render')
    assert painter.render(_clip(doc, 30)) is shown and engine.ops().count('render') == asked
    assert painter.render(_clip(doc, 30, time_ms=1)) is shown               # a simulated frame goes by its number
    others = [_clip(doc, 30, width=40), _clip(doc, 30, height=20), _clip(doc, 31), _clip(doc, 30, baked=['other']),
              _clip(doc, 30, fps=30.0), _clip(doc, 30, keys={'root.x': [[0, 5, 'linear']]}), _clip(doc, 30, keys=None)]
    drawn = []
    for other in others:
        drawn.append(painter.render(other))
        assert drawn[-1] is not shown
        assert painter.render(original) is shown                            # and back: still kept
    assert engine.ops().count('render') == asked + len(others)
    sims = [sent['sim'] for sent in _sent(engine, 'render')[asked:]]
    assert len({(sim['key'], sim['fps'], sim['frame'], tuple(sim['off'])) for sim in sims}) == 6
    latest = list(zip(others, drawn))[::-1][:4]                             # the last three drawn are kept
    assert [painter.render(other) is frame for other, frame in latest] == [True, True, True, False]
    assert engine.ops().count('render') == asked + len(others) + 1


def test_two_clips_of_one_document_are_both_kept_for_the_paused_preview(engines, library):
    """Final review Minor 3: two clips of one document on a paused picture are each handed back on the
    repaints, not drawn again in turn because each pushed the other out."""
    doc = _stored_chained()
    painter = EngineRenderer('preview')
    clips = [_clip(doc, 30), _clip(doc, 30, keys={'root.x': [[0, 5, 'linear']]})]
    shown = [painter.render(clip) for clip in clips]
    [(engine, _)] = engines
    for _ in range(3):
        assert all(painter.render(clip) is frame for clip, frame in zip(clips, shown))
    assert engine.ops().count('render') == 2


def _scratch_digest(record: dict) -> str:
    """The performance digest worked out from scratch: SHA-256 of the sorted, compact JSON of every key but
    id, doc and fps."""
    rest = {key: value for key, value in record.items() if key not in ('id', 'doc', 'fps')}
    return hashlib.sha256(json.dumps(rest, sort_keys=True, separators=(',', ':'), default=str).encode('ascii')).hexdigest()


def test_the_painter_and_frame_key_give_one_digest_per_record(engines, library, monkeypatch):
    """Final review Important 2: the painter and ``puppet_layer.frame_key`` take a record's digest from the one
    memo in ``clip_binding``, worked out once for the record (later frames come through new shallow copies, as
    ``clip_binding.binding`` makes them), and give the same digest for it, before and after an in-place change
    (against the contract: seen once the record is replaced). A replaced record with other content gets that
    content's digest in both; an equal copy gets its original's. The painter keeps no copy of the data."""
    from twobyteasr.playback import puppet_layer
    worked, real = [], clip_binding.hashlib.sha256
    monkeypatch.setattr(clip_binding, 'hashlib', SimpleNamespace(sha256=lambda data: worked.append(1) or real(data)))
    doc = _stored_chained()
    keys = {'root.x': [[0, 0, 'linear'], [1000, 10, 'linear']]}
    effects = {'puppet': {'id': 'p', 'doc': doc, 'fps': 25.0, 'keys': keys}}
    pixels = np.zeros((18, 32, 4), np.uint8)
    pixels.flags.writeable = False

    def frame(n):
        return picture.PuppetFrame(clip_binding.binding(effects), n, 25.0, n * 40.0, pixels, 'export')

    def both(n):
        """(the key the painter sent for frame n, frame_key's digest for it)."""
        assert painter.render(frame(n)) is not None
        return _sent(engine, 'render')[-1]['sim']['key'], puppet_layer.frame_key(effects, n * 40.0)[5]
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, _)] = engines
    first = _scratch_digest(effects['puppet'])
    assert {both(n) for n in range(10)} == {(first, first)} and len(worked) == 1
    keys['root.x'].append([2000, 50, 'linear'])                              # changed in place
    assert both(30) == (first, first) and len(worked) == 1
    effects['puppet'] = dict(effects['puppet'], keys=copy.deepcopy(keys))   # replaced, as every writer does
    second = _scratch_digest(effects['puppet'])
    assert second != first and both(31) == (second, second) and len(worked) == 2
    assert _sent(engine, 'render')[-1]['sim']['poses'][-1]['root']['x'] == pytest.approx(19.6)   # the new keys
    effects['puppet'] = copy.deepcopy(effects['puppet'])                    # an equal copy
    assert both(32) == (second, second) and len(worked) == 3
    assert not hasattr(painter, '_clips')


def _whole_channel_sampled(points, time_ms):
    """M1.2's ``_sampled``, every key checked at every sample: the reference for the values."""
    if not isinstance(points, (list, tuple)) or not points:
        return None
    last = None
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 3:
            return None
        ms = engine_renderer._number(point[0])
        if (ms is None or engine_renderer._number(point[1]) is None or not isinstance(point[2], str)
                or last is not None and ms <= last):
            return None
        last = ms
    try:
        return engine_renderer._number(video_keyframes.sample(points, time_ms, None))
    except Exception:
        return None


CURVES = ['linear', 'ease-in', 'ease-out', 'ease-in-out', 'hold', 'bezier:0.25,0.1,0.25,1',
          'bezier:0.4,-0.6,0.6,1.6', 'no-such-curve']


def test_sampling_gives_the_values_it_gave_for_every_well_formed_channel():
    """Task 3 review, Important 1: the binary search samples a well-formed channel to the very value (bit for
    bit) of M1.2's whole-channel sampling: at, between, before and after keys, for 3,000 random channels."""
    rng = random.Random(20261211)
    checked = 0
    for _ in range(3000):
        count = rng.choice([1, 2, 3, rng.randint(4, 60)])
        times = sorted(rng.sample(range(-5000, 100_000), count))
        if rng.random() < 0.5:
            times = [ms + rng.random() for ms in times]
        points = [[ms, rng.choice([rng.uniform(-500, 500), rng.randint(-50, 50)]), rng.choice(CURVES)]
                  for ms in times]
        ats = times + [times[0] - 1, times[-1] + 1, rng.uniform(times[0] - 10, times[-1] + 10)]
        ats += [(a + b) / 2 for a, b in zip(times, times[1:])]
        for at in ats:
            new, old = engine_renderer._sampled(points, at), _whole_channel_sampled(points, at)
            assert (new is None and old is None) or (type(new) is type(old) is float and new.hex() == old.hex()), \
                (points, at, new, old)
            checked += 1
    assert checked > 30_000


class _Counted(list):
    """A list that counts the keys read from it: by index, by slice (one read), and each one iterated."""
    reads = 0

    def __getitem__(self, index):
        self.reads += 1
        return super().__getitem__(index)

    def __iter__(self):
        for point in super().__iter__():
            self.reads += 1
            yield point


def test_sampling_reads_a_handful_of_keys_however_long_the_channel():
    """Task 3 review, Important 1: a 10-minute bake at 60 fps is 36,000 keys a channel; a sample reads at most
    20 of them (a binary search and the pair around the time), and a pose of six such channels 120."""
    keys = [[n * 1000 / 60, math.sin(n / 7) * 40, 'linear'] for n in range(36_000)]
    plain = list(keys)
    for at in (-5, 0, 0.5, 333.3, 300_000, 599_983.3, 599_983.4, 2_000_000):
        points = _Counted(keys)
        assert engine_renderer._sampled(points, at) == video_keyframes.sample(plain, at, None)
        assert 0 < points.reads <= 20, (at, points.reads)
    channels = {f'pin:{pin}.{field}': _Counted(keys) for pin in ('hand', 'head', 'arm.l') for field in 'xy'}
    pose_at(POSE_DOC, {'keys': channels}, 123_456.7)
    assert 0 < sum(channel.reads for channel in channels.values()) <= 120


def test_a_bad_key_is_seen_only_by_the_samples_that_read_it():
    """What changed with the binary search: a malformed key no search for the time reads is not seen (M1.2
    ignored the channel at every time); a sample whose search reads it, or whose two keys around the time
    are out of order (only those two are checked for order, so disorder anywhere else, in the middle of the
    channel too, goes unseen), still ignores the channel. The same channel and time always give the same
    answer."""
    good = [[n * 10.0, float(n), 'linear'] for n in range(1000)]
    for at in (-5, 25, 5005, 9990, 9995):
        assert engine_renderer._sampled(good, at) == _whole_channel_sampled(good, at)
    for bad in ([9990.0, NAN, 'linear'], [9990.0, 1.0], 'key', [9990.0, 1.0, None], [9990.0, 1.0, 'linear', 0]):
        points = good[:-1] + [bad]
        assert _whole_channel_sampled(points, 25) is None
        assert engine_renderer._sampled(points, 25) == 2.5                  # far from it: sampled as ever
        assert engine_renderer._sampled(points, 9995) is None               # after the last key: read
        assert engine_renderer._sampled(points, 9985) is None               # next to the time: read
        assert engine_renderer._sampled(points, 25) == 2.5                  # and again the same
    for swapped, at in (([good[1], good[0]] + good[2:], -5), (good[:-2] + [good[-1], good[-2]], 9995)):
        assert engine_renderer._sampled(swapped, at) is None                # the two keys at the end out of order
        assert engine_renderer._sampled(swapped, 5005) == 500.5             # elsewhere: sampled
    equal = good[:-1] + [[9980.0, 7.0, 'linear']]                          # the last two keys at one time
    assert engine_renderer._sampled(equal, 9995) is None and engine_renderer._sampled(equal, 25) == 2.5


def test_simulate_gives_every_simulated_pins_positions_in_chunks_from_frame_0(engines, library):
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, started)] = engines
    engine.simulated = ['n1', 'n2', 'o1']
    binding = _clip(doc, 0, baked=['rig']).binding
    assert sorted(painter.simulate(binding, 600)) == ['n1', 'n2', 'o1']
    assert engine.ops() == ['open', 'simulate', 'simulate']
    first, second = _sent(engine, 'simulate')
    assert [(sim['sim']['from'], sim['sim']['frame']) for sim in (first, second)] == [(0, 511), (512, 600)]
    document = store.get_document(doc)
    assert [pose for sent in (first, second) for pose in sent['sim']['poses']] == [
        pose_at(document, binding, physics.frame_ms(n, 25.0)) for n in range(601)]
    assert first['sim']['key'] == clip_binding.performance_digest(binding) and first['sim']['off'] == ['rig']
    assert all(timeout == started for op, timeout, _params in engine.calls)


def test_simulate_concatenates_the_chunks(engines, library, monkeypatch):
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, _)] = engines
    engine.simulated = ['n1', 'n2', 'o1']
    positions = painter.simulate(_clip(doc, 0).binding, 600)
    assert sorted(positions) == ['n1', 'n2', 'o1']
    for pin, values in positions.items():
        assert values == [value for n in range(601) for value in _position(pin, n)]
        assert all(type(value) is float for value in values)
    engine.simulated = ['n1', 'n2']
    assert sorted(painter.simulate(_clip(doc, 0, baked=['other']).binding, 3)) == ['n1', 'n2']
    assert painter.simulate(_clip(doc, 0, baked=['tail', 'other']).binding, 3) == {}      # nothing active
    assert engine.ops().count('simulate') == 3


@pytest.mark.parametrize('reply', [
    {'from': 0, 'frame': 3, 'nodes': {'n1': [0.0] * 8, 'n2': [0.0] * 8}},                  # o1 missing
    {'from': 0, 'frame': 3, 'nodes': {'n1': [0.0] * 8, 'n2': [0.0] * 6, 'o1': [0.0] * 8}},  # too short
    {'from': 1, 'frame': 3, 'nodes': {'n1': [0.0] * 8, 'n2': [0.0] * 8, 'o1': [0.0] * 8}},  # other frames
    {'from': 0, 'frame': 3, 'nodes': {'n1': [0.0] * 8, 'n2': ['0'] * 8, 'o1': [0.0] * 8}},  # not numbers
    {'from': 0, 'frame': 3, 'nodes': [0.0] * 8},
    {'from': 0, 'frame': 3, 'nodes': {'n1': [0.0] * 8, 'n2': [0.0] * 8, 'o1': [0.0] * 8, 'drag': [0.0] * 8}},
])
def test_simulate_refuses_a_reply_that_is_not_what_was_asked(engines, library, reply):
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, _)] = engines
    engine.reply = reply
    with pytest.raises(ep.EngineUnavailable) as caught:
        painter.simulate(_clip(doc, 0).binding, 3)
    assert caught.value.code == 'protocol_mismatch' and engine.closed == 1


def test_simulate_raises_on_refusal_and_trouble_and_opens_again_once(engines, library):
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(engine, _)] = engines
    engine.simulated = ['n1', 'n2', 'o1']
    binding = _clip(doc, 0).binding
    engine.fail['simulate'] = [_remote('bad_pose')]
    with pytest.raises(ep.EngineUnavailable) as caught:
        painter.simulate(binding, 3)
    assert caught.value.remote_code == 'bad_pose' and engine.closed == 0  # a refusal: the engine is fine
    engine.opened.clear()
    assert sorted(painter.simulate(binding, 3)) == ['n1', 'n2', 'o1']       # unknown_doc: opened again
    assert engine.ops()[-3:] == ['simulate', 'open', 'simulate']
    engine.fail['simulate'] = [_need(0)]
    with pytest.raises(ep.EngineUnavailable) as caught:
        painter.simulate(binding, 3)
    assert caught.value.code == 'protocol_mismatch' and engine.closed == 1
    painter.warm()
    second = engines[-1][0]
    second.fail['simulate'] = [ep.EngineUnavailable('crashed', 'stand-in trouble')]
    with pytest.raises(ep.EngineUnavailable) as caught:
        painter.simulate(binding, 3)
    assert caught.value.code == 'crashed' and second.closed == 1


def test_simulate_raises_for_a_document_it_cannot_have_or_frames_that_make_no_sense(engines, library, monkeypatch):
    painter = EngineRenderer('export')
    missing = digest(validate(_chained_document('p-missing')))
    with pytest.raises(ValueError) as caught:
        painter.simulate({'id': 'p', 'doc': missing}, 3)
    assert missing in str(caught.value)
    doc = _stored_chained()
    for last in (-1, 2.0, True, None):
        with pytest.raises(ValueError):
            painter.simulate({'id': 'p', 'doc': doc}, last)
    painter.warm()
    engines[-1][0].fail['open'] = [_remote('bad_document')]
    with pytest.raises(ValueError) as caught:
        painter.simulate({'id': 'p', 'doc': doc}, 3)
    assert 'bad_document' in str(caught.value)
    monkeypatch.setattr(engine_renderer, '_REQUEST_LIMIT', 10)
    with pytest.raises(ValueError):
        EngineRenderer('export').simulate({'id': 'p', 'doc': _stored_chained('p-other')}, 3)


def test_simulate_after_the_core_pack_changed_asks_the_new_engine(engines, library, identity, monkeypatch):
    """The old engine is let go, and a document it would not open is sent to the new one."""
    made = ep.start

    def start(*, timeout=10.0):
        engine = made(timeout=timeout)
        engine.simulated = ['n1', 'n2', 'o1']
        return engine
    monkeypatch.setattr(ep, 'start', start)
    doc = _stored_chained()
    painter = EngineRenderer('export')
    painter.warm()
    [(old, _)] = engines
    old.fail['open'] = [_remote('newer_document')]
    with pytest.raises(ValueError):
        painter.simulate({'id': 'p', 'doc': doc}, 3)
    identity[0] = '0.5.1:bbbbbbbbbbbbbbbb'
    assert sorted(painter.simulate({'id': 'p', 'doc': doc}, 3)) == ['n1', 'n2', 'o1']
    [_, (new, _)] = engines
    assert old.closed == 1 and new.ops() == ['open', 'simulate']


def _piece(steps):
    """One piece of a ``simulation``: (whether it is over, its positions)."""
    try:
        next(steps)
    except StopIteration as over:
        return True, over.value
    return False, None


def _simulating(engines, doc=None):
    """(a warm painter, its stand-in, which simulates the pins of ``_stored_chained``, that document)."""
    doc = _stored_chained() if doc is None else doc
    painter = EngineRenderer('preview')
    painter.warm()
    engine = engines[-1][0]
    engine.simulated = ['n1', 'n2', 'o1']
    return painter, engine, doc


def test_a_simulation_stops_after_every_piece(engines, library):
    """What the preview lane drives: each ``next`` is one request of 512 frames at most, soon answered, and a frame
    fits between two of them."""
    painter, engine, doc = _simulating(engines)
    binding = _clip(doc, 0).binding
    steps = painter.simulation(binding, 1100)
    assert engine.calls == [], 'nothing before the first piece is asked for'
    assert _piece(steps) == (False, None) and engine.ops() == ['open', 'simulate']
    assert painter.render(_clip(doc, 7)) is not None
    assert _piece(steps) == (False, None)
    over, positions = _piece(steps)
    assert over and engine.ops() == ['open', 'simulate', 'render', 'simulate', 'simulate']
    assert [(sent['sim']['from'], sent['sim']['frame']) for sent in _sent(engine, 'simulate')] == [
        (0, 511), (512, 1023), (1024, 1100)]
    assert positions == {pin: [value for n in range(1101) for value in _position(pin, n)] for pin in ('n1', 'n2', 'o1')}


def test_a_simulation_whose_state_the_engine_let_go_is_caught_up(engines, library, monkeypatch):
    """Frames drawn between two pieces can cost the engine the state the next piece goes on from."""
    painter, engine, doc = _simulating(engines)
    binding = _clip(doc, 0).binding
    document, sampled, poses = store.get_document(doc), [], engine_renderer._poses

    def sampling(document, binding, fps, first, last):
        sampled.append((first, last))
        return poses(document, binding, fps, first, last)
    monkeypatch.setattr(engine_renderer, '_poses', sampling)
    steps = painter.simulation(binding, 4700)
    assert _piece(steps) == (False, None)
    sampled.clear()
    engine.fail['simulate'] = [_need(500)]
    assert _piece(steps) == (False, None)
    assert sorted(sampled) == [(500, 511), (512, 1023)], 'the poses of the piece are not sampled again'
    caught_up, = _sent(engine, 'step')
    assert (caught_up['sim']['from'], caught_up['sim']['frame']) == (500, 511)
    assert caught_up['sim']['poses'] == [pose_at(document, binding, physics.frame_ms(n, 25.0)) for n in range(500, 512)]
    refused, again = _sent(engine, 'simulate')[-2:]
    assert refused == again and (again['sim']['from'], again['sim']['frame']) == (512, 1023)
    while _sent(engine, 'simulate')[-1]['sim']['frame'] < 4607:
        assert _piece(steps) == (False, None)
    engine.fail['simulate'] = [_need(0)]                    # nothing of it left: all over again, never 4096 poses over
    over, positions = _piece(steps)
    assert over and [(sent['sim']['from'], sent['sim']['frame']) for sent in _sent(engine, 'step')] == [
        (500, 511), (0, 4095), (4096, 4607)]
    assert len(positions['n1']) == 2 * 4701 and engine.closed == 0 and painter.running


@pytest.mark.parametrize('start', [-1, 512, 5000, 2.0, None])
def test_a_simulation_asked_for_poses_that_make_no_sense_is_engine_trouble(engines, library, start):
    painter, engine, doc = _simulating(engines)
    steps = painter.simulation(_clip(doc, 0).binding, 5000)
    assert _piece(steps) == (False, None)
    engine.fail['simulate'] = [_need(start)]
    with pytest.raises(ep.EngineUnavailable) as caught:
        next(steps)
    assert caught.value.code == 'protocol_mismatch' and engine.closed == 1 and not painter.running


def test_a_simulation_still_short_of_poses_after_catching_up_is_engine_trouble(engines, library):
    painter, engine, doc = _simulating(engines)
    steps = painter.simulation(_clip(doc, 0).binding, 5000)
    assert _piece(steps) == (False, None)
    engine.fail['simulate'] = [_need(500), _need(500)]
    with pytest.raises(ep.EngineUnavailable) as caught:
        next(steps)
    assert caught.value.code == 'protocol_mismatch' and engine.closed == 1


def test_a_document_let_go_between_two_pieces_is_opened_and_caught_up(engines, library):
    """Eight other documents drawn in between: ``unknown_doc``, then no state."""
    painter, engine, doc = _simulating(engines)
    steps = painter.simulation(_clip(doc, 0).binding, 600)
    assert _piece(steps) == (False, None)
    engine.opened.clear()
    answer = engine._raise_planned

    def then_need(op):
        if op == 'open':
            engine.fail['simulate'] = [_need(0)]
        answer(op)
    engine._raise_planned = then_need
    over, positions = _piece(steps)
    assert over and len(positions['n1']) == 2 * 601
    assert engine.ops() == ['open', 'simulate', 'simulate', 'open', 'simulate', 'step', 'simulate']


def test_a_simulation_never_mixes_two_core_packs(engines, library, identity):
    painter, engine, doc = _simulating(engines)
    steps = painter.simulation(_clip(doc, 0).binding, 9000)
    assert _piece(steps) == (False, None)
    identity[0] = '0.5.1:bbbbbbbbbbbbbbbb'
    with pytest.raises(picture.Unavailable) as caught:
        next(steps)
    assert caught.value.reason == 'core_pack_changed' and engine.closed == 1 and not painter.running
    painter.warm()
    steps = painter.simulation(_clip(doc, 0).binding, 9000)
    engines[-1][0].simulated = ['n1', 'n2', 'o1']
    assert _piece(steps) == (False, None)
    identity[0] = '0.3.2:cccccccccccccccc'
    with pytest.raises(picture.Unavailable):
        painter.render(_clip(doc, 7))                       # a frame between two pieces notices it first
    painter.warm()
    with pytest.raises(picture.Unavailable) as caught:
        next(steps)
    assert caught.value.reason == 'core_pack_changed'
    assert engines[-1][0].closed == 0 and painter.running, 'the new engine is fine'


def test_a_simulation_goes_on_in_an_engine_started_anew(engines, library, identity):
    """A frame between two pieces ended the engine and the lane warmed the painter up again: the same core
    pack gives the same numbers, from frame 0 once more."""
    painter, engine, doc = _simulating(engines)
    steps = painter.simulation(_clip(doc, 0).binding, 600)
    assert _piece(steps) == (False, None)
    engine.fail['render'] = [ep.EngineUnavailable('crashed', 'stand-in trouble')]
    with pytest.raises(ep.EngineUnavailable):
        painter.render(_clip(doc, 7))
    assert not painter.running
    painter.warm()
    second = engines[-1][0]
    second.simulated, second.fail['simulate'] = ['n1', 'n2', 'o1'], [_need(0)]
    over, positions = _piece(steps)
    assert over and second.ops() == ['open', 'simulate', 'step', 'simulate'] and len(positions['o1']) == 2 * 601


# ---------------------------------------------------------------- a paused preview through the lanes, slow frames

@pytest.fixture
def slow_lanes(engines, library, monkeypatch):
    """The lanes drawing with the engine painter over stand-ins whose frames take 0.7 s (the preview waits
    0.5 s), resting 0.5 s; (an event set by each ``on_recovered`` notice, the purposes noticed)."""
    original = StandIn.call_frame

    def slow(self, op, **params):
        time.sleep(0.7)
        return original(self, op, **params)
    monkeypatch.setattr(StandIn, 'call_frame', slow)
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.5)
    picture.reset()
    picture.set_renderer_factory(EngineRenderer)
    event, seen = threading.Event(), []

    def note(purpose):
        seen.append(purpose)
        event.set()
    unsubscribe = picture.on_recovered(note)
    try:
        yield event, seen
    finally:
        unsubscribe()
        picture.set_renderer_factory(None)
        picture.reset()


def test_a_paused_preview_stepping_through_slow_frames_shows_the_puppet_at_every_step(slow_lanes):
    """Task 3 review, Critical 1: one puppet, paused, the user steps to six new frames, each slower than the
    preview's wait. Each step shows the source first; the late frame is announced and the repaint gets it
    from the painter's memory: the puppet at every step, not only the first three."""
    event, seen = slow_lanes
    effects = {'puppet': {'id': 'p', 'doc': _stored(), 'fps': 25.0, 'keys': MOVING}}
    pixels = np.zeros((18, 32, 4), np.uint8)
    shown = []
    for step in range(1, 7):
        out = picture.puppet_picture(pixels, effects, step * 40)
        for _ in range(3):                                  # the warm-up's notice, then the late frame's
            if out is not pixels or not event.wait(5):
                break
            event.clear()
            out = picture.puppet_picture(pixels, effects, step * 40)
        shown.append(out is not pixels)
    assert shown == [True] * 6, (shown, seen)


@pytest.mark.parametrize('documents', ['two documents', 'one document'])
def test_a_paused_preview_with_two_slow_puppets_settles(slow_lanes, documents):
    """Known issue of M1.2: two puppets in one paused picture, each frame slower than the preview's wait. Each
    is drawn late once and then handed back from the painter's memory, which keeps frames by document and
    lookup key: the notices end after the warm-up's and one per puppet, and the repaint shows both. With one
    frame kept for all documents (and, final review Minor 3, for two clips of one document with one frame
    kept per document), every repaint drew one puppet late and got the other from memory, which reset the
    recovery count: a notice every 1.2 s for ever."""
    event, seen = slow_lanes
    shas = [_stored('p-0'), _stored('p-1')] if documents == 'two documents' else [_stored('p-0')] * 2
    keys = [MOVING, {'root.x': [[0, 0, 'linear'], [1000, -1000, 'linear']]}]
    puppets = [{'puppet': {'id': f'p{n}', 'doc': shas[n], 'fps': 25.0, 'keys': keys[n]}} for n in range(2)]
    pixels = np.zeros((18, 32, 4), np.uint8)

    def repaint():
        return [picture.puppet_picture(pixels, effects, 80) is not pixels for effects in puppets]
    drawn = repaint()
    notices, deadline = 0, time.monotonic() + 12
    while notices < 8 and time.monotonic() < deadline and event.wait(2.5):
        event.clear()
        notices += 1
        drawn = repaint()
    assert notices <= picture.AUTO_RECOVERIES == 3, (notices, seen)
    assert drawn == [True, True], drawn


# ---------------------------------------------------------------- the real engine, through the default factory

def _need_node() -> None:
    if ep.node_binary() is None:
        pytest.skip('the app-owned Node (tools/node) is not in this tree: no engine can be started')


@pytest.fixture(scope='module')
def built_lock(tmp_path_factory) -> Path:
    """The real core pack, built once for this file; returns its lock override."""
    out = tmp_path_factory.mktemp('pack')
    done = subprocess.run([sys.executable, '-X', 'utf8', str(BUILD_SCRIPT), '--out', str(out)], cwd=out,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60,
                          creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stdout + done.stderr
    return out / 'optional_components.local.json'


@pytest.fixture
def model_root(tmp_path, monkeypatch):
    root = tmp_path / 'models'
    root.mkdir()
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(root))
    monkeypatch.delenv(oc.LOCK_OVERRIDE_ENV, raising=False)
    runtime_paths.reset_runtime_paths()
    yield root
    runtime_paths.reset_runtime_paths()


@pytest.fixture
def launched(monkeypatch):
    """Every process started during the test; no node process may still run when it ends."""
    started = []
    original = subprocess.Popen

    class Recording(original):
        def __init__(self, args, *rest, **options):
            super().__init__(args, *rest, **options)
            started.append(self)

    monkeypatch.setattr(subprocess, 'Popen', Recording)
    yield started
    nodes = [process for process in started if Path(str(list(process.args)[0])).stem.lower() == 'node']
    running = [process.pid for process in nodes if process.poll() is None]
    for process in nodes:
        if process.poll() is None:
            process.kill()
            process.wait(10)
    assert not running, f'node processes left running: {running}'


def _nodes(started) -> list:
    return [process for process in started if Path(str(list(process.args)[0])).stem.lower() == 'node']


@pytest.fixture
def default_painter():
    """The picture module with its default factory, nothing remembered; closed again afterwards."""
    picture.set_renderer_factory(None)
    picture.reset()
    try:
        yield picture
    finally:
        picture.reset()
        picture.set_renderer_factory(None)
        _wait_for(lambda: not _puppet_threads(), 10)          # the lanes have closed their engines


def _puppet_threads() -> list[str]:
    return [thread.name for thread in threading.enumerate() if thread.name.startswith('puppet-') and thread.is_alive()]


@pytest.fixture
def real_pack(built_lock, model_root, monkeypatch, launched, library, default_painter):
    _need_node()
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(built_lock))
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'
    default_painter.reset()
    return launched


@pytest.fixture
def recovered():
    """An event set by ``on_recovered``, with the purposes it was called for."""
    seen, event = [], threading.Event()

    def note(purpose):
        seen.append(purpose)
        event.set()
    unsubscribe = picture.on_recovered(note)
    try:
        yield event, seen
    finally:
        unsubscribe()


SIZE = 192          # the stage is canvas [-16, 80]: output pixel = (canvas + 16) * 2
RED, GREY = (0, 0, 255, 255), (128, 128, 128, 255)       # BGRA


def _source() -> np.ndarray:
    return np.random.default_rng(5).integers(0, 256, (SIZE, SIZE, 4), dtype=np.uint8)


def _at(frame: np.ndarray, x: float, y: float) -> tuple:
    """The BGRA pixel at canvas (x, y)."""
    return tuple(frame[int((y + 16) * 2), int((x + 16) * 2)])


def _effects(doc: str, keys=None) -> dict:
    puppet = {'id': 'p-task5', 'doc': doc}
    if keys is not None:
        puppet['keys'] = keys
    return {'puppet': puppet}


def _direct(doc: str, pose: dict) -> np.ndarray:
    """The frame of another engine process, asked directly with a pose written out by hand."""
    document = store.get_document(doc)
    textures = [{'id': 't0', 'path': str(store.texture_path(TEXTURE_SHA)), 'sha256': TEXTURE_SHA}]
    with ep.start() as engine:
        engine.call('open', doc=doc, document=document, textures=textures)
        result, frame = engine.call_frame('render', doc=doc, width=SIZE, height=SIZE, pose=pose, deform='arap')
    assert result['bytes'] == SIZE * SIZE * 4
    return np.frombuffer(frame, np.uint8).reshape(SIZE, SIZE, 4)


def _drawn(source, effects, ms=500, purpose='export'):
    out = picture.puppet_picture(source, effects, ms, purpose=purpose)
    assert out is not source, f'the {purpose} painter did not draw'
    return out


MOVED_KEYS = {'pin:drag.x': [[0, 32, 'linear'], [1000, 44, 'linear']]}            # x = 38 at 500 ms
MOVED_POSE = {'root': {'x': 0, 'y': 0, 'rotation': 0, 'scale': 1},
              'pins': {'drag': {'x': 38, 'y': 32, 'rotation': 0, 'scale': 1}}}
EXPLICIT_REST = {'root': {'x': 0, 'y': 0, 'rotation': 0, 'scale': 1},
                 'pins': {'drag': {'x': 32, 'y': 32}, 'left': {'x': 10, 'y': 54}, 'right': {'x': 54, 'y': 54}}}


def test_the_default_factory_makes_an_engine_painter_without_starting_it(real_pack):
    painter = picture._default_factory('preview')
    try:
        assert isinstance(painter, EngineRenderer) and real_pack == []
    finally:
        painter.close()


def test_the_default_painter_draws_what_the_engine_draws(real_pack):
    doc = _stored()
    source = _source()
    rest = _drawn(source, _effects(doc))
    moved = _drawn(source, _effects(doc, MOVED_KEYS))
    assert not np.array_equal(rest, source)
    assert np.array_equal(rest, _direct(doc, EXPLICIT_REST))               # no keys: exactly the rest pose
    assert np.array_equal(moved, _direct(doc, MOVED_POSE))
    for junk in ({}, {'root.x': 'nope', 'param:mouth': [[0, 1, 'linear']]}, {'pin:drag.x': [[0, NAN, 'linear']]}):
        assert np.array_equal(_drawn(source, _effects(doc, junk)), rest)
    assert _at(rest, 32, 32) == RED and _at(rest, 39, 32) == GREY          # the red block, at rest
    assert _at(moved, 39, 32) == RED                                       # dragged 6 px to the right
    assert _at(rest, 10, 54) == _at(moved, 10, 54) == GREY                 # the fixed pins hold
    assert _at(rest, 54, 54) == _at(moved, 54, 54) == GREY
    assert _at(rest, -10, -10) == _at(moved, -10, -10) == (0, 0, 0, 0)     # the stage's empty margin
    assert rest.flags.writeable is False and moved.shape == source.shape


def test_the_preview_lane_warms_up_then_draws_after_the_notice(real_pack, recovered):
    event, seen = recovered
    doc = _stored()
    source = _source()
    assert picture.lane_state('preview') == 'idle'
    began = time.perf_counter()
    assert picture.puppet_picture(source, _effects(doc), 500) is source     # the engine is starting
    assert time.perf_counter() - began < picture.TIMEOUT_S['preview']
    assert picture.lane_state('preview') == 'warming'
    assert picture.would_ask(_effects(doc)) is False
    assert event.wait(30), 'no notice once the engine was ready'
    assert seen == ['preview'] and picture.lane_state('preview') == 'ready'
    began = time.perf_counter()
    first = picture.puppet_picture(source, _effects(doc), 500)              # opens the document, then draws
    took = time.perf_counter() - began
    assert first is not source and took < picture.TIMEOUT_S['preview'], took
    assert np.array_equal(first, _drawn(source, _effects(doc)))             # what the export lane draws
    assert len(_nodes(real_pack)) == 2                                      # preview, export, nothing more


def _disc_png(size: int, radius: float) -> bytes:
    """An 8-bit RGBA PNG: an opaque grey disc of ``radius`` at the centre, transparent around it."""
    centre = np.arange(size) + 0.5 - size / 2
    inside = centre[None, :] ** 2 + centre[:, None] ** 2 <= radius * radius
    pixels = np.zeros((size, size, 4), np.uint8)
    pixels[inside] = (128, 128, 128, 255)
    rows = np.concatenate([np.zeros((size, 1), np.uint8), pixels.reshape(size, size * 4)], axis=1).tobytes()

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def _stored_slow_to_open() -> str:
    """A 512 x 512 disc with a generated mesh of about 13,800 vertices and a position pin: generating the mesh
    and preparing its solver make ``open`` take about a second here, twice the preview's wait, far below the
    open's own timeout."""
    png = _disc_png(512, 240)
    sha = store.put_texture(png)
    document = new_document(puppet_id='p-slow-open', name='大', width=512, height=512, texture_sha=sha)
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                           'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 4, 'simplify': 1}}]
    document['pins'] = [{'id': 'drag', 'mesh': 'm0', 'position': [256, 256], 'kind': 'position'},
                        {'id': 'left', 'mesh': 'm0', 'position': [112, 400], 'kind': 'fixed'},
                        {'id': 'right', 'mesh': 'm0', 'position': [400, 400], 'kind': 'fixed'}]
    return store.put_document(document)


def test_a_preview_whose_document_is_slow_to_open_shows_the_source_then_the_puppet_without_a_rest(
        real_pack, recovered, caplog):
    """Final review A2: the first frame of a document whose ``open`` takes longer than the preview's wait gives
    the source; when that frame arrives, drawn, the lane says it is ready, and the redraw is the puppet, long
    before ``RETRY_AFTER_S`` (20 s, not shortened here) would have ended a rest."""
    caplog.set_level(logging.INFO, logger=PICTURE_LOGGER)
    assert picture.RETRY_AFTER_S == 20.0
    event, seen = recovered
    doc = _stored_slow_to_open()
    source = _source()
    picture.puppet_picture(source, _effects(doc), 500)                      # the engine starts
    assert event.wait(30), 'the preview engine did not start'
    event.clear()
    began = time.perf_counter()
    assert picture.puppet_picture(source, _effects(doc), 500) is source     # opening takes longer than the wait
    assert time.perf_counter() - began < picture.TIMEOUT_S['preview'] + 0.3
    assert event.wait(10), 'no notice once the slow first frame came'
    announced = time.perf_counter() - began
    drawn = picture.puppet_picture(source, _effects(doc), 500)
    assert drawn is not source, 'the redraw after the notice was not drawn'
    assert announced < 5, announced
    assert picture.lane_state('preview') == 'ready' and seen == ['preview', 'preview']
    assert np.array_equal(drawn, _drawn(source, _effects(doc)))             # what the export lane draws
    reasons = [record.args[1] for record in caplog.records if record.name == PICTURE_LOGGER]
    assert reasons == ['timeout'], reasons


def test_an_export_waits_for_the_engine_to_start(real_pack):
    doc = _stored()
    source = _source()
    assert picture.lane_state('export') == 'idle'
    out = picture.puppet_picture(source, _effects(doc), 500, purpose='export')
    assert out is not source and picture.lane_state('export') == 'ready'


def test_a_killed_engine_gives_the_source_a_rest_then_a_drawn_frame_again(real_pack, recovered, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=PICTURE_LOGGER)
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 1.0)
    event, seen = recovered
    effects = _effects(_stored(), MOVED_KEYS)
    source = _source()
    picture.puppet_picture(source, effects, 500)                            # warming up
    assert event.wait(30)
    event.clear()
    before = picture.puppet_picture(source, effects, 500)
    assert before is not source
    [engine] = _nodes(real_pack)
    engine.kill()
    engine.wait(10)
    # Another frame than the one just drawn: that one the preview painter would hand back without the engine.
    assert picture.puppet_picture(source, effects, 600) is source           # the frame fails: the source
    assert picture.lane_state('preview') == 'resting'
    assert picture.puppet_picture(source, effects, 500) is source           # refused during the rest
    assert event.wait(30), 'no notice after the rest'
    assert len(_nodes(real_pack)) == 2, 'the engine was not started again during the warm-up'
    began = time.perf_counter()
    after = picture.puppet_picture(source, effects, 500)
    assert after is not source and time.perf_counter() - began < picture.TIMEOUT_S['preview']
    assert np.array_equal(after, before)
    reasons = [record.args[1] for record in caplog.records if record.name == PICTURE_LOGGER]
    assert reasons == ['error'], reasons                                   # no timeout, no start-up timeout


def test_without_the_core_pack_nothing_is_started(model_root, launched, library, default_painter, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=PICTURE_LOGGER)
    doc = _stored()
    source = _source()
    assert picture.renderer_identity() == 'none'
    with pytest.raises(picture.Unavailable) as caught:
        picture._default_factory('preview')
    assert caught.value.reason == 'not_installed'
    for purpose in ('preview', 'export', 'preview'):
        assert picture.puppet_picture(source, _effects(doc), 500, purpose=purpose) is source
    assert launched == [], 'a process was started without the core pack'
    assert picture.lane_state('preview') == picture.lane_state('export') == 'resting'
    assert picture.would_ask(_effects(doc)) is False and picture.would_ask(_effects(doc), 'export') is False
    logged = [(record.levelno, record.args[0], record.args[1]) for record in caplog.records if record.name == PICTURE_LOGGER]
    assert logged == [(logging.INFO, 'preview', 'not_installed'), (logging.INFO, 'export', 'not_installed')]
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.2)
    time.sleep(0.3)
    assert picture.would_ask(_effects(doc)) is True                        # after the rest it would ask again
    assert picture.puppet_picture(source, _effects(doc), 500) is source and launched == []


# Answers hello with protocol 1, as the 0.1.0 core pack does; ends by itself within 30 s.
OLD_ENGINE = """import { createInterface } from 'node:readline';
setTimeout(() => process.exit(0), 30_000);
createInterface({ input: process.stdin }).on('line', (line: string) => {
  const request = JSON.parse(line);
  if (request.op === 'hello') {
    process.stdout.write(JSON.stringify({ id: request.id, ok: true, result: { engine: '0.1.0', protocol: 1, formats: [1] } }) + '\\n');
  }
});
"""


def _install_old_pack(tmp_path, monkeypatch) -> None:
    """Install a stand-in for the 0.1.0 core pack (protocol 1) from a zip on this machine."""
    files = {'engine/index.ts': OLD_ENGINE.encode('utf-8'), 'package.json': b'{"type": "module"}\n'}
    rows = [{'path': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for name, data in files.items()]
    archive = tmp_path / 'old' / f'{CORE}-0.1.0.zip'
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('manifest.json', json.dumps({'id': CORE, 'version': '0.1.0', 'files': rows}))
        for name, data in files.items():
            bundle.writestr(name, data)
    data = archive.read_bytes()
    lock = tmp_path / 'old-lock.json'
    lock.write_text(json.dumps({CORE: {
        'title': '木偶动画核心包', 'summary': '旧版的替身', 'version': '0.1.0', 'license': 'GPL-3.0-only',
        'entry': 'engine/index.ts', 'entry_sha256': hashlib.sha256(files['engine/index.ts']).hexdigest(),
        'archive': {'file': archive.name, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data),
                    'sources': [str(archive)]},
    }}, ensure_ascii=False), encoding='utf-8', newline='\n')
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(lock))
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'


def test_an_old_core_pack_starts_one_engine_and_then_none(tmp_path, model_root, launched, library, default_painter,
                                                          monkeypatch, caplog):
    """The installed 0.1.0 pack answers protocol 1: the source picture, one line per lane, and one engine
    process in all, not one every rest."""
    _need_node()
    caplog.set_level(logging.INFO, logger=PICTURE_LOGGER)
    _install_old_pack(tmp_path, monkeypatch)
    picture.reset()
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.3)
    doc = _stored()
    source = _source()
    assert picture.puppet_picture(source, _effects(doc), 500) is source
    assert _wait_for(lambda: picture.lane_state('preview') == 'resting', 30), picture.lane_state('preview')
    for _round in range(3):
        time.sleep(0.35)
        assert picture.puppet_picture(source, _effects(doc), 500) is source
    assert picture.puppet_picture(source, _effects(doc), 500, purpose='export') is source
    time.sleep(0.35)
    assert picture.puppet_picture(source, _effects(doc), 500, purpose='export') is source
    nodes = _nodes(launched)
    assert len(nodes) == 1 and nodes[0].poll() is not None
    logged = [(record.levelno, record.args[0], record.args[1]) for record in caplog.records if record.name == PICTURE_LOGGER]
    assert logged == [(logging.INFO, 'preview', 'protocol_mismatch'), (logging.INFO, 'export', 'protocol_mismatch')]


def _wait_for(check, within: float) -> bool:
    deadline = time.monotonic() + within
    while not check():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


def test_close_all_leaves_no_node_process_and_no_thread(real_pack):
    doc = _stored()
    source = _source()
    _drawn(source, _effects(doc))
    assert _wait_for(lambda: picture.puppet_picture(source, _effects(doc), 500) is not source, 30)
    assert len(_nodes(real_pack)) == 2 and all(node.poll() is None for node in _nodes(real_pack))
    picture.close_all()
    assert _wait_for(lambda: all(node.poll() is not None for node in _nodes(real_pack)), 5), 'a node process is left'
    assert _wait_for(lambda: not _puppet_threads(), 5), _puppet_threads()


def test_the_same_request_gives_the_same_bytes_in_both_lanes(real_pack):
    doc = _stored()
    source = _source()
    effects = _effects(doc, MOVED_KEYS)
    exported = [_drawn(source, effects), _drawn(source, effects)]
    assert _wait_for(lambda: picture.puppet_picture(source, effects, 500) is not source, 30)
    previewed = [_drawn(source, effects, purpose='preview'), _drawn(source, effects, purpose='preview')]
    assert len(_nodes(real_pack)) == 2                                       # one engine per lane
    digests = {hashlib.sha256(frame.tobytes()).hexdigest() for frame in exported + previewed}
    assert len(digests) == 1


@pytest.fixture(scope='module')
def newer_lock(tmp_path_factory) -> Path:
    """The same engine sources packed as version 0.5.1, so another identity; returns its lock override."""
    spec = importlib.util.spec_from_file_location('build_puppet_pack_newer', BUILD_SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    script.engine_version = lambda: '0.5.1'
    return Path(script.build(tmp_path_factory.mktemp('newer-pack'))['lock'])


def _pack_version(process) -> str:
    """The core pack version folder an engine process was started from (its entry is the last argument)."""
    return Path(str(list(process.args)[-1])).parents[1].name


def _both_lanes_drawing(real_pack, recovered, source, effects) -> np.ndarray:
    """Draw with the export lane, then warm up the preview lane and draw with it; returns the frame."""
    event, seen = recovered
    exported = _drawn(source, effects)
    picture.puppet_picture(source, effects, 500)
    assert _wait_for(lambda: 'preview' in seen, 30), 'the preview engine did not start'
    event.clear()
    seen.clear()
    assert np.array_equal(_drawn(source, effects, purpose='preview'), exported)
    assert len(_nodes(real_pack)) == 2
    return exported


def _left_in(folder: Path) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob('*')) if folder.exists() else []


def test_an_update_ends_both_engines_first_and_the_next_frames_come_from_the_new_pack(real_pack, newer_lock, recovered,
                                                                                      monkeypatch):
    """M1.2 task 5b: ``install`` asks the painter module to let go right before it swaps the folders, so when
    it returns both engines of the old pack have ended and the old version folder is gone (before, on
    Windows, the engines kept working in it and it was left behind). Export's next frame waits for an
    engine of the new pack; preview gets the source while one starts, then the notice, with no rest. What
    drew agrees with renderer_identity()."""
    from twobyteasr.playback import puppet_layer
    monkeypatch.setattr(picture, 'IDENTITY_FRESH_S', 0.0)
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 60.0)                     # a rest would outlast the test
    _event, seen = recovered
    source = _source()
    effects = _effects(_stored(), MOVED_KEYS)
    before = _both_lanes_drawing(real_pack, recovered, source, effects)
    old_export, old_preview = _nodes(real_pack)
    old_folder = oc.install_dir(CORE)
    assert old_folder.name == '0.5.0'
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(newer_lock))
    oc.install(CORE)                                                         # the update, both engines running
    assert not old_folder.exists(), f'the old version folder is left: {_left_in(old_folder)}'
    assert old_export.poll() is not None and old_preview.poll() is not None, 'an engine of the old pack still runs'
    new_identity = picture.renderer_identity()
    assert new_identity.startswith('0.5.1:') and oc.install_dir(CORE).name == '0.5.1'
    assert np.array_equal(_drawn(source, effects), before)                  # export: drawn by a new engine
    seen.clear()
    assert picture.puppet_picture(source, effects, 500) is source            # preview: a new engine is starting
    assert picture.lane_state('preview') != 'resting'
    assert _wait_for(lambda: 'preview' in seen, 30), 'no notice once the new preview engine was ready'
    assert np.array_equal(_drawn(source, effects, purpose='preview'), before)
    nodes = _nodes(real_pack)
    assert len(nodes) == 4 and [_pack_version(node) for node in nodes[2:]] == ['0.5.1', '0.5.1']
    assert all(node.poll() is None for node in nodes[2:])
    assert puppet_layer.frame_key(effects, 500)[4] == picture.renderer_identity() == new_identity


def test_a_removal_ends_both_engines_first_and_succeeds_at_the_first_call(real_pack, recovered, monkeypatch, caplog):
    """M1.2 task 5b, the defect found in task 5: with both lanes' engines running, ``remove`` failed with
    WinError 32 (the engines worked in the pack's folder) after it had deleted the install record. Now it
    asks the painter module to let go first: it succeeds at once, no engine is left, the folder is gone,
    and the next frames show the source and start nothing."""
    caplog.set_level(logging.INFO, logger=PICTURE_LOGGER)
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.3)
    source = _source()
    effects = _effects(_stored())
    _both_lanes_drawing(real_pack, recovered, source, effects)
    folder = oc.install_dir(CORE).parent
    oc.remove(CORE)                                                          # the first call
    assert all(node.poll() is not None for node in _nodes(real_pack)), 'an engine still runs'
    assert not folder.exists() and oc.status(CORE) == 'missing'
    for purpose in ('export', 'preview'):
        assert picture.puppet_picture(source, effects, 500, purpose=purpose) is source
    time.sleep(0.4)                                                          # the rests are over
    for purpose in ('export', 'preview'):
        assert picture.puppet_picture(source, effects, 500, purpose=purpose) is source
    assert len(_nodes(real_pack)) == 2, 'an engine was started without the core pack'
    assert _wait_for(lambda: picture.renderer_identity() == 'none', 5)     # read again within IDENTITY_FRESH_S
    warned = [record.getMessage() for record in caplog.records
              if record.name == PICTURE_LOGGER and record.levelno >= logging.WARNING]
    assert warned == []


@pytest.mark.parametrize('purpose', ['export', 'preview'])
def test_a_removal_while_a_frame_is_drawn_neither_waits_for_it_nor_raises_into_the_frame(real_pack, recovered,
                                                                                         monkeypatch, purpose):
    """M1.2 task 5b: the lane's thread is inside a frame (held here until the removal has returned) when the
    pack is removed. Letting go waits for the lanes at most ``picture._CLOSE_WAIT_S``, so the removal comes
    back while that frame is still being drawn. On Windows its engine still works in the folder then: the
    removal is refused ('io') and the pack stays installed, so the same button can try again. The frame's
    caller gets a picture or the source, never an error; once the frame is done the lane ends its engine
    and removing again succeeds."""
    source = _source()
    effects = _effects(_stored(), MOVED_KEYS)
    _both_lanes_drawing(real_pack, recovered, source, effects)
    engines = _nodes(real_pack)
    drawing, release = threading.Event(), threading.Event()
    original = ep.Engine.call_frame

    def held(self, op, **params):
        drawing.set()
        release.wait(30)
        return original(self, op, **params)
    monkeypatch.setattr(ep.Engine, 'call_frame', held)
    outcome = []

    def ask():
        try:            # not the 500 ms frame just drawn, which the preview painter would hand back itself
            outcome.append(picture.puppet_picture(source, effects, 600, purpose=purpose))
        except BaseException as exc:                                         # noqa: BLE001 - reported below
            outcome.append(exc)
    caller = threading.Thread(target=ask, name='frame-caller', daemon=True)
    caller.start()
    refused = None
    try:
        assert drawing.wait(10), 'the frame was never asked of the engine'
        began = time.monotonic()
        try:
            oc.remove(CORE)
        except oc.ComponentError as exc:
            refused = exc
        took = time.monotonic() - began
    finally:
        release.set()
        caller.join(30)
    assert took < 15, took                                                   # the frame was held for 30 s
    if os.name == 'nt':
        assert refused is not None and refused.code == 'io', refused
        assert oc.status(CORE) == 'ready' and oc.entry_path(CORE) is not None
    else:
        assert refused is None
    [answer] = outcome
    assert isinstance(answer, np.ndarray) and answer.shape == source.shape, answer
    assert _wait_for(lambda: all(node.poll() is not None for node in engines), 10), 'the lane did not end its engine'
    if os.name == 'nt':
        folder = oc.install_dir(CORE).parent
        oc.remove(CORE)
        assert not folder.exists() and oc.status(CORE) == 'missing'
    assert len(_nodes(real_pack)) == 2


class _Playback:
    """Asks the preview lane for a frame about 30 times a second on a thread of its own, as playback does, and
    notes each answer: 'drawn' (an engine frame of the source's shape), 'source', or what was raised."""

    def __init__(self, source: np.ndarray, effects: dict):
        self.source, self.effects = source, effects
        self.answers: list = []
        self.last_drawn: np.ndarray | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name='playback', daemon=True)

    def __enter__(self) -> '_Playback':
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        self._thread.join(10)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                out = picture.puppet_picture(self.source, self.effects, 500)
            except BaseException as exc:                                     # noqa: BLE001 - reported by the test
                self.answers.append(exc)
            else:
                if out is self.source:
                    self.answers.append('source')
                elif isinstance(out, np.ndarray) and out.shape == self.source.shape:
                    self.last_drawn = out
                    self.answers.append('drawn')
                else:
                    self.answers.append(repr(out))
            self._stop.wait(1 / 30)

    def drawing_again(self, within: float = 30) -> bool:
        """Whether the preview draws an engine frame within ``within`` seconds from now."""
        mark = len(self.answers)
        return _wait_for(lambda: 'drawn' in self.answers[mark:], within)

    def odd_answers(self) -> list:
        return [answer for answer in self.answers if not isinstance(answer, str) or answer not in ('drawn', 'source')]


def test_removals_while_a_puppet_plays_all_succeed_at_the_first_call(real_pack, recovered, monkeypatch):
    """Task 5b review round 1: with a puppet clip playing (preview frames asked about 30 times a second from
    another thread), 10 removals in a row, reinstalled in between, each with the preview engine drawing. Each
    succeeds at the first call: before, about 3 in 10 were refused, because the next frame made a new lane
    whose engine started in the folder before the rename. After each no engine of this test is left, and every
    frame asked meanwhile is an engine frame or the source."""
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.3)
    source = _source()
    effects = _effects(_stored())
    _both_lanes_drawing(real_pack, recovered, source, effects)
    folder = oc.install_dir(CORE).parent
    refused, running = [], []
    with _Playback(source, effects) as playback:
        for attempt in range(10):
            assert playback.drawing_again(), f'removal {attempt}: the preview did not draw before it'
            try:
                oc.remove(CORE)
            except oc.ComponentError as exc:
                refused.append((attempt, exc.code, oc.status(CORE)))
                continue
            running += [(attempt, node.pid) for node in _nodes(real_pack) if node.poll() is None]
            assert not folder.exists() and oc.status(CORE) == 'missing'
            oc.install(CORE)
    assert refused == [], f'{len(refused)} of 10 removals were refused: {refused}'
    assert running == [], f'engines still running after a removal: {running}'
    assert playback.odd_answers() == []
    assert playback.answers.count('drawn') >= 10


def test_an_update_while_a_puppet_plays_succeeds_and_the_frames_then_come_from_the_new_pack(real_pack, newer_lock,
                                                                                           recovered, monkeypatch):
    """Task 5b review round 1: the update to 0.5.1 during playback succeeds at the first call, the old version
    folder is gone and every engine of the old pack has ended when it returns; after the lane's rest the
    frames come from an engine of 0.5.1, by themselves (playback keeps asking), equal to the old ones."""
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.3)
    source = _source()
    effects = _effects(_stored(), MOVED_KEYS)
    before = _both_lanes_drawing(real_pack, recovered, source, effects)
    old_folder = oc.install_dir(CORE)
    with _Playback(source, effects) as playback:
        assert playback.drawing_again()
        old = _nodes(real_pack)
        monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(newer_lock))
        oc.install(CORE)
        assert not old_folder.exists(), f'the old version folder is left: {_left_in(old_folder)}'
        assert oc.install_dir(CORE).name == '0.5.1'
        assert all(node.poll() is not None for node in old), 'an engine of the old pack still runs'
        assert playback.drawing_again(), 'the preview did not draw with the new pack'
    new = _nodes(real_pack)[len(old):]
    assert new and [_pack_version(node) for node in new] == ['0.5.1'] * len(new)
    assert np.array_equal(playback.last_drawn, before)
    assert playback.odd_answers() == []


def test_after_an_update_during_playback_the_preview_draws_again_well_before_a_rest_would_end(real_pack, newer_lock,
                                                                                              recovered, monkeypatch):
    """Final review C9: at the real RETRY_AFTER_S (20 s), a frame asked while the update ran made a lane that
    rested after ``core_pack_busy``, so the preview showed the source for 20 s after the update. Now the end
    of the update drops that lane: playback draws again as soon as a new engine is ready."""
    assert picture.RETRY_AFTER_S == 20
    source = _source()
    effects = _effects(_stored(), MOVED_KEYS)
    before = _both_lanes_drawing(real_pack, recovered, source, effects)
    with _Playback(source, effects) as playback:
        assert playback.drawing_again()
        monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(newer_lock))
        began = time.monotonic()
        oc.install(CORE)
        installed = time.monotonic()
        mark = len(playback.answers)
        assert playback.drawing_again(15), 'the preview did not draw again within 15 s of the update'
        back = time.monotonic()
    print(f'C9: update took {installed - began:.2f} s; preview drawn again {back - installed:.2f} s after it '
          f'({playback.answers[mark:].count("source")} frames of the source meanwhile)')
    assert back - installed < 10
    assert np.array_equal(playback.last_drawn, before)
    assert playback.odd_answers() == []


def test_reinstalls_of_the_same_pack_while_a_puppet_plays_all_succeed(real_pack, recovered, monkeypatch):
    """Task 5b review round 1: the same race made a reinstall of the installed version fail half-way (its
    folder is deleted before the new files move in; a new engine working in it stopped that, and the pack
    then read 'partial'). Ten reinstalls during playback all succeed and the pack reads 'ready'."""
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.3)
    source = _source()
    effects = _effects(_stored())
    _both_lanes_drawing(real_pack, recovered, source, effects)
    failed = []
    with _Playback(source, effects) as playback:
        for attempt in range(10):
            assert playback.drawing_again(), f'reinstall {attempt}: the preview did not draw before it'
            try:
                oc.install(CORE)
            except oc.ComponentError as exc:
                failed.append((attempt, exc.code, oc.status(CORE)))
                break
            assert oc.status(CORE) == 'ready'
    assert failed == [], failed
    assert playback.odd_answers() == []
