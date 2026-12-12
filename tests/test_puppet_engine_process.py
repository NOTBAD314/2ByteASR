"""The puppet engine process (puppet/engine_process.py): start, hello, calls, frames, refusals, cleanup.

The real engine is built by scripts/build_puppet_pack.py into tmp_path and installed through a lock
override, so nothing needs the network. Small TypeScript stand-ins, run by the same Node, play an
engine that never answers, answers another protocol, crashes, keeps running after its input ends,
stops reading its input, or sends frames whole, in many small writes, cut short or stalled; each one
also ends by itself within 30 s, so a test run killed half-way leaves nothing for long. Every test
fails if a node process it started is still running at the end, and the tests of frames and
failures also check that the engine's reader and writer threads have ended. Without the app's own
Node (tools/node) the tests that start an engine are skipped, saying so.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import struct
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from pathlib import Path

import pytest

from twobyteasr import runtime_paths
from twobyteasr.local_models import optional_components as oc
from twobyteasr.puppet import engine_process as ep
from twobyteasr.puppet.document import digest, new_document, validate

ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = ROOT / 'scripts' / 'build_puppet_pack.py'
CORE = 'puppet-core-pack'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

# Answers hello and nothing else; keeps running after its input ends (the timer holds it).
HELLO_ONLY = """import { createInterface } from 'node:readline';
setTimeout(() => process.exit(0), 30_000);
createInterface({ input: process.stdin }).on('line', (line: string) => {
  const request = JSON.parse(line);
  if (request.op === 'hello') {
    process.stdout.write(JSON.stringify({ id: request.id, ok: true, result: { engine: 'fake', protocol: 3, formats: [1] } }) + '\\n');
  }
});
"""
SILENT = "setTimeout(() => {}, 30_000);\n"
OTHER_PROTOCOL = HELLO_ONLY.replace('protocol: 3', 'protocol: 2')
CRASH = "process.stderr.write('engine fell over\\n');\nprocess.exit(3);\n"
# Answers hello, then stops reading its input and keeps running.
DEAF = """import { createInterface } from 'node:readline';
setTimeout(() => process.exit(0), 30_000);
const lines = createInterface({ input: process.stdin });
lines.once('line', (line: string) => {
  const request = JSON.parse(line);
  process.stdout.write(JSON.stringify({ id: request.id, ok: true, result: { engine: 'fake', protocol: 3, formats: [1] } }) + '\\n');
  lines.close();
  process.stdin.pause();
});
"""
# Answers hello, and 'render' with a patterned frame of width * height * 4 bytes sent as request.mode
# says: whole, in many small writes, cut short by exiting, or stalled half-way; or with a reply whose
# bytes is missing or not sane, or an error. 'peek' answers with bytes and a frame, as no plain call may.
FRAMES = """import { createInterface } from 'node:readline';
setTimeout(() => process.exit(0), 30_000);
function pattern(count: number): Buffer {
  const frame = Buffer.alloc(count);
  for (let i = 0; i < count; i++) frame[i] = (i * 7 + (i >> 11)) & 255;
  return frame;
}
const pause = () => new Promise((resolve) => setImmediate(resolve));
createInterface({ input: process.stdin }).on('line', async (line: string) => {
  const request = JSON.parse(line);
  const reply = (result: unknown) => process.stdout.write(JSON.stringify({ id: request.id, ok: true, result }) + '\\n');
  if (request.op === 'hello') reply({ engine: 'fake', protocol: 3, formats: [1] });
  if (request.op === 'peek') {
    reply({ bytes: 4 });
    process.stdout.write(Buffer.from([1, 2, 3, 4]));
  }
  if (request.op !== 'render') return;
  const count = request.width * request.height * 4;
  const frame = pattern(count);
  const header = { width: request.width, height: request.height, format: 'bgra8', bytes: count };
  switch (request.mode) {
    case 'whole': reply(header); process.stdout.write(frame); break;
    case 'split':
      reply(header);
      for (let at = 0; at < count; at += 331) {
        await pause();
        process.stdout.write(frame.subarray(at, at + 331));
      }
      break;
    case 'cut': reply(header); process.stdout.write(frame.subarray(0, count >> 1), () => process.exit(5)); break;
    case 'stall': reply(header); process.stdout.write(frame.subarray(0, count >> 1)); break;
    case 'no-bytes': reply({ width: request.width, height: request.height }); break;
    case 'negative': reply({ ...header, bytes: -1 }); break;
    case 'text': reply({ ...header, bytes: String(count) }); break;
    case 'boolean': reply({ ...header, bytes: true }); break;
    case 'huge': reply({ ...header, bytes: 256 * 1024 * 1024 + 1 }); break;
    case 'refuse':
      process.stdout.write(JSON.stringify({ id: request.id, ok: false, error: { code: 'bad_pose', message: 'no such pin' } }) + '\\n');
      break;
  }
});
"""


def _pattern(count: int) -> bytes:
    """Byte i is (7 i + i // 2048) mod 256, as FRAMES sends; built a 2048-byte block at a time."""
    block = bytes((i * 7) & 255 for i in range(2048))   # 2048 * 7 is a multiple of 256
    shifted = (block.translate(bytes((value + k) & 255 for value in range(256))) for k in range(-(-count // 2048)))
    return b''.join(shifted)[:count]


def _engine_threads() -> list[str]:
    return sorted(thread.name for thread in threading.enumerate()
                  if thread.name.startswith('puppet-engine-') and thread.is_alive())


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


def _puppet(tmp_path) -> tuple[dict, list[dict]]:
    """A one-part document with a generated mesh and three pins, valid for document.py, and its texture."""
    png = _png(64, 64, _marked_pixel)
    sha = _sha(png)
    path = tmp_path / f'{sha}.png'
    path.write_bytes(png)
    document = new_document(puppet_id='p-frames', name='立绘', width=64, height=64, texture_sha=sha)
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                           'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 6, 'simplify': 1}}]
    document['pins'] = [{'id': 'drag', 'mesh': 'm0', 'position': [32, 32], 'kind': 'position'},
                        {'id': 'left', 'mesh': 'm0', 'position': [10, 54], 'kind': 'fixed'},
                        {'id': 'right', 'mesh': 'm0', 'position': [54, 54], 'kind': 'fixed'}]
    return validate(document), [{'id': 't0', 'path': str(path), 'sha256': sha}]


def _rgba(frame: bytes, width: int, x: int, y: int) -> tuple[int, int, int, int]:
    at = (y * width + x) * 4
    blue, green, red, alpha = frame[at:at + 4]
    return (red, green, blue, alpha)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _engine_version() -> str:
    text = (ROOT / 'puppet' / 'engine' / 'version.ts').read_text(encoding='utf-8')
    return re.search(r"^export const ENGINE_VERSION = '([^']+)';", text, re.M).group(1)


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


@pytest.fixture(autouse=True)
def model_root(tmp_path, monkeypatch):
    root = tmp_path / 'models'
    root.mkdir()
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(root))
    monkeypatch.delenv(oc.LOCK_OVERRIDE_ENV, raising=False)
    runtime_paths.reset_runtime_paths()
    yield root
    runtime_paths.reset_runtime_paths()


@pytest.fixture(autouse=True)
def launched(monkeypatch):
    """Every node process started during the test; none may still run when it ends."""
    started = []
    original = subprocess.Popen

    class Recording(original):
        def __init__(self, args, *rest, **options):
            super().__init__(args, *rest, **options)
            if Path(str(list(args)[0])).stem.lower() == 'node':
                started.append(self)

    monkeypatch.setattr(subprocess, 'Popen', Recording)
    yield started
    running = [process.pid for process in started if process.poll() is None]
    for process in started:
        if process.poll() is None:
            process.kill()
            process.wait(10)
    assert not running, f'node processes left running: {running}'


@pytest.fixture
def real_engine(built_lock, monkeypatch) -> Path:
    _need_node()
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(built_lock))
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'
    return built_lock


def _install_fake(tmp_path, monkeypatch, script: str) -> None:
    """Install a stand-in engine as puppet-core-pack 0.1.0 from a zip on this machine."""
    _need_node()
    files = {'engine/index.ts': script.encode('utf-8'), 'package.json': b'{"type": "module"}\n'}
    rows = [{'path': name, 'size': len(data), 'sha256': _sha(data)} for name, data in files.items()]
    archive = tmp_path / 'fake' / f'{CORE}-0.1.0.zip'
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('manifest.json', json.dumps({'id': CORE, 'version': '0.1.0', 'files': rows}))
        for name, data in files.items():
            bundle.writestr(name, data)
    data = archive.read_bytes()
    lock = tmp_path / 'fake-lock.json'
    lock.write_text(json.dumps({CORE: {
        'title': '木偶动画核心包', 'summary': '测试用的假引擎', 'version': '0.1.0', 'license': 'GPL-3.0-only',
        'entry': 'engine/index.ts', 'entry_sha256': _sha(files['engine/index.ts']),
        'archive': {'file': archive.name, 'sha256': _sha(data), 'size': len(data), 'sources': [str(archive)]},
    }}, ensure_ascii=False), encoding='utf-8', newline='\n')
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(lock))
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'


def _refusal(code: str, **options) -> ep.EngineUnavailable:
    with pytest.raises(ep.EngineUnavailable) as caught:
        ep.start(**options)
    assert caught.value.code == code, str(caught.value)
    return caught.value


# ---------------------------------------------------------------- the real engine

def test_real_engine_says_hello_describes_and_reports_its_errors(real_engine, launched):
    before = set(threading.enumerate())
    engine = ep.start()
    try:
        assert engine.info['protocol'] == ep.PROTOCOL == 3
        assert engine.info['engine'] == _engine_version()
        document = new_document(puppet_id='p1', name='立绘', width=640, height=960, texture_sha='a' * 64)
        described = engine.call('describe', document=document)
        assert described['parts'] == 1 and described['meshes'] == 0 and described['id'] == 'p1'
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call('nope')
        assert caught.value.code == 'remote' and caught.value.remote_code == 'unknown_op'
        assert 'unknown_op' in str(caught.value) and 'nope' in caught.value.remote_message
        assert engine.call('hello')['protocol'] == 3          # an error from the engine leaves it running
        # The new threads: the engine's own stdout reader, and the app-wide process log writer that
        # system.processes starts with the first child of any kind.
        added = {thread.name for thread in set(threading.enumerate()) - before}
        assert added <= {'process-window-diagnostics', f'puppet-engine-reader-{engine.pid}'}, added
        assert _engine_threads() == [f'puppet-engine-reader-{engine.pid}']
    finally:
        engine.close()
    [process] = launched
    assert process.poll() is not None
    assert _engine_threads() == []


def test_real_engine_opens_a_document_and_renders_a_1080p_frame(real_engine, launched, tmp_path):
    document, textures = _puppet(tmp_path)
    engine = ep.start()
    try:
        opened = engine.call('open', doc=digest(document), document=document, textures=textures)
        assert opened['doc'] == digest(document) and opened['meshes'] == 1 and opened['pins'] == 3
        assert opened['vertices'] > 20 and opened['triangles'] > 20
        # The stage is canvas [-16, 80]^2, so canvas (x, y) is output ((x + 16) * 20, (y + 16) * 11.25).
        rest, frame = engine.call_frame('render', doc=digest(document), width=1920, height=1080, pose={}, deform='arap')
        assert rest == {'width': 1920, 'height': 1080, 'format': 'bgra8', 'bytes': 1920 * 1080 * 4}
        assert isinstance(frame, bytearray) and len(frame) == 1920 * 1080 * 4
        assert _rgba(frame, 1920, 960, 540) == (255, 0, 0, 255)          # the red block at canvas (32, 32)
        assert _rgba(frame, 1920, 10, 10) == (0, 0, 0, 0)                # the stage's empty margin
        assert _rgba(frame, 1920, 600, 300) == (128, 128, 128, 255)       # canvas (14, 10.7): grey
        pose = {'pins': {'drag': {'x': 40, 'y': 32}}}
        _, moved = engine.call_frame('render', doc=digest(document), width=1920, height=1080, pose=pose, deform='arap')
        assert _rgba(moved, 1920, 1120, 540) == (255, 0, 0, 255)          # the pinned point is now at canvas (40, 32)
        reply_seconds, frame_seconds = engine.last_timing
        assert 0 < reply_seconds < 5 and 0 <= frame_seconds < 5
        # A call that is not call_frame never asks for a frame, and the engine is still in step.
        with pytest.raises(ValueError):
            engine.call('render', doc=digest(document), width=8, height=8, pose={}, deform='arap')
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call_frame('render', doc='never-opened', width=8, height=8, pose={}, deform='arap')
        assert caught.value.code == 'remote' and caught.value.remote_code == 'unknown_doc'
        assert engine.call('hello')['protocol'] == 3
        assert engine.call('close', doc=digest(document)) == {'doc': digest(document), 'closed': True}
    finally:
        engine.close()
    assert launched[0].poll() is not None and _engine_threads() == []


def test_a_remote_error_keeps_its_fields_besides_code_and_message(real_engine, launched, tmp_path):
    """need_poses names the frame to send the poses from (``from``): it is kept in ``remote_detail``; an error
    with only a code and a message has an empty one, and ``remote_code`` / ``remote_message`` read as before."""
    document, textures = _puppet(tmp_path)
    engine = ep.start()
    try:
        engine.call('open', doc=digest(document), document=document, textures=textures)
        sim = {'key': 'k', 'fps': 30, 'frame': 3, 'from': 3, 'poses': [{}]}
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call_frame('render', doc=digest(document), width=8, height=8, sim=sim, deform='arap')
        assert caught.value.code == 'remote' and caught.value.remote_code == 'need_poses'
        assert caught.value.remote_detail == {'from': 0} and caught.value.remote_message
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call('nope')
        assert caught.value.remote_code == 'unknown_op' and caught.value.remote_detail == {}
    finally:
        engine.close()
    assert ep.EngineUnavailable('remote', 'x', remote_code='bad_pose').remote_detail == {}
    assert ep.EngineUnavailable('crashed', 'x').remote_detail == {}


def test_a_large_request_is_written_whole(real_engine, launched, tmp_path):
    """An open of several MB goes through the writer thread and is answered."""
    document, textures = _puppet(tmp_path)
    cells = 300
    vertices = [coordinate for j in range(cells + 1) for i in range(cells + 1) for coordinate in (i * 64 / cells, j * 64 / cells)]
    triangles = []
    for j in range(cells):
        for i in range(cells):
            a = j * (cells + 1) + i
            triangles += [a, a + 1, a + cells + 1, a + 1, a + cells + 2, a + cells + 1]
    document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': vertices, 'uvs': vertices, 'triangles': triangles}]
    document['pins'] = []
    assert len(json.dumps(document)) > 4_000_000
    engine = ep.start()
    try:
        opened = engine.call('open', timeout=30, doc='big', document=document, textures=textures)
        assert opened == {'doc': 'big', 'meshes': 1, 'vertices': (cells + 1) ** 2, 'triangles': 2 * cells * cells, 'pins': 0}
        assert _engine_threads() == [f'puppet-engine-reader-{engine.pid}']   # the writer has finished
    finally:
        engine.close()
    assert _engine_threads() == []


def test_two_hundred_quick_hellos(real_engine, launched):
    engine = ep.start()
    try:
        latencies = []
        for _ in range(200):
            started = time.perf_counter()
            assert engine.call('hello')['protocol'] == 3
            latencies.append(time.perf_counter() - started)
    finally:
        engine.close()
    median, worst = statistics.median(latencies), max(latencies)
    print(f'200 hello calls: median {median * 1000:.3f} ms, worst {worst * 1000:.3f} ms')
    assert median < 0.005, latencies                          # polling with sleeps took 1 - 20 ms


def test_node_keeps_the_entry_path_as_given(real_engine, launched):
    """On a network share Node's realpath of the entry can fail (EINVAL readlink), so the engine is
    started with --preserve-symlinks --preserve-symlinks-main; it still answers hello and describe."""
    engine = ep.start()
    try:
        [process] = launched
        node, *flags, entry = process.args
        assert Path(node) == ep.node_binary()
        assert flags == ['--preserve-symlinks', '--preserve-symlinks-main']
        assert Path(entry) == oc.entry_path(CORE)
        document = new_document(puppet_id='p2', name='立绘', width=64, height=64, texture_sha='b' * 64)
        assert engine.call('describe', document=document)['id'] == 'p2'
        assert engine.call('hello')['protocol'] == ep.PROTOCOL
    finally:
        engine.close()
    assert launched[0].poll() is not None


def test_close_ends_the_engine_within_two_seconds(real_engine, launched):
    engine = ep.start()
    started = time.monotonic()
    engine.close()
    assert time.monotonic() - started < 2.0
    assert launched[0].poll() is not None
    engine.close()                                            # closing twice is harmless
    with pytest.raises(ep.EngineUnavailable) as caught:
        engine.call('hello')
    assert caught.value.code == 'crashed'


# ---------------------------------------------------------------- refused before a process starts

def test_not_installed(tmp_path, monkeypatch, built_lock, launched):
    assert _refusal('not_installed').code == 'not_installed'           # shipped lock: nothing to download
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(built_lock))
    assert oc.status(CORE) == 'missing'
    _refusal('not_installed')
    staged = oc.components_root() / '.downloads' / CORE
    staged.mkdir(parents=True)
    (staged / 'part').write_bytes(b'x')
    assert oc.status(CORE) == 'partial'
    _refusal('not_installed')
    assert launched == []


