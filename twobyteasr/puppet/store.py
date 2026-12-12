"""Content-addressed puppet documents and their textures.

The library under the studio data folder is flat: ``<library>/<sha>.2bpuppet.json``
and ``<library>/textures/<sha>.png``.  A project carries copies of what it uses
under ``<project folder>/puppets/`` with the same names, so a project moved to
another computer still opens; ``backup/*.previous.2byteproj`` and recovery
points in the project's own ``autosave/`` share the project folder's copies.  A
document's sha is :func:`document.digest` of its content and the stored file
holds exactly those canonical bytes, so a file name always says what the file
must contain, and a file is never rewritten in place.

A library file's mtime is when it was last used (read, adopted, or kept by
:func:`prune`), refreshed at most once a day.  ``<library>/<sha>.keep`` is the
keep marker of a document whose copy into a project folder failed: the library
may hold the only copy, so :func:`prune` leaves it and its textures alone.  The
marker is a JSON list of the (normalised) project folders that still lack the
document, so it survives a restart; an export into a listed folder takes that
folder off, and the marker goes with the last one.  A marker that cannot be
read (an empty one from an earlier build, a damaged one) keeps the document for
folders nobody knows and is never removed by an export.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterable, Mapping
from pathlib import Path

from ..storage.atomic_files import write_bytes_atomic
from .document import SHA256, canonical_bytes, digest, validate

DOC_SUFFIX = '.2bpuppet.json'
KEEP_SUFFIX = '.keep'
PROJECT_FOLDER = 'puppets'
TEXTURE_FOLDER = 'textures'
_USED_REFRESH_SECONDS = 86400
_HEX_RUN = re.compile(r'(?<![0-9a-fA-F])[0-9a-f]{64}(?![0-9a-fA-F])')
# Recovery point names: projects.studio_project._autosave_path_for_identity / autosave_path (24 hex),
# with session_autosave_path's ".<session>" (the Studio's is uuid4().hex).
_RECOVERY_POINT = re.compile(r'[0-9a-f]{24}(\.[A-Za-z0-9]+)?\.2byteproj')
_log = logging.getLogger(__name__)


class PuppetStoreError(RuntimeError):
    """``code`` is 'missing' or 'corrupt'."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def library_root() -> Path:
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / 'puppet-docs'


def _is_sha(value) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def _doc_file(folder: Path, sha: str) -> Path:
    return folder / f'{sha}{DOC_SUFFIX}'


def _texture_file(folder: Path, sha: str) -> Path:
    return folder / TEXTURE_FOLDER / f'{sha}.png'


