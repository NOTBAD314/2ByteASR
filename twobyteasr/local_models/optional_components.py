"""Optional downloadable components: registry, status, install and removal.

The ``optional_components`` section of ``dependencies.lock.json`` registers
each component; an entry without ``archive`` has nothing to download yet. The
file named by ``TWOBYTEASR_OPTIONAL_COMPONENTS_LOCK`` (same shape as that
section) replaces entries of the same name, so tests and local acceptance can
install a pack built on this machine.

Layout under ``<model_root>/components``::

    <id>/<version>/        unpacked files
    <id>/installed.json    what was installed, written last
    .<id>.removing<n>/     ``<id>/`` renamed aside by a removal; left only when it could not all be deleted
    .downloads/<id>/       download staging and resume data, ``.install.lock``

An archive is a zip with ``manifest.json`` at its root. It comes from the
model downloader (resumable, SHA-256 checked) or, when a source is a path to a
local file (a relative one starts at the install folder), is checked and read
where it is. Every member is checked before
anything is unpacked; files are unpacked into staging and renamed into place.

Something that uses a component's files (the puppet engine works in the core
pack's folder) registers with ``on_release``; ``install`` and ``remove`` ask it
to let go before they replace or delete those files. A removal renames the
component's folder aside in one step before deleting it, so one refused
because something still holds the folder changes nothing.

No Qt, and nothing is read until a function is called.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import queue
import re
import shutil
import stat
import subprocess
import threading
import time
import zipfile
import zlib
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ..runtime_paths import get_runtime_paths
from .download_diagnostics import redact

_log = logging.getLogger(__name__)

COMPONENT_IDS = ('puppet-core-pack', 'puppet-ai-decompose', 'puppet-ai-autorig')
LOCK_OVERRIDE_ENV = 'TWOBYTEASR_OPTIONAL_COMPONENTS_LOCK'

_SECTION = 'optional_components'
_DOWNLOADS = '.downloads'
_LOCK_NAME = '.install.lock'
_UNPACK = '.unpack'
_RECORD = 'installed.json'
_REMOVING = '.removing'   # components/.<id>.removing<n>: a removed component's folder, renamed aside to be deleted
_MANIFEST = 'manifest.json'
_MANIFEST_LIMIT = 16 << 20
_BLOCK = 1 << 20
_SILENCE_LIMIT = 150
_TIME_LIMIT = 6 * 3600
_ID = re.compile(r'[a-z0-9][a-z0-9-]*')
_NAME = re.compile(r'[0-9A-Za-z][0-9A-Za-z._+-]*')
_HEX64 = re.compile(r'[0-9a-fA-F]{64}')
_CANCELLED = '已取消安装'


class ComponentError(RuntimeError):
    """An install, status or removal failure the UI can act on, by ``code``."""

    CODES = frozenset({'unknown', 'unavailable', 'busy', 'cancelled', 'download_failed', 'bad_archive', 'io'})

    def __init__(self, code: str, message: str):
        if code not in self.CODES:
            raise ValueError(f'unknown ComponentError code: {code!r}')
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Archive:
    file: str
    sha256: str
    size: int
    sources: tuple[str, ...]


@dataclass(frozen=True)
class Component:
    id: str
    title: str
    summary: str
    version: str
    license: str
    archive: Archive | None
    entry: str
    entry_sha256: str


# ---------------------------------------------------------------- registry

def components() -> dict[str, Component]:
    """Registered components, read from the lock (and override) on every call."""
    return {key: _parse(key, raw) for key, raw in _lock_entries().items()}


def component(component_id: str) -> Component:
    found = components().get(component_id)
    if found is None:
        raise ComponentError('unknown', f'没有登记这个扩展组件：{component_id}')
    return found


def downloadable() -> dict[str, Component]:
    """The components that can be downloaded (an entry with an archive), in ``COMPONENT_IDS`` order.

    The one rule for whether the workshop shows 扩展组件 and which cards it lists. {} (logged) when
    the lock or its override cannot be read: a broken override file must not break the workshop.
    """
    try:
        found = components()
    except Exception as exc:
        _log.warning('Optional components are not offered: %s', exc)
        return {}
    return {key: found[key] for key in COMPONENT_IDS if key in found and found[key].archive is not None}


def _read_json(path: Path, what: str):
    try:
        text = path.read_text(encoding='utf-8-sig')
    except OSError as exc:
        raise ComponentError('io', f'{what}读取失败：{path}（{exc}）') from exc
    try:
        return json.loads(text)
    except ValueError as exc:
        raise ValueError(f'{what}不是有效的 JSON：{path}（{exc}）') from exc


def _lock_entries() -> dict:
    lock = _read_json(get_runtime_paths().install_root / 'dependencies.lock.json', '依赖锁定文件')
    section = lock.get(_SECTION, {}) if isinstance(lock, dict) else None
    if not isinstance(section, dict):
        raise ValueError(f'依赖锁定文件的 {_SECTION} 一节不是对象')
    entries = dict(section)
    override = os.environ.get(LOCK_OVERRIDE_ENV, '').strip()
    if override:
        replacement = _read_json(Path(override), '扩展组件锁覆盖文件')
        if not isinstance(replacement, dict):
            raise ValueError(f'扩展组件锁覆盖文件不是对象：{override}')
        entries.update(replacement)
    return entries


def _parse(component_id: str, raw) -> Component:
    where = f'扩展组件 {component_id!r} 的登记无效'
    if not _ID.fullmatch(component_id):
        raise ValueError(f'{where}：id 只能用小写字母、数字和连字符')
    if not isinstance(raw, dict):
        raise ValueError(f'{where}：不是对象')
    text = {}
    for key in ('title', 'summary', 'version', 'license'):
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'{where}：缺少 {key}')
        text[key] = value
    if not _NAME.fullmatch(text['version']):
        raise ValueError(f'{where}：version 不能当文件夹名')
    entry = raw.get('entry', '')
    if not isinstance(entry, str) or entry and _relative_parts(entry) is None:
        raise ValueError(f'{where}：entry 必须是安装目录里的相对路径')
    entry_sha256 = raw.get('entry_sha256', '')
    if not isinstance(entry_sha256, str) or entry_sha256 and not _HEX64.fullmatch(entry_sha256):
        raise ValueError(f'{where}：entry_sha256 必须为空或是 64 位十六进制')
    archive = _parse_archive(where, raw.get('archive'))
    if archive is not None and entry and not entry_sha256:
        raise ValueError(f'{where}：有 archive 和 entry 时必须写 entry_sha256（64 位十六进制）')
    return Component(id=component_id, archive=archive, entry=entry, entry_sha256=entry_sha256.lower(), **text)


def _parse_archive(where: str, raw) -> Archive | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f'{where}：archive 不是对象')
    name, digest, size, sources = raw.get('file'), raw.get('sha256'), raw.get('size'), raw.get('sources')
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError(f'{where}：archive 缺少 file，或 file 不是单纯的文件名')
    if not isinstance(digest, str) or not _HEX64.fullmatch(digest):
        raise ValueError(f'{where}：archive 缺少 sha256（64 位十六进制）')
    if not _is_size(size) or size <= 0:
        raise ValueError(f'{where}：archive 缺少 size（正整数字节数）')
    if (not isinstance(sources, list) or not sources
            or not all(isinstance(item, str) and item.strip() for item in sources)):
        raise ValueError(f'{where}：archive 缺少 sources（网址或本机文件路径的列表）')
    return Archive(file=name, sha256=digest.lower(), size=size, sources=tuple(sources))


# ---------------------------------------------------------------- where and what

def components_root() -> Path:
    return get_runtime_paths().model_root / 'components'


def install_dir(component_id: str) -> Path:
    item = component(component_id)
    return components_root() / item.id / item.version


def _staging_dir(component_id: str) -> Path:
    return components_root() / _DOWNLOADS / component_id


def status(component_id: str) -> str:
    """'unavailable' | 'missing' | 'partial' | 'outdated' | 'ready'; sizes only, no hashing."""
    return _status(component(component_id))


def _status(item: Component) -> str:
    if item.archive is None:
        return 'unavailable'
    home = components_root() / item.id
    record = _read_record(home / _RECORD)
    if record is None:
        return 'partial' if _holds_staged_files(_staging_dir(item.id)) else 'missing'
    if not record:
        return 'partial'
    if record['version'] != item.version or record['archive_sha256'].lower() != item.archive.sha256:
        return 'outdated'
    folder = home / item.version
    for row in record['files']:
        try:
            info = os.stat(folder / row['path'])
        except OSError:
            return 'partial'
        if not stat.S_ISREG(info.st_mode) or info.st_size != row['size']:
            return 'partial'
    return 'ready'


def entry_path(component_id: str) -> Path | None:
    """The entry file, only when installed and its SHA-256 is the registered one."""
    item = component(component_id)
    if not item.entry or not item.entry_sha256 or _status(item) != 'ready':
        return None
    path = components_root() / item.id / item.version / item.entry
    try:
        digest = _file_sha256(path)
    except OSError:
        return None
    return path if digest == item.entry_sha256 else None


def installed_size(component_id: str) -> int:
    """Bytes in the component's folder (older version folders an update could not delete included), and in
    what a removal renamed aside but could not delete yet."""
    item = component(component_id)
    return _tree_size(components_root() / item.id) + sum(map(_tree_size, _set_aside_folders(item.id)))


def _read_record(path: Path) -> dict | None:
    """None when absent; {} when present but unusable."""
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}
    if (not isinstance(payload, dict) or not isinstance(payload.get('version'), str)
            or not isinstance(payload.get('archive_sha256'), str) or not isinstance(payload.get('files'), list)):
        return {}
    for row in payload['files']:
        if (not isinstance(row, dict) or not isinstance(row.get('path'), str)
                or _relative_parts(row['path']) is None or not _is_size(row.get('size'))):
            return {}
    return payload


def _holds_staged_files(staging: Path) -> bool:
    try:
        with os.scandir(staging) as entries:
            return any(entry.name != _LOCK_NAME for entry in entries)
    except OSError:
        return False


# ---------------------------------------------------------------- holders of a component's files

_holders_lock = threading.Lock()
_holders: dict[str, dict[object, Callable[[], Callable[[], None] | None]]] = {}   # component id -> {token: release}


def on_release(component_id: str, release: Callable[[], Callable[[], None] | None]) -> Callable[[], None]:
    """Have ``release()`` called before ``install`` replaces or ``remove`` deletes this component's files.

    It is called on the thread doing that, inside the component's install lock: by ``install`` once the
    archive is downloaded and unpacked, right before the swap (an update that fails before then stops
    nothing), by ``remove`` before it touches anything. It must let go of the files (end processes, close
    files) and return quickly. One that raises is logged and stops neither the others nor the install or
    removal. Returns the function that takes the registration back (harmless to call again).

    ``release()`` may return a callable (or None): it is called once that install or removal is over,
    whether it succeeded, failed or raised, still inside the lock, the last returned first. A holder that
    keeps the files free meanwhile (starts nothing new in them) stops doing so there. One that raises is
    logged the same way.
    """
    token = object()
    with _holders_lock:
        _holders.setdefault(component_id, {})[token] = release

    def unregister() -> None:
        with _holders_lock:
            registered = _holders.get(component_id)
            if registered is not None:
                registered.pop(token, None)
                if not registered:
                    del _holders[component_id]
    return unregister


@contextmanager
def _holders_let_go(item: Component):
    """Ask the holders of ``item``'s files to let go (``on_release``) and, on the way out whatever happened,
    call what they returned, the last first."""
    finishing = _release(item)
    try:
        yield
    finally:
        _finish(item, finishing)


def _release(item: Component) -> list[Callable[[], None]]:
    """Call each holder; returns the callables they returned. One warning for those that raised."""
    with _holders_lock:
        releases = list(_holders.get(item.id, {}).values())
    finishing, failures = [], []
    try:
        for release in releases:
            try:
                done = release()
            except Exception as exc:
                failures.append(exc)
            else:
                if callable(done):
                    finishing.append(done)
    except BaseException:
        _finish(item, finishing)            # interrupted: what the holders asked so far returned still runs
        raise
    _log_failures(item, failures, len(releases), 'let go of its files')
    return finishing


def _finish(item: Component, finishing: list[Callable[[], None]]) -> None:
    failures = []
    for done in reversed(finishing):
        try:
            done()
        except Exception as exc:
            failures.append(exc)
    _log_failures(item, failures, len(finishing), 'finish once the install or removal was over')


def _log_failures(item: Component, failures: list[Exception], count: int, what: str) -> None:
    if failures:
        _log.warning('Optional component %s: %d of %d holders failed to %s: %s', item.id, len(failures), count,
                     what, '; '.join(map(repr, failures)), exc_info=failures[0])


# ---------------------------------------------------------------- install and remove

def install(component_id: str, *, progress=lambda done, total: None, cancelled=lambda: False) -> None:
    """Download (or take the local file), check, unpack and record one component.

    ``progress(done, total)`` reports archive bytes; ``cancelled()`` is polled
    while downloading and unpacking. A failure never leaves ``installed.json``
    describing the new files; an older installed version is removed only after
    the new one is recorded. The holders (``on_release``) are asked to let go
    right before the new files are moved into place; what they returned is
    called right after, whether that worked or not.
    """
    item = component(component_id)
    if item.archive is None:
        raise ComponentError('unavailable', f'「{item.title}」还没有可下载的文件')
    staging = _staging_dir(item.id)
    unpack = staging / _UNPACK
    with _install_lock(item.id):
        try:
            archive_file = _fetch(item, staging, progress, cancelled)
            files = _unpack(item, archive_file, unpack, cancelled)
            with _holders_let_go(item):
                _publish(item, unpack, files)
        except ComponentError as exc:
            _discard(unpack)
            if exc.code == 'bad_archive':
                _clear_staging(staging)  # the registered archive itself is unusable: nothing to resume
            raise
        except OSError as exc:
            _discard(unpack)
            raise ComponentError('io', f'安装「{item.title}」时读写文件失败：{exc}') from exc
        _clear_staging(staging)


def remove(component_id: str) -> int:
    """Delete the component's folder and its download staging; returns the bytes freed.

    The holders (``on_release``) are asked to let go first; what they returned is called at the end, whatever
    happened. Then the folder, install record included, is renamed aside in one step and deleted. A rename
    refused (on Windows: a process still works in the folder or has a file in it open) changes nothing: the
    component reads as before and ``ComponentError('io')`` says so, so trying again later works. What cannot be deleted once renamed aside stays there, counted by
    ``installed_size``, and is deleted at the next install or removal; this one ends with
    ``ComponentError('io')`` too.
    """
    item = component(component_id)
    home = components_root() / item.id
    staging = _staging_dir(item.id)
    with _install_lock(item.id), _holders_let_go(item):
        freed = _tree_size(home) + _tree_size(staging) + sum(map(_tree_size, _set_aside_folders(item.id)))
        try:
            if os.path.lexists(home):
                _set_aside(home, item.id)
            _clear_staging(staging, strict=True)
        except OSError as exc:
            raise ComponentError('io', f'删除「{item.title}」失败：{exc}') from exc
        finally:
            left = _sweep(item.id)
        if left:
            raise ComponentError('io', f'「{item.title}」有文件没能删掉，下次安装或删除时再删：{left[0]}')
    return freed


def _fetch(item: Component, staging: Path, progress, cancelled) -> Path:
    """The verified archive: a matching local source as it is, else a download."""
    archive = item.archive
    problems = []
    urls = []
    for source in archive.sources:
        if source.lower().startswith(('http://', 'https://')):
            urls.append(source)
            continue
        local = get_runtime_paths().install_root / source       # an absolute path stays itself
        try:
            if local.is_absolute() and local.is_file() and _matches(local, archive):
                progress(archive.size, archive.size)
                return local
        except OSError as exc:
            problems.append(f'{source}：{exc}')
            continue
        problems.append(f'{source}：文件不存在，或大小、SHA-256 与登记不符')
    if not urls:
        raise ComponentError('download_failed', f'无法取得「{item.title}」：' + '；'.join(problems))
    if cancelled():
        raise ComponentError('cancelled', _CANCELLED)
    return _download(item, staging, urls, progress, cancelled)


def _download(item: Component, staging: Path, urls: list[str], progress, cancelled) -> Path:
    """Run scripts/download_file_fast.py the way repository_download._download_direct does."""
    from ..repository_download import MainRuntimeMissing, downloader_command
    from ..runtime_paths import detect_install_root
    from ..system.processes import run_hidden_subprocess

    archive = item.archive
    target = staging / archive.file
    root = detect_install_root()
    try:
        command = downloader_command(root)
    except MainRuntimeMissing as exc:
        raise ComponentError('download_failed', str(exc)) from None
    for url in urls:
        command += ['--url', url]
    command += ['--out', str(target), '--source-mode', 'AUTO', '--sha256', archive.sha256,
                '--resume-root', str(staging)]
    process = run_hidden_subprocess(
        command, purpose='optional component download', runner=subprocess.Popen, cwd=str(root),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
    lines: queue.Queue = queue.Queue()

    def pump():
        try:
            for line in process.stdout:
                lines.put(line)
        except (OSError, ValueError):
            pass
        finally:
            lines.put(None)

    reader = threading.Thread(target=pump, name='optional-component-download', daemon=True)
    reader.start()
    recent: deque = deque(maxlen=12)
    failure: dict = {}
    try:
        started = heard = time.monotonic()
        while True:
            if cancelled():
                raise ComponentError('cancelled', '已取消安装；已下载的部分会保留，下次接着下载')
            now = time.monotonic()
            if now - heard > _SILENCE_LIMIT or now - started > _TIME_LIMIT:
                raise ComponentError('download_failed', '下载进程超过 150 秒没有反馈或超过 6 小时；已下载的部分会保留')
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                break
            heard = time.monotonic()
            marker, _, payload = line.partition(' ')
            if marker == '[2BYTEASR_PROGRESS]':
                try:
                    report = json.loads(payload)
                    done, total = int(report['downloaded']), int(report['total'])
                except (ValueError, KeyError, TypeError):
                    continue
                progress(done, total)
            elif marker == '[2BYTEASR_ERROR]':
                try:
                    failure = json.loads(payload)
                except ValueError:
                    pass
            elif line.strip():
                recent.append(redact(line.rstrip()))
        try:
            returncode = process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            raise ComponentError('download_failed', '下载进程结束输出后没有退出') from None
    finally:
        if process.poll() is None:
            process.kill()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        reader.join(timeout=5)
        process.stdout.close()
    if returncode != 0:
        if isinstance(failure, dict) and failure.get('category') == 'checksum':
            _clear_staging(staging)  # wrong bytes from every source: nothing worth resuming
        detail = str((failure.get('detail') if isinstance(failure, dict) else '') or '\n'.join(recent))
        raise ComponentError('download_failed', f'下载「{item.title}」失败：{detail}')
    try:
        verified = _matches(target, archive)
    except OSError:
        verified = False
    if not verified:
        _clear_staging(staging)
        raise ComponentError('download_failed', f'下载的「{item.title}」与登记的大小或 SHA-256 不符')
    progress(archive.size, archive.size)
    return target


def _unpack(item: Component, archive_file: Path, unpack: Path, cancelled) -> list[dict]:
    """Check every member against the rules and the manifest, and the manifest's entry file against the
    registered ``entry_sha256``, then unpack into ``unpack``."""
    _discard(unpack)
    unpack.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive_file) as bundle:
            members = _checked_members(bundle, unpack)
            listed = _read_manifest(bundle, item)
            if set(members) != set(listed):
                extra = sorted(set(members) - set(listed))
                absent = sorted(set(listed) - set(members))
                raise _bad(f'压缩包里的文件与 manifest.json 不一致（多出 {extra}，缺少 {absent}）')
            if item.entry and item.entry not in listed:
                raise _bad(f'manifest.json 里没有登记的入口文件 {item.entry}')
            if item.entry and listed[item.entry][1] != item.entry_sha256:
                raise _bad(f'manifest.json 里入口文件 {item.entry} 的 SHA-256 与登记的不同')
            files = []
            for path in sorted(listed):
                if cancelled():
                    raise ComponentError('cancelled', _CANCELLED)
                size, digest = listed[path]
                _extract(bundle, members[path], unpack.joinpath(*path.split('/')), path, size, digest)
                files.append({'path': path, 'size': size, 'sha256': digest})
    except ComponentError:
        raise
    except (zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error, RuntimeError) as exc:
        raise _bad(f'压缩包已损坏或格式不受支持：{exc}') from exc
    return files


def _checked_members(bundle: zipfile.ZipFile, unpack: Path) -> dict[str, zipfile.ZipInfo]:
    """Refuse links, absolute or parent paths, escapes and clashes; files other than the manifest."""
    root = unpack.resolve()
    files: dict[str, zipfile.ZipInfo] = {}
    seen: set[str] = set()
    folders: set[str] = set()
    for info in bundle.infolist():
        name = info.filename
        if stat.S_ISLNK(info.external_attr >> 16):
            raise _bad(f'压缩包里有符号链接：{name}')
        parts = _relative_parts(name[:-1] if info.is_dir() else name)
        if parts is None or not unpack.joinpath(*parts).resolve().is_relative_to(root):
            raise _bad(f'压缩包里有不安全的路径：{name}')
        key = '/'.join(parts).casefold()
        if key in seen:
            raise _bad(f'压缩包里有重名的成员：{name}')
        seen.add(key)
        folders.update('/'.join(parts[:index]).casefold() for index in range(1, len(parts)))
        if not info.is_dir():
            files['/'.join(parts)] = info
    if folders & {path.casefold() for path in files}:
        raise _bad('压缩包里有同名的文件和文件夹')
    files.pop(_MANIFEST, None)
    return files


def _read_manifest(bundle: zipfile.ZipFile, item: Component) -> dict[str, tuple[int, str]]:
    try:
        info = bundle.getinfo(_MANIFEST)
    except KeyError:
        raise _bad('压缩包根目录没有 manifest.json') from None
    if info.file_size > _MANIFEST_LIMIT:
        raise _bad('manifest.json 过大')
    try:
        payload = json.loads(bundle.read(info).decode('utf-8-sig'))
    except ValueError as exc:
        raise _bad(f'manifest.json 不是有效的 JSON：{exc}') from exc
    if not isinstance(payload, dict) or not isinstance(payload.get('files'), list):
        raise _bad('manifest.json 缺少 files 列表')
    if payload.get('id') != item.id or payload.get('version') != item.version:
        raise _bad(f'manifest.json 写的是 {payload.get("id")} {payload.get("version")}，'
                   f'登记的是 {item.id} {item.version}')
    listed: dict[str, tuple[int, str]] = {}
    for row in payload['files']:
        path = row.get('path') if isinstance(row, dict) else None
        size = row.get('size') if isinstance(row, dict) else None
        digest = row.get('sha256') if isinstance(row, dict) else None
        if (not isinstance(path, str) or path in listed or not _is_size(size)
                or not isinstance(digest, str) or not _HEX64.fullmatch(digest)):
            raise _bad('manifest.json 的 files 里有无效或重复的条目')
        listed[path] = (size, digest.lower())
    return listed


def _extract(bundle: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path, name: str, size: int, digest: str):
    if info.file_size != size:
        raise _bad(f'{name} 的大小与 manifest.json 不符')
    target.parent.mkdir(parents=True, exist_ok=True)
    hasher = hashlib.sha256()
    written = 0
    with bundle.open(info) as stream, open(target, 'xb') as sink:
        while block := stream.read(_BLOCK):
            written += len(block)
            if written > size:
                raise _bad(f'{name} 比 manifest.json 写的大')
            hasher.update(block)
            sink.write(block)
    if written != size or hasher.hexdigest() != digest:
        raise _bad(f'{name} 的 SHA-256 与 manifest.json 不符')


def _publish(item: Component, unpack: Path, files: list[dict]) -> None:
    """Rename the checked files into place, record them, then drop other versions and what a removal set
    aside. A folder that cannot be deleted then (still in use) is logged and left where it is, counted by
    ``installed_size``, and tried again at the next install or removal."""
    home = components_root() / item.id
    target = home / item.version
    record = home / _RECORD
    home.mkdir(parents=True, exist_ok=True)
    if target.exists():
        record.unlink(missing_ok=True)  # never let the record describe a folder being replaced
        shutil.rmtree(target)
    os.replace(unpack, target)
    payload = {
        'version': item.version,
        'archive_sha256': item.archive.sha256,
        'files': files,
        'installed_at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
    }
    temporary = home / (_RECORD + '.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    os.replace(temporary, record)
    left = []
    for child in home.iterdir():
        if child.is_dir() and child.name != item.version:
            shutil.rmtree(child, ignore_errors=True)
            if os.path.lexists(child):
                left.append(child)
    left += _sweep(item.id)
    if left:
        _log.warning('Optional component %s: could not delete %s yet; tried again at its next install or removal',
                     item.id, ', '.join(map(str, left)))


def _set_aside_folders(component_id: str) -> list[Path]:
    """The component's folders that removals renamed aside and could not delete (yet)."""
    prefix = f'.{component_id}{_REMOVING}'
    try:
        with os.scandir(components_root()) as entries:
            return [Path(entry.path) for entry in entries if entry.name.startswith(prefix)]
    except OSError:
        return []


