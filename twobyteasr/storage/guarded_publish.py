"""Optimistic publication of the external glossary JSON, including non-cooperating editors."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import os
from pathlib import Path
import uuid

UNSPECIFIED = object()
_guard = ContextVar("glossary_publish_guard", default=None)


def digest(path):
    try:
        with open(path, "rb") as file:
            h = hashlib.sha256()
            for block in iter(lambda: file.read(1024 * 1024), b""):
                h.update(block)
        return h.digest()
    except FileNotFoundError:
        return None


@contextmanager
def protect(path):
    target = Path(path).resolve()
    existing = _guard.get()
    if existing is not None and existing[0] == target:
        yield existing
        return
    state = [target, digest(target)]
    token = _guard.set(state)
    try:
        yield state
    finally:
        _guard.reset(token)


def _exchange(new, target, backup):
    """Publish new while retaining the file actually displaced by this operation."""
    import ctypes
    import sys
    if os.name == "nt":
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        replace = api.ReplaceFileW
        replace.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                            ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
        # 6 = ignore what cannot be merged (attributes, permissions): a network share refuses to copy
        # the old file's permissions, and without this the whole replacement fails with "access denied".
        if not replace(str(target), str(new), str(backup), 6, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        libc = ctypes.CDLL(None, use_errno=True)
        if sys.platform == "darwin":
            rc = libc.renamex_np(os.fsencode(new), os.fsencode(target), 2)
        else:
            rc = libc.renameat2(-100, os.fsencode(new), -100, os.fsencode(target), 2)
        if rc:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        os.replace(new, backup)


def publish_if_guarded(temporary, target):
    state = _guard.get()
    if state is None or Path(target).resolve() != state[0]:
        return False
    target = state[0]
    temporary = Path(temporary)
    expected = state[1]
    conflict = "词库文件已在别处修改，请重新读取后再提交"
    if digest(target) != expected:
        raise ValueError(conflict)
    published = digest(temporary)
    if expected is None:
        # Create-if-absent, so a new external file cannot be overwritten.
        if os.name == "nt":
            os.rename(temporary, target)
        else:
            os.link(temporary, target)
            temporary.unlink()
    else:
        backup = target.with_name(f".{target.name}.{uuid.uuid4().hex}.displaced")
        _exchange(temporary, target, backup)
        if digest(backup) != expected:
            if digest(target) == published:
                displaced = backup.with_suffix(".concurrent")
                _exchange(backup, target, displaced)
                if digest(displaced) == published:
                    displaced.unlink()
            raise ValueError(conflict)
        try:
            backup.unlink(missing_ok=True)
        except OSError:
            pass  # Publication succeeded. A locked preimage remains recoverable.
    state[1] = published
    return True
