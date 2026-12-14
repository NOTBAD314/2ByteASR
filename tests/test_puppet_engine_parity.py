"""M1.2 acceptance A4 (task 6, 2026-12-10): the real engine through the four picture outputs; and (M1.3
task 3, at the end) sway chains through the painter: the same bytes in any order, baking, the chain
checks, and timings printed.

A core pack built from this tree (``scripts/build_puppet_pack.py``, once for the file) is installed
through the lock override into a model folder of this file's own, so the default painter
(``engine_renderer.EngineRenderer``) draws: no fake painter anywhere here. Two hand-made puppets share
one texture (96 x 72, a transparent margin, an asymmetric pattern: a yellow L top left, a red block
at the position pin, a blue block at the fixed pin): one with a fixed and a position pin whose
keyframes move it (one eased segment), one with a fixed and a bend pin and ``root.*`` keys. Their
stage is 144 x 108; the clip's source picture is 160 x 120, so every output asks for a frame of a
size that is not the stage's.

The reference is a third engine process asked directly (``Engine.call_frame``) with the pose
``pose_at`` gives for the frame time; those poses are also written out by hand here. Its frame is
saved as a PNG and composed in the same project without a puppet, as M1.1's ``baked`` references
were; every output must equal that within ``layer_parity.assert_same``'s 0.35/255. Where the
paused preview compares byte for byte: the second picture ``VideoCompositionScene._layer_pictures``
returns, which is ``puppet_layer.layer_picture``'s answer, before redaction, chroma key, crop,
geometry, opacity and blending; for export, the bytes ``puppet_layer.frame_bytes`` hands back.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import subprocess
import sys
import threading
import time
from contextlib import closing
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import (FILM_PAINTERS, SIZE, _frame, all_painters, assert_same, clip, exported,  # noqa: E402
                                graph_of, preview_layers, rgb_of, write_movie, write_picture)
from tests import puppet_chain_cases as chain_cases  # noqa: E402
from tests import puppet_rig_cases as rig_cases  # noqa: E402
from tests.puppet_fakes import quiet_hooks  # noqa: E402,F401
from twobyteasr import runtime_paths  # noqa: E402
from twobyteasr.local_models import optional_components as oc  # noqa: E402
from twobyteasr.playback import puppet_layer  # noqa: E402
from twobyteasr.puppet import engine_process as ep  # noqa: E402
from twobyteasr.puppet import engine_renderer, physics, picture, store  # noqa: E402
from twobyteasr.puppet.document import PuppetDocumentError, new_document, validate  # noqa: E402
from twobyteasr.puppet.engine_renderer import EngineRenderer, pose_at  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = ROOT / 'scripts' / 'build_puppet_pack.py'
CORE = 'puppet-core-pack'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
HALF = dict(scale_x=.5, scale_y=.5)
FPS = 25                                    # the binding's frame rate; the film's too
TEXTURE = 96, 72                            # the puppet's canvas; its stage is [-24, 120] x [-18, 90]
PICTURE = 160, 120                          # the clip's source picture, so the size of every frame asked
SCALE = PICTURE[0] / 144                    # output pixels per canvas pixel (144 x 108 stage -> 160 x 120)
TIMES = (160, 320, 800)                     # first key, a quarter into the eased segment, last key (ms)
RED, BLUE = (0, 0, 255, 255), (255, 0, 0, 255)            # BGRA

# The position-pin puppet: tip (position) at the red block, base (fixed) at the blue block.
PIN_KEYS = {'pin:tip.x': [[160, 66, 'ease-in-out'], [800, 86, 'linear']],
            'pin:tip.y': [[160, 32, 'linear'], [800, 16, 'linear']]}
# By hand: ease-in-out a quarter in is 0.125 of the way (2 * 0.25**2), y is linear.
PIN_POSES = {160: {'tip': (66.0, 32.0)}, 320: {'tip': (68.5, 28.0)}, 800: {'tip': (86.0, 16.0)}}
# The bend-pin puppet: base (fixed) at the blue block, joint (bend) in the middle; the root moves too.
BEND_KEYS = {'pin:joint.rotation': [[160, 0, 'linear'], [800, 30, 'linear']],
             'root.x': [[160, 0, 'linear'], [800, 12, 'linear']],
             'root.rotation': [[160, -10, 'linear'], [800, 15, 'linear']],
             'root.scale': [[160, 1, 'linear'], [800, 1.2, 'linear']]}
BEND_POSES = {160: dict(root=(0., -10., 1.), joint=0.), 320: dict(root=(3., -3.75, 1.05), joint=7.5),
              800: dict(root=(12., 15., 1.2), joint=30.)}
REST = {'root': {'x': 0., 'y': 0., 'rotation': 0., 'scale': 1.}, 'pins': {}}


# ---------------------------------------------------------------- the puppet, made by hand

def texture_png() -> bytes:
    """96 x 72 RGBA: transparent 6 px margin; inside a colour ramp, a yellow L at the top left, a red
    8 x 8 block centred on (72, 28) and a blue one centred on (18, 56). Mirrored, shifted or undeformed
    pictures put these blocks elsewhere."""
    from PIL import Image
    width, height = TEXTURE
    x, y = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
    rgba = np.stack([70 + 120 * x, 60 + 110 * y, 150 - 60 * x * y, np.full_like(x, 255)], -1).astype(np.uint8)
    rgba[10:20, 10:36] = rgba[10:42, 10:18] = (250, 220, 40, 255)
    rgba[24:32, 68:76] = (255, 0, 0, 255)
    rgba[52:60, 14:22] = (0, 0, 255, 255)
    rgba[:6], rgba[-6:], rgba[:, :6], rgba[:, -6:] = 0, 0, 0, 0
    buffer = io.BytesIO()
    Image.fromarray(rgba, 'RGBA').save(buffer, format='PNG')
    return buffer.getvalue()


def puppet_document(puppet_id: str, texture_sha: str, pins: list) -> dict:
    document = new_document(puppet_id=puppet_id, name='对照木偶', width=TEXTURE[0], height=TEXTURE[1],
                            texture_sha=texture_sha)
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                           'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 8, 'simplify': 1}}]
    document['pins'] = [dict(pin, mesh='m0') for pin in pins]
    return document


def output_pixel(x: float, y: float) -> tuple[int, int]:
    """(column, row) of the output pixel holding canvas point (x, y)."""
    return int((x + 24) * SCALE), int((y + 18) * SCALE)


def bgra_of(image: QImage) -> np.ndarray:
    assert image.format() == QImage.Format.Format_ARGB32, image.format()       # BGRA in memory
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4).copy()


def baked(frame: np.ndarray, path: Path) -> Path:
    """The engine's BGRA frame as an RGBA PNG: a picture to compose without a puppet."""
    from PIL import Image
    Image.fromarray(np.ascontiguousarray(frame[..., [2, 1, 0, 3]]), 'RGBA').save(path)
    return path