def _set_aside(home: Path, component_id: str) -> None:
    """Rename ``home`` to a fresh ``.<id>.removing<n>`` beside it; OSError, with nothing moved, when refused."""
    index = 0
    while os.path.lexists(aside := home.parent / f'.{component_id}{_REMOVING}{index}'):
        index += 1
    os.rename(home, aside)


def _sweep(component_id: str) -> list[Path]:
    """Delete as much as can be of what removals set aside; returns the folders still there."""
    left = []
    for folder in _set_aside_folders(component_id):
        shutil.rmtree(folder, ignore_errors=True)
        if os.path.lexists(folder):
            left.append(folder)
    return left


# ---------------------------------------------------------------- the per-component lock

@contextmanager
def _install_lock(component_id: str):
    """OS lock on ``.downloads/<id>/.install.lock``; held elsewhere -> ComponentError('busy').

    The lock file is deleted afterwards when nothing else is staged.
    """
    path = _staging_dir(component_id) / _LOCK_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(path, 'a+b')
    except OSError as exc:
        raise ComponentError('io', f'无法创建安装锁：{path}（{exc}）') from exc
    acquired = False
    try:
        acquired = _try_lock(handle, path)
        if not acquired:
            raise ComponentError('busy', '这个扩展组件正在安装或删除，请等它结束')
        try:
            yield
        finally:
            _drop_lock_file(path)  # POSIX: unlink while still holding it (Windows refuses: still open)
            _unlock(handle)
    finally:
        handle.close()
        if acquired:
            _drop_lock_file(path)