def test_outdated_when_the_lock_names_a_newer_version(real_engine, tmp_path, monkeypatch, launched):
    lock = json.loads(real_engine.read_text(encoding='utf-8'))
    lock[CORE]['version'] = '9.9.9'
    newer = tmp_path / 'newer-lock.json'
    newer.write_text(json.dumps(lock, ensure_ascii=False), encoding='utf-8', newline='\n')
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(newer))
    assert oc.status(CORE) == 'outdated'
    _refusal('outdated')
    assert launched == []


def test_entry_changed_after_install_is_refused(real_engine, launched):
    entry = oc.install_dir(CORE) / 'engine' / 'index.ts'
    data = bytearray(entry.read_bytes())
    data[0] ^= 0x01                                           # same size: status() still says ready
    entry.write_bytes(bytes(data))
    assert oc.status(CORE) == 'ready' and oc.entry_path(CORE) is None
    _refusal('entry_tampered')
    assert launched == []


def test_node_missing(real_engine, monkeypatch, launched):
    monkeypatch.setattr(ep, 'node_binary', lambda: None)
    _refusal('node_missing')
    assert launched == []


def test_node_binary_is_the_app_owned_node(tmp_path, monkeypatch):
    name = 'node.exe' if os.name == 'nt' else 'node'
    found = ep.node_binary()
    if found is not None:
        assert found == runtime_paths.detect_install_root() / 'tools' / 'node' / name
    root = tmp_path / 'install'
    node = root / 'tools' / 'node' / name
    node.parent.mkdir(parents=True)
    monkeypatch.setenv(runtime_paths.INSTALL_ROOT_ENV, str(root))
    assert ep.node_binary() is None                           # absent
    node.write_bytes(b'x' * 100)
    assert ep.node_binary() is None                           # too small to be a real Node
    node.write_bytes(b'x' * 4096)
    assert ep.node_binary() == node


