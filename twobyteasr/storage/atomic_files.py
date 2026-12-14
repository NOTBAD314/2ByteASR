"""Atomic text writes, tolerating a brief Windows reader/scanner share lock.

Formerly ``twobyteasr/theme_persistence.py``: it started with theme drafts
but is now the shared atomic writer for model, download, speaker and design
records.
"""
import os
from pathlib import Path
import time
import uuid


def replace_atomic(temporary, target):
    """Publish complete bytes, waiting out a Windows share lock (virus scanner, sync tool) for 0.6 s."""
    for attempt in range(7):
        try:
            from .guarded_publish import publish_if_guarded
            if not publish_if_guarded(temporary, target):
                os.replace(temporary, target)
            return
        except PermissionError as exc:
            if getattr(exc, 'winerror', None) not in (5, 32) or attempt == 6:
                raise
            time.sleep(.01 * (2 ** attempt))


def write_text_atomic(path,text):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('w',encoding='utf8',newline='\n') as handle:
            handle.write(text);handle.flush();os.fsync(handle.fileno())
        replace_atomic(temporary, path)
        return path
    finally:
        temporary.unlink(missing_ok=True)


def write_bytes_atomic(path, content: bytes, *, flush=True) -> Path:
    """``flush=False``: whoever asks sees to it that the disk really has it (``paint_store``)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as handle:
            handle.write(content)
            if flush:
                handle.flush()
                os.fsync(handle.fileno())
        replace_atomic(temporary, path)
        return path
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
