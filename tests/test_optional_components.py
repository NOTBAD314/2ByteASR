"""Optional downloadable components: lock registry, install, resume and archive checks; holders of a
component's files (``on_release``) and removals that cannot delete everything (M1.2 task 5b, 2026-12-10).

Every test points the model root at tmp_path; tests that install something
point LOCK_OVERRIDE_ENV at a lock written here. Archives come from a loopback
HTTP server with Range support (through scripts/download_file_fast.py) or
from a local file path (the local-acceptance source). A folder that cannot be
deleted is, on Windows, the working folder of a child process (or holds a
read-only file); every such child is ended in ``finally``.
"""
from __future__ import annotations

import hashlib
import http.server
import json
import logging
import os
import re
import stat
import subprocess
import sys
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from twobyteasr import runtime_paths
from twobyteasr.local_models import optional_components as oc

ROOT = Path(__file__).resolve().parents[1]
CORE = 'puppet-core-pack'
ENTRY = 'engine/index.ts'
FILES = {
    ENTRY: b'export const protocol = 1;\n',
    'LICENSES/GPL-3.0.txt': b'GNU GENERAL PUBLIC LICENSE\n',
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Pack:
    path: Path
    sha256: str
    size: int


def build_pack(path, files=FILES, *, version='0.1.0', listed=None, extra=(), manifest=True):
    """Write a component archive. ``listed`` replaces the manifest rows; ``extra`` adds unlisted members."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = listed if listed is not None else [
        {'path': name, 'sha256': _sha(data), 'size': len(data)} for name, data in files.items()]
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_STORED) as bundle:
        if manifest:
            bundle.writestr('manifest.json', json.dumps({'id': CORE, 'version': version, 'files': rows}))
        for name, data in files.items():
            bundle.writestr(name, data)
        for member, data in extra:
            bundle.writestr(member, data)
    data = path.read_bytes()
    return Pack(path, _sha(data), len(data))


def core_entry(pack, sources, *, version='0.1.0', sha256=None):
    return {
        'title': '木偶动画核心包', 'summary': '测试用的核心包', 'version': version,
        'license': 'GPL-3.0-only', 'entry': ENTRY, 'entry_sha256': _sha(FILES[ENTRY]),
        'archive': {'file': f'{CORE}-{version}.zip', 'sha256': sha256 or pack.sha256,
                    'size': pack.size, 'sources': sources},
    }


def use_lock(tmp_path, monkeypatch, entries):
    path = tmp_path / 'optional_components.local.json'
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding='utf-8', newline='\n')
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(path))


def sources_for(kind, pack, server):
    if kind == 'local':
        return [str(pack.path)]
    server.files['/' + pack.path.name] = pack.path.read_bytes()
    return [f'{server.url}/{pack.path.name}']


def files_under(root):
    return {path.relative_to(root).as_posix() for path in root.rglob('*') if path.is_file()}


@pytest.fixture
def model_root(tmp_path, monkeypatch):
    root = tmp_path / 'models'
    root.mkdir()
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(root))
    monkeypatch.delenv(oc.LOCK_OVERRIDE_ENV, raising=False)
    # The downloader child must reach the loopback server directly, never through a proxy.
    monkeypatch.setenv('NO_PROXY', '127.0.0.1,localhost')
    runtime_paths.reset_runtime_paths()
    yield root.resolve()
    runtime_paths.reset_runtime_paths()


class PackServer:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.ranges: list[str] = []          # Range header of every GET ('' when absent)
        self.stall_after: int | None = None  # next long body: send this many bytes, then wait for release
        self.release = threading.Event()
        self.url = ''


class _QuietServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # a client killed mid-transfer is expected here


@pytest.fixture
def pack_server():
    state = PackServer()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            data = state.files.get(self.path)
            requested = self.headers.get('Range', '')
            state.ranges.append(requested)
            if data is None:
                self.send_error(404)
                return
            start, end, code = 0, len(data) - 1, 200
            match = re.fullmatch(r'bytes=(\d+)-(\d*)', requested)
            if match:
                start = int(match.group(1))
                end = min(int(match.group(2)) if match.group(2) else len(data) - 1, len(data) - 1)
                code = 206
            body = data[start:end + 1]
            self.send_response(code)
            self.send_header('Content-Type', 'application/zip')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Accept-Ranges', 'bytes')
            if code == 206:
                self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
            self.end_headers()
            try:
                stall, state.stall_after = state.stall_after, None
                if stall is not None and len(body) > stall:
                    self.wfile.write(body[:stall])
                    self.wfile.flush()
                    state.release.wait(30)
                    body = body[stall:]
                else:
                    state.stall_after = stall
                self.wfile.write(body)
            except OSError:
                pass

    server = _QuietServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state.url = f'http://127.0.0.1:{server.server_port}'
    try:
        yield state
    finally:
        state.release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def test_lock_registers_three_and_shipped_lock_has_no_archive(model_root):
    registered = oc.components()
    assert set(registered) == set(oc.COMPONENT_IDS)
    for component_id in oc.COMPONENT_IDS:
        item = registered[component_id]
        assert item.id == component_id
        assert item.title and item.summary and item.version and item.license
        assert item.archive is None
        assert oc.status(component_id) == 'unavailable'
        assert oc.entry_path(component_id) is None
    core = registered[CORE]
    assert (core.title, core.summary, core.version, core.license, core.entry, core.entry_sha256) == (
        '木偶动画核心包', '给立绘放图钉、让头发和衣摆摆动，以及骨骼与参数变形用的引擎和编辑器',
        '0.1.0', 'GPL-3.0-only', 'engine/index.ts', '')
    assert [(registered[key].title, registered[key].summary) for key in oc.COMPONENT_IDS[1:]] == [
        ('木偶 AI 拆层', '把单张立绘拆成分层并补全被遮住的部分'),
        ('木偶 AI 绑骨', '从单张图找出关节并生成骨架'),
    ]
    for key in oc.COMPONENT_IDS[1:]:
        assert (registered[key].license, registered[key].version, registered[key].entry) == ('见组件说明', '0.0.0', '')
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE)
    assert caught.value.code == 'unavailable'
    with pytest.raises(oc.ComponentError) as caught:
        oc.component('puppet-not-registered')
    assert caught.value.code == 'unknown'
    assert not (model_root / 'components').exists()


@pytest.mark.parametrize('missing', ['sha256', 'size'])
def test_lock_entry_with_archive_needs_sha_and_size(model_root, tmp_path, monkeypatch, missing):
    entry = core_entry(Pack(tmp_path / 'x.zip', _sha(b'x'), 10), [str(tmp_path / 'x.zip')])
    del entry['archive'][missing]
    use_lock(tmp_path, monkeypatch, {CORE: entry})
    with pytest.raises(ValueError) as caught:
        oc.components()
    assert not isinstance(caught.value, oc.ComponentError)
    assert missing in str(caught.value)


@pytest.mark.parametrize('value', [None, '', 'abc'], ids=['absent', 'empty', 'not-hex64'])
def test_lock_entry_with_archive_and_entry_needs_entry_sha256(model_root, tmp_path, monkeypatch, value):
    entry = core_entry(Pack(tmp_path / 'x.zip', _sha(b'x'), 10), [str(tmp_path / 'x.zip')])
    if value is None:
        del entry['entry_sha256']
    else:
        entry['entry_sha256'] = value
    use_lock(tmp_path, monkeypatch, {CORE: entry})
    with pytest.raises(ValueError) as caught:
        oc.components()
    assert not isinstance(caught.value, oc.ComponentError)
    assert 'entry_sha256' in str(caught.value)
    del entry['archive']                                   # nothing to download yet: may stay empty
    entry['entry_sha256'] = ''
    use_lock(tmp_path, monkeypatch, {CORE: entry})
    assert oc.components()[CORE].entry_sha256 == ''


@pytest.mark.parametrize('case', ['entry-not-listed', 'entry-other-sha'])
def test_pack_whose_entry_is_not_the_registered_one_is_refused(model_root, tmp_path, monkeypatch, case):
    """The manifest is consistent with the zip, but its entry is missing or is another file."""
    if case == 'entry-not-listed':
        files = {'engine/main.ts': FILES[ENTRY], 'LICENSES/GPL-3.0.txt': FILES['LICENSES/GPL-3.0.txt']}
    else:
        files = {**FILES, ENTRY: b'export const protocol = 2;\n'}
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip', files)
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})   # entry_sha256 of FILES[ENTRY]
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE)
    assert caught.value.code == 'bad_archive'
    assert ENTRY in str(caught.value)
    assert not (model_root / 'components' / CORE).exists()
    assert not (model_root / 'components' / '.downloads').exists()
    assert oc.status(CORE) == 'missing'


@pytest.mark.parametrize('kind', ['http', 'local'])
def test_install_ready_remove(model_root, tmp_path, monkeypatch, pack_server, kind):
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, sources_for(kind, pack, pack_server))})
    assert oc.status(CORE) == 'missing'
    seen = []
    oc.install(CORE, progress=lambda done, total: seen.append((done, total)))

    home = model_root / 'components' / CORE
    assert oc.status(CORE) == 'ready'
    assert oc.components_root() == model_root / 'components'
    assert oc.install_dir(CORE) == home / '0.1.0'
    assert oc.entry_path(CORE) == home / '0.1.0' / ENTRY
    for name, data in FILES.items():
        assert (home / '0.1.0' / name).read_bytes() == data
    record = json.loads((home / 'installed.json').read_text(encoding='utf-8'))
    assert (record['version'], record['archive_sha256']) == ('0.1.0', pack.sha256) and record['installed_at']
    assert {row['path']: (row['size'], row['sha256']) for row in record['files']} == {
        name: (len(data), _sha(data)) for name, data in FILES.items()}
    assert seen[-1] == (pack.size, pack.size)
    assert not (model_root / 'components' / '.downloads').exists()
    assert pack.path.is_file()  # a local source is used where it is, never moved
    assert bool(pack_server.ranges) == (kind == 'http')

    payload = sum(len(data) for data in FILES.values())
    assert oc.installed_size(CORE) >= payload
    assert oc.remove(CORE) >= payload
    assert not home.exists()
    assert oc.status(CORE) == 'missing'
    assert oc.installed_size(CORE) == 0


def test_a_relative_source_starts_at_the_install_folder(model_root, tmp_path, monkeypatch):
    import dataclasses
    pack = build_pack(tmp_path / 'packs' / 'core.zip')
    app = tmp_path / 'dist' / 'app'
    app.mkdir(parents=True)
    (app / 'dependencies.lock.json').write_text('{}', 'utf-8')
    paths = dataclasses.replace(oc.get_runtime_paths(), install_root=app)
    monkeypatch.setattr(oc, 'get_runtime_paths', lambda: paths)
    monkeypatch.chdir(tmp_path)                         # the current folder plays no part
    missing = f'packs/{pack.path.name}'
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [missing])})
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE)
    assert caught.value.code == 'download_failed'
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [missing, f'../../{missing}'])})
    oc.install(CORE)
    assert oc.status(CORE) == 'ready' and oc.entry_path(CORE) is not None


def test_without_a_main_python_the_download_says_what_to_do(model_root, tmp_path, monkeypatch):
    """The downloader command is the model downloader's (repository_download.downloader_command,
    2026-12-10); without a main Python it still ends as this module's own download_failed."""
    from twobyteasr import repository_download
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, ['http://127.0.0.1:9/never-fetched.zip'])})
    monkeypatch.delenv('TWOBYTEASR_DOWNLOAD_PYTHON', raising=False)
    monkeypatch.setattr(repository_download, 'main_python_executable', lambda *args: '')
    with pytest.raises(oc.ComponentError, match='主运行环境尚未配置；请先运行“配置或修复 2ByteASR”') as caught:
        oc.install(CORE)
    assert caught.value.code == 'download_failed' and oc.status(CORE) == 'missing'


