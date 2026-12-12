"""The puppet picture function, its frame rate and the shared QImage / bytes conversion (M1.1, 2026-12-10);
the key of a puppet's frame and ``renderer_identity`` (M1.2, 2026-12-10).

The small painters below stand in for the engine (whose painter is tested in
``tests/test_puppet_engine_renderer.py``): a mirror, one that hangs until released, one that raises, one
that answers the wrong shape. Every hanging painter is released in ``finally``; subprocesses have a
timeout. Warm-up, cancelled waits and the notice that a
lane is ready again are in ``tests/test_puppet_picture_lanes.py``.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import subprocess
import sys
import threading
import time
from fractions import Fraction
from pathlib import Path
from statistics import median

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QImage  # noqa: E402

from tests.puppet_fakes import hooks_may_warn, quiet_hooks  # noqa: E402,F401
from twobyteasr.puppet import clip_binding  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
SHA = 'ab' * 32
LOGGER = 'twobyteasr.puppet.picture'
ARGB32 = QImage.Format.Format_ARGB32


def _effects(fps=None, **other) -> dict:
    puppet = {'id': 'p', 'doc': SHA}
    if fps is not None:
        puppet['fps'] = fps
    return {'puppet': puppet, **other}


def _pixels(height=6, width=8) -> np.ndarray:
    return np.random.default_rng(7).integers(0, 256, (height, width, 4), dtype=np.uint8)


def _array(image: QImage) -> np.ndarray:
    return np.ndarray((image.height(), image.width(), 4), np.uint8, buffer=image.constBits(),
                      strides=(image.bytesPerLine(), 4, 1)).copy()


class Mirror:
    identity = 'mirror-1'

    def __init__(self):
        self.requests, self.threads, self.closed = [], [], 0

    def render(self, request):
        self.requests.append(request)
        self.threads.append(threading.current_thread().name)
        return np.ascontiguousarray(request.pixels[:, ::-1])

    def close(self):
        self.closed += 1


class Hanging(Mirror):
    identity = 'hanging-1'

    def __init__(self, release: threading.Event):
        super().__init__()
        self.release = release

    def render(self, request):
        self.requests.append(request)
        self.release.wait(10)
        return None


class Late(Hanging):
    """Hangs until released, then reads the pixels it was handed."""

    def __init__(self, release: threading.Event):
        super().__init__(release)
        self.done, self.seen = threading.Event(), []

    def render(self, request):
        super().render(request)
        self.seen.append(request.pixels.copy())
        self.done.set()
        return None


class Raising(Mirror):
    def render(self, request):
        self.requests.append(request)
        raise RuntimeError('painter broke')


class HalfWidth(Mirror):
    def render(self, request):
        self.requests.append(request)
        return request.pixels[:, : request.pixels.shape[1] // 2].copy()


class Floats(Mirror):
    def render(self, request):
        self.requests.append(request)
        return request.pixels.astype(np.float32)


class Echo(Mirror):
    def render(self, request):
        self.requests.append(request)
        return request.pixels


class Factory:
    """Counts the calls; ``make(purpose)`` builds the painter or raises."""

    def __init__(self, make):
        self.make, self.calls = make, []

    def __call__(self, purpose):
        self.calls.append(purpose)
        return self.make(purpose)


def _refuse(_purpose):
    from twobyteasr.puppet.picture import Unavailable
    raise Unavailable('not_installed')


@pytest.fixture
def picture():
    from twobyteasr.puppet import picture
    picture.reset()
    try:
        yield picture
    finally:
        picture.set_renderer_factory(None)
        picture.reset()


def _subprocess_json(code: str):
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(ROOT)], cwd=ROOT,
                          env=dict(os.environ, QT_QPA_PLATFORM='offscreen'), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=60, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr[-4000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_frame_index_is_nearest_frame(picture):
    frame = picture.frame_index
    assert frame(33, 30) == frame(Fraction(100, 3), 30) == 1
    assert frame(16, 30) == 0
    assert frame(17, 30) == 1
    assert frame(-5, 30) == 0
    assert frame(520, 25) == 13
    assert type(frame(Fraction(100, 3), 30.0)) is int


def test_bound_fps_is_optional_and_checked():
    plain = clip_binding.bound({}, puppet_id='p', doc_sha=SHA)
    assert plain == {'id': 'p', 'doc': SHA}
    timed = clip_binding.bound({}, puppet_id='p', doc_sha=SHA, fps=25)
    assert timed == {'id': 'p', 'doc': SHA, 'fps': 25.0} and type(timed['fps']) is float
    assert clip_binding.bound({'puppet': timed}, puppet_id='p', doc_sha=SHA)['fps'] == 25.0
    assert clip_binding.bound({}, puppet_id='p', doc_sha=SHA, fps=30000 / 1001)['fps'] == 29.97003
    for bad in (0, 241, float('nan'), 'x'):
        with pytest.raises(ValueError):
            clip_binding.bound({}, puppet_id='p', doc_sha=SHA, fps=bad)
    assert (clip_binding.frame_rate(None) == clip_binding.frame_rate({'id': 'p', 'doc': SHA})
            == clip_binding.frame_rate({'fps': 'bad'}) == 30.0)
    assert clip_binding.frame_rate(timed) == 25.0


def test_default_frame_rate_has_one_source(monkeypatch):
    from twobyteasr.puppet import picture
    assert picture.DEFAULT_FPS == clip_binding.DEFAULT_FPS == clip_binding.frame_rate(None) == 30.0
    monkeypatch.setattr(clip_binding, 'DEFAULT_FPS', 24.0)
    assert clip_binding.frame_rate(None) == clip_binding.frame_rate({'fps': 'bad'}) == 24.0


def test_no_binding_returns_the_same_array(picture):
    factory = Factory(lambda _purpose: Mirror())
    picture.set_renderer_factory(factory)
    pixels = _pixels()
    for effects in (None, {}, {'puppet': {'id': 'p', 'doc': 'nope'}}):
        assert picture.puppet_picture(pixels, effects, 400) is pixels
    assert factory.calls == []
    assert [thread.name for thread in threading.enumerate() if thread.name.startswith('puppet-')] == []


def test_renderer_gets_frame_time_and_read_only_pixels(picture):
    mirror = Mirror()
    picture.set_renderer_factory(Factory(lambda _purpose: mirror))
    pixels = _pixels()
    picture.puppet_picture(pixels, _effects(fps=25), 520)
    (request,) = mirror.requests
    assert (request.frame, request.fps, request.time_ms, request.purpose) == (13, 25.0, 520.0, 'preview')
    assert request.binding['id'] == 'p' and request.binding['doc'] == SHA
    assert request.pixels.flags.writeable is False
    assert np.shares_memory(request.pixels, pixels) and pixels.flags.writeable   # a view; the caller's stays writable
    assert mirror.threads[0].startswith('puppet-preview')


def test_mirror_result_is_returned(picture):
    picture.set_renderer_factory(Factory(lambda _purpose: Mirror()))
    pixels = _pixels()
    before = pixels.copy()
    out = picture.puppet_picture(pixels, _effects(), 400)
    assert out is not pixels
    assert np.array_equal(out, pixels[:, ::-1])
    assert np.array_equal(pixels, before)


def test_echoed_pixels_mean_the_source_without_cooling_down(picture):
    echo = Echo()
    picture.set_renderer_factory(Factory(lambda _purpose: echo))
    pixels = _pixels()
    assert picture.puppet_picture(pixels, _effects(), 0) is pixels
    assert picture.puppet_picture(pixels, _effects(), 40) is pixels
    assert len(echo.requests) == 2
    assert picture.lane_state('preview') == 'ready'


def test_unavailable_gives_the_still_logs_once_and_retries_later(picture, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    factory = Factory(_refuse)
    picture.set_renderer_factory(factory)
    pixels = _pixels()

    def logged():
        return [record for record in caplog.records if record.name == LOGGER and 'not_installed' in record.getMessage()]
    assert picture.puppet_picture(pixels, _effects(), 0) is pixels
    assert picture.puppet_picture(pixels, _effects(), 40) is pixels
    assert len(logged()) == 1 and logged()[0].levelno == logging.INFO
    assert factory.calls == ['preview']
    assert picture.lane_state('preview') == 'resting'
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.05)
    time.sleep(0.1)
    assert picture.puppet_picture(pixels, _effects(), 80) is pixels
    assert factory.calls == ['preview', 'preview']
    assert len(logged()) == 1


def test_raising_or_wrong_shape_cools_down(picture, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    pixels = _pixels()
    raising = Raising()
    picture.set_renderer_factory(Factory(lambda _purpose: raising))
    assert picture.puppet_picture(pixels, _effects(), 0) is pixels
    assert picture.puppet_picture(pixels, _effects(), 40) is pixels       # cooling down: not asked again
    assert len(raising.requests) == 1
    warnings = [record for record in caplog.records if record.name == LOGGER and record.levelno == logging.WARNING]
    assert len(warnings) == 1 and 'painter broke' in warnings[0].getMessage()
    assert picture.lane_state('preview') == 'resting'
    for wrong in (HalfWidth(), Floats()):
        picture.set_renderer_factory(Factory(lambda _purpose, wrong=wrong: wrong))
        assert picture.puppet_picture(pixels, _effects(), 0) is pixels
        assert picture.puppet_picture(pixels, _effects(), 40) is pixels
        assert len(wrong.requests) == 1
        assert picture.lane_state('preview') == 'resting'


def test_hanging_renderer_does_not_hold_callers(picture, monkeypatch):
    monkeypatch.setitem(picture.TIMEOUT_S, 'preview', 0.2)
    release = threading.Event()
    hanging = Hanging(release)
    picture.set_renderer_factory(Factory(lambda _purpose: hanging))
    pixels = _pixels()
    try:
        start = time.perf_counter()
        assert picture.puppet_picture(pixels, _effects(), 0) is pixels
        assert time.perf_counter() - start < 0.6
        start = time.perf_counter()
        assert picture.puppet_picture(pixels, _effects(), 40) is pixels
        assert time.perf_counter() - start < 0.05
        assert len(hanging.requests) == 1
        assert picture.lane_state('preview') == 'resting'
    finally:
        release.set()


def test_export_lane_is_separate(picture, monkeypatch):
    monkeypatch.setitem(picture.TIMEOUT_S, 'preview', 0.2)
    release = threading.Event()
    made = {}

    def make(purpose):
        made[purpose] = Hanging(release) if purpose == 'preview' else Mirror()
        return made[purpose]
    factory = Factory(make)
    picture.set_renderer_factory(factory)
    pixels = _pixels()
    try:
        assert picture.puppet_picture(pixels, _effects(), 0) is pixels          # the preview lane is stuck
        out = picture.puppet_picture(pixels, _effects(), 0, purpose='export')
        assert np.array_equal(out, pixels[:, ::-1])
        assert sorted(factory.calls) == ['export', 'preview']
        assert made['preview'] is not made['export']
        assert made['export'].requests[0].purpose == 'export'
        assert made['export'].threads[0].startswith('puppet-export')
    finally:
        release.set()


def test_default_factory_starts_nothing(picture, monkeypatch, tmp_path):
    from twobyteasr import runtime_paths
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path))
    runtime_paths.reset_runtime_paths()
    monkeypatch.delitem(sys.modules, 'twobyteasr.puppet.engine_process', raising=False)
    monkeypatch.delitem(sys.modules, 'twobyteasr.puppet.engine_renderer', raising=False)
    started = []

    def no_process(*args, **kwargs):
        started.append(args)
        raise AssertionError('the default painter factory must not start a process')
    monkeypatch.setattr(subprocess, 'Popen', no_process)
    picture.set_renderer_factory(None)
    try:
        pixels = _pixels()
        assert picture.puppet_picture(pixels, _effects(), 0) is pixels
        assert picture.puppet_picture(pixels, _effects(), 0, purpose='export') is pixels
        assert picture.renderer_identity() == 'none' and picture.lane_state('export') == 'resting'
        assert started == []
        assert 'twobyteasr.puppet.engine_process' not in sys.modules
        assert 'twobyteasr.puppet.engine_renderer' not in sys.modules     # M1.2: imported only once installed
    finally:
        runtime_paths.reset_runtime_paths()


def test_hooks_without_puppet_return_the_same_object_and_import_nothing():
    code = '''
import json, sys
sys.path.insert(0, sys.argv[1])
from twobyteasr.test_isolation import install
install()
from PySide6.QtGui import QImage
from twobyteasr.playback import puppet_layer
image = QImage(8, 6, QImage.Format.Format_ARGB32)
image.fill(0)
result = ((8, 6, bytes(8 * 6 * 4)), {'source_opaque': True})
clips = [{'effects': {'crop': {'left': 0.1}}}, {'effects': {}}, {}]
print(json.dumps({
    'image': puppet_layer.layer_picture(image, {'crop': {'left': 0.1}}, 400) is image,
    'bytes': puppet_layer.frame_bytes(result, {}, 400.0) is result,
    'key': puppet_layer.frame_key({}, 0) is None,
    'graph': puppet_layer.graph_has_puppet({'video_tracks': [{'clips': clips}, {'clips': []}]}),
    'graph_with_puppet': puppet_layer.graph_has_puppet(
        {'video_tracks': [{'clips': clips + [{'effects': {'puppet': {'id': 'p'}}}]}]}),
    'puppet': sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet')),
}))
'''
    found = _subprocess_json(code)
    assert found == {'image': True, 'bytes': True, 'key': True, 'graph': False, 'graph_with_puppet': True,
                     'puppet': []}


def test_layer_picture_round_trip_keeps_format_and_size(picture):
    from twobyteasr.playback import puppet_layer
    raw = np.random.default_rng(3).integers(0, 256, (120, 161, 4), dtype=np.uint8)
    source = QImage(raw.data, 161, 120, 161 * 4, ARGB32).copy()
    picture.set_renderer_factory(Factory(lambda _purpose: Mirror()))
    for fmt in (QImage.Format.Format_ARGB32_Premultiplied, QImage.Format.Format_RGB888):
        image = source.convertToFormat(fmt)
        before = image.copy()
        out = puppet_layer.layer_picture(image, _effects(), 400)
        assert out is not image and out.format() == fmt and out.size() == image.size()
        assert np.array_equal(_array(out.convertToFormat(ARGB32)), _array(image.convertToFormat(ARGB32))[:, ::-1])
        assert image == before
    assert QImage(161, 120, QImage.Format.Format_RGB888).bytesPerLine() > 161 * 3     # rows are padded
    picture.set_renderer_factory(Factory(_refuse))
    image = source.convertToFormat(QImage.Format.Format_RGB888)
    assert puppet_layer.layer_picture(image, _effects(), 400) is image


def test_layer_view_keeps_the_handed_picture_after_the_caller_gave_up(picture, monkeypatch):
    """A painter still busy after the caller stopped waiting reads the picture as it was handed over,
    even when the caller paints over its image or drops it meanwhile."""
    from twobyteasr.playback import puppet_layer
    monkeypatch.setitem(picture.TIMEOUT_S, 'preview', 0.2)
    release = threading.Event()
    late = Late(release)
    picture.set_renderer_factory(Factory(lambda _purpose: late))
    image = QImage(64, 48, ARGB32)
    image.fill(0xff336699)
    try:
        assert puppet_layer.layer_picture(image, _effects(), 0) is image   # gave up after 0.2 s
        image.fill(0xff000000)
        del image
        gc.collect()
        filler = [QImage(64, 48, ARGB32) for _ in range(8)]
        for other in filler:
            other.fill(0xffffffff)
    finally:
        release.set()
    assert late.done.wait(5)
    assert (late.seen[0] == np.array([0x99, 0x66, 0x33, 0xff], np.uint8)).all()


def test_layer_view_owns_the_pixels_of_an_image_over_outside_memory(picture, monkeypatch):
    """Layer pictures are QImages over a decoder's bytes (video_composition_worker.py). A painter still
    busy after the caller gave up reads the picture as handed over, though the caller has since
    overwritten those bytes and dropped them."""
    from twobyteasr.playback import puppet_layer
    monkeypatch.setitem(picture.TIMEOUT_S, 'preview', 0.2)
    release = threading.Event()
    late = Late(release)
    picture.set_renderer_factory(Factory(lambda _purpose: late))
    decoded = np.empty((48, 64, 4), np.uint8)
    decoded[...] = (1, 2, 3, 0xff)
    image = QImage(decoded.data, 64, 48, 64 * 4, ARGB32)
    assert image.pixel(0, 0) == 0xff030201
    decoded[...] = (0x99, 0x66, 0x33, 0xff)
    assert image.pixel(0, 0) == 0xff336699                               # the image reads the outside bytes
    try:
        assert puppet_layer.layer_picture(image, _effects(), 0) is image   # gave up after 0.2 s
        decoded[...] = 0
        del image, decoded
        gc.collect()
    finally:
        release.set()
    assert late.done.wait(5)
    assert (late.seen[0] == np.array([0x99, 0x66, 0x33, 0xff], np.uint8)).all()


def test_frame_bytes_mirrors_and_clears_opaque(picture):
    from twobyteasr.playback import puppet_layer
    mirror = Mirror()
    picture.set_renderer_factory(Factory(lambda _purpose: mirror))
    width, height = 7, 5
    raw = np.random.default_rng(5).integers(0, 256, (height, width, 4), dtype=np.uint8).tobytes()
    result = ((width, height, raw), {'source_opaque': True, 'pts_ms': 3})
    (out_width, out_height, data), receipt = puppet_layer.frame_bytes(result, _effects(), 400.0)
    assert (out_width, out_height) == (width, height) and memoryview(data).readonly
    assert len(data) == memoryview(data).nbytes == width * height * 4
    assert np.array_equal(np.frombuffer(data, np.uint8).reshape(height, width, 4),
                          np.frombuffer(raw, np.uint8).reshape(height, width, 4)[:, ::-1])
    assert receipt == {'source_opaque': False, 'pts_ms': 3} and result[1]['source_opaque'] is True
    assert mirror.requests[0].purpose == 'export'
    assert puppet_layer.frame_bytes(result, {'crop': {'left': 0.1}}, 400.0) is result
    picture.set_renderer_factory(Factory(_refuse))
    assert puppet_layer.frame_bytes(result, _effects(), 400.0) is result


class SizeOnly(Mirror):
    """Reads only the size of what it is handed: an opaque picture of its own each time, kept in ``made``."""

    def __init__(self):
        super().__init__()
        self.made = []

    def render(self, request):
        self.requests.append(request)
        height, width = request.pixels.shape[:2]
        self.made.append(np.full((height, width, 4), (10, 20, 30, 255), np.uint8))
        return self.made[-1]


def test_a_painter_that_reads_only_the_size_gets_no_copy_of_the_picture(picture, monkeypatch):
    """The engine painter draws at the picture's size and reads nothing else of it (``reads_pixels``): the hooks
    copy and convert nothing on the way in, copy or convert once on the way back, and hand the export the
    painter's own bytes, read-only."""
    from twobyteasr.playback import puppet_layer
    assert picture.reads_pixels() is False                     # the default factory's painter is the engine's
    painter = SizeOnly()
    factory = Factory(lambda _purpose: painter)
    picture.set_renderer_factory(factory)
    assert picture.reads_pixels() is True                      # another factory's painters read them ...
    factory.reads_pixels = False
    assert picture.reads_pixels() is False                     # ... unless it says they do not
    back = []

    class Counted(QImage):
        """What the hook makes of the painter's picture, counting its deep copies."""

        def copy(self, *args):
            back.append('copy')
            return Counted(super().copy(*args))

        def convertToFormat(self, *args):
            back.append('convert')
            return Counted(super().convertToFormat(*args))
    monkeypatch.setattr(puppet_layer, 'QImage', Counted)
    for fmt in (ARGB32, QImage.Format.Format_ARGB32_Premultiplied, QImage.Format.Format_RGB888):
        image = _counting_image(fmt)
        back.clear()
        out = puppet_layer.layer_picture(image, _effects(), 400)
        assert out is not image and out.format() == fmt and out.size() == image.size()
        assert image.copies == 0, fmt                          # nothing copied or converted on the way in
        assert len(back) == 1, (fmt, back)                     # one copy or one conversion on the way back
        assert out.pixel(3, 4) == 0xff1e140a
        handed = painter.requests[-1].pixels
        assert handed.shape == (24, 32, 4) and handed.dtype == np.uint8 and not handed.flags.writeable
    result = ((16, 12, bytes(16 * 12 * 4)), {'source_opaque': True, 'pts_ms': 3})
    (width, height, data), receipt = puppet_layer.frame_bytes(result, _effects(), 400.0)
    assert (width, height) == (16, 12) and receipt == {'source_opaque': False, 'pts_ms': 3}
    assert memoryview(data).readonly and len(data) == 16 * 12 * 4
    assert np.shares_memory(np.frombuffer(data, np.uint8), painter.made[-1]), 'the export got a copy'
    assert painter.requests[-1].pixels.shape == (12, 16, 4)


