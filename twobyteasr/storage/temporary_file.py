"""A temporary file beside the file it will replace."""
import os
from pathlib import Path
import re
import time
import uuid

_swept = set()


def sweep(folder):
    """Remove what a program that was killed while saving left here, once a session for each folder."""
    folder = str(folder)
    if folder in _swept:
        return
    _swept.add(folder)
    try:
        for entry in os.scandir(folder):
            if (re.fullmatch(r'\.2byte-[0-9a-f]{32}\.tmp', entry.name) and entry.is_file(follow_symlinks=False)
                    and time.time() - entry.stat().st_mtime > 86_400):
                os.unlink(entry.path)
    except OSError:
        pass


def beside(path, prefix='.2byte-'):
    """An open descriptor and its name, like ``tempfile.mkstemp``, but a folder that refuses says so at once.

    On Windows ``mkstemp`` takes every PermissionError for a name in use and tries 2147483647 more names:
    saving into a folder without write permission never ended.
    """
    folder = Path(path).parent
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOINHERIT', 0)
    for _ in range(100):
        name = folder / f'{prefix}{uuid.uuid4().hex}.tmp'
        try:
            return os.open(name, flags, 0o600), str(name)
        except FileExistsError:
            continue
    raise FileExistsError(folder)
