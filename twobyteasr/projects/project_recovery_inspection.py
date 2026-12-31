"""Prepare recovery comparisons while the reader exclusively owns the document."""
from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path


def recovery_files(path):
    """The checkpoint, overlay and fingerprint all participate in freshness."""
    path=Path(path)
    return (path,path.with_name(path.name+'.overlay'),path.with_name(path.stem+'.fingerprint.json'))


@lru_cache(maxsize=1)
def _windows_change_reader():
    import ctypes
    from ctypes import wintypes

    class BasicInfo(ctypes.Structure):
        _fields_ = [(key, ctypes.c_int64) for key in ('creation', 'access', 'write', 'change')]
        _fields_.append(('attributes', wintypes.DWORD))

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    query = kernel.GetFileInformationByHandleEx
    query.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    query.restype = wintypes.BOOL
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL

    def read(path):
        # Read attributes only. Share read/write/delete, don't follow reparse points.
        handle = create(str(path), 0x80, 7, None, 3, 0x00200000, None)
        if handle == ctypes.c_void_p(-1).value:
            return None
        try:
            info = BasicInfo()
            if query(handle, 0, ctypes.byref(info), ctypes.sizeof(info)):
                return info.change or None
            return None
        finally:
            close(handle)

    return read


def _changed_at(path, stat):
    """Change time, not creation time. Sync tools can preserve last-write time."""
    if os.name == 'nt':
        return _windows_change_reader()(path)
    return stat.st_ctime_ns


def signature(path):
    rows = []
    for p in recovery_files(path):
        try:
            st = p.stat()
            rows.append((str(p.resolve()), st.st_dev, st.st_ino, st.st_size,
                         st.st_mtime_ns, _changed_at(p, st)))
        except OSError:
            rows.append((str(p.resolve()), None, None))
    return tuple(rows)


@dataclass(frozen=True)
class VerifiedFingerprint:
    """A digest-checked sidecar and the exact three files it described."""
    files: tuple
    content: str
    compared: bool = False

    def matches(self, files, fingerprint):
        return self.files == files and self.content == fingerprint


def checkpoint_listing(path,official):
    from .studio_project import recovery_points
    return tuple((str(p.resolve()),signature(p)) for p in sorted(recovery_points(official.project_id,path)))


@dataclass
class RecoveryInspection:
    project_id: str
    official_path: str
    official_signature: tuple
    candidate: str
    candidate_signature: tuple
    candidates_signature: tuple
    official_fingerprint: str
    equivalent: bool
    recovered: object=None
    invalid: bool=False

    def matches(self,path,official,candidate=None):
        return (self.project_id==official.project_id and self.official_path==str(Path(path).resolve())
            and (candidate is None or self.candidate==str(Path(candidate).resolve()))
            and self.official_signature==signature(path)
            and self.candidate_signature==signature(self.candidate)
            and self.candidates_signature==checkpoint_listing(path,official))


def load_when_free(candidate,official_path):
    """A scanner or sync tool may hold a recovery point just after a crash. Taken for a bad one it was never offered again."""
    import time
    from .studio_project import load_recovery_point
    for wait in (.1,.3,.8,1.5,None):
        try:
            return load_recovery_point(candidate,official_path)
        except PermissionError:
            if wait is None:raise
            time.sleep(wait)


def missing_saved_history(path, official, candidate, recovered):
    """A newer checkpoint can be a peer's edit, made without seeing the latest save.

    History nodes are immutable. A normal undo or branch still retains the saved
    nodes, even when its current head is an ancestor or a sibling. Compare IDs
    without expanding any edit payload or changing the on-disk schema.
    """
    if not (vars(recovered).get('_recovery_note') or {}).get('session_id'):
        return False
    from .document_read import read_value
    from .studio_revisions import EDIT_JOURNAL_KEY
    from .save_ownership import access
    with access(official), access(recovered):
        saved = read_value(official, 'studio_state', EDIT_JOURNAL_KEY) or {}
        draft = read_value(recovered, 'studio_state', EDIT_JOURNAL_KEY) or {}
        current = saved.get('nodes') if isinstance(saved, dict) else None
        known = draft.get('nodes') if isinstance(draft, dict) else None
        if not isinstance(current, dict):
            return False
        if not isinstance(known, dict):
            known = {}
        if not current or all(key in known for key in current):
            return False
    # Only the native Studio-to-Studio case. Legacy import has its own rules.
    from .durable_proposal import checkpoint_source
    return checkpoint_source(path) and checkpoint_source(candidate)


def inspect_recovery(path,official):
    from .studio_project import (ProjectValidationError,
        project_content_fingerprint,_probe_recoverable_autosave, UNREADABLE)
    candidate,checked,version=_probe_recoverable_autosave(path,official=official)
    if candidate is None:return None
    from .save_ownership import access
    before,checkpoint=signature(path),signature(candidate)
    listing=checkpoint_listing(path,official)
    fingerprint=project_content_fingerprint(official)
    recovered=None;invalid=version is UNREADABLE
    equivalent=False
    if version is not UNREADABLE:
        try:
            # A legacy autosave without a fresh sidecar was already opened
            # to check its project ID. Reuse that exact version only.
            if checked is not None and version == checkpoint:
                recovered=checked
            else:
                recovered=load_when_free(candidate,path)
            if recovered.project_id != official.project_id:
                return None
            # The reader still owns this copy. Hashing it outside ``access`` counted as lending its
            # captions, and the recovered project then never got the fast editing path.
            with access(recovered):
                equivalent=project_content_fingerprint(recovered)==fingerprint
            if equivalent:
                recovered=None
        except (OSError,ProjectValidationError):invalid=True
    return RecoveryInspection(project_id=official.project_id,official_path=str(Path(path).resolve()),
        official_signature=before,candidate=str(candidate.resolve()),candidate_signature=checkpoint,
        candidates_signature=listing,official_fingerprint=fingerprint,equivalent=equivalent,
        recovered=recovered,invalid=invalid)