def _try_lock(handle, path: Path) -> bool:
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    try:
        # The holder before us may have deleted the file we opened.
        same = os.path.samestat(os.fstat(handle.fileno()), os.stat(path))
    except OSError:
        same = False
    if not same:
        _unlock(handle)
    return same


def _unlock(handle) -> None:
    try:
        handle.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_UN)
    except OSError:
        pass


def _drop_lock_file(path: Path) -> None:
    staging = path.parent
    try:
        with os.scandir(staging) as entries:
            if any(entry.name != _LOCK_NAME for entry in entries):
                return
        path.unlink(missing_ok=True)
        staging.rmdir()
        staging.parent.rmdir()  # .downloads, when no other component is staged
    except OSError:
        pass


# ---------------------------------------------------------------- small helpers

def _bad(message: str) -> ComponentError:
    return ComponentError('bad_archive', message)


def _is_size(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _relative_parts(name: str) -> list[str] | None:
    """Parts of a plain relative ``a/b/c`` path, or None for anything else."""
    if not name or '\\' in name or ':' in name or '\x00' in name or name.startswith('/'):
        return None
    parts = name.split('/')
    if any(part in ('', '.', '..') for part in parts):
        return None
    return parts


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        while block := stream.read(_BLOCK):
            digest.update(block)
    return digest.hexdigest()


def _matches(path: Path, archive: Archive) -> bool:
    return path.stat().st_size == archive.size and _file_sha256(path) == archive.sha256


def _tree_size(folder: Path) -> int:
    total = 0
    for directory, _folders, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(directory, name)).st_size
            except OSError:
                continue
    return total


def _discard(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def _clear_staging(staging: Path, *, strict: bool = False) -> None:
    """Empty the staging folder except the lock file (held by the caller)."""
    try:
        with os.scandir(staging) as found:
            entries = list(found)
    except FileNotFoundError:
        return
    except OSError:
        if strict:
            raise
        return
    for entry in entries:
        if entry.name == _LOCK_NAME:
            continue
        try:
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.unlink(entry.path)
        except OSError:
            if strict:
                raise
