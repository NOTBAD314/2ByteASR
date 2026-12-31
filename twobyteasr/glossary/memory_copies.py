"""Copies of the learning memory. It grows for years, nothing can make it again, and it had none.

One copy on the first use of a day, the last three stay beside the database. A database that is gone or was cut to
nothing comes back from the newest; one with a damaged page keeps every row that can still be read. Clearing the
memory removes the copies as well.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import logging
import os
from pathlib import Path
import sqlite3
import uuid

from ..storage.sqlite_paths import read_only_uri

_log = logging.getLogger(__name__)
COPIES = 3
TABLES = ('config', 'rules', 'events', 'applications', 'imports', 'profiles', 'ignored')


def copies(path) -> list[Path]:
    path = Path(path)
    return sorted(path.parent.glob(path.name + '.copy-????????'), reverse=True)


def sound(path) -> bool:
    try:
        with closing(sqlite3.connect(read_only_uri(Path(path)), uri=True)) as db:
            return (db.execute('PRAGMA quick_check').fetchone()[0] == 'ok'
                    and db.execute('SELECT count(*) FROM config').fetchone()[0] == 1)
    except sqlite3.DatabaseError:
        return False


def after_removal(db, path) -> None:
    """The user removed something or changed what may be learned: no copy may bring it back.

    A damaged memory makes no new copy either. Then the old ones are all there is to repair it with."""
    if copies(path) and copy_today(db, path, again=True) is False and sound(path):
        try:
            forget(path)
        except OSError:                             # another program reads one; what was asked for is done
            _log.warning('兔白记忆的旧备份正被别的程序用着，下次改动时再换', exc_info=True)


def copy_today(db, path, *, again=False) -> bool:
    """``db`` is the open memory. On its own worker thread; a copy that cannot be made is not the user's problem.

    ``again``: replace today's copy and drop the older ones. False when there is no copy with today's content."""
    path = Path(path)
    target = path.with_name(path.name + datetime.now().strftime('.copy-%Y%m%d'))
    part = path.with_name(f'.{uuid.uuid4().hex}.copying')
    try:
        if target.exists() and not again:
            return True
        if not db.execute('SELECT EXISTS(SELECT 1 FROM rules) OR EXISTS(SELECT 1 FROM events)').fetchone()[0]:
            return False
        with closing(sqlite3.connect(part)) as copy:
            db.backup(copy)
            copy.execute('PRAGMA journal_mode=DELETE')          # one file, nothing beside it
        if not sound(part):
            return False
        os.replace(part, target)
        for old in copies(path)[1 if again else COPIES:]:
            old.unlink(missing_ok=True)
        return True
    except (sqlite3.Error, OSError):
        _log.warning('没有留下兔白记忆今天的备份', exc_info=True)
        return False
    finally:
        for suffix in ('-wal', '-shm', ''):
            Path(str(part) + suffix).unlink(missing_ok=True)


def forget(path) -> None:
    held = None
    for old in copies(path):
        try:
            old.unlink(missing_ok=True)
        except OSError as exc:
            held = exc
    if held is not None:
        raise held


def set_aside(path) -> Path | None:
    """The database with its log under ``damaged-<id>``; None when there was nothing."""
    path = Path(path)
    files = [file for suffix in ('-wal', '-shm', '') if (file := Path(str(path) + suffix)).exists()]
    if not files:
        return None
    quarantine = path.parent / ('damaged-' + uuid.uuid4().hex)
    quarantine.mkdir()
    for file in files:
        file.rename(quarantine / file.name)
    return quarantine


def put_back_if_gone(path) -> bool:
    """Before it is opened: a missing or empty file used to become a new, empty memory without a word."""
    import shutil
    path = Path(path)
    try:
        if path.exists() and path.stat().st_size:
            return False
        newest = newest_sound(path)
        if newest is None:
            return False
        set_aside(path)
        part = path.with_name(f'.{uuid.uuid4().hex}.copying')
        shutil.copyfile(newest, part)
        os.replace(part, path)
        from ..storage import kept_copy
        kept_copy.leave_notice(path, None, restored=True)
        _log.warning('兔白记忆不见了，已换回 %s', newest.name)
        return True
    except OSError:
        _log.warning('暂时无法换回兔白记忆的备份', exc_info=True)
        return False


def newest_sound(path) -> Path | None:
    return next((copy for copy in copies(path) if sound(copy)), None)


def salvage(damaged, fresh) -> int:
    """Copy every row of ``damaged`` that can be read into ``fresh``, an empty memory or a copy of an earlier day;
    how many rules and events it holds then."""
    with closing(sqlite3.connect(read_only_uri(Path(damaged)), uri=True)) as old, closing(sqlite3.connect(fresh)) as new:
        new.execute('PRAGMA foreign_keys=OFF')
        for table in TABLES:
            columns = [row[1] for row in new.execute(f'PRAGMA table_info({table})')]
            insert = f"INSERT OR REPLACE INTO {table}({','.join(columns)}) VALUES({','.join('?' * len(columns))})"
            for order in ('rowid', 'rowid DESC'):               # from both ends towards the damaged page
                try:
                    for row in old.execute(f"SELECT {','.join(columns)} FROM {table} NOT INDEXED ORDER BY {order}"):
                        new.execute(insert, row)
                    break
                except sqlite3.DatabaseError:
                    continue
        new.commit()
        return sum(new.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in ('rules', 'events'))
