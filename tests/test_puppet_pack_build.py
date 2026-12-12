"""The puppet core pack: Node tests, reproducible build, complete contents, local lock override,
stdio hello, and a frame drawn by the engine started from the installed pack.

The pack is downloaded separately; the installer spec must never list puppet/.
Every build goes to pytest's tmp_path, never into the source tree.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import queue
import re
import struct
import subprocess
import sys
import threading
import zipfile
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PUPPET = ROOT / 'puppet'
BUILD_SCRIPT = ROOT / 'scripts' / 'build_puppet_pack.py'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LOCK_NAME = 'optional_components.local.json'
# Every file of the engine the pack carries: code (.ts, .js, .mjs), the vendored packages' LICENSE
# files and, of the Markdown files, vendor/README.md only. puppet/tests/ (tests and fixtures) stays out.
PACKED_SUFFIXES = ('.ts', '.js', '.mjs')
PACKED_DOCUMENTS = ('vendor/README.md',)
THIRD_PARTY_LICENSES = {
    'LICENSES/delaunator.txt': 'engine/vendor/delaunator/LICENSE',
    'LICENSES/constrainautor.txt': 'engine/vendor/constrainautor/LICENSE',
    'LICENSES/robust-predicates.txt': 'engine/vendor/robust-predicates/LICENSE',
}


def _node() -> Path:
    for candidate in ('tools/node/node.exe', 'tools/node/bin/node', 'tools/node/node'):
        if (ROOT / candidate).is_file():
            return ROOT / candidate
    pytest.skip('the app-owned Node (tools/node) is not in this tree')


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _engine_version() -> str:
    text = (PUPPET / 'engine' / 'version.ts').read_text(encoding='utf-8')
    return re.search(r"^export const ENGINE_VERSION = '([^']+)';", text, re.M).group(1)


def _build(out: Path, cwd: Path) -> tuple[Path, dict]:
    done = subprocess.run([sys.executable, '-X', 'utf8', str(BUILD_SCRIPT), '--out', str(out)], cwd=cwd,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60,
                          creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stdout + done.stderr
    archives = sorted(out.glob('puppet-core-pack-*.zip'))
    assert [p.name for p in archives] == [f'puppet-core-pack-{_engine_version()}.zip']
    return archives[0], json.loads(done.stdout.strip().splitlines()[-1])


def test_node_tests_pass():
    node = _node()
    assert sorted((PUPPET / 'tests').glob('*.test.ts'))
    # The same command as puppet/package.json's "test" script; Node expands the pattern itself.
    done = subprocess.run([str(node), '--test', 'tests/*.test.ts'], cwd=PUPPET, capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=120, creationflags=NO_WINDOW)
    output = done.stdout + done.stderr
    assert done.returncode == 0, output[-6000:]
    passed = re.search(r'^\S* ?pass (\d+)$', done.stdout, re.M)
    assert passed and int(passed.group(1)) > 0, output[-6000:]
    assert 'Warning' not in done.stderr, done.stderr


def test_build_is_reproducible_and_complete(tmp_path):
    first, printed = _build(tmp_path / 'first', cwd=tmp_path)
    second, _ = _build(tmp_path / 'second', cwd=ROOT)
    data = first.read_bytes()
    assert _sha256(data) == _sha256(second.read_bytes())
    assert data == second.read_bytes()
    assert printed == {'archive': os.path.abspath(first), 'size': len(data), 'sha256': _sha256(data)}

    engine = sorted('engine/' + p.relative_to(PUPPET / 'engine').as_posix()
                    for p in (PUPPET / 'engine').rglob('*')
                    if p.is_file() and (p.suffix in PACKED_SUFFIXES or p.name == 'LICENSE'
                                        or p.relative_to(PUPPET / 'engine').as_posix() in PACKED_DOCUMENTS))
    for needed in ('engine/index.ts', 'engine/protocol.ts', 'engine/render.ts', 'engine/version.ts',
                   'engine/vendor/README.md', 'engine/vendor/delaunator/index.js', 'engine/vendor/delaunator/LICENSE',
                   'engine/vendor/constrainautor/Constrainautor.mjs', 'engine/vendor/constrainautor/LICENSE',
                   'engine/vendor/robust-predicates/index.js', 'engine/vendor/robust-predicates/esm/orient2d.js',
                   'engine/vendor/robust-predicates/esm/incircle.js', 'engine/vendor/robust-predicates/esm/util.js',
                   'engine/vendor/robust-predicates/LICENSE'):
        assert needed in engine, needed
    licences = ['LICENSES/GPL-3.0.txt', 'LICENSES/fdlibm.txt', *THIRD_PARTY_LICENSES]
    with zipfile.ZipFile(first) as pack:
        names = pack.namelist()
        assert names == sorted(names)
        assert sorted(names) == sorted(['manifest.json', 'package.json', *licences, *engine])
        assert not [name for name in names if 'test' in name or 'fixture' in name]
        for info in pack.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0), info.filename
            # Stored, not compressed: the bytes do not depend on the zlib of the Python that builds them.
            assert info.compress_type == zipfile.ZIP_STORED, info.filename
            assert info.compress_size == info.file_size, info.filename
            assert (info.create_system, info.external_attr) == (3, 0o100644 << 16), info.filename
        manifest = json.loads(pack.read('manifest.json').decode('utf-8'))
        assert manifest['id'] == 'puppet-core-pack'
        assert manifest['version'] == _engine_version()
        listed = {entry['path']: entry for entry in manifest['files']}
        assert len(listed) == len(manifest['files'])
        assert set(listed) == set(names) - {'manifest.json'}
        for path, entry in listed.items():
            member = pack.read(path)
            assert entry == {'path': path, 'sha256': _sha256(member), 'size': len(member)}
        assert pack.read('LICENSES/GPL-3.0.txt') == (ROOT / 'LICENSE').read_bytes()
        for copy, original in THIRD_PARTY_LICENSES.items():
            assert pack.read(copy) == (PUPPET / original).read_bytes(), copy
        # The fdlibm notice that engine/det.ts carries in its header comment, as plain text.
        notice = pack.read('LICENSES/fdlibm.txt').decode('utf-8')
        assert notice.startswith('Copyright (C) 1993 by Sun Microsystems, Inc.') and notice.endswith('\n')
        assert 'provided that this notice is preserved.' in re.sub(r'\s+', ' ', notice) and '\r' not in notice
        det = re.sub(r'\s+', ' ', (PUPPET / 'engine' / 'det.ts').read_text(encoding='utf-8').replace('//', ' '))
        assert re.sub(r'\s+', ' ', notice).strip() in det
        # The pack's own package.json fixes the module type, whatever sits above the install folder.
        package_text = pack.read('package.json').decode('utf-8')
        assert '\r' not in package_text and package_text.endswith('}\n')
        package = json.loads(package_text)
        assert package == {'license': 'GPL-3.0-only', 'name': 'puppet-core-pack', 'private': True,
                           'type': 'module', 'version': _engine_version()}
        assert list(package) == sorted(package)
        for path in engine:
            assert pack.read(path) == (PUPPET / path).read_bytes(), path


def test_local_lock_matches_archive(tmp_path):
    archive, printed = _build(tmp_path / 'pack', cwd=tmp_path)
    data = archive.read_bytes()
    lock_text = (tmp_path / 'pack' / LOCK_NAME).read_bytes().decode('utf-8')
    assert '\r' not in lock_text
    lock = json.loads(lock_text)
    assert lock == {'puppet-core-pack': {
        'title': '木偶动画核心包',
        'summary': '给立绘放图钉、让头发和衣摆摆动，以及骨骼与参数变形用的引擎和编辑器',
        'version': _engine_version(),
        'license': 'GPL-3.0-only',
        'entry': 'engine/index.ts',
        'entry_sha256': _sha256((PUPPET / 'engine' / 'index.ts').read_bytes()),
        'archive': {
            'file': archive.name,
            'sha256': _sha256(data),
            'size': len(data),
            'sources': [os.path.abspath(archive)],
        },
    }}
    assert printed['sha256'] == _sha256(data) and printed['size'] == len(data)


def _build_module():
    spec = importlib.util.spec_from_file_location('build_puppet_pack_under_test', BUILD_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_lock_names_the_entry_that_was_packed(tmp_path, monkeypatch):
    """entry_sha256 is the hash of the bytes in the zip, not of a second read of the file on disk."""
    module = _build_module()
    real_members = module.pack_members

    def members(version):
        packed = real_members(version)
        packed['engine/index.ts'] += b'// changed between packing and writing the lock\n'
        return packed
    monkeypatch.setattr(module, 'pack_members', members)
    result = module.build(tmp_path / 'pack')
    with zipfile.ZipFile(result['archive']) as pack:
        entry = pack.read('engine/index.ts')
    lock = json.loads(Path(result['lock']).read_text(encoding='utf-8'))
    assert lock['puppet-core-pack']['entry_sha256'] == _sha256(entry)


@pytest.mark.parametrize('version', ['0.1', '0.1.0-beta', '../0.1.0', '0.1.0/x', '1.2.3 ', ''])
def test_a_version_that_is_not_three_numbers_is_refused(tmp_path, monkeypatch, version):
    module = _build_module()
    engine = tmp_path / 'engine'
    engine.mkdir()
    (engine / 'version.ts').write_text(f"export const ENGINE_VERSION = '{version}';\n", encoding='utf-8')
    monkeypatch.setattr(module, 'ENGINE', engine)
    with pytest.raises(SystemExit):
        module.build(tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


@pytest.mark.parametrize('stray', ['notes.md', 'vendor/delaunator/README.md', 'README.md'])
def test_a_markdown_file_other_than_the_vendor_readme_stops_the_build(tmp_path, monkeypatch, stray):
    """Final review C5: Markdown in the engine folder is packed only as vendor/README.md; another one (a
    note left behind, a vendored package's own README) stops the build instead of shipping."""
    module = _build_module()
    engine = tmp_path / 'engine'
    for source in (PUPPET / 'engine').rglob('*'):
        if source.is_file():
            target = engine / source.relative_to(PUPPET / 'engine')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
    monkeypatch.setattr(module, 'ENGINE', engine)
    assert sorted(name for name in module.engine_files() if name.endswith('.md')) == ['engine/vendor/README.md']
    (engine / stray).write_text('# 笔记\n', encoding='utf-8')
    with pytest.raises(SystemExit, match=stray):
        module.build(tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_public_source_tree_carries_the_pack_source():
    """Release CI runs tests/ on the public tree, and the pack tests need puppet/ (GPL source)."""
    spec = importlib.util.spec_from_file_location('release_public_tree_under_test',
                                                  ROOT / 'scripts' / 'release_public_tree.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for rel in ('puppet/engine/index.ts', 'puppet/engine/version.ts', 'puppet/tests/protocol.test.ts',
                'puppet/package.json', 'puppet/README.md'):
        assert module.in_scope(rel), rel


@pytest.mark.parametrize('parent_package', [None, '{"type": "commonjs"}\n'], ids=['plain', 'commonjs-parent'])
def test_engine_answers_hello_over_stdio(tmp_path, parent_package):
    node = _node()
    archive, _ = _build(tmp_path / 'pack', cwd=tmp_path)
    unpacked = tmp_path / 'unpacked'
    with zipfile.ZipFile(archive) as pack:
        pack.extractall(unpacked)
    if parent_package is not None:
        # A package.json above the install folder must not change how the engine loads.
        (unpacked.parent / 'package.json').write_text(parent_package, encoding='utf-8', newline='\n')
    process = subprocess.Popen([str(node), 'engine/index.ts'], cwd=unpacked, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    try:
        lines: queue.Queue[bytes] = queue.Queue()
        threading.Thread(target=lambda: lines.put(process.stdout.readline()), daemon=True).start()
        process.stdin.write(b'{"id": 1, "op": "hello"}\n')
        process.stdin.flush()
        # The reply arrives while stdin is still open: the engine answers line by line.
        line = lines.get(timeout=20)
        if not line:
            process.wait(timeout=10)
            pytest.fail('engine closed stdout without a reply: '
                        + process.stderr.read().decode('utf-8', 'replace')[-3000:])
        reply = json.loads(line.decode('utf-8'))
        assert reply == {'id': 1, 'ok': True,
                         'result': {'engine': _engine_version(), 'protocol': 3, 'formats': [1]}}
        process.stdin.close()
        assert process.wait(timeout=5) == 0
        assert process.stderr.read() == b''
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        for stream in (process.stdin, process.stdout, process.stderr):
            if not stream.closed:
                stream.close()


def _png(width: int, height: int, pixel) -> bytes:
    """An 8-bit RGBA PNG, every row with filter 0."""
    rows = b''.join(b'\x00' + b''.join(bytes(pixel(x, y)) for x in range(width)) for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def test_engine_started_from_the_installed_pack_draws_a_deformed_frame(tmp_path, monkeypatch):
    """Built, installed the way the app installs it (a lock override naming the local zip), started by
    engine_process.start(): a file the engine imports that the pack lacks fails here, not for a user."""
    _node()
    from twobyteasr import runtime_paths
    from twobyteasr.local_models import optional_components as oc
    from twobyteasr.puppet import engine_process
    from twobyteasr.puppet.document import digest, new_document, validate

    _build(tmp_path / 'pack', cwd=tmp_path)
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path / 'models'))
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(tmp_path / 'pack' / LOCK_NAME))
    runtime_paths.reset_runtime_paths()
    try:
        oc.install(engine_process.CORE)
        assert oc.status(engine_process.CORE) == 'ready'

        def pixel(x, y):  # 48 x 48: a transparent 3 px border, grey, a red 6 x 6 block centred on (24, 24)
            if x < 3 or y < 3 or x > 44 or y > 44:
                return (0, 0, 0, 0)
            return (255, 0, 0, 255) if 21 <= x < 27 and 21 <= y < 27 else (128, 128, 128, 255)
        png = _png(48, 48, pixel)
        texture = tmp_path / f'{_sha256(png)}.png'
        texture.write_bytes(png)
        document = new_document(puppet_id='p-pack', name='立绘', width=48, height=48, texture_sha=_sha256(png))
        document['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [], 'uvs': [], 'triangles': [],
                               'generator': {'kind': 'alpha_contour', 'threshold': 128, 'spacing': 6, 'simplify': 1}}]
        document['pins'] = [{'id': 'drag', 'mesh': 'm0', 'position': [24, 24], 'kind': 'position'},
                            {'id': 'foot', 'mesh': 'm0', 'position': [8, 40], 'kind': 'fixed'},
                            {'id': 'hand', 'mesh': 'm0', 'position': [40, 40], 'kind': 'fixed'}]
        document = validate(document)
        doc = digest(document)
        with engine_process.start() as engine:
            assert Path(engine_process.optional_components.entry_path(engine_process.CORE)).is_relative_to(
                oc.install_dir(engine_process.CORE))
            assert engine.info['engine'] == _engine_version() and engine.info['protocol'] == 3
            opened = engine.call('open', doc=doc, document=document,
                                 textures=[{'id': 't0', 'path': str(texture), 'sha256': _sha256(png)}])
            assert opened['meshes'] == 1 and opened['pins'] == 3 and opened['triangles'] > 20
            # Stage: canvas [-12, 60]^2 at 72 x 72, so output pixel = canvas + 12.
            result, frame = engine.call_frame('render', doc=doc, width=72, height=72,
                                              pose={'pins': {'drag': {'x': 30, 'y': 20}}}, deform='arap')
            assert result == {'width': 72, 'height': 72, 'format': 'bgra8', 'bytes': 72 * 72 * 4}

            def rgba(x, y):
                blue, green, red, alpha = frame[(y * 72 + x) * 4:(y * 72 + x) * 4 + 4]
                return (red, green, blue, alpha)
            assert rgba(41, 31) == rgba(42, 32) == (255, 0, 0, 255)   # the pinned point moved to canvas (30, 20)
            assert rgba(20, 52) == (128, 128, 128, 255)                # at the fixed foot (8, 40): still grey
            assert rgba(2, 2) == (0, 0, 0, 0)
    finally:
        runtime_paths.reset_runtime_paths()


def test_installer_spec_does_not_ship_puppet():
    spec = (ROOT / 'packaging' / '2byteasr_main.spec').read_text(encoding='utf-8')
    for needle in ('"puppet"', "'puppet'", 'puppet/'):
        assert needle not in spec, needle