def stacked(movie, source, effects=None, transform=None):
    """V1 the film, V2 the picture (or puppet) at half size with ``effects``."""
    return graph_of(movie, [clip('v'), clip('p', effects, dict(HALF, **(transform or {})), asset_id='p')],
                    pictures={'p': source})


def frame_time(ms: float) -> float:
    return picture.frame_index(ms, FPS) * 1000 / FPS


def region_mean(first, second, where) -> float:
    return float(np.abs(first - second)[where].mean())


def _wait_for(check, within: float) -> bool:
    deadline = time.monotonic() + within
    while not check():
        if time.monotonic() > deadline:
            return False
        time.sleep(.05)
    return True


# ---------------------------------------------------------------- fixtures: one pack, one library, one reference engine

@pytest.fixture(scope='module')
def pack(tmp_path_factory):
    """The core pack built from this tree, installed through the lock override into a model folder of
    this file's own, with a puppet library of its own. Every process started meanwhile is recorded; no
    Node process may still run when the file is done."""
    if ep.node_binary() is None:
        pytest.skip('the app-owned Node (tools/node) is not in this tree: no engine can be started')
    QApplication.instance() or QApplication([])
    out = tmp_path_factory.mktemp('pack')
    done = subprocess.run([sys.executable, '-X', 'utf8', str(BUILD_SCRIPT), '--out', str(out)], cwd=out,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120,
                          creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stdout + done.stderr
    started = []
    original = subprocess.Popen

    class Recording(original):
        def __init__(self, args, *rest, **options):
            super().__init__(args, *rest, **options)
            started.append(self)

    patch = pytest.MonkeyPatch()
    models, data = tmp_path_factory.mktemp('models'), tmp_path_factory.mktemp('data')
    patch.setattr(subprocess, 'Popen', Recording)
    patch.setenv(runtime_paths.MODEL_ROOT_ENV, str(models))
    patch.setenv(oc.LOCK_OVERRIDE_ENV, str(out / 'optional_components.local.json'))
    patch.setattr('twobyteasr.projects.studio_project.studio_data_root', lambda: data)
    patch.setattr(store, '_TEXTURE_CHECKS', {})
    patch.setattr(engine_renderer, '_logged', set())
    patch.setattr(engine_renderer, '_refused', {})
    runtime_paths.reset_runtime_paths()
    picture.set_renderer_factory(None)
    picture.reset()
    try:
        oc.install(CORE)
        assert oc.status(CORE) == 'ready' and picture.renderer_identity().startswith('0.5.0:')
        yield SimpleNamespace(started=started, models=models)
    finally:
        picture.reset()
        nodes = _nodes(started)
        _wait_for(lambda: all(process.poll() is not None for process in nodes), 10)
        running = [process.pid for process in nodes if process.poll() is None]
        for process in nodes:
            if process.poll() is None:
                process.kill()
                process.wait(10)
        patch.undo()
        runtime_paths.reset_runtime_paths()
        picture.reset()
        assert not running, f'node processes left running: {running}'


def _nodes(started) -> list:
    return [process for process in started if Path(str(list(process.args)[0])).stem.lower() == 'node']


@pytest.fixture(scope='module')
def media(pack, tmp_path_factory):
    folder = tmp_path_factory.mktemp('engine-parity')
    texture = store.put_texture(texture_png())
    pin = store.put_document(puppet_document('p-pin', texture, [
        {'id': 'tip', 'position': [72, 28], 'kind': 'position'}, {'id': 'base', 'position': [18, 56], 'kind': 'fixed'}]))
    bend = store.put_document(puppet_document('p-bend', texture, [
        {'id': 'base', 'position': [18, 56], 'kind': 'fixed'}, {'id': 'joint', 'position': [48, 36], 'kind': 'bend'}]))
    return SimpleNamespace(folder=folder, movie=write_movie(folder / 'film.mkv'), picture=write_picture(folder / 'picture.png'),
                           texture=texture, pin=pin, bend=bend)


@pytest.fixture(scope='module')
def direct(pack, media):
    """``draw(sha, pose)``: the frame a third engine process draws for that request, at the picture's size."""
    engine = ep.start(timeout=30)
    for sha in (media.pin, media.bend):
        textures = [{'id': row['id'], 'path': str(store.texture_path(row['sha256'])), 'sha256': row['sha256']}
                    for row in store.get_document(sha)['textures']]
        engine.call('open', timeout=30, doc=sha, document=store.get_document(sha), textures=textures)

    def draw(sha, pose):
        result, frame = engine.call_frame('render', timeout=30, doc=sha, width=PICTURE[0], height=PICTURE[1],
                                          pose=pose, deform='arap')
        assert (result['width'], result['height'], result['format']) == (*PICTURE, 'bgra8')
        return np.frombuffer(frame, np.uint8).reshape(PICTURE[1], PICTURE[0], 4)
    try:
        yield draw
    finally:
        engine.close()


def bound(sha: str, keys=None) -> dict:
    puppet = {'id': 'p-' + sha[:6], 'doc': sha, 'fps': float(FPS)}
    if keys is not None:
        puppet['keys'] = deepcopy(keys)
    return {'puppet': puppet}


CASES = {'pin': ('pin', PIN_KEYS), 'bend': ('bend', BEND_KEYS)}


@pytest.fixture
def ready(pack, media):
    """Both lanes running an engine that has opened both puppets (preview starts its engine on the first
    call and hands back the source meanwhile; that is the lanes' own business, covered by their tests)."""
    source = np.zeros((PICTURE[1], PICTURE[0], 4), np.uint8)
    for sha, keys in ((media.pin, PIN_KEYS), (media.bend, BEND_KEYS)):
        effects = bound(sha, keys)
        assert picture.puppet_picture(source, effects, 800, purpose='export') is not source, 'export did not draw'
        assert _wait_for(lambda: picture.puppet_picture(source, effects, 800) is not source, 60), \
            ('the preview lane did not draw', picture.lane_state('preview'))
    return media


def reference(media, direct, case: str, ms: float, *, pose=None):
    """(the engine's frame, its PNG) for ``case`` at source time ``ms`` (or at ``pose``)."""
    sha = getattr(media, case)
    keys = CASES[case][1]
    frame = direct(sha, pose if pose is not None else pose_at(store.get_document(sha), bound(sha, keys)['puppet'],
                                                               frame_time(ms)))
    name = f'{case}-{"rest" if pose is REST else int(ms)}.png'
    return frame, baked(frame, media.folder / name)


# ---------------------------------------------------------------- the poses, by hand

def test_pose_at_gives_the_hand_written_poses(media):
    pin_document, bend_document = store.get_document(media.pin), store.get_document(media.bend)
    for ms in TIMES:
        assert frame_time(ms) == ms
        tip = PIN_POSES[ms]['tip']
        assert pose_at(pin_document, bound(media.pin, PIN_KEYS)['puppet'], ms) == {
            'root': REST['root'], 'pins': {'tip': {'x': tip[0], 'y': tip[1], 'rotation': 0., 'scale': 1.}}}
        (x, degrees, scale), joint = BEND_POSES[ms]['root'], BEND_POSES[ms]['joint']
        pose = pose_at(bend_document, bound(media.bend, BEND_KEYS)['puppet'], ms)
        assert pose == {'root': {'x': pytest.approx(x), 'y': 0., 'rotation': pytest.approx(math.radians(degrees)),
                                 'scale': pytest.approx(scale)},
                        'pins': {'joint': {'x': 48., 'y': 36., 'rotation': pytest.approx(math.radians(joint)), 'scale': 1.}}}


def test_the_reference_engine_moves_what_the_pins_and_root_say(media, direct):
    """Independent of pose_at and the outputs: where the blocks land in the engine's frames."""
    rest, _ = reference(media, direct, 'pin', 0, pose=REST)
    assert tuple(rest[output_pixel(72, 28)[::-1]]) == RED and tuple(rest[output_pixel(18, 56)[::-1]]) == BLUE
    assert tuple(rest[2, 2]) == (0, 0, 0, 0) and tuple(rest[-3, -3]) == (0, 0, 0, 0)      # the stage's empty room
    last, _ = reference(media, direct, 'pin', 800)
    assert tuple(last[output_pixel(86, 16)[::-1]]) == RED, 'the position pin is not at its last key'
    assert tuple(last[output_pixel(72, 28)[::-1]]) != RED
    assert tuple(last[output_pixel(18, 56)[::-1]]) == BLUE, 'the fixed pin moved'
    # The bend puppet at 800 ms: the fixed base (18, 56) stays where the deformation leaves it, then the root
    # turns 15 degrees clockwise on screen about the canvas centre (48, 36), scales 1.2 and moves 12 px right:
    # (-30, 20) -> 1.2 * (-30 cos 15 - 20 sin 15, -30 sin 15 + 20 cos 15) + (48 + 12, 36) = (19.0, 49.9).
    turned, _ = reference(media, direct, 'bend', 800)
    turn = math.radians(15)
    x = 48 + 12 + 1.2 * (-30 * math.cos(turn) - 20 * math.sin(turn))
    y = 36 + 1.2 * (-30 * math.sin(turn) + 20 * math.cos(turn))
    assert tuple(turned[output_pixel(x, y)[::-1]]) == BLUE, 'the root did not turn clockwise, scale and move as keyed'
    bend_rest, _ = reference(media, direct, 'bend', 0, pose=REST)
    assert tuple(bend_rest[output_pixel(x, y)[::-1]]) != BLUE


def _fan_document(texture_sha: str) -> dict:
    """A stored mesh that is one fan: the centre (48, 36), a bend pin on it, and 8 vertices 30 px around it,
    so the pin's one-ring is the whole mesh and a turn of the pin turns the whole octagon rigidly about it."""
    document = new_document(puppet_id='p-fan', name='扇', width=TEXTURE[0], height=TEXTURE[1], texture_sha=texture_sha)
    half = math.sqrt(2) / 2 * 30
    ring = [(30, 0), (half, half), (0, 30), (-half, half), (-30, 0), (-half, -half), (0, -30), (half, -half)]
    vertices = [48., 36.] + [value for dx, dy in ring for value in (48 + dx, 36 + dy)]
    triangles = [index for k in range(8) for index in (0, 1 + k, 1 + (k + 1) % 8)]
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': vertices, 'uvs': list(vertices), 'triangles': triangles}]
    document['pins'] = [{'id': 'joint', 'mesh': 'm0', 'position': [48, 36], 'kind': 'bend'}]
    return document


# What a +90 key turns, about which point, and where the red block centred on canvas (72, 28) lands. A
# quarter turn clockwise on screen (y down) takes an offset (dx, dy) from the centre of the turn to (-dy, dx).
TURNS = {
    # root.rotation turns about the canvas centre (48, 36): red is at (24, -8) from it and goes to (8, 24), i.e.
    # (56, 60); anticlockwise it would be at (40, 12), and 90 taken as radians (about 116.6 degrees) at
    # (44.4, 61.0). The fixed blue block (18, 56), at (-30, 20), goes to (-20, -30), i.e. (28, 6).
    'root': ('pin', {'root.rotation': [[0, 90, 'linear']]}, [((28, 6), BLUE)]),
    # pin:joint.rotation turns the fan about its bend pin, which is at the canvas centre too: the same places.
    'pin': ('fan', {'pin:joint.rotation': [[0, 90, 'linear']]}, []),
}


@pytest.mark.parametrize('turned', TURNS)
def test_rotation_keys_turn_clockwise_on_screen_in_degrees_through_pose_at_and_the_engine(media, turned):
    """Final review B: the rotation convention end to end, keys -> pose_at -> the real engine -> pixels, with
    the places worked out by hand in ``TURNS``."""
    which, keys, others = TURNS[turned]
    sha = media.pin if which == 'pin' else store.put_document(_fan_document(media.texture))
    document = store.get_document(sha)
    textures = [{'id': row['id'], 'path': str(store.texture_path(row['sha256'])), 'sha256': row['sha256']}
                for row in document['textures']]
    with ep.start(timeout=30) as engine:
        engine.call('open', timeout=30, doc=sha, document=document, textures=textures)

        def draw(pose):
            _result, frame = engine.call_frame('render', timeout=30, doc=sha, width=PICTURE[0], height=PICTURE[1],
                                               pose=pose, deform='arap')
            return np.frombuffer(frame, np.uint8).reshape(PICTURE[1], PICTURE[0], 4)
        rest, drawn = draw(REST), draw(pose_at(document, bound(sha, keys)['puppet'], 0))
    assert tuple(rest[output_pixel(72, 28)[::-1]]) == RED
    assert tuple(drawn[output_pixel(56, 60)[::-1]]) == RED, '+90 did not turn a quarter turn clockwise in degrees'
    for x, y in ((40, 12), (44.4, 61.0), (72, 28)):                 # anticlockwise, radians, not turned
        assert tuple(drawn[output_pixel(x, y)[::-1]]) != RED, (x, y)
    for (x, y), colour in others:
        assert tuple(drawn[output_pixel(x, y)[::-1]]) == colour, (x, y)


# ---------------------------------------------------------------- the four outputs agree with the engine

@pytest.mark.parametrize('case', CASES)
def test_the_four_outputs_draw_the_engines_frame(ready, direct, case):
    """Paused preview, playback thread, colour snapshot and both export decoders at three times: within
    0.35/255 of the reference and of each other; far from the source picture, and from the rest pose."""
    media = ready
    sha, keys = getattr(media, case), CASES[case][1]
    plain = {ms: exported(stacked(media.movie, media.picture), ms) for ms in TIMES}
    _rest_frame, rest_png = reference(media, direct, case, 0, pose=REST)
    for ms in TIMES:
        _frame_drawn, png = reference(media, direct, case, ms)
        want = exported(stacked(media.movie, png), ms)
        rest = exported(stacked(media.movie, rest_png), ms)
        pictures = all_painters(stacked(media.movie, media.picture, bound(sha, keys)), ms, FILM_PAINTERS)
        assert_same(dict(pictures, reference=want))
        changed = np.abs(want - plain[ms]).sum(-1) > 60
        moved = np.abs(want - rest).sum(-1) > 60
        assert changed.sum() > 2000 and moved.sum() > 80, (ms, int(changed.sum()), int(moved.sum()))
        assert region_mean(want, plain[ms], changed) > 30 and region_mean(want, rest, moved) > 30
        for name, got in pictures.items():
            assert region_mean(got, want, changed) < 3, (case, ms, name, 'not the engine\'s frame where the puppet is')
            assert region_mean(got, want, moved) < 3, (case, ms, name, 'not the moved pose')
            assert region_mean(got, plain[ms], changed) > 30, (case, ms, name, 'shows the source picture')
            assert region_mean(got, rest, moved) > 30, (case, ms, name, 'shows the rest pose')


@pytest.fixture
def hooked(monkeypatch):
    """What the paused preview's hook and the export's hook handed back for a puppet layer, and which
    engine process (pid, lane thread) drew each frame."""
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    seen = SimpleNamespace(paused=[], exported=[], engines=[])
    layer_pictures, frame_bytes, call_frame = (VideoCompositionScene._layer_pictures, puppet_layer.frame_bytes,
                                               ep.Engine.call_frame)

    def noting_layer(self, layer, image, source_ms):
        decoded, shown = layer_pictures(self, layer, image, source_ms)
        if puppet_layer.has_puppet(layer.get('effects')):
            seen.paused.append((decoded is not shown, bgra_of(shown)))
        return decoded, shown

    def noting_bytes(result, effects, source_ms, **options):
        answer = frame_bytes(result, effects, source_ms, **options)
        if puppet_layer.has_puppet(effects):
            (width, height, data), _receipt = answer
            seen.exported.append((answer is not result, np.frombuffer(data, np.uint8).reshape(height, width, 4).copy()))
        return answer

    def noting_engine(self, op, **params):
        answer = call_frame(self, op, **params)
        seen.engines.append((self.pid, threading.current_thread().name))
        return answer
    monkeypatch.setattr(VideoCompositionScene, '_layer_pictures', noting_layer)
    monkeypatch.setattr(puppet_layer, 'frame_bytes', noting_bytes)
    monkeypatch.setattr(ep.Engine, 'call_frame', noting_engine)
    return seen


def test_the_hooks_hand_over_the_engines_bytes_from_two_engine_processes(ready, pack, direct, hooked):
    """At each time the paused preview's layer picture (preview lane) and the export's frame bytes
    (export lane) are byte for byte the reference engine's frame, so the two lanes' engines agree."""
    from tests.layer_parity import paused
    media = ready
    for ms in TIMES:
        want, _png = reference(media, direct, 'pin', ms)
        hooked.paused.clear(), hooked.exported.clear()
        graph = stacked(media.movie, media.picture, bound(media.pin, PIN_KEYS))
        paused(graph, ms)
        exported(graph, ms)
        assert [drew for drew, _ in hooked.paused] == [True] and [drew for drew, _ in hooked.exported] == [True]
        assert np.array_equal(hooked.paused[0][1], want), ('paused preview', ms)
        assert np.array_equal(hooked.exported[0][1], want), ('export', ms)
    lanes = {thread: pid for pid, thread in hooked.engines if thread.startswith('puppet-')}
    assert set(lanes) == {'puppet-preview', 'puppet-export'} and len(set(lanes.values())) == 2, hooked.engines
    assert len([process for process in _nodes(pack.started) if process.poll() is None]) == 3   # and the reference's


# ---------------------------------------------------------------- effects, nests, the engine missing

def test_the_clips_own_grade_acts_on_the_puppets_picture(ready, direct):
    """A grade with no colour left: every output equals the reference graded the same way, and the grade
    really changes the puppet (M1.1's Stamp tests did this with a fake)."""
    media = ready
    grade = {'colorGradeV1': dict(version=1, saturation=-1.)}
    ms = 800
    _frame_drawn, png = reference(media, direct, 'pin', ms)
    want = exported(stacked(media.movie, png, grade), ms)
    ungraded = exported(stacked(media.movie, png), ms)
    pictures = all_painters(stacked(media.movie, media.picture, dict(bound(media.pin, PIN_KEYS), **grade)), ms,
                            FILM_PAINTERS)
    assert_same(dict(pictures, reference=want))
    where = np.abs(want - ungraded).sum(-1) > 40
    assert where.sum() > 300 and region_mean(want, ungraded, where) > 25, (int(where.sum()), region_mean(want, ungraded, where))
    for name, got in pictures.items():
        assert region_mean(got, want, where) < 3, (name, 'the grade did not act on the puppet as on the reference')


def nest_of(movie, source, effects):
    """A two-frame nest (25 fps): the film under the picture with ``effects``, as ``nest_graph`` builds it."""
    from twobyteasr.exports.video_export import export_tracks
    graph = graph_of(movie, [clip('v'), clip('p', effects, asset_id='p')], pictures={'p': source})
    return dict(graph, video_tracks=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool']),
                duration_ms=80, transparent=True)


def nest_frames(result) -> list:
    import av
    with av.open(result['path']) as container:
        return [frame.to_ndarray(format='bgra').astype(np.int16) for frame in container.decode(video=0)]


def test_a_nest_holding_the_puppet_clip_draws_it(ready, direct, monkeypatch, tmp_path):
    """Both frames of the nest (0 and 40 ms, before the first key: the first key's pose) equal the nest
    of the reference picture, and differ from the nest of the source picture."""
    from twobyteasr.exports import nested_render
    media = ready
    monkeypatch.setattr(nested_render, 'renders_root', lambda: tmp_path / 'nests')
    frame_drawn, png = reference(media, direct, 'pin', 0)
    assert np.array_equal(frame_drawn, reference(media, direct, 'pin', 160)[0])       # held before the first key
    want = nest_frames(nested_render.render_graph(nest_of(media.movie, png, {})))
    source = nest_frames(nested_render.render_graph(nest_of(media.movie, media.picture, {})))
    graph = nest_of(media.movie, media.picture, bound(media.pin, PIN_KEYS))
    result = nested_render.render_graph(graph)
    got = nest_frames(result)
    assert Path(result['path']) == nested_render.picture_path(graph), 'the nest was kept as a fallback'
    assert len(got) == len(want) == 2
    for index, (frame, wanted, plain) in enumerate(zip(got, want, source)):
        assert float(np.abs(frame - wanted).mean()) <= .35, (index, float(np.abs(frame - wanted).mean()))
        assert float(np.abs(frame - plain).mean()) > 2, (index, 'the nest shows the source picture')


def _keyed(graph, start_ms, count):
    """``layer_parity.exported_film``'s decoder for ``count`` frames from ``start_ms``."""
    from twobyteasr.exports.effect_frames import keyed_frames
    from twobyteasr.exports.export_media import probe_media
    from twobyteasr.exports.video_export import export_tracks
    from twobyteasr.media.animated_gif import is_frame_image
    graph = dict(graph, video_tracks=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool']))
    assets = {asset['asset_id']: asset for asset in graph['media_pool']}
    clips = [dict(item, track_id=track['id'])
             for track in sorted(graph['video_tracks'], key=lambda track: (track.get('z_index', 0), track['id']))
             for item in track['clips']]
    plan = dict(width=SIZE[0], height=SIZE[1], fps=Fraction(str(graph.get('fps') or 30)), start=Fraction(start_ms) / 1000,
                clips=clips, assets=assets, indexes={})
    for item in clips:
        path = str(Path(assets[item['asset_id']]['canonical_source']).resolve())
        if is_frame_image(path):
            plan['indexes'][path] = probe_media(None, path)
    with closing(keyed_frames(plan, graph, False, None, range(count))) as frames:
        return [rgb_of(image) for image, *_rest in frames]


@pytest.fixture
def asked(monkeypatch):
    """Each frame the painters asked the engine for: (purpose, doc, frame, whether it drew)."""
    calls = []
    render = EngineRenderer.render

    def counting(self, request):
        answer = render(self, request)
        calls.append((request.purpose, request.binding.get('doc'), request.frame, answer is not None))
        return answer
    monkeypatch.setattr(EngineRenderer, 'render', counting)
    return calls


def test_no_output_asks_the_engine_twice_for_one_frame(ready, asked):
    """One paused preview composition asks for its frame once; a 10-frame export asks for each of its
    10 frames once. The other three outputs are counted as well (one pass each)."""
    from tests.layer_parity import paused, playing, snapshot
    media = ready
    graph = stacked(media.movie, media.picture, bound(media.pin, PIN_KEYS))
    counts = {}
    for name, paint in dict(paused=paused, playing=playing, snapshot=snapshot, exported=exported).items():
        asked.clear()
        paint(graph, 320)
        counts[name] = list(asked)
    asked.clear()
    frames = _keyed(graph, 200, 10)
    counts['film-10'] = list(asked)
    assert len(frames) == 10
    one = [('preview', media.pin, 8, True)]
    assert counts['paused'] == one, counts
    assert counts['snapshot'] == one and counts['playing'] == one, counts
    assert counts['exported'] == [('export', media.pin, 8, True)], counts
    assert sorted(counts['film-10']) == [('export', media.pin, frame, True) for frame in range(5, 15)], counts['film-10']
    assert not np.array_equal(frames[5], frames[9]), 'the export\'s frames do not move'


def paused_keeping(graph, ms):
    """``layer_parity.paused``, also handing back how many pictures the scene's chroma-key cache keeps per clip."""
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    from types import SimpleNamespace as Player
    scene = VideoCompositionScene()
    scene.resize(*SIZE)
    layers = preview_layers(graph, ms)
    scene._layers, scene._composes_base = layers, True
    frames = {layer['clip_id']: _frame(layer) for layer in layers}
    scene._players = {key: Player(image=image, pts_ms=pts, generation=1, frame_age_ms=0) for key, (image, pts) in frames.items()}
    scene._render_composition()
    result = rgb_of(scene._rendered_frames[0])
    kept = {key: len(cache) for key, cache in scene._chroma_cache.items()}
    scene._players = {}
    scene.close()
    return result, kept


CHROMA = {'chromaKey': dict(enabled=True, color='#00ff00', similarity=.32, smoothness=.1, spillSuppression=True)}


def test_without_the_core_pack_every_output_shows_the_source_and_nothing_is_kept(ready, pack, monkeypatch, tmp_path):
    """Control first: with the engine drawing, the paused scene's chroma-key cache keeps the keyed puppet.
    Then a model folder without the pack: every output equals the project without a puppet, no process
    starts, the chroma-key cache keeps nothing and the nest is not kept under its own name."""
    from twobyteasr.exports import nested_render
    media = ready
    effects = dict(bound(media.pin, PIN_KEYS), **CHROMA)
    _drawn, kept = paused_keeping(stacked(media.movie, media.picture, effects), 320)
    assert kept.get('p') == 1, ('control: the drawn puppet is cached', kept)
    monkeypatch.setattr(nested_render, 'renders_root', lambda: tmp_path / 'nests')
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path / 'no-models'))
        (tmp_path / 'no-models').mkdir()
        runtime_paths.reset_runtime_paths()
        picture.reset()
        try:
            before = len(pack.started)
            assert picture.renderer_identity() == 'none' and oc.status(CORE) == 'missing'
            plain = all_painters(stacked(media.movie, media.picture), 320, FILM_PAINTERS)
            bound_pictures = all_painters(stacked(media.movie, media.picture, bound(media.pin, PIN_KEYS)), 320, FILM_PAINTERS)
            _keyed_picture, kept = paused_keeping(stacked(media.movie, media.picture, effects), 320)
            graph = nest_of(media.movie, media.picture, bound(media.pin, PIN_KEYS))
            nest = nested_render.render_graph(graph)
            started = pack.started[before:]
        finally:
            patch.undo()
            runtime_paths.reset_runtime_paths()
            picture.reset()
    for name, got in bound_pictures.items():
        assert np.array_equal(got, plain[name]), (name, float(np.abs(got - plain[name]).mean()))
    assert _nodes(started) == [], [process.args for process in started]
    assert kept.get('p', 0) == 0, ('a picture the painter did not draw was cached', kept)
    assert Path(nest['path']) != nested_render.picture_path(graph), 'a nest drawn without the puppet kept its own name'