def test_unknown_code_is_a_programming_error():
    with pytest.raises(ValueError):
        ep.EngineUnavailable('nonsense', 'x')


# ---------------------------------------------------------------- engines that misbehave

def test_engine_that_never_answers_times_out_and_is_ended(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, SILENT)
    started = time.monotonic()
    _refusal('timeout', timeout=1.0)
    assert time.monotonic() - started < 6
    [process] = launched
    assert process.poll() is not None


def test_call_that_times_out_ends_the_engine(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, HELLO_ONLY)
    engine = ep.start()
    try:
        assert engine.info == {'engine': 'fake', 'protocol': 3, 'formats': [1]}
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call('describe', timeout=0.5)
        assert caught.value.code == 'timeout'
        assert launched[0].poll() is not None
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call('hello')
        assert caught.value.code == 'crashed'
    finally:
        engine.close()


def test_other_protocol_is_refused_and_ended(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, OTHER_PROTOCOL)
    refusal = _refusal('protocol_mismatch')
    assert '2' in str(refusal) and '3' in str(refusal)
    assert launched[0].poll() is not None


def test_engine_that_exits_is_reported_with_its_last_words(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, CRASH)
    refusal = _refusal('crashed')
    assert 'engine fell over' in str(refusal) and '3' in str(refusal)
    assert launched[0].poll() is not None


