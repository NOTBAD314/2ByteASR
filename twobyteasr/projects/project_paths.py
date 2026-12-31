"""Bounded internal project locations; full titles belong in display metadata."""
from __future__ import annotations
import hashlib
import os
import re
from pathlib import Path


def legacy_stem(title):
    return ''.join('_' if c in '<>:"/\\|?*' or ord(c)<32 else c for c in str(title)).strip(' .') or 'Subtitle Project'


def internal_project_path(root, identity, *, kind='p'):
    # A 128-bit identity leaves room for atomic temporary files and sidecars.
    # Every caller's full job/media identity remains in the saved metadata.
    key=hashlib.sha256(str(identity).encode('utf8')).hexdigest()[:32]
    return Path(root)/f'{kind}-{key}'/'project.2byteproj'


def save_error_details(error, path):
    path=Path(path)
    return {'exception_type': type(error).__name__, 'errno':getattr(error,'errno',None),
            'winerror':getattr(error,'winerror',None), 'path':str(path),
            'path_utf16_units':len(str(path).encode('utf-16-le'))//2,
            'component_utf16_units':[len(p.encode('utf-16-le'))//2 for p in path.parts],
            'parent_exists':path.parent.is_dir(), 'error':str(error)}


_INTERNAL_PROJECT_DIRS = {
    "autosave", "autosaves", "backup", "backups", "recovery",
    "recoveries", "checkpoint", "checkpoints", "temp", "tmp",
}


def _mapped_share(drive: str) -> str:
    """The share behind a drive letter (``Z:``), or ''. Asks Windows only, never the server."""
    if os.name != "nt":
        return ""
    import ctypes
    size = ctypes.c_ulong(1024)
    share = ctypes.create_unicode_buffer(size.value)
    return "" if ctypes.windll.mpr.WNetGetConnectionW(drive, share, ctypes.byref(size)) else share.value


def library_roots(root) -> tuple[Path, ...]:
    """The library folder as the setting writes it and as saved project paths write it.

    Saved paths are resolved, so a library on a mapped drive is a share there.
    An offline share is not asked, so the GUI thread may call this.
    """
    lexical = os.path.abspath(root)
    drive, tail = os.path.splitdrive(lexical)
    if drive.startswith("\\\\"):
        return (Path(lexical),)
    share = _mapped_share(drive) if drive else ""
    return tuple(dict.fromkeys((Path(lexical), Path(share + tail if share else os.path.realpath(lexical)))))


def _internal_project_snapshot(path: Path, library_root: Path) -> bool:
    """Autosave/backup/recovery copies inside the library are not projects.

    Folder names count only below the library root: a project the user keeps in
    ``D:\\Backup`` is a project. Copies the app writes next to an outside project
    are known by their file names.
    """
    parts = path.relative_to(library_root).parts if path.is_relative_to(library_root) else ()
    from .before_upgrade import is_kept_name
    lowered_parts = {part.lower() for part in parts}
    name = path.name.lower()
    return bool(
        lowered_parts & _INTERNAL_PROJECT_DIRS
        or is_kept_name(name)
        or any(marker in name for marker in (".previous", ".autosave", ".recovery", ".checkpoint", ".tmp"))
        or re.fullmatch(r"[0-9a-f]{24,64}(\.[0-9a-z]+)?\.2byteproj", name)
    )


class FilePresence:
    """``is_file()`` for a list of paths; an offline drive or share is asked once, not once per file."""

    def __init__(self):
        self._offline = {}

    def __call__(self, path) -> bool:
        anchor = path.anchor
        if self._offline.get(anchor):
            return False
        try:
            if path.is_file():
                return True
        except PermissionError:
            return False
        except OSError:            # "the network name is gone" (WinError 64), after many seconds: not asked twice
            self._offline[anchor] = True
            return False
        if anchor and anchor not in self._offline:
            try:
                self._offline[anchor] = not type(path)(anchor).is_dir()
            except OSError:
                self._offline[anchor] = False      # it answered: no right to read the root
        return False