# ---------------------------------------------------------------- sway chains through the painter (M1.3 task 3)

SWAY_CANVAS = 64, 96                        # the strip puppet of puppet/tests/helpers.ts (swayPuppet)
SWAY_SIZE = 96, 144                         # its stage: one output pixel per canvas pixel
SWAY_FPS = 30.0
SWAY_LAST = 60                              # frames 0..60, two seconds
BIG = 1090, 613                             # the preview's size in the measurements
# The root handle swings and turns and the chain's root pin is keyed sideways; every key is over by 1.5 s,
# so the last half second shows the chain settling.
SWAY_KEYS = {'root.x': [[0, 0, 'linear'], [500, 6, 'ease-in-out'], [1000, -4, 'ease-in-out'], [1500, 0, 'linear']],
             'root.rotation': [[0, 0, 'linear'], [700, 8, 'ease-in-out'], [1400, 0, 'linear']],
             'pin:top.x': [[0, 32, 'linear'], [600, 37, 'ease-in-out'], [1200, 30, 'linear']]}


def sway_png() -> bytes:
    """64 x 96 RGBA, transparent but for a 20 x 60 strip at canvas x 22..42, y 12..72: a colour ramp with a
    light line every 6 rows, so a bend of the strip moves pixels."""
    from PIL import Image
    width, height = SWAY_CANVAS
    rgba = np.zeros((height, width, 4), np.uint8)
    ys, xs = np.mgrid[0:60, 0:20]
    rgba[12:72, 22:42] = np.stack([40 + 9 * xs, 30 + 3 * ys, 220 - 3 * ys, np.full_like(xs, 255)], -1)
    rgba[12:72:6, 22:42, :3] = 245
    buffer = io.BytesIO()
    Image.fromarray(rgba, 'RGBA').save(buffer, format='PNG')
    return buffer.getvalue()