def test_cancel_then_resume(model_root, tmp_path, monkeypatch, pack_server):
    files = {**FILES, 'engine/blob.bin': os.urandom(3 << 20)}
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip', files)
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, sources_for('http', pack, pack_server))})
    pack_server.stall_after = 3 << 19  # 1.5 MiB, then the server holds the connection open
    staging = model_root / 'components' / '.downloads' / CORE

    def received_some():
        try:
            return any(path.is_file() and path.stat().st_size >= 1 << 20 for path in staging.rglob('*'))
        except OSError:
            return False

    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE, cancelled=received_some)
    assert caught.value.code == 'cancelled'
    pack_server.release.set()
    assert oc.status(CORE) == 'partial'
    assert not (model_root / 'components' / CORE / 'installed.json').exists()

    first = len(pack_server.ranges)
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'
    assert (oc.install_dir(CORE) / 'engine' / 'blob.bin').read_bytes() == files['engine/blob.bin']
    offsets = [int(match.group(1)) for value in pack_server.ranges[first:]
               if (match := re.fullmatch(r'bytes=(\d+)-', value))]
    assert offsets and min(offsets) >= 1 << 20


@pytest.mark.parametrize('kind', ['http', 'local'])
def test_wrong_sha_rejected_and_cleaned(model_root, tmp_path, monkeypatch, pack_server, kind):
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    entry = core_entry(pack, sources_for(kind, pack, pack_server), sha256=_sha(b'another archive'))
    use_lock(tmp_path, monkeypatch, {CORE: entry})
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE)
    assert caught.value.code == 'download_failed'
    assert not (model_root / 'components' / CORE).exists()
    assert not (model_root / 'components' / '.downloads').exists()
    assert oc.status(CORE) == 'missing'