def test_frame_key_is_binding_frame_renderer_and_performance_only(picture, monkeypatch):
    """M1.2: the key never says how the lane is doing (a fallen-back picture is simply not kept, see
    ``puppet_layer.drawn``) and never asks a lane; what draws is ``renderer_identity()``."""
    from twobyteasr.playback import puppet_layer
    monkeypatch.setitem(picture.TIMEOUT_S, 'preview', 0.2)
    release = threading.Event()
    picture.set_renderer_factory(Factory(lambda _purpose: Hanging(release)))
    effects = _effects(fps=25)
    try:
        first = puppet_layer.frame_key(effects, 0)
        assert first == ('p', SHA, 25.0, 0, 'none', None)      # 'none': no core pack here; None: no performance data
        assert puppet_layer.frame_key(effects, 15) == first
        assert puppet_layer.frame_key(effects, 40) != first
        assert puppet_layer.frame_key({'puppet': {'id': 'p'}}, 0) == ('invalid',)
        assert puppet_layer.frame_key({'crop': {'left': 0.1}}, 0) is None
        assert _puppet_threads() == [], 'working a key out made a lane'
        pixels = _pixels()
        assert picture.puppet_picture(pixels, effects, 0) is pixels           # the lane times out
        assert picture.lane_state('preview') == 'resting'
        assert puppet_layer.frame_key(effects, 0) == first
    finally:
        release.set()
    monkeypatch.setattr(picture, 'renderer_identity', lambda: '0.2.0:0123456789abcdef')
    assert puppet_layer.frame_key(effects, 0) == ('p', SHA, 25.0, 0, '0.2.0:0123456789abcdef', None)


