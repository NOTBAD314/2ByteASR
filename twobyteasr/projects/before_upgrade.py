"""The project file as an older version left it, kept beside the project when this version first writes over it.

2026-12-27: a save keeps one previous copy. After an upgrade the second save already replaced the file the
older version had written, and an older version cannot always read what a newer one saves, so nothing was
left to go back to. Now that file stays as ``<name>.<version>之前.backup.2byteproj``: one for each project,
and only the first save after the next upgrade replaces it.

A project file does not say which version wrote it: older versions carry unknown entries along, so a mark in
there would survive them. This version remembers what it wrote itself instead; whatever it does not know, it
keeps. At worst that is one copy too many.

The copy is for a person to open. Repairing a damaged project does not use it: its captions are the oldest there are.
"""
from __future__ import annotations

import itertools
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading

from ..system import studio_mode

_log = logging.getLogger(__name__)
_known: dict[Path, set] = {}
_lock = threading.Lock()


def version() -> str:
    from ..app.updater import current_version
    return current_version()


def _own_files() -> Path:
    """What this version wrote, one line for each save. Older versions' lists are left alone: they may still be in use."""
    from .studio_project import studio_data_root
    return studio_data_root() / 'written-by' / f'{version()}.txt'


def _mark(path) -> str:
    """Size and time stay with a file that is moved, renamed or copied; its place does not."""
    st = os.stat(path)
    return f'{st.st_size:x}-{st.st_mtime_ns:x}'


def written(path) -> None:
    """Remember a file this version is about to publish as a project. Never fails a save."""
    try:
        studio_mode.remember_written(Path(path))
        own, mark = _own_files(), _mark(path)
        with _lock:
            _known.setdefault(own, set()).add(mark)
        own.parent.mkdir(parents=True, exist_ok=True)
        with own.open('a', encoding='ascii', newline='\n') as stream:
            stream.write(mark + '\n')
    except Exception:  # noqa: BLE001
        _log.warning('没有记下这次保存', exc_info=True)


def _is_own(path) -> bool:
    own, mark = _own_files(), _mark(path)
    with _lock:
        if mark in _known.get(own, ()):
            return True
    try:
        return mark in own.read_text('ascii', 'replace').split()
    except FileNotFoundError:
        return False


_BACKUP_SUFFIX = r'\.(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)之前(?:-\d+)?\.backup'


def is_kept_name(name: str) -> bool:
    return re.fullmatch(r'.+' + _BACKUP_SUFFIX + r'\.2byteproj', name, re.IGNORECASE) is not None


def copies(path) -> dict[Path, str]:
    """The kept files under this project's name, and the version each was kept from."""
    path = Path(path)
    name = re.compile(re.escape(path.stem) + _BACKUP_SUFFIX + re.escape(path.suffix))
    try:
        return {item: found[1] for item in path.parent.iterdir() if (found := name.fullmatch(item.name)) and item.is_file()}
    except OSError:
        return {}


def _free_name(path) -> Path:
    names = (path.with_name(f'{path.stem}.{version()}之前{more}.backup{path.suffix}')
             for more in itertools.chain([''], map('-{}'.format, itertools.count(2))))
    return next(name for name in names if not name.exists())


def keep(path) -> Path | None:
    """Call before writing over the project at ``path``. Returns the copy if one was made. Never fails a save."""
    from .damaged_project import _project_id
    path = Path(path)
    try:
        now = version()
        if now == '0.0.0' or _is_own(path):
            return None
        project = _project_id(path)
        # Another project may have had this name before: its copy is neither ours to count nor to remove.
        ours = {item: kept_from for item, kept_from in copies(path).items() if _project_id(item) == project}
        if now in ours.values():
            return None
        kept = _free_name(path)
        _same_file(path, kept)
        for older in ours if project else ():
            older.unlink()
        return kept
    except Exception:  # noqa: BLE001
        _log.warning('升级前的工程文件没有留下来：%s', path, exc_info=True)
        return None


def _same_file(path, kept) -> None:
    """A second name for the same bytes costs nothing: a save never writes into a file, it replaces it."""
    try:
        os.link(path, kept)
        return
    except OSError:
        pass
    handle, temporary = tempfile.mkstemp(prefix='.2byte-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(handle, 'wb') as target, path.open('rb') as source:
            shutil.copyfileobj(source, target)
            target.flush()
            os.fsync(target.fileno())
        shutil.copystat(path, temporary)
        os.replace(temporary, kept)
    finally:
        Path(temporary).unlink(missing_ok=True)