def _symlink(name, target):
    info = zipfile.ZipInfo(name)
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return info, target.encode()


UNSAFE_MEMBERS = {
    'parent': ('../evil.txt', b'evil\n'),
    'nested-parent': ('engine/../../evil.txt', b'evil\n'),
    'absolute': ('/evil.txt', b'evil\n'),
    'symlink': _symlink('engine/evil.txt', '../../../evil.txt'),
    'case-clash': ('engine/Index.ts', b'evil\n'),
    'file-and-folder': ('engine', b'evil\n'),
}


@pytest.mark.parametrize('case', sorted(UNSAFE_MEMBERS))
def test_archive_with_parent_path_rejected(model_root, tmp_path, monkeypatch, case):
    member, data = UNSAFE_MEMBERS[case]
    name = member.filename if isinstance(member, zipfile.ZipInfo) else member
    # The manifest lists the member too, so only the member checks can refuse it.
    listed = [{'path': key, 'sha256': _sha(value), 'size': len(value)} for key, value in FILES.items()]
    listed.append({'path': name, 'sha256': _sha(data), 'size': len(data)})
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip', listed=listed, extra=[(member, data)])
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    before = files_under(tmp_path)
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE)
    assert caught.value.code == 'bad_archive'
    assert files_under(tmp_path) == before
    assert not Path(tmp_path.anchor, 'evil.txt').exists()
    assert oc.status(CORE) == 'missing'