def test_a_painters_identity_takes_no_part_in_keys(picture):
    """``Renderer.identity`` is gone from the contract: a painter may have one or not, and keys stay the same."""
    from twobyteasr.playback import puppet_layer
    assert not hasattr(picture, 'identity')

    class Plain:
        def render(self, request):
            return np.ascontiguousarray(request.pixels[:, ::-1])

        def close(self):
            pass
    pixels = _pixels()
    keys = []
    for painter in (Mirror(), Hanging(threading.Event()), Plain()):
        picture.set_renderer_factory(Factory(lambda _purpose, painter=painter: painter))
        keys.append(puppet_layer.frame_key(_effects(), 400))
    assert keys == [('p', SHA, 30.0, 12, 'none', None)] * 3
    assert np.array_equal(picture.puppet_picture(pixels, _effects(), 400), pixels[:, ::-1])    # Plain draws


def _offered(folder: Path, version: str, engine: bytes) -> dict:
    """The lock entries of ``tests/optional_component_locks.core_offered``, at another version and engine file."""
    import copy
    import hashlib
    import zipfile
    from tests.optional_component_locks import CORE, NOTHING_OFFERED
    files = {'engine/index.ts': engine, 'LICENSES/GPL-3.0.txt': b'GNU GPL\n'}
    rows = [{'path': name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for name, data in files.items()]
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / f'{CORE}-{version}.zip'
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('manifest.json', json.dumps({'id': CORE, 'version': version, 'files': rows}))
        for name, data in files.items():
            bundle.writestr(name, data)
    data = archive.read_bytes()
    entries = copy.deepcopy(NOTHING_OFFERED)
    entries[CORE].update(version=version, entry_sha256=hashlib.sha256(engine).hexdigest(),
                         archive={'file': archive.name, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data),
                                  'sources': [str(archive)]})
    return entries