def _file_sha(path: Path) -> str | None:
    try:
        hasher = hashlib.sha256()
        with open(path, 'rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                hasher.update(block)
        return hasher.hexdigest()
    except OSError:
        return None


# (path, size, mtime_ns) -> whether that file hashes to the sha in its name.
_TEXTURE_CHECKS: dict[tuple[str, int, int], bool] = {}
_TEXTURE_CHECKS_MAX = 512


def _texture_intact(path: Path, sha: str) -> bool | None:
    """Whether ``path`` hashes to ``sha``, None when absent or unreadable; an unchanged file is hashed once."""
    try:
        info = path.stat()
    except OSError:
        return None
    key = (str(path), info.st_size, info.st_mtime_ns)
    known = _TEXTURE_CHECKS.get(key)
    if known is not None:
        return known
    actual = _file_sha(path)
    if actual is None:
        return None
    if len(_TEXTURE_CHECKS) >= _TEXTURE_CHECKS_MAX:
        _TEXTURE_CHECKS.clear()
    _TEXTURE_CHECKS[key] = intact = actual == sha
    return intact


def _touch(path: Path) -> None:
    """Mark a file that was asked for again as recent, so :func:`prune` keeps it."""
    try:
        os.utime(path)
    except OSError:
        pass


def _mark_used(path: Path) -> None:
    """Restart the retention of a library file used now; a file used within the last day is left alone."""
    try:
        if path.stat().st_mtime < time.time() - _USED_REFRESH_SECONDS:
            os.utime(path)
    except OSError:
        pass


def _mark_document_used(doc: Mapping, sha: str, library: Path) -> None:
    _mark_used(_doc_file(library, sha))
    for texture in doc['textures']:
        _mark_used(_texture_file(library, texture['sha256']))


def _load(path: Path, sha: str) -> dict | None:
    """The parsed document at ``path``, None when it cannot be read; raises 'corrupt' when it does not hash to ``sha``."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    try:
        data = json.loads(raw.decode('utf-8'))
        intact = isinstance(data, dict) and digest(data) == sha
    except ValueError:  # undecodable text, broken JSON, values JSON cannot hold
        intact = False
    if not intact:
        raise PuppetStoreError('corrupt', f'木偶文档 {sha} 已损坏：内容与文件名里的校验值不符（{path}）')
    return data


def _copy_texture(sha: str, source: Path, target: Path) -> None:
    """Give ``target`` the texture from ``source`` unless it already holds an intact copy."""
    destination = _texture_file(target, sha)
    if _texture_intact(destination, sha):
        return
    png = _texture_file(source, sha).read_bytes()
    if hashlib.sha256(png).hexdigest() != sha:
        raise PuppetStoreError('corrupt', f'木偶贴图 {sha} 已损坏（{_texture_file(source, sha)}）')
    write_bytes_atomic(destination, png)


def _adopt(doc: dict, sha: str, project_folder: Path) -> None:
    """Copy a project's document and its textures into the library when the library lacks them.

    Either way the library's copy counts as used now."""
    library = library_root()
    target = _doc_file(library, sha)
    raw = canonical_bytes(doc)
    try:
        same = target.read_bytes() == raw
    except OSError:
        same = False
    if not same:
        try:
            for texture in doc['textures']:
                try:
                    _copy_texture(texture['sha256'], project_folder / PROJECT_FOLDER, library)
                except (OSError, PuppetStoreError) as exc:
                    _log.warning('木偶贴图 %s 没能从工程拷进文档库：%s', texture['sha256'], exc)
            write_bytes_atomic(target, raw)
        except OSError as exc:
            _log.warning('木偶文档 %s 没能从工程拷进文档库：%s', sha, exc)
    _mark_document_used(doc, sha, library)


def put_document(data: Mapping) -> str:
    """Validate and store ``data``; an intact file of the same content is kept as it is.  Returns its sha."""
    doc = validate(data)
    raw = canonical_bytes(doc)
    sha = hashlib.sha256(raw).hexdigest()
    path = _doc_file(library_root(), sha)
    try:
        same = path.read_bytes() == raw
    except OSError:
        same = False
    if same:
        _touch(path)
    else:
        write_bytes_atomic(path, raw)
    return sha


def get_document(doc_sha: str, *, project_folder: Path | None = None) -> dict:
    """The project folder's copy first, then the library's; a copy that does not hash to ``doc_sha`` is skipped."""
    if not _is_sha(doc_sha):
        raise PuppetStoreError('missing', f'找不到木偶文档 {doc_sha!r}：不是 64 位十六进制校验值')
    places = [(_doc_file(Path(project_folder) / PROJECT_FOLDER, doc_sha), True)] if project_folder is not None else []
    places.append((_doc_file(library_root(), doc_sha), False))
    damaged = None
    for path, in_project in places:
        try:
            data = _load(path, doc_sha)
        except PuppetStoreError as exc:
            damaged = exc
            continue
        if data is None:
            continue
        doc = validate(data)
        if in_project:
            _adopt(doc, doc_sha, Path(project_folder))
        else:
            _mark_document_used(doc, doc_sha, path.parent)
        return doc
    if damaged is not None:
        raise damaged
    raise PuppetStoreError('missing', f'找不到木偶文档 {doc_sha}：工程文件夹和木偶文档库里都没有')


def put_texture(png: bytes) -> str:
    raw = bytes(png)
    sha = hashlib.sha256(raw).hexdigest()
    path = _texture_file(library_root(), sha)
    if _file_sha(path) == sha:
        _touch(path)
    else:
        write_bytes_atomic(path, raw)
    return sha


def texture_path(texture_sha: str, *, project_folder: Path | None = None) -> Path:
    """An intact copy of the texture: the project folder's first, then the library's; damaged copies are skipped."""
    damaged = None
    if _is_sha(texture_sha):
        folders = [Path(project_folder) / PROJECT_FOLDER] if project_folder is not None else []
        for folder in (*folders, library_root()):
            path = _texture_file(folder, texture_sha)
            intact = _texture_intact(path, texture_sha)
            if intact:
                return path
            if intact is False:
                damaged = path
    if damaged is not None:
        raise PuppetStoreError('corrupt', f'木偶贴图 {texture_sha} 已损坏：内容与文件名里的校验值不符（{damaged}）')
    raise PuppetStoreError('missing', f'找不到木偶贴图 {texture_sha!r}：工程文件夹和木偶文档库里都没有')


def project_folder_for(project_path: Path | str | None) -> Path | None:
    """The folder whose ``puppets/`` belongs to a project file; backups and the project's own
    ``autosave/`` recovery points share their project's (a user's project that merely sits in a
    folder named ``autosave`` keeps that folder)."""
    if project_path is None:
        return None
    path = Path(project_path)
    if path.parent.name == 'backup' and path.name.endswith('.previous.2byteproj'):
        return path.parent.parent
    if path.parent.name == 'autosave' and _RECOVERY_POINT.fullmatch(path.name):
        return path.parent.parent
    return path.parent


def _export(sha: str, target: Path) -> None:
    if not _is_sha(sha):
        raise PuppetStoreError('missing', f'找不到木偶文档 {sha!r}：不是 64 位十六进制校验值')
    destination = _doc_file(target, sha)
    try:
        existing = _load(destination, sha)
    except PuppetStoreError:
        existing = None
    doc = get_document(sha) if existing is None else validate(existing)
    library = library_root()
    for texture in doc['textures']:
        _copy_texture(texture['sha256'], library, target)
    if existing is None:
        write_bytes_atomic(destination, canonical_bytes(doc))


# Project folder (normalized) -> shas its latest export could not write; no entry once one fully succeeds.
_EXPORT_FAILURES: dict[str, tuple[str, ...]] = {}
# Held around _EXPORT_FAILURES and around every read-change-write of a keep marker.
_LOCK = threading.Lock()


def _folder_key(folder: Path | str) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(folder)))


