"""Experiment, off by default: one program at a time replaces a project file.

``TWOBYTEASR_EXPERIMENT_SAVE_LOCK=1`` turns it on. A save already compares the file with what it started from right
before it replaces it, but a second program can still get in between the two. Here the whole save holds a lock that
every program with this switch respects. The lock is a small file next to the project, so two names of one folder
meet at the same lock; the system frees it when its program ends, and the file goes away with the save. The project
file itself is not changed in any way.

When the lock cannot be had for certain, nothing is written: the save ends as a conflict, which keeps the original
and offers to save a copy.
"""
from contextlib import contextmanager
import errno
import hashlib
import os
from pathlib import Path
import time

from .project_disk import SaveConflictError, path_key, write_lock

SWITCH = 'TWOBYTEASR_EXPERIMENT_SAVE_LOCK'
SECONDS = 5.0                       # another program's save takes this long at most; then a copy is offered
_BUSY = {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK, getattr(errno, 'EDEADLOCK', errno.EDEADLK)}
_held = {}                          # path key -> [open lock file, its path, how many saves inside each other]


class SaveLockUnavailable(SaveConflictError):
    """Nobody can say whether another program is saving this project right now."""


def lock_path(path):
    path = Path(path).resolve()
    name = hashlib.sha256(os.fsencode(os.path.normcase(path.name))).hexdigest()[:32]
    return path.parent / f'.2byte-saving-{name}.lock'


def _lock(handle):
    if os.name == 'nt':
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _is_there(handle, path):
    """False when the lock file was removed or replaced: others would meet at another one."""
    try:
        return os.path.samestat(os.fstat(handle.fileno()), os.stat(path))
    except FileNotFoundError:
        return False


def _take(path, deadline):
    path = lock_path(path)
    while True:
        handle = open(path, 'a+b')
        try:
            _lock(handle)
            if _is_there(handle, path):
                return [handle, path, 0]
        except OSError as error:
            if error.errno not in _BUSY:
                handle.close()
                raise
        handle.close()
        if time.monotonic() >= deadline:
            raise SaveLockUnavailable("另一个程序正在保存这个工程。原文件没有改动，当前修改已保留，请另存副本。")
        time.sleep(.05)


def _release(handle, path):
    ours = _is_there(handle, path)
    if os.name == 'nt':
        handle.close()              # an open file cannot be removed here, and one that others opened stays
    if ours:
        try:
            os.unlink(path)
        except OSError:
            pass
    handle.close()


@contextmanager
def only_writer(path):
    """Hold the project ``path`` against other programs for one save; saves inside each other share the lock."""
    if os.environ.get(SWITCH) != '1':
        yield
        return
    key, deadline = path_key(path), time.monotonic() + SECONDS
    threads = write_lock(path)
    if not threads.acquire(timeout=SECONDS):
        raise SaveLockUnavailable("本程序的另一次保存还没有结束。原文件没有改动，当前修改已保留，请另存副本。")
    try:
        if key not in _held:
            try:
                _held[key] = _take(path, deadline)
            except SaveConflictError:
                raise
            except OSError as error:
                if Path(path).exists():
                    raise SaveLockUnavailable("无法确认有没有别的程序同时保存这个工程（"
                                              f"{error.strerror or error}）。原文件没有改动，当前修改已保留，请另存副本。") from error
        if key not in _held:            # a new file, such as that copy, where no lock is to be had: nothing to protect
            yield
            return
        _held[key][2] += 1
        try:
            yield
        finally:
            _held[key][2] -= 1
            if not _held[key][2]:
                handle, file, _depth = _held.pop(key)
                _release(handle, file)
    finally:
        threads.release()


def still_held(path):
    """Right before the file is replaced: the lock must still be the one that others meet."""
    held = _held.get(path_key(path)) if _held else None
    if held and not _is_there(*held[:2]):
        raise SaveLockUnavailable("保存期间锁文件被移走。原文件没有改动，当前修改已保留，请另存副本。")
