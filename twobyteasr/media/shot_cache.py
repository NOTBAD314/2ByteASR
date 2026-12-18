"""Local shot index. Cache identities include both the source and the scan policy."""
from __future__ import annotations

from array import array
import hashlib
import json
import os
from pathlib import Path
import sys

VERSION = 2
BLOCK = 64 * 1024


def source_stamp(path, *, cancelled=None):
    """Include bounded content samples to catch a replacement with copied timestamps."""
    from ..system.preparation_cache import change_time
    path = Path(path).resolve(strict=True)
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        before = os.fstat(stream.fileno())
        size = before.st_size
        # The filesystem change clock also catches same-size writes outside
        # the samples when an editor restores the original modification time.
        change = change_time(stream)
        digest.update(str(change).encode())
        if change is None:
            # Some mounted filesystems have no change clock. Hash the bounded
            # original length off-thread rather than trust a restored mtime.
            remaining = size
            while remaining:
                if cancelled and cancelled():
                    raise InterruptedError('已取消镜头检测')
                chunk = stream.read(min(4*1024**2, remaining))
                if not chunk:
                    raise OSError('检测期间视频长度发生变化')
                remaining -= len(chunk)
                digest.update(chunk)
        else:
            for offset in sorted({0, max(0, (size-BLOCK)//2), max(0, size-BLOCK)}):
                stream.seek(offset)
                digest.update(stream.read(BLOCK))
    return (os.path.normcase(str(path)), size, before.st_mtime_ns, before.st_dev,
            before.st_ino, digest.hexdigest())


def location(root, stamp, sensitivity):
    from ..runtime_paths import get_runtime_paths
    base = Path(root) if root is not None else get_runtime_paths().cache_root
    key = hashlib.sha256(json.dumps((VERSION, stamp, sensitivity)).encode()).hexdigest()
    return base/'shot-index-v1'/(key+'.pts')


def read(path, stamp):
    from .shot_detection import ScanResult, ShotEvent
    from ..storage.storage_service import safe_path
    try:
        if (not safe_path(path, (path.parent,)) or path.stat().st_size > 64*1024**2):
            return None
        raw = path.read_bytes()
        body = memoryview(raw)[32:]
        if hashlib.sha256(body).digest() != raw[:32]:
            return None
        size = int.from_bytes(body[:4], 'little')
        header = json.loads(bytes(body[4:4+size]))
        if header['key'] != path.stem:
            return None
        points = array('q')
        points.frombytes(body[4+size:])
        if sys.byteorder != 'little':
            points.byteswap()
        if len(points) < 2 or points[0] != 0:
            return None
        events = tuple(ShotEvent(*row) for row in header['events'])
        return ScanResult(events, tuple(points), True, stamp)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return None


def write(path, result, cancelled):
    from ..storage.atomic_files import write_bytes_atomic
    from ..storage.storage_service import safe_path
    if not safe_path(path, (path.parent,)):
        return
    events = [(e.kind,e.start_ms,e.end_ms,e.frame_count,e.score) for e in result.events]
    header = json.dumps(dict(key=path.stem,events=events), separators=(',', ':')).encode()
    points = array('q',result.pts_ms)
    if sys.byteorder != 'little':
        points.byteswap()
    body = len(header).to_bytes(4,'little') + header + points.tobytes()
    if cancelled():
        raise InterruptedError('镜头检测已取消')
    if len(body)+32 <= 64*1024**2:
        write_bytes_atomic(path,hashlib.sha256(body).digest()+body)
        return True
    return False