def test_close_ends_an_engine_that_keeps_running(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, HELLO_ONLY)
    engine = ep.start()
    started = time.monotonic()
    engine.close()
    waited = time.monotonic() - started
    assert 1.8 <= waited < 6, waited                          # two seconds' grace, then ended
    assert launched[0].poll() is not None


# ---------------------------------------------------------------- frames

def test_frames_whole_and_in_many_small_writes(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, FRAMES)
    engine = ep.start()
    try:
        result, frame = engine.call_frame('render', width=1920, height=1080, mode='whole')
        assert result['bytes'] == len(frame) == 1920 * 1080 * 4
        assert frame == _pattern(1920 * 1080 * 4)
        result, frame = engine.call_frame('render', width=160, height=90, mode='split', timeout=20)
        assert frame == _pattern(160 * 90 * 4)                 # 174 writes of 331 bytes
        assert engine.call('hello')['protocol'] == 3           # nothing left over before the next reply
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call_frame('render', width=4, height=4, mode='refuse')
        assert caught.value.code == 'remote' and caught.value.remote_code == 'bad_pose'
        assert engine.call_frame('render', width=2, height=1, mode='whole')[1] == _pattern(8)
    finally:
        engine.close()
    assert launched[0].poll() is not None and _engine_threads() == []


