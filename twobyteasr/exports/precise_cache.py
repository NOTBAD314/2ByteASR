"""Disposable packet metadata and local seek windows, shared by export workers.

Each hash bucket holds four independent immutable entries. Replacing the
oldest slot can lose a concurrent cache fill but cannot return the other
writer's data. No global directory scan, database locks or full-file digest.
"""
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..system.preparation_cache import change_time
from .export_validation import _check_cancelled

_SCHEMA = 1
_BUCKETS = 256
_WAYS = 4
_LIMIT = 64 * 1024  # 64 MiB across the fixed slot names
_SAMPLE = 4096


def _directory():
    from ..projects.studio_project import studio_data_root
    return studio_data_root() / 'export-index' / 'packet-windows'


@lru_cache(maxsize=1)
def _versions():
    from .. import __version__
    import av
    return __version__, av.__version__, av.library_versions


def _stamp(stream):
    st = os.fstat(stream.fileno())
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, change_time(stream))


def _identity(path, cancelled):
    # Drive letters can change. The mounted file identity, change clock and
    # sampled bytes, not a path or a basename, identify cached media.
    with path.open('rb', buffering=0) as stream:
        before = _stamp(stream)
        size = before[2]
        fingerprint = sha256()
        for pos in sorted({0, max(0, (size-_SAMPLE)//2), max(0, size-_SAMPLE)}):
            _check_cancelled(cancelled)
            stream.seek(pos)
            block = stream.read(_SAMPLE)
            if len(block) != min(_SAMPLE, size-pos):
                raise OSError('素材抽样读取不完整')
            fingerprint.update(block)
        if before != _stamp(stream):
            raise OSError('素材在检查期间发生变化')
    return before, fingerprint.digest()


def _lookup(directory, digest):
    index = int.from_bytes(digest[:2], 'big') % _BUCKETS
    candidates = []
    for way in range(_WAYS):
        slot = directory / f'{index:03x}-{way}.window'
        try:
            stat = slot.stat()
            if not 64 < stat.st_size <= _LIMIT:
                raise ValueError()
            with slot.open('rb') as f:
                raw = f.read(_LIMIT+1)
            if len(raw) > _LIMIT or sha256(raw[32:]).digest() != raw[:32]:
                raise ValueError()
            if raw[32:64] == digest:
                value = json.loads(raw[64:])
                if isinstance(value, (dict, list)):
                    return slot, value
                raise ValueError()
            candidates.append((stat.st_mtime_ns, way, slot))
        except (OSError, ValueError, RecursionError):
            candidates.append((-1, way, slot))
    return min(candidates)[2], None


def _save(slot, digest, value):
    temporary = None
    try:
        payload = digest + json.dumps(value, ensure_ascii=False, allow_nan=False,
                                      separators=(',', ':')).encode('utf8')
        if len(payload)+32 > _LIMIT:
            return
        slot.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=slot.parent, suffix='.partial', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(sha256(payload).digest()+payload)
        os.replace(temporary, slot)
    except (OSError, ValueError, TypeError, RecursionError):
        pass  # Storage is optional; the fresh result is still usable.
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def cached(path, key: str, loader, cancelled=None):
    """Load JSON data, never caching errors or hiding unavailable media.

    Callers version their own keys and include any external probe identity.
    Packet validation and the final source check still belong to the renderer.
    """
    path = Path(path)
    _check_cancelled(cancelled)
    stamp, fingerprint = _identity(path, cancelled)
    slot = value = None
    if stamp[1] and stamp[-1] is not None:
        data = json.dumps([_SCHEMA, _versions(), stamp, key], sort_keys=True).encode()
        digest = sha256(data+fingerprint).digest()
        try:
            slot, value = _lookup(_directory(), digest)
        except OSError:
            pass
    hit = value is not None
    _check_cancelled(cancelled)
    if not hit:
        value = loader()
    _check_cancelled(cancelled)
    with path.open('rb', buffering=0) as stream:
        if stamp != _stamp(stream):
            raise OSError('素材在分析期间发生变化')
    if not hit and slot is not None and isinstance(value, (dict, list)):
        _save(slot, digest, value)
    return value