@pytest.fixture
def offer(picture, tmp_path, monkeypatch):
    """``offer(version)`` registers a local core pack archive of that version (nothing installed); returns
    the archive's SHA-256. The model folder is a fresh one under ``tmp_path``."""
    from tests.optional_component_locks import CORE, write_lock
    from twobyteasr import runtime_paths
    from twobyteasr.local_models import optional_components
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path / 'models'))
    runtime_paths.reset_runtime_paths()

    def offered(version: str) -> str:
        entries = _offered(tmp_path / f'pack-{version}', version, f'export const protocol = 1; // {version}\n'.encode())
        monkeypatch.setenv(optional_components.LOCK_OVERRIDE_ENV, str(write_lock(tmp_path / f'lock-{version}.json', entries)))
        return entries[CORE]['archive']['sha256']
    try:
        yield offered
    finally:
        runtime_paths.reset_runtime_paths()


def _soon(check, within=3.0) -> bool:
    deadline = time.monotonic() + within
    while not check():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


def test_renderer_identity_notices_an_install(picture, offer):
    from twobyteasr.local_models import optional_components
    sha = offer('0.1.0')
    assert picture.renderer_identity() == 'none'                       # offered, not installed
    optional_components.install('puppet-core-pack')
    assert _soon(lambda: picture.renderer_identity() == f'0.1.0:{sha[:16]}'), picture.renderer_identity()
    assert _puppet_threads() == []


def test_renderer_identity_notices_an_update(picture, offer):
    from twobyteasr.local_models import optional_components
    first = offer('0.1.0')
    optional_components.install('puppet-core-pack')
    assert _soon(lambda: picture.renderer_identity() == f'0.1.0:{first[:16]}'), picture.renderer_identity()
    second = offer('0.2.0')
    assert first != second
    assert _soon(lambda: picture.renderer_identity() == 'none'), picture.renderer_identity()     # outdated
    optional_components.install('puppet-core-pack')
    assert _soon(lambda: picture.renderer_identity() == f'0.2.0:{second[:16]}'), picture.renderer_identity()


def test_renderer_identity_notices_a_removal(picture, offer):
    from twobyteasr.local_models import optional_components
    sha = offer('0.1.0')
    optional_components.install('puppet-core-pack')
    assert _soon(lambda: picture.renderer_identity() == f'0.1.0:{sha[:16]}'), picture.renderer_identity()
    optional_components.remove('puppet-core-pack')
    assert _soon(lambda: picture.renderer_identity() == 'none'), picture.renderer_identity()


def test_renderer_identity_reads_the_install_record_again_only_when_it_may_have_changed(picture, offer, monkeypatch):
    """Looking again costs a few file stats; the lock, its override, the install record and the pack's files
    are read and parsed only when one of them changed (or every ``_IDENTITY_FULL_S``), and the answer is the
    one a full read gives. With the default ``IDENTITY_FRESH_S`` a removal shows within half a second."""
    from twobyteasr.local_models import optional_components
    first = offer('0.1.0')
    optional_components.install('puppet-core-pack')
    monkeypatch.setattr(picture, 'IDENTITY_FRESH_S', 0.0)                 # look again at every call
    reads, read = [], picture._read_identity

    def counted():
        reads.append(1)
        return read()
    monkeypatch.setattr(picture, '_read_identity', counted)
    assert picture.renderer_identity() == f'0.1.0:{first[:16]}'
    reads.clear()
    for _call in range(20):
        assert picture.renderer_identity() == f'0.1.0:{first[:16]}'
    assert reads == []                                                     # nothing changed: nothing read
    licence = optional_components.install_dir('puppet-core-pack') / 'LICENSES' / 'GPL-3.0.txt'
    licence.write_bytes(b'GNU GPL, and more\n')                           # a file of the pack changed
    assert picture.renderer_identity() == 'none' and len(reads) == 1       # 'partial'
    licence.write_bytes(b'GNU GPL\n')
    assert picture.renderer_identity() == f'0.1.0:{first[:16]}' and len(reads) == 2
    second = offer('0.2.0')                                                # another registration: outdated
    assert picture.renderer_identity() == 'none' and len(reads) == 3
    optional_components.install('puppet-core-pack')                        # a new install record
    assert picture.renderer_identity() == f'0.2.0:{second[:16]}' and len(reads) == 4
    assert picture.renderer_identity() == f'0.2.0:{second[:16]}' and len(reads) == 4
    monkeypatch.setattr(picture, '_IDENTITY_FULL_S', 0.0)
    assert picture.renderer_identity() == f'0.2.0:{second[:16]}' and len(reads) == 5
    monkeypatch.setattr(picture, '_IDENTITY_FULL_S', 60.0)
    monkeypatch.setattr(picture, 'IDENTITY_FRESH_S', 0.5)
    optional_components.remove('puppet-core-pack')
    removed = time.monotonic()
    assert _soon(lambda: picture.renderer_identity() == 'none', within=2.0)
    assert time.monotonic() - removed < 0.5 + 0.2


