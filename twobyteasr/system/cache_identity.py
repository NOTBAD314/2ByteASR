"""Identity and integrity checks for re-creatable media, never project IDs."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path

from .preparation_cache import change_time


def digest_file(path):
    result = sha256()
    with Path(path).open('rb') as file:
        while block := file.read(1024 * 1024):
            result.update(block)
    return result.hexdigest()


def file_revision(path, *, allow_scan=True):
    """A same-name replacement or in-place edit can preserve length and mtime.

    Read one open handle. Windows ctime denotes creation, so use the filesystem
    change clock. On a volume with no reliable identity, only workers may scan.
    """
    with Path(path).open('rb', buffering=0) as f:
        stat = os.fstat(f.fileno())
        clock = change_time(f)
        if stat.st_ino and clock:
            return f'{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}:{clock}'
        if not allow_scan:
            raise OSError('不能确认素材版本')
        h = sha256()
        while block := f.read(1024 * 1024):
            h.update(block)
        return 'bytes:' + h.hexdigest()


def checksum(record):
    return sha256(json.dumps(record, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=True, allow_nan=False).encode('ascii')).hexdigest()
