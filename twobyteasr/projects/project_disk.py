"""Coordinate writers of one official path, never across independent documents."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import threading
from weakref import WeakValueDictionary

from .project_read_cache import identity

_locks = WeakValueDictionary()
_guard = threading.Lock()
_readers = WeakValueDictionary()
_current = ContextVar("studio_project_publication", default=None)


class SaveConflictError(OSError):
    """The document used as the basis of this save has changed on disk."""


def path_key(path):
    return os.path.normcase(str(Path(path).resolve()))


def write_lock(path, project_id=""):
    key = path_key(path) if path else project_id
    with _guard:
        return _locks.setdefault(key, threading.RLock())


def track_open(project, path):
    if project is None or not path or not getattr(project, "_studio_disk_version", None):
        return
    with _guard:
        _readers[id(project)] = project


def release_open(project):
    with _guard:
        _readers.pop(id(project), None)


def in_use(path):
    key = path_key(path)
    with _guard:
        readers = list(_readers.values())
    return any(base and base[0] == key for item in readers
               if (base := vars(item).get("_studio_disk_version")))


def read_for_studio(path, load):
    # Serialize the short check-in with library repair. Once loaded, an
    # active document holds a weak reservation, including during preparation.
    with write_lock(path):
        project = load(path)
        track_open(project, path)
        return project


def check_version(path, expected):
    try:
        current = identity(path)
    except FileNotFoundError:
        current = None
    if current != expected:
        raise SaveConflictError("磁盘上的工程已被更改或移除。当前修改已保留。")


class Publication:
    def __init__(self, path, base, *, exclusive=False):
        self.path = path
        self.key = path_key(path)
        self.expected = base if base and base[0] == self.key else None
        self.exclusive = exclusive
        self.incoming = None

    def check(self):
        if self.expected is not None or self.exclusive:
            check_version(self.path, self.expected)

    def receipt(self):
        # Never adopt another writer's replacement between rename and callback.
        if self.incoming is not None:
            check_version(self.path, self.incoming)
            return self.incoming
        self.check()
        return identity(self.path)


@contextmanager
def writing(path, base, *, exclusive=False):
    from .save_lock import only_writer
    with write_lock(path), only_writer(path):
        ticket = Publication(path, base, exclusive=exclusive)
        ticket.check()
        token = _current.set(ticket)
        try:
            yield ticket
        finally:
            _current.reset(token)


def before_replace(temporary, target):
    from .save_lock import still_held
    still_held(target)
    ticket = _current.get()
    if ticket is not None and path_key(target) == ticket.key:
        ticket.incoming = (ticket.key, *identity(temporary)[1:])
        ticket.check()


def save_candidate(project, candidate, path):
    """A retry commits a detached copy of this live document, not a new owner."""
    from .studio_project import save_project
    with writing(path, getattr(project, "_studio_disk_version", None)) as ticket:
        save_project(candidate, path)
        project._studio_disk_version = ticket.receipt()