def test_renderer_identity_is_quick_and_asks_no_lane(picture, offer):
    """1000 calls on one thread after the first take at most 50 ms; with a painter that hangs installed, no
    lane is made, no factory called."""
    from twobyteasr.local_models import optional_components
    sha = offer('0.1.0')
    optional_components.install('puppet-core-pack')
    factory = Factory(lambda _purpose: Hanging(threading.Event()))
    picture.set_renderer_factory(factory)
    assert _soon(lambda: picture.renderer_identity() == f'0.1.0:{sha[:16]}'), picture.renderer_identity()
    began = time.perf_counter()
    for _call in range(1000):
        picture.renderer_identity()
    took = time.perf_counter() - began
    assert took <= 0.05, took
    assert factory.calls == [] and _puppet_threads() == []
    assert picture.lane_state('preview') == picture.lane_state('export') == 'idle'


@pytest.fixture
def releases(picture, monkeypatch):
    """The threads ``close_all`` was called on, which then closes the lanes as before; the list may be cleared."""
    seen, original = [], picture.close_all

    def recording():
        seen.append(threading.current_thread().name)
        original()
    monkeypatch.setattr(picture, 'close_all', recording)
    return seen


def test_the_first_engine_painter_holds_the_core_pack_until_reset(picture, offer, releases):
    """M1.2 task 5b: once the default factory has handed out an engine painter, installing or removing the
    core pack first closes the lanes (ending their engines), on the thread doing it, once per call;
    ``reset()`` takes that back. Before the first engine painter nothing is held."""
    from twobyteasr.local_models import optional_components
    offer('0.1.0')
    optional_components.install('puppet-core-pack')
    assert releases == []
    assert _soon(lambda: picture.renderer_identity() != 'none'), picture.renderer_identity()
    for purpose in ('preview', 'export', 'preview'):
        picture._default_factory(purpose).close()          # made without starting anything
    assert _puppet_threads() == []
    optional_components.install('puppet-core-pack')        # the same pack again: replaced in place
    assert releases == [threading.current_thread().name]
    worker = threading.Thread(target=optional_components.remove, args=('puppet-core-pack',), name='remover')
    worker.start()
    worker.join(30)
    assert releases == [threading.current_thread().name, 'remover']
    picture.reset()
    releases.clear()
    optional_components.install('puppet-core-pack')
    optional_components.remove('puppet-core-pack')
    assert releases == []


def test_drawing_with_a_test_painter_holds_nothing(picture, offer, releases):
    from twobyteasr.local_models import optional_components
    offer('0.1.0')
    optional_components.install('puppet-core-pack')
    mirror = Mirror()
    picture.set_renderer_factory(Factory(lambda _purpose: mirror))
    pixels = _pixels()
    for purpose in ('preview', 'export'):
        assert np.array_equal(picture.puppet_picture(pixels, _effects(), 0, purpose=purpose), pixels[:, ::-1])
    optional_components.remove('puppet-core-pack')
    assert releases == [] and mirror.closed == 0
    assert picture.lane_state('preview') == picture.lane_state('export') == 'ready'


def _factory_answer(picture, purpose: str) -> str:
    """What the default factory does now: 'painter' (made one, closed again) or the reason it refused."""
    try:
        picture._default_factory(purpose).close()
    except picture.Unavailable as exc:
        return exc.reason
    return 'painter'


def test_while_the_core_pack_is_installed_or_removed_the_default_factory_refuses(picture, offer):
    """Task 5b review round 1: between letting go and the end of an install or removal, a lane made by the
    next frame must not start an engine in the folder being replaced or deleted. The default factory says
    ``Unavailable('core_pack_busy')`` meanwhile (seen here by a holder asked after the picture module's),
    and answers as usual once the operation is over."""
    from twobyteasr.local_models import optional_components
    offer('0.1.0')
    optional_components.install('puppet-core-pack')
    assert _soon(lambda: picture.renderer_identity() != 'none'), picture.renderer_identity()
    assert _factory_answer(picture, 'preview') == 'painter'           # the picture module holds the pack now
    during = []
    unregister = optional_components.on_release(
        'puppet-core-pack', lambda: during.append([_factory_answer(picture, purpose) for purpose in picture.PURPOSES]))
    try:
        optional_components.install('puppet-core-pack')
        assert _factory_answer(picture, 'export') == 'painter'
        optional_components.remove('puppet-core-pack')
    finally:
        unregister()
    assert during == [['core_pack_busy', 'core_pack_busy']] * 2
    assert _soon(lambda: _factory_answer(picture, 'preview') == 'not_installed')


def test_the_busy_core_pack_imports_and_starts_nothing_and_never_stays_busy(picture, offer, monkeypatch):
    from twobyteasr.local_models import optional_components
    offer('0.1.0')
    optional_components.install('puppet-core-pack')
    assert _soon(lambda: picture.renderer_identity() != 'none'), picture.renderer_identity()
    blocked = ('twobyteasr.puppet.engine_renderer', 'twobyteasr.puppet.engine_process')
    saved = {name: sys.modules.get(name) for name in blocked}
    for name in blocked:
        monkeypatch.setitem(sys.modules, name, None)                    # importing either raises ImportError
    started = []

    def no_process(*args, **kwargs):
        started.append(args)
        raise AssertionError('the default painter factory must not start a process')
    monkeypatch.setattr(subprocess, 'Popen', no_process)
    picture.set_renderer_factory(None)
    free = picture._release_core_pack()                                # what optional_components calls first
    assert callable(free)
    assert _factory_answer(picture, 'preview') == 'core_pack_busy'
    pixels = _pixels()
    assert picture.puppet_picture(pixels, _effects(), 0) is pixels
    assert picture.lane_state('preview') == 'resting'
    for name, module in saved.items():                                  # importable again
        if module is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = module
    free()                                                             # what it calls when it is done
    assert _factory_answer(picture, 'preview') == 'painter'
    picture._release_core_pack()
    assert _factory_answer(picture, 'export') == 'core_pack_busy'
    picture.reset()                                                     # clears it too
    assert _factory_answer(picture, 'export') == 'painter'
    assert started == []


def test_once_the_core_pack_is_free_the_next_frame_draws_at_once_from_what_is_installed_now(picture, offer,
                                                                                          monkeypatch):
    """Final review C9: a frame asked while the core pack was busy made a lane that then rested RETRY_AFTER_S
    (20 s) after ``core_pack_busy``, and ``renderer_identity()`` could give the answer of before the install
    for up to IDENTITY_FRESH_S. Freeing the pack ends both in one step: the lanes made meanwhile are closed
    and forgotten and the install record is read again, so the next frame makes a new lane and draws."""
    from twobyteasr.local_models import optional_components
    from twobyteasr.puppet import engine_renderer
    offer('0.1.0')
    optional_components.install('puppet-core-pack')
    assert _soon(lambda: picture.renderer_identity() != 'none'), picture.renderer_identity()
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 60.0)
    monkeypatch.setattr(picture, 'IDENTITY_FRESH_S', 60.0)
    record = ['0.1.0:old']
    monkeypatch.setattr(picture, '_read_identity', lambda: record[0])

    class Painter:
        def __init__(self, purpose):
            self.purpose = purpose

        def render(self, request):
            return np.ascontiguousarray(request.pixels[:, ::-1])

        def close(self):
            pass
    monkeypatch.setattr(engine_renderer, 'EngineRenderer', Painter)
    picture.set_renderer_factory(None)
    picture.reset()
    assert picture.renderer_identity() == '0.1.0:old'
    pixels = _pixels()
    free = picture._release_core_pack()
    for purpose in picture.PURPOSES:
        assert picture.puppet_picture(pixels, _effects(), 0, purpose=purpose) is pixels
        assert picture.lane_state(purpose) == 'resting'
    record[0] = '0.2.0:new'                                             # what the install left
    free()
    assert picture.renderer_identity() == '0.2.0:new'
    began = time.monotonic()
    for purpose in picture.PURPOSES:
        assert picture.lane_state(purpose) == 'idle'                   # the lanes made meanwhile are gone
        assert _soon(lambda: picture.puppet_picture(pixels, _effects(), 0, purpose=purpose) is not pixels)
    assert time.monotonic() - began < 3
    assert _soon(lambda: sorted(_puppet_threads()) == ['puppet-export', 'puppet-preview']), _puppet_threads()


