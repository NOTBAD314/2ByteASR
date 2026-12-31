"""Narrow historical ownership checks. Never infer ownership from a directory alone."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import time

from .storage_service import CacheItem, FileByteCounter, GiB, safe_path


def _sample(path, service):
    if not safe_path(path, service.roots):
        return None
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        return None
    return CacheItem(str(path), 'unknown', st.st_size, None, '',
                     identity=(st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns))


def _old_audio(folder, service):
    # Matches load_shared_audio: it touches the directory on every cache hit.
    from .storage_legacy import candidates
    files = [_sample(folder / leaf, service) for leaf in ('audio_meta.json', 'audio_16k.npy')]
    if not all(files) or files[0].size > 65536:
        return
    meta = json.loads(Path(files[0].path).read_text('utf8'))
    identity = meta['identity']
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False,
                                        separators=(',', ':')).encode()).hexdigest()
    if digest != meta['dependency_hash'] or folder.name != digest[:24]:
        return
    source = Path(identity['path'])
    if (not source.is_absolute() or not safe_path(source, (source.parent,)) or not source.is_file()
            or any(source.is_relative_to(r) for r in service.roots)):
        return
    info = source.stat()
    if (info.st_size, info.st_mtime_ns) != (identity['size'], identity['mtime_ns']):
        return
    created = float(meta['created_at'])
    used = max(folder.stat().st_mtime, *(f.identity[3]/1e9 for f in files))
    if not 0 < created <= used <= time.time():
        return
    known = candidates(service.paths, files)
    if len(known) == 2 and all(i.manual_cleanable for i in known.values()):
        yield files, used, 'audio', 'cache_shared_audio', str(source)


def _historical(service, cancel, registered):
    root = service.paths.cache_root
    if not root.is_dir() or not safe_path(root / 'audio-envelopes', (root,)):
        return
    for folder in root.iterdir():
        if cancel.is_set() or service.busy():
            return
        if not re.fullmatch('[0-9a-f]{24}', folder.name):
            continue
        try:
            if str(folder / 'audio_meta.json') not in registered and (folder / 'audio_meta.json').is_file():
                yield from _old_audio(folder, service)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, EOFError, OverflowError):
            continue
    envelopes = root / 'audio-envelopes'
    if envelopes.is_dir():
        for path in envelopes.iterdir():
            if cancel.is_set() or service.busy():
                return
            if str(path) in registered or not re.fullmatch(r'[0-9a-f]{64}\.expr', path.name):
                continue
            try:
                item = _sample(path, service)
                if not item or not 900 <= item.size <= 4 * 1024**2:
                    continue
                data = path.read_bytes()
                if hashlib.sha256(data).hexdigest() == path.stem and b'clip(' in data and b'ld(0)' in data:
                    # No actual last-use clock. Only a real consumer may set it.
                    yield [item], None, 'preview', 'audio_envelope', ''
            except OSError:
                continue


def adopt_verified_cache(service, cancel, registered):
    count = 0
    for files, used, category, producer, source in _historical(service, cancel, registered):
        if cancel.is_set() or service.busy() or not service.policy()['enabled']:
            break
        with service._db() as db:
            db.execute('BEGIN IMMEDIATE')
            if any(db.execute('SELECT 1 FROM entries WHERE path=? UNION ALL SELECT 1 FROM leases WHERE path=?',
                              (item.path, item.path)).fetchone() for item in files):
                continue
            try:
                if any(_sample(Path(item.path), service) != item for item in files):
                    continue
            except OSError:
                continue
            db.executemany('INSERT INTO entries VALUES(?,?,?,?,?,?,?)',
                           ((i.path, category, producer, source, 'local', '', used) for i in files))
            count += len(files)
    return count


def _over_budget(roots, budget, service, cancel, *, exact):
    pending = list(roots)
    total = 0
    counter = FileByteCounter()
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    if service.busy() or cancel.is_set():
                        return None
                    try:
                        # Windows DirEntry.stat reports zero for volume, ID and link count.
                        info = (os.lstat(entry.path) if exact and os.name == 'nt'
                                else entry.stat(follow_symlinks=False))
                    except OSError:
                        continue
                    if getattr(info, 'st_file_attributes', 0) & 0x400 or stat.S_ISLNK(info.st_mode):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(entry.path)
                    elif stat.S_ISREG(info.st_mode):
                        total += counter.charge_stat(info) if exact else info.st_size
                        if total > budget:
                            return True
        except OSError:
            continue
    return False


def cache_pressure(service, cancel):
    root = service.paths.cache_root
    budget = service.policy()['budget_bytes']
    studio = service.paths.user_data_root / 'SubtitleStudioPreview'
    candidates = {folder for folder in (root, studio / 'filmstrip-v3', studio / 'waveform-cache')
                  if safe_path(folder / 'pressure-check', service.roots)}
    roots = [folder for folder in candidates if candidates.isdisjoint(folder.parents)]
    # The sum by name is an upper bound. Avoid opening every Windows file
    # for an ID unless that cheap pass would actually report pressure.
    over = _over_budget(roots, budget, service, cancel, exact=os.name != 'nt')
    if over and os.name == 'nt':
        over = _over_budget(roots, budget, service, cancel, exact=True)
    if over is None:
        return {}
    try:
        low = shutil.disk_usage(root if root.exists() else root.parent).free < 2 * GiB
    except OSError:
        low = False
    return dict(over_budget=over, low_space=low)