def sway_document(texture_sha: str, preset: str | None) -> dict:
    """The strip with the position pins top, n1, n2, n3 down its middle and, given a ``preset``, the chain
    'tail' over them (seed 3)."""
    document = new_document(puppet_id=f'p-sway-{preset}', name='摆动', width=SWAY_CANVAS[0], height=SWAY_CANVAS[1],
                            texture_sha=texture_sha)
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                           'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 5, 'simplify': 1}}]
    document['pins'] = [{'id': pin, 'mesh': 'm0', 'position': [32, y], 'kind': 'position'}
                        for pin, y in (('top', 16), ('n1', 31), ('n2', 46), ('n3', 61))]
    if preset is not None:
        document['chains'] = [{'id': 'tail', 'name': '发梢', 'kind': 'pins', 'nodes': ['top', 'n1', 'n2', 'n3'],
                               'preset': preset, 'seed': 3}]
    return document


@pytest.fixture(scope='module')
def sway(pack):
    """The strip puppet stored once per preset, and once without a chain (``shas[None]``)."""
    texture = store.put_texture(sway_png())
    return SimpleNamespace(shas={preset: store.put_document(sway_document(texture, preset))
                                 for preset in (*physics.PRESET_IDS, None)})


def sway_binding(sha: str, **more) -> dict:
    return dict({'id': 'p-sway', 'doc': sha, 'fps': SWAY_FPS, 'keys': deepcopy(SWAY_KEYS)}, **more)