def test_importing_and_drawing_with_a_test_painter_loads_no_component_registry():
    code = '''
import json, sys
sys.path.insert(0, sys.argv[1])
from twobyteasr.test_isolation import install
install()
import numpy as np
from twobyteasr.puppet import picture

class Mirror:
    def render(self, request):
        return np.ascontiguousarray(request.pixels[:, ::-1])
    def close(self):
        pass

picture.set_renderer_factory(lambda purpose: Mirror())
pixels = np.arange(2 * 3 * 4, dtype=np.uint8).reshape(2, 3, 4)
drawn = [picture.puppet_picture(pixels, {'puppet': {'id': 'p', 'doc': 'ab' * 32}}, 0, purpose=purpose) is not pixels
         for purpose in picture.PURPOSES]
picture.reset()
print(json.dumps({'drawn': drawn, 'loaded': sorted(name for name in sys.modules
                                                   if name.startswith('twobyteasr.local_models'))}))
'''
    assert _subprocess_json(code) == {'drawn': [True, True], 'loaded': []}


def _keyed(puppet: dict):
    from twobyteasr.playback import puppet_layer
    return puppet_layer.frame_key({'puppet': puppet}, 0)


def test_frame_key_follows_the_performance_data(picture, monkeypatch):
    """Pins, physics, keys: every other key of the record is part of the picture (M1.1 final review)."""
    picture.set_renderer_factory(Factory(lambda _purpose: Mirror()))
    plain = {'id': 'p', 'doc': SHA, 'fps': 25.0}
    pinned = dict(plain, pins=[{'joint': 'arm', 'at': [1.0, 2.0]}], physics={'gravity': 9.8, 'wind': {'x': 0}})
    assert _keyed(plain) == ('p', SHA, 25.0, 0, 'none', None)
    assert _keyed(pinned) != _keyed(plain) and _keyed(pinned)[:5] == _keyed(plain)[:5]
    assert isinstance(_keyed(pinned)[5], str)
    assert _keyed(dict(plain, pins=[])) != _keyed(plain)                  # an extra key, even empty
    nudged = dict(pinned, pins=[{'joint': 'arm', 'at': [1.0, 2.5]}])
    assert _keyed(nudged) != _keyed(pinned)                               # a nested value
    assert _keyed(dict(pinned, physics={'gravity': 9.8, 'wind': {'x': 1}})) != _keyed(pinned)
    assert _keyed(dict(plain, keys={'a': 1})) != _keyed(dict(plain, physics={'a': 1}))
    reordered = {'physics': {'wind': {'x': 0}, 'gravity': 9.8}, 'fps': 25.0, 'doc': SHA,
                 'pins': [{'at': [1.0, 2.0], 'joint': 'arm'}], 'id': 'p'}
    assert _keyed(reordered) == _keyed(pinned)                            # key order does not count
    assert _keyed(dict(pinned, fps=24.0))[5] == _keyed(pinned)[5]          # id, doc and fps have their own places

    def no_hashing(*_args, **_kwargs):
        raise AssertionError('a record without performance data was hashed')
    monkeypatch.setattr(clip_binding, 'hashlib', type('NoHashing', (), {'sha256': staticmethod(no_hashing)}))
    assert _keyed(plain) == ('p', SHA, 25.0, 0, 'none', None)


def _digest_of(record: dict) -> str:
    """performance_digest worked out from scratch: SHA-256 of the sorted, compact JSON of the performance data."""
    import hashlib
    rest = {key: item for key, item in record.items() if key not in ('id', 'doc', 'fps')}
    return hashlib.sha256(json.dumps(rest, sort_keys=True, separators=(',', ':'), default=str).encode('ascii')).hexdigest()


class Refused:
    """Stands in for ``json`` or ``hashlib`` in ``clip_binding``: a digest worked out again fails the test."""

    def __getattr__(self, name):
        raise AssertionError(f'worked out again ({name})')


def _baked_keys(channels=20, points=900) -> dict:
    """``channels`` channels of ``points`` keyframes each, as ``physics.bake`` writes them (20 x 900: 18,000)."""
    return {f'pin:n{k // 2}.{"xy"[k % 2]}': [[i * 1000 / 30, 100.0 + i % 7, 'linear'] for i in range(points)]
            for k in range(channels)}


def test_performance_digest_is_worked_out_once_per_record(monkeypatch):
    """Final review Important 2: the digest of a record is worked out once and found again by the record's
    containers (text and numbers by value): a new shallow copy (``clip_binding.binding``) costs no JSON dump
    and no hash. Writers replace a record, never change it in place: one changed in place keeps its digest
    until it is replaced; a replacement with other content gets that content's digest, and an equal copy the
    very digest of its original (SHA-256 of the sorted, compact JSON, as ever). Numbers that are equal in
    Python but not in JSON (1, 1.0, True; 0.0 and -0.0) are told apart."""
    keys = _baked_keys()
    record = {'id': 'p', 'doc': SHA, 'fps': 30.0, 'keys': keys, 'pins': [{'joint': 'arm', 'at': [1.0, 2.0]}]}
    first = clip_binding.performance_digest(record)
    assert first == _digest_of(record)
    plain_json, plain_hashlib = clip_binding.json, clip_binding.hashlib
    monkeypatch.setattr(clip_binding, 'json', Refused())
    monkeypatch.setattr(clip_binding, 'hashlib', Refused())
    assert clip_binding.performance_digest(record) == first
    copied = clip_binding.binding({'puppet': record})                     # a new dict, the same containers
    assert copied is not record and clip_binding.performance_digest(copied) == first
    assert clip_binding.performance_digest(dict(record, fps=24.0, id='q')) == first     # not performance data
    keys['pin:n3.x'][5][1] = 7.25                                         # changed in place: against the contract
    record['pins'].append({'joint': 'leg'})
    assert clip_binding.performance_digest(record) == first               # seen once the record is replaced
    monkeypatch.setattr(clip_binding, 'json', plain_json)
    monkeypatch.setattr(clip_binding, 'hashlib', plain_hashlib)
    replaced = dict(record, keys=dict(keys, **{'pin:n3.x': [list(point) for point in keys['pin:n3.x']]}))
    assert clip_binding.performance_digest(replaced) == _digest_of(replaced) != first
    equal = json.loads(json.dumps(replaced))                              # an equal copy, every container new
    assert clip_binding.performance_digest(equal) == clip_binding.performance_digest(replaced)
    seen = set()
    for value in (1, 1.0, True, 0.0, -0.0, '1', None, [1], (1,)):
        digest = clip_binding.performance_digest({'id': 'p', 'doc': SHA, 'speed': value})
        assert digest == _digest_of({'speed': value}), value
        seen.add(digest)
    assert len(seen) == 8                                                 # [1] and (1,) are the same JSON
    odd = {'id': 'p', 'doc': SHA, 'speed': Fraction(1, 3), 'tag': threading.Lock()}   # JSON through str()
    assert clip_binding.performance_digest(odd) == _digest_of(odd)
    odd = dict(odd, speed=Fraction(1, 4))
    assert clip_binding.performance_digest(odd) == _digest_of(odd)