@pytest.mark.parametrize('case, kind', [
    ('extra-member', 'local'), ('wrong-hash', 'local'), ('missing-member', 'local'),
    ('no-manifest', 'local'), ('other-version', 'local'),
    ('wrong-hash', 'http'),  # a downloaded archive that fails its manifest is not kept for a retry
])
def test_archive_not_matching_manifest_rejected(model_root, tmp_path, monkeypatch, pack_server, case, kind):
    target = tmp_path / 'packs' / f'{CORE}-0.1.0.zip'
    listed = [{'path': name, 'sha256': _sha(data), 'size': len(data)} for name, data in FILES.items()]
    if case == 'extra-member':
        pack = build_pack(target, extra=[('engine/extra.ts', b'// not in the manifest\n')])
    elif case == 'wrong-hash':
        listed[0]['sha256'] = _sha(b'something else')
        pack = build_pack(target, listed=listed)
    elif case == 'missing-member':
        listed.append({'path': 'engine/absent.ts', 'sha256': _sha(b'x'), 'size': 1})
        pack = build_pack(target, listed=listed)
    elif case == 'no-manifest':
        pack = build_pack(target, manifest=False)
    else:
        pack = build_pack(target, version='0.0.9')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, sources_for(kind, pack, pack_server))})
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE)
    assert caught.value.code == 'bad_archive'
    assert not (model_root / 'components' / CORE).exists()
    assert not (model_root / 'components' / '.downloads').exists()
    assert oc.status(CORE) == 'missing'
    assert bool(pack_server.ranges) == (kind == 'http')


def test_outdated_after_version_change(model_root, tmp_path, monkeypatch):
    home = model_root / 'components' / CORE
    first = build_pack(tmp_path / 'packs' / 'first.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(first, [str(first.path)])})
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'

    # Same version, another archive: outdated too, and reinstalled in place.
    rebuilt = build_pack(tmp_path / 'packs' / 'rebuilt.zip', {**FILES, 'engine/extra.ts': b'// rebuilt\n'})
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(rebuilt, [str(rebuilt.path)])})
    assert oc.status(CORE) == 'outdated'
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'
    assert (home / '0.1.0' / 'engine' / 'extra.ts').is_file()

    # A failed install of the new version leaves the old one where it was.
    broken = build_pack(tmp_path / 'packs' / 'broken.zip', version='0.2.0', manifest=False)
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(broken, [str(broken.path)], version='0.2.0')})
    with pytest.raises(oc.ComponentError):
        oc.install(CORE)
    assert oc.status(CORE) == 'outdated'
    assert (home / '0.1.0' / ENTRY).is_file()

    newer = build_pack(tmp_path / 'packs' / 'newer.zip', version='0.2.0')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(newer, [str(newer.path)], version='0.2.0')})
    assert oc.status(CORE) == 'outdated'
    assert oc.entry_path(CORE) is None
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'
    assert oc.install_dir(CORE) == home / '0.2.0'
    assert oc.entry_path(CORE) == home / '0.2.0' / ENTRY
    assert not (home / '0.1.0').exists()
    assert json.loads((home / 'installed.json').read_text(encoding='utf-8'))['version'] == '0.2.0'