def sway_frame(binding: dict, frame: int, size=SWAY_SIZE) -> picture.PuppetFrame:
    """The export's request for ``frame``, its time as ``picture.puppet_picture`` gives it."""
    width, height = size
    pixels = np.zeros((height, width, 4), np.uint8)
    pixels.flags.writeable = False
    return picture.PuppetFrame(binding, frame, binding['fps'], frame * 1000 / binding['fps'], pixels, 'export')


def drawn(painter, binding: dict, frames, size=SWAY_SIZE) -> dict:
    """{frame: the painter's picture}, asked in the order given."""
    out = {}
    for frame in frames:
        got = painter.render(sway_frame(binding, frame, size))
        assert got is not None, ('the engine did not draw', binding['doc'][:8], frame)
        out[frame] = got.copy()
    return out


def test_a_swaying_chain_draws_the_same_bytes_in_any_order_and_after_a_restart(sway):
    """Test 7, for each preset: frames 0..60 asked in order of one painter; frames 60, 15, 44 asked of a fresh
    painter (caught up from 0, then from the engine's checkpoints); and the same three again after that
    painter's close() (a new engine): the same bytes. The chain does sway: frames drawn from the same poses
    without simulation (the chain baked away) differ."""
    in_order, jumping = EngineRenderer('export'), EngineRenderer('export')
    frames = {}
    try:
        for preset in physics.PRESET_IDS:
            binding = sway_binding(sway.shas[preset])
            frames[preset] = drawn(in_order, binding, range(SWAY_LAST + 1))
            for frame, got in drawn(jumping, binding, (60, 15, 44)).items():
                assert np.array_equal(got, frames[preset][frame]), (preset, frame, 'a jump drew other bytes')
            still = drawn(in_order, sway_binding(sway.shas[preset], baked=['tail']), range(0, SWAY_LAST + 1, 3))
            assert np.array_equal(still[0], frames[preset][0]), (preset, 'frame 0 is not the pose')
            swayed = [frame for frame, got in still.items() if not np.array_equal(got, frames[preset][frame])]
            assert len(swayed) >= 5, (preset, swayed, 'the chain hardly moved')
        jumping.close()
        for preset in physics.PRESET_IDS:
            for frame, got in drawn(jumping, sway_binding(sway.shas[preset]), (60, 15, 44)).items():
                assert np.array_equal(got, frames[preset][frame]), (preset, frame, 'another engine drew other bytes')
    finally:
        in_order.close()
        jumping.close()