def test_frame_key_reads_none_of_a_records_keys_after_the_first_call(monkeypatch):
    """Final review Important 2 (S0.5): ``frame_key`` on a record of 18,000 keyframes works the digest out
    once; every later call, for any frame and through a new shallow copy of the effects, reads none of the
    keys and hashes nothing: it does no work in proportion to the clip's keys."""
    from twobyteasr.playback import puppet_layer

    class Counted(list):
        reads = 0

        def __getitem__(self, index):
            Counted.reads += 1
            return super().__getitem__(index)

        def __iter__(self):
            Counted.reads += 1
            return super().__iter__()

        def __len__(self):
            Counted.reads += 1
            return super().__len__()

    class CountedKeys(dict):
        reads = 0

        def items(self):
            CountedKeys.reads += 1
            return super().items()

        def __iter__(self):
            CountedKeys.reads += 1
            return super().__iter__()

    keys = CountedKeys({name: Counted(points) for name, points in _baked_keys().items()})
    assert sum(len(points) for points in dict.values(keys)) == 18_000
    effects = {'puppet': {'id': 'p', 'doc': SHA, 'fps': 30.0, 'keys': keys}}
    first = puppet_layer.frame_key(effects, 0)
    assert first[5] == _digest_of({'keys': {name: list(points) for name, points in dict.items(keys)}})
    Counted.reads = CountedKeys.reads = 0
    monkeypatch.setattr(clip_binding, 'json', Refused())
    monkeypatch.setattr(clip_binding, 'hashlib', Refused())
    for frame in range(1, 50):
        key = puppet_layer.frame_key({'puppet': dict(effects['puppet'])}, frame * 1000 / 30)
        assert key[3] == frame and key[5] == first[5]
    assert Counted.reads == CountedKeys.reads == 0


def test_the_digest_memo_is_bounded_and_lets_its_records_go():
    """The memo keeps the containers of the last ``_DIGESTS_KEPT`` records it was asked about (so no other
    object can take their id while it names them) and lets them go once pushed out."""
    import weakref

    class Keys(dict):
        pass
    keys = Keys({'root.x': [[0, 1, 'linear']]})
    gone = weakref.ref(keys)
    clip_binding.performance_digest({'id': 'p', 'doc': SHA, 'keys': keys})
    del keys
    gc.collect()
    assert gone() is not None, 'the memo does not hold the containers it names'
    for n in range(clip_binding._DIGESTS_KEPT):
        clip_binding.performance_digest({'id': 'p', 'doc': SHA, 'keys': {'root.x': [[0, n, 'linear']]}})
    gc.collect()
    assert gone() is None, 'a record pushed out of the memo is still held'
    assert len(clip_binding._digests) == clip_binding._DIGESTS_KEPT


def test_performance_digest_is_the_same_in_another_process(picture):
    """No hash(): another process (another hash seed) gives the same key for the same record."""
    picture.set_renderer_factory(Factory(lambda _purpose: Mirror()))
    record = {'id': 'p', 'doc': SHA, 'pins': [{'joint': '左臂', 'at': [1.0, 2.0]}], 'physics': {'b': 1, 'a': None}}
    code = '''
import json, sys
sys.path.insert(0, sys.argv[1])
from twobyteasr.test_isolation import install
install()
from twobyteasr.puppet import clip_binding
print(json.dumps(clip_binding.performance_digest(json.loads(sys.argv[2]))))
'''
    done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(ROOT), json.dumps(record)], cwd=ROOT,
                          env=dict(os.environ, PYTHONHASHSEED='12345'), capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=60, creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stderr[-4000:]
    assert _keyed(record)[5] == json.loads(done.stdout.strip().splitlines()[-1])


class CountingImage(QImage):
    """A layer picture that counts the deep copies taken of it (``copy`` and ``convertToFormat``)."""

    def __init__(self, *args):
        super().__init__(*args)
        self.copies = 0

    def copy(self, *args):
        self.copies += 1
        return super().copy(*args)

    def convertToFormat(self, *args):
        self.copies += 1
        return super().convertToFormat(*args)


def _counting_image(fmt=ARGB32) -> CountingImage:
    image = CountingImage(32, 24, fmt)
    image.fill(0xff336699)
    return image


def _puppet_threads() -> list[str]:
    return [thread.name for thread in threading.enumerate() if thread.name.startswith('puppet-')]


def test_would_ask_is_a_quick_look_that_starts_nothing(picture, monkeypatch):
    monkeypatch.setitem(picture.TIMEOUT_S, 'preview', 0.2)
    factory = Factory(_refuse)
    picture.set_renderer_factory(factory)
    for effects in (None, {}, {'puppet': None}, {'puppet': {}}, {'puppet': {'id': 'p'}}):
        assert picture.would_ask(effects) is False
    assert picture.would_ask(_effects()) is True                # no lane yet: the painter would be asked
    assert factory.calls == [] and _puppet_threads() == []
    pixels = _pixels()
    assert picture.puppet_picture(pixels, _effects(), 0) is pixels          # refused: the lane cools down
    assert picture.would_ask(_effects()) is False
    assert picture.would_ask(_effects(), 'export') is True                 # the export lane is its own
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.05)
    time.sleep(0.1)
    assert picture.would_ask(_effects()) is True
    release = threading.Event()
    hanging = Hanging(release)
    picture.set_renderer_factory(Factory(lambda _purpose: hanging))
    try:
        assert picture.puppet_picture(pixels, _effects(), 0) is pixels      # times out; the call is late
        time.sleep(0.1)                                                     # cooled down, still late
        start = time.perf_counter()
        assert picture.would_ask(_effects()) is False
        assert time.perf_counter() - start < 0.05
    finally:
        release.set()
    deadline = time.monotonic() + 5
    while not picture.would_ask(_effects()) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert picture.would_ask(_effects()) is True                # the late call is back


