"""「不保存」 stays 「不保存」 after more than one crash.

Every editing session writes a recovery file of its own. One that starts from the file of a
crashed session goes on from it, and leaves it alone. After a second crash both are newer than
the project, and declining the newest used to bring the older one back at the next start.

A session therefore notes which files its own goes on from, with their size and time. Once the
newest is declined, those are no longer offered by themselves as long as they are unchanged.
Nothing but the declined file is deleted: the older ones stay on disk, and a file that another
window has written since is offered as before.
"""
from __future__ import annotations

import json
from pathlib import Path

NOTE = 'continues'


def stamp(path) -> list:
    from .studio_project import autosave_effective_mtime_ns
    path = Path(path)
    return [path.name, path.stat().st_size, autosave_effective_mtime_ns(path)]


def _sidecar(path) -> Path:
    return Path(path).with_name(f'{Path(path).stem}.fingerprint.json')


def _marker(path) -> Path:
    return Path(path).with_name(f'{Path(path).stem}.declined.json')


def _read(path) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _rows(value) -> list:
    return [row for row in value or () if isinstance(row, list) and len(row) == 3
            and isinstance(row[0], str) and Path(row[0]).name == row[0]]


def lineage(path) -> list:
    """The recovery files that the session which wrote ``path`` went on from, newest first."""
    return _rows(_read(_sidecar(path)).get(NOTE))


def is_declined(path) -> bool:
    """Whether the user declined what ``path`` holds, and nobody has written it since."""
    declined = _read(_marker(path)).get('declined')
    try:
        return declined is not None and declined == stamp(path)
    except OSError:
        return False


def forget(path) -> None:
    _marker(path).unlink(missing_ok=True)


def decline(folder, rows) -> None:
    """Stop offering the files in ``rows`` that are still as they were noted."""
    from .studio_project import _atomic_json_write
    for row in _rows(rows):
        path = Path(folder) / row[0]
        try:
            if path.is_file() and stamp(path) == row:
                _atomic_json_write(_marker(path), {'declined': row})
        except OSError:
            continue        # the others can still be kept back
