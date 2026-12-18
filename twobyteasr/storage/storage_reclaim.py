"""Conservative gates for indexed local derivatives and stale index records."""
from __future__ import annotations

import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import re
import time

from .storage_media_preservation import _checked, _hash_file, _read_json


def missing(path):
    """Absence is distinct from a permissions failure or a sharing violation."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        pass
    return False


def forget(service, limit, cancel, batch_size, missing_paths):
    from .storage_service import _alive, safe_path, _TOUCH_LOCK, _UNTRACKED_ACTIVE
    if not service.db_path.is_file() or (limit is not None and limit <= 0):
        return 0
    size = max(1, min(512, int(batch_size)))
    explicit = iter(missing_paths) if missing_paths is not None else None
    count = cursor = 0
    with service._db() as db:
        ceiling = db.execute('SELECT max(rowid) FROM entries').fetchone()[0] or 0
        while not cancel.is_set() and not service.busy():
            if explicit is None:
                rows = db.execute('SELECT rowid,path,used FROM entries WHERE rowid>? AND rowid<=? '
                                  'ORDER BY rowid LIMIT ?', (cursor, ceiling, size)).fetchall()
                if not rows:
                    break
                cursor = rows[-1][0]
            else:
                keys = [str(p) for p in islice(explicit, size)]
                if not keys:
                    break
                marks = ','.join('?' for _ in keys)
                rows = db.execute(f'SELECT rowid,path,used FROM entries WHERE path IN ({marks})', keys).fetchall()
            # Keep filesystem traversal and parent checks outside the write lock.
            absent = []
            parents = {}
            for key, path, used in rows:
                if cancel.is_set():
                    return count
                if not isinstance(path, str) or not path or not missing(path):
                    continue
                parent = Path(path).parent
                if parent not in parents:
                    parents[parent] = safe_path(path, service.roots)
                if parents[parent] and os.path.abspath(path) == path:
                    absent.append((key, path, used))
            if not absent or cancel.is_set() or service.busy():
                continue
            with db:
                db.execute('BEGIN IMMEDIATE')
                for key, path, used in absent:
                    if cancel.is_set() or service.busy():
                        return count
                    owners = db.execute('SELECT owner FROM leases WHERE path=?', (path,))
                    if any(_alive(owner) for owner, in owners):
                        continue
                    with _TOUCH_LOCK:
                        if _UNTRACKED_ACTIVE.get(path):
                            continue
                    if not missing(path):
                        continue
                    removed = db.execute('DELETE FROM entries WHERE rowid=? AND path=? AND used IS ?',
                                         (key, path, used)).rowcount
                    if removed:
                        db.execute('DELETE FROM leases WHERE path=?', (path,))
                        count += removed
                        if limit is not None and count >= limit:
                            return count
    return count


def known_derivative(paths, item):
    path = Path(item.path)
    studio = paths.user_data_root / 'SubtitleStudioPreview'
    if item.category == 'thumbnail' and item.producer == 'video_filmstrip':
        return path.parent == studio / 'filmstrip-v3' and bool(re.fullmatch(
            r'[0-9a-f]{24}(?:-missing)?-t\d+-\d+x72-lod\d+-srgb3\.(jpg|json)', path.name))
    if item.category == 'waveform' and item.producer == 'waveform_cache':
        return (path.parent.parent == studio / 'waveform-cache'
                and bool(re.fullmatch(r'[0-9a-f]{32}(?:-a\d+)?', path.parent.name))
                and bool(re.fullmatch(r'metadata\.json|(?:lod\d+|outline)\.f32', path.name)))
    if item.category == 'audio' and item.producer == 'cache_shared_audio':
        return (path.parent.parent == paths.cache_root and path.name in {'audio_meta.json', 'audio_16k.npy'}
                and bool(re.fullmatch(r'[0-9a-f]{24}', path.parent.name)))
    return False


def expired_derivative(paths, item, cutoff):
    return (item.category in {'thumbnail', 'waveform', 'audio'} and item.rebuild == 'local'
            and item.last_used is not None and 0 < item.last_used < cutoff
            and len(item.identity) == 4 and 0 < item.identity[3] < cutoff * 1e9
            and item.source and Path(item.source).is_absolute() and known_derivative(paths, item))


def remove_leaf(db, paths, roots, item, dependency):
    """Only after deleting an owned file. Never recurse or infer ownership from a name alone."""
    from .storage_service import safe_path, _TOUCH_LOCK, _UNTRACKED_ACTIVE
    ocr = (item.category == 'thumbnail' and item.producer == 'visual_ocr'
           and Path(item.path).parent.parent == paths.cache_root / 'visual-ocr-v1'
           and re.fullmatch('[a-f0-9]{64}', Path(item.path).parent.name))
    if not ocr and (item.category not in {'waveform', 'audio'} or not known_derivative(paths, item)):
        return False
    folder = Path(item.path).parent
    if not safe_path(folder, roots) or dependency(folder):
        return False
    with _TOUCH_LOCK:
        if any(Path(p).is_relative_to(folder) for p in _UNTRACKED_ACTIVE):
            return False
    if any(Path(p).is_relative_to(folder) for p, in db.execute('SELECT path FROM leases')):
        return False
    try:
        folder.rmdir()
        return True
    except OSError:
        return False


def _audio_key(meta, source, deadline, cancel):
    data, receipt = _read_json(meta, cancel, deadline, 65536)
    identity = data['identity']
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()
    if (data['schema'] != 3 or data['sample_rate'] != 16000 or data['dependency_hash'] != key
            or meta.parent.name != key[:24] or Path(identity['path']) != Path(source)
            or not re.fullmatch('[0-9a-f]{64}', identity['sha256']) or identity['size'] <= 0):
        raise ValueError('识别音频凭据不一致')
    return (identity['sha256'], identity['size']), receipt


def audio_backups(service, items, cutoff, cancel):
    """Match another indexed source by full content, never by filename or cached digest alone."""
    pending = {}
    backups = {}
    deadline = time.monotonic() + 20
    errors = (OSError, ValueError, KeyError, TypeError, OverflowError)
    for item in items:
        if item.category != 'audio' or not expired_derivative(service.paths, item, cutoff):
            continue
        if cancel.is_set() or service.busy() or time.monotonic() >= deadline:
            return {}
        if not missing(item.source):
            continue
        meta = Path(item.path).with_name('audio_meta.json')
        try:
            key, receipt = _audio_key(meta, item.source, deadline, cancel)
            pending.setdefault(key, {})[meta] = receipt
        except errors:
            continue
    if not pending:
        return {}
    with service._db() as db:
        rows = db.execute("SELECT path,source FROM entries WHERE producer='cache_shared_audio' "
                          "AND category='audio' AND rebuild='local' AND protected=''").fetchall()
    for path, source in rows:
        if not pending or cancel.is_set() or time.monotonic() >= deadline or service.busy():
            break
        meta = Path(path)
        if meta.name != 'audio_meta.json' or meta.parent.parent != service.paths.cache_root:
            continue
        try:
            source = Path(source)
            if not source.is_absolute() or '..' in source.parts or any(source.is_relative_to(root) for root in service.roots):
                continue
            key, _ = _audio_key(meta, source, deadline, cancel)
            if key not in pending:
                continue
            identity = _checked(source)
            if identity[2] == key[1] and _hash_file(source, identity, lambda: cancel.is_set() or service.busy(), deadline) == key[0]:
                for old, receipt in pending.pop(key).items():
                    backups[old] = (receipt, source, identity)
        except errors:
            continue
    return backups


def disposable(paths, item, cutoff, backups):
    if not expired_derivative(paths, item, cutoff) or not missing(item.source):
        return False
    if item.category != 'audio':
        return True
    path = Path(item.path)
    meta = path.with_name('audio_meta.json')
    try:
        receipt, source, identity = backups[meta]
        if _checked(meta) != receipt or _checked(source) != identity:
            return False
        if path == meta:
            return missing(meta.with_name('audio_16k.npy'))
        # Never treat an unrelated replacement in the old slot as PCM.
        import numpy.lib.format as fmt
        with path.open('rb') as stream:
            version = fmt.read_magic(stream)
            if version != (1, 0):
                return False
            shape, fortran, dtype = fmt.read_array_header_1_0(stream, max_header_size=8192)
            return (not fortran and len(shape) == 1 and dtype.str == '<f4'
                    and stream.tell() + shape[0] * dtype.itemsize == item.size)
    except (KeyError, ValueError, OSError, EOFError, TypeError, ImportError):
        return False