def test_entry_tampered_is_not_served(model_root, tmp_path, monkeypatch):
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    oc.install(CORE)
    entry = oc.entry_path(CORE)
    assert entry is not None
    data = bytearray(entry.read_bytes())
    data[0] ^= 1
    entry.write_bytes(bytes(data))
    assert oc.status(CORE) == 'ready'
    assert oc.entry_path(CORE) is None


@pytest.mark.parametrize('damage', ['deleted', 'resized', 'record-unreadable'])
def test_missing_or_resized_file_is_partial(model_root, tmp_path, monkeypatch, damage):
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    oc.install(CORE)
    license_file = oc.install_dir(CORE) / 'LICENSES' / 'GPL-3.0.txt'
    if damage == 'deleted':
        license_file.unlink()
    elif damage == 'resized':
        license_file.write_bytes(license_file.read_bytes() + b'more')
    else:
        (model_root / 'components' / CORE / 'installed.json').write_text('{', encoding='utf-8')
    assert oc.status(CORE) == 'partial'
    assert oc.entry_path(CORE) is None


def test_cancel_while_unpacking_keeps_nothing(model_root, tmp_path, monkeypatch):
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE, cancelled=lambda: True)
    assert caught.value.code == 'cancelled'
    assert not (model_root / 'components' / CORE).exists()
    assert not (model_root / 'components' / '.downloads').exists()
    assert oc.status(CORE) == 'missing'


def _lock_byte(handle, *, release=False):
    handle.seek(0)
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_second_install_is_busy(model_root, tmp_path, monkeypatch):
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    lock = model_root / 'components' / '.downloads' / CORE / '.install.lock'
    lock.parent.mkdir(parents=True)
    with open(lock, 'a+b') as handle:
        handle.write(b'0')
        handle.flush()
        _lock_byte(handle)
        try:
            assert oc.status(CORE) == 'missing'  # the lock file alone is not a partial download
            for action in (oc.install, oc.remove):
                with pytest.raises(oc.ComponentError) as caught:
                    action(CORE)
                assert caught.value.code == 'busy'
        finally:
            _lock_byte(handle, release=True)
    assert not (model_root / 'components' / CORE).exists()
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'


# ---------------------------------------------------------------- holders of a component's files

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
OTHER = 'puppet-ai-autorig'
LOGGER = 'twobyteasr.local_models.optional_components'
NEWER = {**FILES, 'engine/added.ts': b'// added in 0.2.0\n'}
PAYLOAD = sum(len(data) for data in FILES.values())


@pytest.fixture
def holders():
    """``holders(component_id, release)`` registers through ``on_release``; all are taken back afterwards."""
    taken = []

    def register(component_id, release):
        taken.append(oc.on_release(component_id, release))
        return taken[-1]
    yield register
    for unregister in taken:
        unregister()


def _installed(tmp_path, monkeypatch, *, version='0.1.0', files=FILES):
    """Install a local pack of ``version``; returns it."""
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-{version}.zip', files, version=version)
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)], version=version)})
    oc.install(CORE)
    assert oc.status(CORE) == 'ready'
    return pack


def test_remove_asks_the_holders_to_let_go_before_it_touches_anything(model_root, tmp_path, monkeypatch, holders):
    _installed(tmp_path, monkeypatch)
    home = model_root / 'components' / CORE
    seen = []

    def release():
        seen.append(('on disk', oc.status(CORE), files_under(home)))
        try:
            oc.install(CORE)
        except oc.ComponentError as exc:
            seen.append(('inside the lock', exc.code))
    holders(CORE, release)
    holders(OTHER, lambda: seen.append('another component'))
    assert oc.remove(CORE) >= PAYLOAD
    assert seen == [('on disk', 'ready', {'installed.json', *(f'0.1.0/{name}' for name in FILES)}),
                    ('inside the lock', 'busy')]
    assert not home.exists() and oc.status(CORE) == 'missing'