def test_layer_picture_copies_nothing_when_nothing_will_be_drawn(picture, monkeypatch, tmp_path):
    """The layer's pixels are deep-copied only when the painter will be asked: never for a bad binding,
    nor while the lane cools down after a refusal or a failure (M1.1 final review, 2026-12-10)."""
    from twobyteasr import runtime_paths
    from twobyteasr.playback import puppet_layer
    mirror = Mirror()
    picture.set_renderer_factory(Factory(lambda _purpose: mirror))
    for fmt in (ARGB32, QImage.Format.Format_RGB888):
        image = _counting_image(fmt)
        for effects in ({'puppet': None}, {'puppet': {}}, {'puppet': {'id': 'p'}}, {'puppet': {'doc': SHA}}):
            assert puppet_layer.layer_picture(image, effects, 400) is image
        assert image.copies == 0, fmt
    assert mirror.requests == [] and _puppet_threads() == []
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path))
    runtime_paths.reset_runtime_paths()
    try:
        for factory in (Factory(_refuse), Factory(lambda _purpose: Raising()), None):    # None: the default
            picture.set_renderer_factory(factory)
            for fmt in (ARGB32, QImage.Format.Format_RGB888):
                image = _counting_image(fmt)
                assert puppet_layer.layer_picture(image, _effects(), 0) is image    # asked once, and learnt
                image.copies = 0
                for ms in (40, 80, 120):
                    assert puppet_layer.layer_picture(image, _effects(), ms) is image
                assert image.copies == 0, (factory, fmt)
    finally:
        runtime_paths.reset_runtime_paths()
    picture.set_renderer_factory(Factory(lambda _purpose: Mirror()))
    image = _counting_image()
    out = puppet_layer.layer_picture(image, _effects(), 0)
    assert out is not image and image.copies == 1                # asked: the painter gets pixels it owns


HOOKS_LOGGER = 'twobyteasr.playback.puppet_layer'
HOOKS = ('frame_bytes', 'frame_key', 'layer_picture')


def _hook_answers(effects, ms) -> list[tuple]:
    """(answer, fall-back) of each hook on a small picture."""
    from twobyteasr.playback import puppet_layer
    image = QImage(16, 12, ARGB32)
    image.fill(0xff336699)
    result = ((16, 12, bytes(16 * 12 * 4)), {'source_opaque': True})
    return [(puppet_layer.layer_picture(image, effects, ms), image),
            (puppet_layer.frame_bytes(result, effects, ms), result),
            (puppet_layer.frame_key(effects, ms), puppet_layer.FAILED)]


def _hook_warnings(caplog) -> list[str]:
    records = [record for record in caplog.records if record.name == HOOKS_LOGGER and record.levelno == logging.WARNING]
    return sorted(next(hook for hook in HOOKS if hook in record.getMessage()) for record in records)


def test_hooks_fall_back_and_warn_once_when_they_fail(picture, monkeypatch, caplog, hooks_may_warn):
    """An exception inside a hook would end the playback thread's loop or fail an export (M1.1 final review)."""
    from twobyteasr.playback import puppet_layer
    caplog.set_level(logging.INFO, logger=HOOKS_LOGGER)
    monkeypatch.setattr(puppet_layer, '_warned', set())
    mirror = Mirror()
    picture.set_renderer_factory(Factory(lambda _purpose: mirror))

    def broken(source_ms, fps):
        raise RuntimeError('frame index broke')
    monkeypatch.setattr(picture, 'frame_index', broken)
    for _round in range(3):
        for answer, fallback in _hook_answers(_effects(), 400):
            assert answer is fallback
    assert puppet_layer.FAILED is not None and puppet_layer.FAILED != ('invalid',) and len(puppet_layer.FAILED) != 6
    assert isinstance(hash(puppet_layer.FAILED), int)                    # usable in a cache key
    assert _hook_warnings(caplog) == list(HOOKS)                 # one per hook, however often it failed
    assert mirror.requests == []


@pytest.mark.parametrize('ms, extra', [(float('inf'), {}), (400, {'fps': 10 ** 400})], ids=['infinite-time', 'huge-fps'])
def test_hooks_fall_back_on_impossible_numbers(picture, monkeypatch, caplog, ms, extra, hooks_may_warn):
    from twobyteasr.playback import puppet_layer
    caplog.set_level(logging.INFO, logger=HOOKS_LOGGER)
    monkeypatch.setattr(puppet_layer, '_warned', set())
    picture.set_renderer_factory(Factory(lambda _purpose: Mirror()))
    effects = {'puppet': {'id': 'p', 'doc': SHA, **extra}}
    for _round in range(2):
        for answer, fallback in _hook_answers(effects, ms):
            assert answer is fallback
    assert _hook_warnings(caplog) == list(HOOKS)


@pytest.mark.parametrize('fps', ['25', float('inf')], ids=['text', 'infinite'])
def test_odd_frame_rates_draw_at_the_default_rate(picture, caplog, fps):
    """A frame rate that is not a finite number from 1 to 240 is no failure: the default rate stands in."""
    from twobyteasr.playback import puppet_layer
    caplog.set_level(logging.INFO, logger=HOOKS_LOGGER)
    mirror = Mirror()
    picture.set_renderer_factory(Factory(lambda _purpose: mirror))
    effects = _effects(fps=fps)
    (image, given), (result, handed), (key, _) = _hook_answers(effects, 400)
    assert image is not given and result is not handed                   # both drawn
    assert [(request.fps, request.frame) for request in mirror.requests] == [(clip_binding.DEFAULT_FPS, 12)] * 2
    assert key == ('p', SHA, clip_binding.DEFAULT_FPS, 12, 'none', None)
    assert _hook_warnings(caplog) == []


@pytest.mark.parametrize('error', [KeyboardInterrupt, SystemExit])
def test_hooks_let_interrupts_through(picture, monkeypatch, error):
    from twobyteasr.playback import puppet_layer
    picture.set_renderer_factory(Factory(lambda _purpose: Mirror()))

    def interrupted(source_ms, fps):
        raise error()
    monkeypatch.setattr(picture, 'frame_index', interrupted)
    image = QImage(16, 12, ARGB32)
    image.fill(0)
    result = ((16, 12, bytes(16 * 12 * 4)), {'source_opaque': True})
    for call in (lambda: puppet_layer.layer_picture(image, _effects(), 400),
                 lambda: puppet_layer.frame_bytes(result, _effects(), 400.0),
                 lambda: puppet_layer.frame_key(_effects(), 400)):
        with pytest.raises(error):
            call()


def _median_cost(call, *args) -> float:
    costs = []
    for _group in range(10):
        start = time.perf_counter()
        for _call in range(10_000):
            call(*args)
        costs.append((time.perf_counter() - start) / 10_000)
    return median(costs)


def test_hook_cost_without_puppet():
    from twobyteasr.playback import puppet_layer
    image = QImage(64, 36, ARGB32)
    image.fill(0)
    effects = {'crop': {'left': 0.1}}
    result = ((64, 36, bytes(64 * 36 * 4)), {'source_opaque': True})
    assert puppet_layer.layer_picture(image, effects, 400) is image
    assert puppet_layer.frame_bytes(result, effects, 400.0) is result
    assert puppet_layer.frame_key(effects, 400) is None
    costs = {'layer_picture': _median_cost(puppet_layer.layer_picture, image, effects, 400),
             'frame_bytes': _median_cost(puppet_layer.frame_bytes, result, effects, 400.0),
             'frame_key': _median_cost(puppet_layer.frame_key, effects, 400)}
    assert all(cost <= 2e-6 for cost in costs.values()), costs


def test_picture_module_is_qt_free():
    code = ('import json, sys; sys.path.insert(0, sys.argv[1]); '
            'from twobyteasr.test_isolation import install; install(); '
            'import twobyteasr.puppet.picture; '
            'print(json.dumps(sorted(sys.modules)))')
    loaded = _subprocess_json(code)
    assert 'twobyteasr.puppet.picture' in loaded
    assert [name for name in loaded if name.split('.')[0] == 'PySide6'] == []
    assert 'twobyteasr.local_models.optional_components' not in loaded
    assert 'twobyteasr.puppet.engine_process' not in loaded