def test_a_frame_is_read_into_a_buffer_of_its_own_and_wakes_its_caller_once(tmp_path, monkeypatch, launched):
    """However many pieces a frame arrives in, the reader puts them straight into the frame's own buffer and
    wakes the waiting caller once it is whole, not once per piece; a frame handed out stays as it was."""
    plain = threading.Condition
    caller = threading.current_thread()
    waits = []

    class Counting(plain):
        def wait(self, timeout=None):
            if threading.current_thread() is caller:
                waits.append(self)
            return super().wait(timeout)
    monkeypatch.setattr(threading, 'Condition', Counting)
    _install_fake(tmp_path, monkeypatch, FRAMES)
    engine = ep.start()
    monkeypatch.setattr(threading, 'Condition', plain)
    try:
        assert isinstance(engine._ready, Counting)
        first = engine.call_frame('render', width=160, height=90, mode='split', timeout=20)[1]
        waits.clear()
        _result, frame = engine.call_frame('render', width=160, height=90, mode='split', timeout=20)
        waited = sum(condition is engine._ready for condition in waits)
        assert frame == _pattern(160 * 90 * 4)
        # Once for the reply line, once for the frame: not once per write (174 writes of 331 bytes).
        assert waited <= 3, waited
        assert isinstance(frame, bytearray)
        big = engine.call_frame('render', width=1920, height=1080, mode='whole')[1]
        assert big == _pattern(1920 * 1080 * 4)
        assert first == frame and first is not frame and big[:len(first)] == first
    finally:
        engine.close()
    assert launched[0].poll() is not None and _engine_threads() == []