@pytest.mark.parametrize('kind', ['http', 'local'])
def test_install_asks_the_holders_after_download_and_unpack_and_before_the_swap(model_root, tmp_path, monkeypatch,
                                                                              pack_server, holders, kind):
    _installed(tmp_path, monkeypatch)
    home = model_root / 'components' / CORE
    newer = build_pack(tmp_path / 'packs' / f'{CORE}-0.2.0.zip', NEWER, version='0.2.0')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(newer, sources_for(kind, newer, pack_server), version='0.2.0')})
    reported, seen = [], []

    def release():
        added = NEWER['engine/added.ts']
        # Sizes first: the install lock file in staging is locked and cannot be read.
        unpacked = [path for path in (model_root / 'components' / '.downloads').rglob('*')
                    if path.is_file() and path.stat().st_size == len(added) and path.read_bytes() == added]
        record = json.loads((home / 'installed.json').read_text(encoding='utf-8'))
        seen.append((reported[-1], len(unpacked), record['version'], files_under(home / '0.1.0'),
                     (home / '0.2.0').exists()))
    holders(CORE, release)
    oc.install(CORE, progress=lambda done, total: reported.append((done, total)))
    assert seen == [((newer.size, newer.size), 1, '0.1.0', set(FILES), False)]
    assert oc.status(CORE) == 'ready' and not (home / '0.1.0').exists()
    assert files_under(home / '0.2.0') == set(NEWER)


@pytest.mark.parametrize('code', ['download_failed', 'bad_archive', 'cancelled'])
def test_holders_are_not_asked_when_the_install_fails_before_the_swap(model_root, tmp_path, monkeypatch, pack_server,
                                                                     holders, code):
    """An update that cannot be downloaded or unpacked must not stop what uses the installed version."""
    _installed(tmp_path, monkeypatch)
    newer = build_pack(tmp_path / 'packs' / f'{CORE}-0.2.0.zip', NEWER, version='0.2.0', manifest=code != 'bad_archive')
    if code == 'download_failed':
        entry = core_entry(newer, sources_for('http', newer, pack_server), version='0.2.0', sha256=_sha(b'another'))
    else:
        entry = core_entry(newer, [str(newer.path)], version='0.2.0')
    use_lock(tmp_path, monkeypatch, {CORE: entry})
    asked = []
    holders(CORE, lambda: asked.append(code))
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE, cancelled=lambda: code == 'cancelled')
    assert caught.value.code == code and asked == []
    assert oc.status(CORE) == 'outdated'
    assert files_under(model_root / 'components' / CORE / '0.1.0') == set(FILES)


def test_a_holder_that_raises_is_logged_once_per_call_and_the_others_still_run(model_root, tmp_path, monkeypatch,
                                                                             holders, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    calls = []

    def broken():
        calls.append('broken')
        raise RuntimeError('cannot let go')
    holders(CORE, broken)
    holders(CORE, lambda: calls.append('fine'))
    holders(CORE, broken)
    oc.install(CORE)
    assert sorted(calls) == ['broken', 'broken', 'fine'] and oc.status(CORE) == 'ready'
    assert oc.remove(CORE) >= PAYLOAD
    assert sorted(calls) == ['broken'] * 4 + ['fine'] * 2 and oc.status(CORE) == 'missing'
    warnings = [record.getMessage() for record in caplog.records if record.name == LOGGER]
    assert len(warnings) == 2 and all('cannot let go' in text for text in warnings), warnings
    assert all(record.levelno == logging.WARNING for record in caplog.records if record.name == LOGGER)


def test_a_holder_taken_back_is_not_asked_again(model_root, tmp_path, monkeypatch, holders):
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    calls = []
    unregister = holders(CORE, lambda: calls.append(CORE))
    holders(OTHER, lambda: calls.append(OTHER))
    oc.install(CORE)
    assert calls == [CORE]
    unregister()
    unregister()                                       # a second time is harmless
    oc.remove(CORE)
    assert calls == [CORE]


def _holding(events: list, name: str, *, returns=True):
    """A holder noting ``name`` when asked to let go; it returns a callable noting ``name + ' done'`` with
    what the component reads as by then, and whether the install lock was still held (``returns=False``:
    it returns None)."""
    def done():
        try:
            oc.remove(CORE)
            locked = False
        except oc.ComponentError as exc:
            locked = exc.code == 'busy'
        events.append((f'{name} done', oc.status(CORE), locked))

    def release():
        events.append(name)
        return done if returns else None
    return release


@pytest.mark.parametrize('operation', ['install', 'remove'])
def test_what_holders_return_is_called_after_the_operation_inside_the_lock_last_first(model_root, tmp_path,
                                                                                     monkeypatch, holders, operation):
    """Round 1 of the task 5b review: a holder may return a callable, called once the install or removal
    has finished, still inside the lock, the last returned first; one that returned None is fine."""
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    if operation == 'remove':
        oc.install(CORE)
    events = []
    for name, returns in (('first', True), ('second', False), ('third', True)):
        holders(CORE, _holding(events, name, returns=returns))
    getattr(oc, operation)(CORE)
    after = 'ready' if operation == 'install' else 'missing'
    assert events == ['first', 'second', 'third', ('third done', after, True), ('first done', after, True)]


def test_what_holders_return_is_called_after_a_failed_swap(model_root, tmp_path, monkeypatch, holders):
    _installed(tmp_path, monkeypatch)
    newer = build_pack(tmp_path / 'packs' / f'{CORE}-0.2.0.zip', NEWER, version='0.2.0')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(newer, [str(newer.path)], version='0.2.0')})

    def failing(*_args):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(oc, '_publish', failing)
    events = []
    holders(CORE, _holding(events, 'holder'))
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE)
    assert caught.value.code == 'io'
    assert events == ['holder', ('holder done', 'outdated', True)]


