"""Bounded, local source identities for event evidence and cover previews."""
import hashlib
import os
from pathlib import Path


def file_identity(path):
    if not path or "://" in str(path) or str(path).replace("\\", "/").startswith("//"):
        return None
    try:
        from ..system.preparation_cache import change_time
        source = Path(path)
        if not source.is_file():
            return None
        with source.open("rb") as stream:
            s = os.fstat(stream.fileno())
            # A recording may be replaced in place with its old timestamp.
            # Reuse the same change clock as the shot cache. Do not scan a
            # multi-hour file on the UI thread if a volume has no such clock.
            change = change_time(stream)
            if change is None:
                digest = hashlib.sha256()
                block = 65536
                for offset in sorted({0,max(0,(s.st_size-block)//2),max(0,s.st_size-block)}):
                    stream.seek(offset)
                    digest.update(stream.read(block))
                change = digest.hexdigest()
            return [s.st_size,str(s.st_mtime_ns),str(s.st_dev),str(s.st_ino),str(change)]
    except (OSError, ValueError):
        return None