def test_a_frame_cut_short_by_the_engine_dying(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, FRAMES)
    engine = ep.start()
    try:
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call_frame('render', width=640, height=480, mode='cut')
        assert caught.value.code == 'crashed' and '5' in str(caught.value)
        assert launched[0].poll() is not None and _engine_threads() == []
    finally:
        engine.close()


def test_a_timeout_in_the_middle_of_a_frame_ends_the_engine(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, FRAMES)
    engine = ep.start()
    try:
        started = time.monotonic()
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call_frame('render', width=640, height=480, mode='stall', timeout=1.0)
        assert caught.value.code == 'timeout'
        assert time.monotonic() - started < 6
        assert launched[0].poll() is not None and _engine_threads() == []
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call('hello')
        assert caught.value.code == 'crashed'
    finally:
        engine.close()


@pytest.mark.parametrize('mode', ['no-bytes', 'negative', 'text', 'boolean', 'huge'])
def test_a_frame_reply_without_a_sane_size_ends_the_engine(tmp_path, monkeypatch, launched, mode):
    _install_fake(tmp_path, monkeypatch, FRAMES)
    engine = ep.start()
    try:
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call_frame('render', width=4, height=4, mode=mode)
        assert caught.value.code == 'protocol_mismatch'
        assert launched[0].poll() is not None and _engine_threads() == []
    finally:
        engine.close()


def test_a_plain_call_never_leaves_frame_bytes_behind(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, FRAMES)
    engine = ep.start()
    try:
        with pytest.raises(ValueError):
            engine.call('render', width=4, height=4, mode='whole')
        assert engine.call('hello')['protocol'] == 3           # nothing was sent
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call('peek')                                 # a reply with bytes to a plain call
        assert caught.value.code == 'protocol_mismatch'
        assert launched[0].poll() is not None and _engine_threads() == []
    finally:
        engine.close()


def test_a_large_request_to_an_engine_that_stops_reading_times_out(tmp_path, monkeypatch, launched):
    _install_fake(tmp_path, monkeypatch, DEAF)
    engine = ep.start()
    try:
        started = time.monotonic()
        with pytest.raises(ep.EngineUnavailable) as caught:
            engine.call('open', timeout=1.0, doc='d', document={'padding': 'x' * 20_000_000}, textures=[])
        assert caught.value.code == 'timeout'
        assert time.monotonic() - started < 6
        assert launched[0].poll() is not None and _engine_threads() == []
    finally:
        engine.close()