@pytest.mark.skipif(os.name != 'nt', reason='only Windows refuses to move or delete the folder a process works in')
def test_what_holders_return_is_called_after_a_refused_removal(model_root, tmp_path, monkeypatch, holders):
    _installed(tmp_path, monkeypatch)
    events = []
    holders(CORE, _holding(events, 'holder'))
    child = _working_in(oc.install_dir(CORE))
    try:
        with pytest.raises(oc.ComponentError) as caught:
            oc.remove(CORE)
    finally:
        _end(child)
    assert caught.value.code == 'io'
    assert events == ['holder', ('holder done', 'ready', True)]


@pytest.mark.parametrize('code', ['cancelled', 'bad_archive'])
def test_an_install_that_fails_before_the_swap_asks_and_calls_nothing(model_root, tmp_path, monkeypatch, holders,
                                                                    code):
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip', manifest=code != 'bad_archive')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    events = []
    holders(CORE, _holding(events, 'holder'))
    with pytest.raises(oc.ComponentError) as caught:
        oc.install(CORE, cancelled=lambda: code == 'cancelled')
    assert caught.value.code == code and events == []


def test_one_returned_callable_that_raises_is_logged_once_and_the_others_still_run(model_root, tmp_path,
                                                                                  monkeypatch, holders, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    pack = build_pack(tmp_path / 'packs' / f'{CORE}-0.1.0.zip')
    use_lock(tmp_path, monkeypatch, {CORE: core_entry(pack, [str(pack.path)])})
    calls = []

    def broken():
        calls.append('broken')
        raise RuntimeError('cannot carry on')
    holders(CORE, lambda: (calls.append('fine'), None)[1])
    holders(CORE, lambda: broken)
    holders(CORE, lambda: lambda: calls.append('after'))
    oc.install(CORE)
    assert calls == ['fine', 'after', 'broken'] and oc.status(CORE) == 'ready'
    assert oc.remove(CORE) >= PAYLOAD
    assert calls == ['fine', 'after', 'broken'] * 2 and oc.status(CORE) == 'missing'
    warnings = [record.getMessage() for record in caplog.records if record.name == LOGGER]
    assert len(warnings) == 2 and all('cannot carry on' in text for text in warnings), warnings


def _working_in(folder: Path) -> subprocess.Popen:
    """A child process whose working folder is ``folder``, returned once it runs; it ends when its stdin closes.

    Waiting for its first line matters: right after ``Popen`` returns, the child may not hold its working folder
    yet, and a rename then succeeds (3 of 40 on a busy machine, 0 of 40 after the line)."""
    child = subprocess.Popen([sys.executable, '-I', '-c', 'import sys; print("ready", flush=True); sys.stdin.read()'],
                             cwd=str(folder), stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=NO_WINDOW)
    if child.stdout.readline().strip() != b'ready':
        _end(child)
        raise AssertionError('the child working in the folder did not start')
    return child


def _end(child: subprocess.Popen) -> None:
    child.stdout.close()
    child.stdin.close()
    try:
        child.wait(30)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait(10)


@pytest.mark.skipif(os.name != 'nt', reason='only Windows refuses to move or delete the folder a process works in')
def test_a_removal_that_cannot_delete_the_folder_leaves_it_installed_and_a_retry_succeeds(model_root, tmp_path,
                                                                                        monkeypatch):
    """The defect of 2026-12-10: the record was deleted first, so a refused removal read as not installed."""
    _installed(tmp_path, monkeypatch)
    components = model_root / 'components'
    before = files_under(components)
    child = _working_in(oc.install_dir(CORE))
    try:
        for _attempt in range(2):                      # the same button again: refused again, still installed
            with pytest.raises(oc.ComponentError) as caught:
                oc.remove(CORE)
            assert caught.value.code == 'io'
            assert oc.status(CORE) == 'ready' and oc.entry_path(CORE) == oc.install_dir(CORE) / ENTRY
            assert files_under(components) == before and oc.installed_size(CORE) >= PAYLOAD
    finally:
        _end(child)
    assert oc.remove(CORE) >= PAYLOAD
    assert oc.status(CORE) == 'missing' and oc.installed_size(CORE) == 0
    assert list(components.iterdir()) == []


@pytest.mark.skipif(os.name != 'nt', reason='a read-only file stops a deletion only on Windows')
@pytest.mark.parametrize('then', ['remove', 'install'])
def test_what_a_removal_could_not_delete_is_counted_and_deleted_at_the_next_install_or_remove(model_root, tmp_path,
                                                                                            monkeypatch, then):
    """Moved out of the way but not all deleted: the component reads as not installed, the bytes left are
    still its size (storage management lists them), and the next install or removal deletes them."""
    _installed(tmp_path, monkeypatch)
    components = model_root / 'components'
    stuck = 'LICENSES/GPL-3.0.txt'
    os.chmod(oc.install_dir(CORE) / stuck, stat.S_IREAD)
    try:
        with pytest.raises(oc.ComponentError) as caught:
            oc.remove(CORE)
        assert caught.value.code == 'io'
        assert oc.status(CORE) == 'missing' and oc.entry_path(CORE) is None
        assert oc.installed_size(CORE) == len(FILES[stuck])
    finally:
        for path in components.rglob('GPL-3.0.txt'):
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    if then == 'remove':
        assert oc.remove(CORE) >= len(FILES[stuck])
        assert oc.installed_size(CORE) == 0 and list(components.iterdir()) == []
    else:
        oc.install(CORE)
        assert oc.status(CORE) == 'ready' and [path.name for path in components.iterdir()] == [CORE]
        assert files_under(components / CORE) == {'installed.json', *(f'0.1.0/{name}' for name in FILES)}


@pytest.mark.skipif(os.name != 'nt', reason='only Windows refuses to delete the folder a process works in')
def test_an_older_version_folder_that_could_not_be_deleted_is_counted_and_goes_at_the_next_removal(
        model_root, tmp_path, monkeypatch):
    _installed(tmp_path, monkeypatch)
    home = model_root / 'components' / CORE
    child = _working_in(oc.install_dir(CORE))
    try:
        _installed(tmp_path, monkeypatch, version='0.2.0', files=NEWER)          # the update itself succeeds
        assert oc.install_dir(CORE) == home / '0.2.0' and (home / '0.1.0').is_dir()
        left = sum(path.stat().st_size for path in (home / '0.1.0').rglob('*') if path.is_file())
        record = (home / 'installed.json').stat().st_size
        assert oc.installed_size(CORE) == sum(len(data) for data in NEWER.values()) + record + left
    finally:
        _end(child)
    assert oc.remove(CORE) > 0 and not home.exists()


IMPORT_PROBE = r'''
import json, os, sys
import twobyteasr  # the package's own test-isolation setup runs here, before the probe
touched = []
def watch(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes)):
        name = os.fsdecode(args[0])
        if not name.endswith(('.py', '.pyc', '.pyd', '.dll', '.so')):
            touched.append(name)
    elif event in ('os.mkdir', 'os.remove', 'os.rename', 'os.replace', 'os.scandir', 'shutil.rmtree'):
        touched.append(event + ' ' + str(args[0]))
sys.addaudithook(watch)
import twobyteasr.local_models.optional_components
print(json.dumps({'qt': sorted(name for name in sys.modules if name.split('.')[0] == 'PySide6'),
                  'touched': touched}))
'''


def test_import_does_no_io():
    result = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', IMPORT_PROBE], cwd=ROOT,
                            capture_output=True, text=True, encoding='utf-8', timeout=120)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout.strip().splitlines()[-1])
    assert report == {'qt': [], 'touched': []}