def _listed_folders(raw: bytes) -> list[str] | None:
    """The folder keys a keep marker lists, None when it cannot be read as such a list."""
    try:
        folders = json.loads(raw.decode('utf-8'))
    except ValueError:  # undecodable text or broken JSON; an empty marker of an earlier build
        return None
    if not isinstance(folders, list) or not all(isinstance(folder, str) and folder for folder in folders):
        return None
    return folders


def _keep_marker(sha: str, folder: str, *, failed: bool) -> None:
    """Add ``folder`` to the folders the document's keep marker lists (``failed``), or take it off.

    A new marker is only written while the library holds the document.  The
    marker goes when no folder is left; one that cannot be read stays as it is."""
    library = library_root()
    marker = library / f'{sha}{KEEP_SUFFIX}'
    with _LOCK:
        try:
            try:
                raw = marker.read_bytes()
            except FileNotFoundError:
                if failed and _doc_file(library, sha).is_file():
                    write_bytes_atomic(marker, json.dumps([folder], ensure_ascii=False).encode('utf-8'))
                return
            folders = _listed_folders(raw)
            if folders is None:
                return                                # it keeps the document for folders nobody knows
            if failed:
                if folder not in folders:
                    write_bytes_atomic(marker, json.dumps([*folders, folder], ensure_ascii=False).encode('utf-8'))
                return
            rest = [listed for listed in folders if listed != folder]
            if not rest:
                marker.unlink(missing_ok=True)
            elif len(rest) != len(folders):
                write_bytes_atomic(marker, json.dumps(rest, ensure_ascii=False).encode('utf-8'))
        except OSError as exc:
            _log.warning('木偶文档 %s 的保留标记没能更新：%s', sha, exc)


