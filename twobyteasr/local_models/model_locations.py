"""Which folders on this computer held models, and which of them may be asked right now.

Until 2026-12-23 every start looked for old model folders on every disk, on the window's thread and
before Home: a sleeping hard disk took seconds to answer, an unplugged one its time-out. The folders
a search found are kept here (``model-locations.json`` in the user data folder) with the drives that
were searched, so the search runs only when there is a reason (``runtime_paths.confirm_model_locations``).

The file is a hint, never the truth: a folder in it counts only while it is there. A damaged or
missing file means "not searched yet", and the next search writes a new one.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

FILENAME = 'model-locations.json'
SCHEMA = 1
# How long the window's thread waits, once in a run and for all folders together, for disks that
# are not the program's or the user data's own.
ANSWER_S = 0.25
_LOCK = threading.RLock()
_ASKED: dict[str, threading.Event] = {}


def key(path) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))


def drive_of(path) -> str:
    """``d:``, ``\\\\server\\share`` or, elsewhere, the volume a path is on ('' for the system's)."""
    full = os.path.abspath(os.path.expanduser(str(path)))
    drive = os.path.splitdrive(full)[0].lower()
    if drive or os.name == 'nt':
        return drive
    parts = Path(full).parts
    return '/'.join(parts[:3]).lower() if len(parts) > 2 and parts[1] in ('Volumes', 'media', 'mnt') else ''


def letters_present() -> frozenset[str] | None:
    """Drive letters Windows has now. Asks Windows, not the disks. None where there are none."""
    if sys.platform != 'win32':
        return None
    import ctypes
    mask = int(ctypes.windll.kernel32.GetLogicalDrives())
    return frozenset(f'{chr(97 + n)}:' for n in range(26) if mask & (1 << n)) if mask else None


def away(path) -> bool:
    """True when the drive letter of ``path`` does not exist now (disk unplugged). No disk access."""
    drive = drive_of(path)
    present = letters_present() if len(drive) == 2 and drive[1] == ':' else None
    return present is not None and drive not in present


# Windows: the drive or the server did not answer (as opposed to: there is no such folder).
_NO_ANSWER = {21, 51, 53, 54, 59, 64, 65, 67, 121, 1222, 1231, 1232, 1326}


def touch(path) -> bool:
    """False when the disk or the server of ``path`` did not answer; a folder that is not there is an answer."""
    try:
        os.stat(path)
    except OSError as error:
        return getattr(error, 'winerror', None) not in _NO_ANSWER
    return True


def unreachable(path) -> bool:
    """For a worker thread: the whole disk or network share of ``path`` is not there now."""
    anchor = Path(path).anchor
    return away(path) or bool(anchor) and not os.path.isdir(anchor)


def _ask(path) -> threading.Event:
    with _LOCK:
        name = key(path)
        answered = _ASKED.get(name)
        if answered is None:
            answered = _ASKED[name] = threading.Event()

            def run():
                try:
                    answered.dead = touch(path) is False
                finally:
                    answered.set()
            threading.Thread(target=run, name='ask-model-folder', daemon=True).start()
        else:
            answered.waited = True
        return answered


def usable(paths, *, near=()) -> list[Path]:
    """The ``paths`` that may be looked at without waiting for a disk, in the same order.

    A path on the drive of one of ``near`` (program, user data) always may. Any other is asked on a
    thread of its own the first time; one that has not answered within ``ANSWER_S`` is left out until
    it has, and nobody waits for it a second time.
    """
    paths = [Path(path) for path in paths]
    home = {drive_of(path) for path in near}
    waiting = {}
    for path in paths:
        if drive_of(path) not in home and key(path) not in waiting and not away(path):
            waiting[key(path)] = _ask(path)
    until = time.monotonic() + ANSWER_S
    for answered in waiting.values():
        if not answered.is_set() and not getattr(answered, 'waited', False):
            answered.wait(max(0.0, until - time.monotonic()))
    return [path for path in paths
            if drive_of(path) in home or (key(path) in waiting and waiting[key(path)].is_set()
                                          and not getattr(waiting[key(path)], 'dead', False))]


def wait_for(path) -> None:
    """For a worker thread: until the disk of ``path`` has answered. One that failed before is asked again."""
    with _LOCK:
        if getattr(_ASKED.get(key(path)), 'dead', False):
            del _ASKED[key(path)]
    _ask(path).wait()


def state_of(path, *, near=()) -> str:
    """'here', 'missing' (also: its disk is unplugged) or 'waiting' (its disk has not answered)."""
    if away(path):
        return 'missing'
    if not usable([path], near=near):
        return 'waiting'
    return 'here' if os.path.isdir(path) else 'missing'


def forget_answers() -> None:
    with _LOCK:
        _ASKED.clear()


def load(data_root) -> dict:
    """``{'searched': bool, 'roots': [Path, ...], 'drives': {'c:', ...}}``."""
    try:
        payload = json.loads((Path(data_root) / FILENAME).read_text(encoding='utf-8-sig'))
        roots = [Path(row['path']) for row in payload['roots'] if isinstance(row.get('path'), str) and row['path'].strip()]
        drives = {str(name).lower() for name in payload['drives']}
        return dict(searched=True, roots=roots, drives=drives)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return dict(searched=False, roots=[], drives=set())


def save(data_root, roots, drives) -> None:
    from ..storage.atomic_files import write_bytes_atomic
    rows, seen = [], set()
    for root in roots:
        if key(root) not in seen:
            seen.add(key(root))
            rows.append(dict(path=str(root)))
    payload = dict(schema_version=SCHEMA, saved_at=int(time.time()), roots=rows, drives=sorted(drives))
    raw = json.dumps(payload, ensure_ascii=False, indent=1).encode('utf-8')
    with _LOCK:
        write_bytes_atomic(Path(data_root) / FILENAME, raw)


def add(data_root, roots, drives=()) -> None:
    """Put found folders into the file. Before the first search there is no file to add to, except
    when ``drives`` says that this was one."""
    with _LOCK:
        known = load(data_root)
        roots = list(roots)
        if not known['searched'] and not drives:
            return
        have = {key(root) for root in known['roots']}
        merged = known['roots'] + [root for root in roots if key(root) not in have]
        drives = known['drives'] | {str(name).lower() for name in drives}
        if known['searched'] and len(merged) == len(known['roots']) and drives == known['drives']:
            return
        try:
            save(data_root, merged, drives)
        except OSError:
            pass          # a full or read-only disk: the next start searches again