def test_a_baked_chain_draws_what_the_simulation_drew(sway):
    """Test 8 (S3), for each preset: ``EngineRenderer.simulate`` over 0..60 baked into keys by ``physics.bake``
    and drawn without simulation equals the simulated frames, within 1/255 per channel, and (asserted on
    its own, as puppet/README.md promises for simulate's positions) byte for byte."""
    simulating, playing = EngineRenderer('export'), EngineRenderer('export')
    worst, unequal = {}, []
    try:
        for preset in physics.PRESET_IDS:
            sha = sway.shas[preset]
            document, binding = store.get_document(sha), sway_binding(sha)
            positions = simulating.simulate(binding, SWAY_LAST)
            assert sorted(positions) == ['n1', 'n2', 'n3'], positions.keys()
            assert all(len(values) == 2 * (SWAY_LAST + 1) for values in positions.values())
            baked_binding = physics.bake(document, binding, positions, 0, SWAY_LAST)
            assert baked_binding['baked'] == ['tail'] and physics.active_chains(document, baked_binding) == []
            want = drawn(simulating, binding, range(SWAY_LAST + 1))
            got = drawn(playing, baked_binding, range(SWAY_LAST + 1))
            worst[preset] = max(int(np.abs(got[n].astype(np.int16) - want[n]).max()) for n in want)
            unequal += [(preset, n) for n in want if not np.array_equal(got[n], want[n])]
    finally:
        simulating.close()
        playing.close()
    assert max(worst.values()) <= 1, worst
    assert unequal == [], (len(unequal), unequal[:10])