def export_to_project(doc_shas: Iterable[str], project_folder: Path) -> list[str]:
    """Copy documents and their textures into the project folder.  Returns the shas that could not be written.

    The result is recorded for the folder (:func:`export_failures`).  A failed
    document's keep marker lists this folder, so the library keeps it until an
    export of it into this folder succeeds, also after a restart."""
    target = Path(project_folder) / PROJECT_FOLDER
    key = _folder_key(project_folder)
    failed = []
    for sha in dict.fromkeys(doc_shas):
        try:
            _export(sha, target)
        except (OSError, ValueError, PuppetStoreError) as exc:
            _log.warning('木偶文档 %s 没能写进工程文件夹 %s：%s', sha, target, exc)
            failed.append(sha)
            if _is_sha(sha):
                _keep_marker(sha, key, failed=True)
        else:
            _keep_marker(sha, key, failed=False)
    with _LOCK:
        if failed:
            _EXPORT_FAILURES[key] = tuple(failed)
        else:
            _EXPORT_FAILURES.pop(key, None)
    return failed


def export_failures(project_folder: Path | str | None) -> tuple[str, ...]:
    """The shas the latest export into ``project_folder`` could not write in this run, empty when none."""
    if project_folder is None:
        return ()
    key = _folder_key(project_folder)
    with _LOCK:
        return _EXPORT_FAILURES.get(key, ())


def adopt_from_project(doc_shas: Iterable[str], project_folder: Path) -> None:
    """Copy into the library the documents the project folder has and the library lacks."""
    folder = Path(project_folder)
    for sha in dict.fromkeys(doc_shas):
        if not _is_sha(sha):
            continue
        try:
            data = _load(_doc_file(folder / PROJECT_FOLDER, sha), sha)
            if data is not None:
                _adopt(validate(data), sha, folder)
        except (ValueError, PuppetStoreError) as exc:
            _log.warning('工程里的木偶文档 %s 没有拷进文档库：%s', sha, exc)


def shas_in_text(text: str, folder: Path | None = None) -> set[str]:
    """64-hex runs in ``text`` that name a document stored in the library, or in ``folder``'s ``puppets/``."""
    root = library_root() if folder is None else Path(folder) / PROJECT_FOLDER
    return {sha for sha in set(_HEX_RUN.findall(text)) if _doc_file(root, sha).is_file()}


def prune(keep: set[str], *, days: float) -> list[Path]:
    """Delete library documents unused for ``days`` that are neither in ``keep`` nor kept by a keep marker,
    then textures no remaining document uses.

    Documents in ``keep`` and their textures count as used now.  Textures are
    also subject to the age limit.  If a remaining document cannot be read, no
    texture is deleted this time.
    """
    root = library_root()
    cutoff = time.time() - days * 86400
    kept = {path.name[:-len(KEEP_SUFFIX)] for path in root.glob(f'*{KEEP_SUFFIX}')}
    removed, remaining = [], []
    for path in sorted(root.glob(f'*{DOC_SUFFIX}')):
        sha = path.name[:-len(DOC_SUFFIX)]
        if not _is_sha(sha):
            continue
        if sha in keep:
            _mark_used(path)
        elif sha not in kept:
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed.append(path)
                    continue
            except OSError:
                pass
        remaining.append(path)
    referenced, unreadable = set(), False
    for path in remaining:
        try:
            textures = {texture['sha256'] for texture in json.loads(path.read_bytes())['textures']}
        except (OSError, ValueError, LookupError, TypeError) as exc:
            _log.warning('木偶文档 %s 读不出来，这次不清理贴图：%s', path.name, exc)
            unreadable = True
            continue
        referenced |= textures
        if path.name[:-len(DOC_SUFFIX)] in keep:
            for texture_sha in textures:
                if _is_sha(texture_sha):
                    _mark_used(_texture_file(root, texture_sha))
    if unreadable:
        return removed
    for path in sorted((root / TEXTURE_FOLDER).glob('*.png')):
        if not _is_sha(path.stem) or path.stem in referenced:
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed.append(path)
        except OSError:
            pass
    return removed