def test_a_bake_across_the_4096_frame_pieces_is_the_simulation(sway):
    """``simulate`` over 0..4200 comes in two pieces (0..4095, 4096..4200); a fresh painter's jump to 4200
    catches up with one ``step`` of 4096 poses and a render of the other 105, then goes back over the seam
    from a checkpoint. The gale keeps the chain moving that late (the frames differ from the poses drawn
    without it); the baked frames are the simulated ones, byte for byte."""
    sha = sway.shas['gale']
    document, binding = store.get_document(sha), sway_binding(sha)
    simulating, jumping, playing = EngineRenderer('export'), EngineRenderer('export'), EngineRenderer('export')
    seam = (4200, 4094, 4095, 4096, 4097)
    try:
        positions = simulating.simulate(binding, 4200)
        assert all(len(values) == 2 * 4201 for values in positions.values())
        baked_binding = physics.bake(document, binding, positions, 0, 4200)
        want = drawn(jumping, binding, seam)
        got = drawn(playing, baked_binding, seam)
        still = drawn(playing, sway_binding(sha, baked=['tail']), seam)
    finally:
        simulating.close()
        jumping.close()
        playing.close()
    for frame in seam:
        assert np.array_equal(got[frame], want[frame]), (frame, int(np.abs(got[frame].astype(np.int16) - want[frame]).max()))
    assert sum(not np.array_equal(still[frame], want[frame]) for frame in seam) >= 3, 'the chain sleeps: a weak check'


def chain_document(texture_sha: str, chains: list) -> dict:
    """``puppet_chain_cases``'s document on this file's texture: part p0 with mesh m0, part p1 (hidden, the
    same picture) with mesh m1, both generated, the table's pins and these chains."""
    document = puppet_document('p-chains', texture_sha, [])
    document['parts'].append(dict(deepcopy(document['parts'][0]), id='p1', visible=False))
    document['meshes'].append(dict(deepcopy(document['meshes'][0]), id='m1', part='p1'))
    document['pins'] = deepcopy(chain_cases.PINS)
    document['chains'] = deepcopy(chains)
    return document


def test_the_chain_checks_are_the_engines(media):
    """Test 9: every case of tests/puppet_chain_cases.py through ``document.validate`` and the engine's
    ``open``: both accept the document, or both refuse it (the engine with bad_document)."""
    disagree = []
    with ep.start(timeout=30) as engine:
        for name, chains, verdict in chain_cases.CASES:
            document = chain_document(media.texture, chains)
            try:
                validate(deepcopy(document))
                ours = None
            except PuppetDocumentError as exc:
                ours = f'{exc.code}: {exc}'
            assert (ours is None) == (verdict is None), (name, ours)
            doc = hashlib.sha256(json.dumps(document, sort_keys=True).encode('utf-8')).hexdigest()
            textures = [{'id': row['id'], 'path': str(store.texture_path(row['sha256'])), 'sha256': row['sha256']}
                        for row in document['textures']]
            try:
                engine.call('open', timeout=30, doc=doc, document=document, textures=textures)
                theirs = None
                engine.call('close', timeout=30, doc=doc)
            except ep.EngineUnavailable as exc:
                if exc.code != 'remote':
                    raise
                theirs = f'{exc.remote_code}: {exc.remote_message}'
            if (ours is None) != (theirs is None) or theirs is not None and not theirs.startswith('bad_document'):
                disagree.append((name, ours, theirs))
    assert disagree == [], disagree
    assert len(chain_cases.CASES) > 90


def test_the_rig_checks_are_the_engines(media):
    """Every case of tests/puppet_rig_cases.py through ``document.validate`` and the engine's ``open``: what both read
    (weights, shapes, opacity, warp, the bones' ids) both accept or both refuse; what only the app reads the engine
    opens. The whole rigged document then draws with a pose that uses each key."""
    disagree = []
    with ep.start(timeout=30) as engine:
        def opened(document, name):
            textures = [{'id': row['id'], 'path': str(store.texture_path(row['sha256'])), 'sha256': row['sha256']}
                        for row in document['textures']]
            engine.call('open', timeout=30, doc=name, document=document, textures=textures)
        for name, change, verdict, shared in rig_cases.CASES:
            document = rig_cases.document(media.texture)
            change(document)
            try:
                opened(document, 'case')
                theirs = None
            except ep.EngineUnavailable as exc:
                if exc.code != 'remote':
                    raise
                theirs = f'{exc.remote_code}: {exc.remote_message}'
            wanted = verdict is not None and shared
            if wanted != (theirs is not None) or theirs is not None and not theirs.startswith('bad_document'):
                disagree.append((name, verdict, theirs))
        assert disagree == [], disagree
        opened(rig_cases.document(media.texture), 'rig')
        frames = [engine.call_frame('render', timeout=30, doc='rig', width=144, height=108, deform='arap', pose=pose)[1]
                  for pose in ({}, {'root': REST['root'], 'pins': {}, 'bones': {'arm': [1, 0, 0, 1, 9, 0]}, 'shapes': {'s0': 1},
                                    'parts': {'p2': {'m': [0, 1, -1, 0, 80, 0], 'opacity': .5, 'order': -1, 'warp': [2.5] * 12}}})]
    assert all(len(frame) == 144 * 108 * 4 for frame in frames) and frames[0] != frames[1]


def test_a_puppet_with_pins_and_a_chain_bends_with_bones(sway):
    """``weights.auto_weights`` on the swaying strip: at rest the engine draws what it drew with its own mesh, the pins
    and the chain go on working on the stored grid, and a bone turns the strip's lower half."""
    from twobyteasr.puppet import weights
    document = store.get_document(sway.shas['ahoge'])
    document['bones'] = [{'id': 'b0', 'name': '上', 'parent': None, 'head': [32, 14], 'tail': [32, 42]},
                         {'id': 'b1', 'name': '下', 'parent': 'b0', 'head': [32, 42], 'tail': [32, 70]}]
    from PIL import Image
    texture = store.texture_path(document['textures'][0]['sha256'])
    with Image.open(texture) as image:
        alpha = np.array(image.getchannel('A'))
    bent = validate(weights.auto_weights(document, 'p0', ['b0', 'b1'], alpha))
    quarter = [0, 1, -1, 0, 32 + 42, 42 - 32]                        # clockwise about (32, 42)
    with ep.start(timeout=30) as engine:
        frames = {}
        for name, doc in (('own', document), ('grid', bent)):
            engine.call('open', timeout=30, doc=name, document=doc,
                        textures=[{'id': row['id'], 'path': str(texture), 'sha256': row['sha256']} for row in doc['textures']])
            for what, pose in (('rest', {}), ('pinned', {'pins': {'n3': {'x': 40, 'y': 60}}}),
                               ('bone', {'bones': {'b1': quarter}} if doc is bent else {})):
                _result, frame = engine.call_frame('render', timeout=30, doc=name, width=SWAY_SIZE[0], height=SWAY_SIZE[1],
                                                   deform='arap', pose=pose)
                frames[name, what] = np.frombuffer(frame, np.uint8).reshape(SWAY_SIZE[1], SWAY_SIZE[0], 4).astype(int)
        path = engine.call('simulate', timeout=30, doc='grid', sim={
            'key': 'k', 'fps': 30, 'frame': 30, 'from': 0,
            'poses': [{'bones': {'b0': [1, 0, 0, 1, frame, 0]}} for frame in range(31)]})['nodes']
    assert np.abs(frames['own', 'rest'] - frames['grid', 'rest']).max() <= 1
    assert np.abs(frames['own', 'pinned'] - frames['grid', 'pinned'])[..., 3].mean() < 3
    left, top = (SWAY_SIZE[0] - SWAY_CANVAS[0]) // 2, (SWAY_SIZE[1] - SWAY_CANVAS[1]) // 2
    turned = frames['grid', 'bone'][..., 3]
    assert turned[top + 16, left + 32] == 255 and turned[top + 42, left + 32 - 20] == 255      # what hung down lies to the left
    assert turned[top + 68, left + 32] == 0 and frames['grid', 'rest'][top + 68, left + 32, 3] == 255
    assert min(path['n3'][::2]) < 31, 'the tip does not lag behind the bone that carries it'


def _spread(values) -> str:
    ordered = sorted(values)
    return f'{ordered[0] * 1000:.1f} / {ordered[len(ordered) // 2] * 1000:.1f} / {ordered[-1] * 1000:.1f}'


def test_far_jumps_and_playback_are_measured(sway, monkeypatch, capsys):
    """Test 10, printed and not judged: a fresh painter's first frame far into a clip (frame 1,800 and 17,999
    at 30 fps, the document already open), split into the poses sampled in Python, the length checks, and
    the engine's requests (writing them included); and per-frame times of sequential playback at 1090 x 613
    with the chain and without one (the same strip, no chain). Three fresh painters per jump."""
    spent = dict(sampling=0.0, length=0.0, engine=0.0)

    def timed(name, function):
        def wrapper(*args, **kwargs):
            began = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                spent[name] += time.perf_counter() - began
        return wrapper
    monkeypatch.setattr(engine_renderer, '_poses', timed('sampling', engine_renderer._poses))
    monkeypatch.setattr(engine_renderer, '_sim_line_length', timed('length', engine_renderer._sim_line_length))
    monkeypatch.setattr(engine_renderer, '_pose_bound', timed('length', engine_renderer._pose_bound))
    monkeypatch.setattr(ep.Engine, 'call', timed('engine', ep.Engine.call))
    monkeypatch.setattr(ep.Engine, 'call_frame', timed('engine', ep.Engine.call_frame))
    sha = sway.shas['ahoge']
    binding = sway_binding(sha)
    lines = []
    for target in (1800, 17999):
        rows = []
        for _ in range(3):
            painter = EngineRenderer('export')
            try:
                painter.warm()
                assert painter._open(sha, painter._document(sha))
                spent.update(sampling=0.0, length=0.0, engine=0.0)
                began = time.perf_counter()
                assert painter.render(sway_frame(binding, target, BIG)) is not None
                rows.append((time.perf_counter() - began, spent['sampling'], spent['length'], spent['engine']))
            finally:
                painter.close()
        total, sampling, length, engine = zip(*rows)
        lines.append(f'jump to {target}: total {_spread(total)} ms (min / median / max), Python sampling '
                     f'{_spread(sampling)}, length checks {_spread(length)}, engine requests {_spread(engine)}')
    for label, playing in (('with chain', binding), ('without chain', sway_binding(sway.shas[None]))):
        painter = EngineRenderer('export')
        try:
            drawn(painter, playing, [0], BIG)
            times = []
            for frame in range(1, 121):
                began = time.perf_counter()
                drawn(painter, playing, [frame], BIG)
                times.append(time.perf_counter() - began)
        finally:
            painter.close()
        times.sort()
        lines.append(f'playback {label} at {BIG[0]}x{BIG[1]}, frames 1..120: median {times[60] * 1000:.1f} ms, '
                     f'p90 {times[108] * 1000:.1f} ms, max {times[-1] * 1000:.1f} ms')
    simulating = EngineRenderer('export')
    try:
        document = store.get_document(sha)
        long_binding = physics.bake(document, binding, simulating.simulate(binding, 1800), 0, 1800)
    finally:
        simulating.close()
    for label, sampled in (('keyed', binding), ('baked 0..1800', long_binding)):
        times = []
        for frame in range(0, 1800, 9):
            began = time.perf_counter()
            pose_at(document, sampled, physics.frame_ms(frame, SWAY_FPS))
            times.append(time.perf_counter() - began)
        times.sort()
        lines.append(f'pose_at per frame, {label}: median {times[len(times) // 2] * 1000:.3f} ms, '
                     f'max {times[-1] * 1000:.3f} ms')
    with capsys.disabled():
        print('\n[puppet M1.3 task 3 measurements]\n' + '\n'.join(lines))
