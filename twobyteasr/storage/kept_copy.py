"""One spare copy beside each of the user's own files, and what happens when the file cannot be read.

2026-12-12: settings, keys, presets and profiles were read with 「unreadable → defaults」, and the
next save wrote those defaults over the only file. A power cut or a sync tool could cost every
saved key or preset without a word.

Reading keeps ``<name>.last-good`` up to date. A damaged file is replaced by that copy; the damaged
bytes stay beside it as ``<name>.damaged-<time>``, and a one-line notice lets the window say so.
Without a copy the reader still gets its defaults, but the damaged bytes are set aside before
anything is written over them. A file another program is holding is never taken for a damaged one.

2026-12-25: a file that vanished (a sync tool, a quarantine) comes back from its copy too: it used to be
answered with defaults, and the next save replaced the copy as well. So whoever deletes a file on purpose
calls ``forget``. A save that leaves less than half of what was there keeps the fuller copy.
"""
from __future__ import annotations

from datetime import datetime
from functools import wraps
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import threading
import time

from .atomic_files import write_bytes_atomic

_log = logging.getLogger(__name__)
_UNSEEN: dict[str, float] = {}   # files this process could not read, and when; see write()
_UNSEEN_LOCK = threading.Lock()
BUSY_WAITS = (.02, .05, .1, .2)  # a virus scanner or a sync tool lets go within this
FULLER_COPIES = 3
GONE = '(gone)'


_updates = threading.local()


def updating(resolve):
    """Serialize a whole read/modify/write operation, including nested helpers.

    Base versions live only for this transaction, never in settings or sidecars.
    The digest also detects writers which do not take our lock.
    """
    def decorate(operation):
        @wraps(operation)
        def run(*args, **kwargs):
            from .durable import locked
            path = resolve(*args, **kwargs)
            if path is None:  # session-only credentials
                return operation(*args, **kwargs)
            path = Path(path).resolve()
            versions = getattr(_updates, 'versions', None)
            if versions is None:
                versions = _updates.versions = {}
            if path in versions:
                return operation(*args, **kwargs)
            # Keep the persistent lock outside the family removed by forget().
            with locked(path.with_name('.' + path.name)):
                versions[path] = None
                try:
                    return operation(*args, **kwargs)
                finally:
                    versions.pop(path)
        return run
    return decorate


def _observe(path, raw, *, committed=False):
    versions = getattr(_updates, 'versions', None)
    if not versions or (key := path.resolve()) not in versions:
        return
    version = sha256(raw).digest() if raw is not None else GONE
    if not committed and versions[key] not in (None, version):
        raise OSError(f'{path.name} 已被其他程序更改，请重新读取后再保存')
    versions[key] = version


def json_object(raw: bytes) -> dict:
    payload = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(payload, dict):
        raise ValueError('not a JSON object')
    return payload


def good_path(path) -> Path:
    path = Path(path)
    return path.with_name(path.name + '.last-good')


def notice_path(path) -> Path:
    path = Path(path)
    return path.with_name(path.name + '.recovery-notice')


def _bytes(path: Path) -> bytes | None:
    """The file's bytes, None without a file; waits out a short lock."""
    for wait in (*BUSY_WAITS, None):
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def _decoded(raw, decode):
    """(payload, readable). ``decode`` may fail in its own ways (a key store raises OSError)."""
    if raw:
        try:
            return decode(raw), True
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
    return None, False


def good_copy(path, decode=json_object):
    """(bytes, payload) of the spare copy, or (None, None)."""
    try:
        raw = _bytes(good_path(path))
    except OSError:
        return None, None
    payload, readable = _decoded(raw, decode)
    return (raw, payload) if readable else (None, None)


def remember(path, raw: bytes, *, newer_than=None) -> None:
    """Keep ``raw`` as the spare copy; a copy that cannot be written is not the caller's problem."""
    spare = good_path(path)
    try:
        if newer_than is not None:
            try:
                if spare.stat().st_mtime_ns >= newer_than:
                    return
            except FileNotFoundError:
                pass
        _keep_fuller(spare, raw)
        write_bytes_atomic(spare, raw)      # on the disk too: after a power failure it was the same length, all zeros
    except OSError:
        _log.info('没有更新备份 %s', spare, exc_info=True)


def _keep_fuller(spare: Path, raw: bytes) -> None:
    """One wrong but well-formed save must not leave the shrunken content as the only copy."""
    try:
        old = spare.read_bytes()
    except OSError:
        return
    if len(old) < 512 or len(raw) * 2 >= len(old):
        return
    stem = spare.name + '-fuller-'
    fuller = sorted(spare.parent.glob(stem + '*'))
    if any(path.read_bytes() == old for path in fuller):
        return
    write_bytes_atomic(spare.with_name(stem + datetime.now().strftime('%Y%m%d-%H%M%S-%f')), old)
    for path in fuller[:max(0, len(fuller) - FULLER_COPIES + 1)]:
        path.unlink(missing_ok=True)


def forget(path) -> None:
    """Delete a file for good, with every copy of it: the user asked for it to be gone."""
    path = Path(path)
    for name in (path, good_path(path), notice_path(path), *path.parent.glob(path.name + '.last-good-fuller-*'),
                 *path.parent.glob(path.name + '.damaged-*')):
        name.unlink(missing_ok=True)


def set_aside(path, raw: bytes) -> Path:
    """The damaged bytes under their own name, on disk before anything replaces the original; the same bytes once."""
    path = Path(path)
    for known in path.parent.glob(path.name + '.damaged-*'):
        try:
            if known.stat().st_size == len(raw) and known.read_bytes() == raw:
                return known
        except OSError:
            continue
    aside = path.with_name(path.name + '.damaged-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    with aside.open('xb') as saved:
        saved.write(raw)
        saved.flush()
        os.fsync(saved.fileno())
    return aside


def leave_notice(path, aside: Path | None, *, restored: bool) -> None:
    """``aside``: the damaged file, None when the file was gone."""
    try:
        write_bytes_atomic(notice_path(path), ((aside.name if aside else GONE) + ('\nrestored' if restored else '')).encode('utf-8'))
    except OSError:
        _log.warning('无法保存恢复提示', exc_info=True)


def take_notice(path):
    """(damaged file or None when it was gone, whether a good copy replaced it) once, or None. Only the window calls this."""
    path = Path(path)
    notice = notice_path(path)
    try:
        name, _, state = notice.read_text(encoding='utf-8').partition('\n')
        if name == GONE:
            notice.unlink()
            return None, state.strip() == 'restored'
        if not name.startswith(path.name + '.damaged-') or Path(name).name != name:
            return None
        notice.unlink()
        return path.with_name(name), state.strip() == 'restored'
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        _log.warning('暂时无法读取恢复提示', exc_info=True)
        return None


def make_room(path, decode=json_object) -> Path | None:
    """Move a damaged file aside when no spare copy can replace it, so that the next save starts a new one.

    For a store whose writers refuse a file they cannot read; ``write`` does this by itself."""
    path = Path(path)
    raw = _bytes(path)
    if raw is None or _decoded(raw, decode)[1] or good_copy(path, decode)[0] is not None:
        return None
    aside = set_aside(path, raw)
    if _bytes(path) != raw:             # somebody saved it meanwhile
        aside.unlink(missing_ok=True)
        return None
    path.unlink()
    leave_notice(path, aside, restored=False)
    _log.warning('%s 损坏，也没有备份，原件移到 %s', path, aside)
    return aside


def _seen(path: Path, seen: bool) -> None:
    key, now = str(path), time.monotonic()
    with _UNSEEN_LOCK:
        if not seen:
            _UNSEEN[key] = now
        elif now - _UNSEEN.get(key, now) > 1.5:
            # Not sooner: one save reads a file several times, and the first answer was defaults.
            del _UNSEEN[key]


def load(path, decode=json_object):
    """The file's payload, None when there is no file and no spare copy of it.

    Raises OSError while another program holds it and ValueError when it is damaged; both only
    when there is no spare copy to answer with."""
    path = Path(path)
    try:
        raw = _bytes(path)
    except OSError:
        payload = good_copy(path, decode)[1]
        _seen(path, payload is not None)
        if payload is None:
            raise
        return payload
    if raw is None:
        _observe(path, None)
        _seen(path, True)
        good, payload = good_copy(path, decode)
        if good is not None:
            try:
                if _bytes(path) is None:
                    write_bytes_atomic(path, good)
                    _observe(path, good, committed=True)
                    leave_notice(path, None, restored=True)
                    _log.warning('%s 不见了，已换回上一次能用的内容', path)
            except OSError:
                _log.warning('暂时无法放回 %s', path, exc_info=True)
        return payload
    payload, readable = _decoded(raw, decode)
    if not readable and _just_written(path):
        time.sleep(.025)                # a writer without an atomic replace may be half way
        raw = _bytes(path)
        payload, readable = _decoded(raw, decode)
    _observe(path, raw)
    if readable:
        _seen(path, True)
        try:
            remember(path, raw, newer_than=path.stat().st_mtime_ns)
        except OSError:
            pass
        return payload
    good, payload = good_copy(path, decode)
    _seen(path, True)                   # write() looks at the damaged bytes itself
    if good is None:
        raise ValueError(f'{path.name} 读不出来，也没有能用的备份')
    try:
        if _bytes(path) == raw:         # nobody repaired or saved it meanwhile
            aside = set_aside(path, raw)
            write_bytes_atomic(path, good)
            _observe(path, good, committed=True)
            leave_notice(path, aside, restored=True)
            _log.warning('%s 损坏，已换回上一次能用的内容；原件在 %s', path, aside)
    except OSError:
        _log.warning('暂时无法修复 %s', path, exc_info=True)
    return payload


# Reads of these stores may restore a missing file or refresh the spare.
# Serialize them with deletion too, so an old reader cannot restore a removed key.
shared_load = updating(lambda path, *args, **kwargs: path)(load)


def _just_written(path: Path) -> bool:
    try:
        return abs(time.time() - path.stat().st_mtime) < 2
    except OSError:
        return False


def write(path, raw: bytes, decode=json_object, *, private=False) -> Path:
    """Replace the file and its spare copy. Never over content nobody has read.

    ``private``: keys and memories. What the user takes out of them must not stay in a fuller copy."""
    path = Path(path)
    current = _bytes(path)
    _observe(path, current)
    with _UNSEEN_LOCK:
        unseen = str(path) in _UNSEEN       # until a reading succeeds: the caller may keep its defaults for hours
    aside = None
    if current is not None and current != raw:
        if not _decoded(current, decode)[1]:
            aside = set_aside(path, current)
        elif unseen:
            # The caller started from defaults because the file was locked; saving those would
            # drop everything in it.
            raise OSError(f'{path.name} 刚才被别的程序占用，没有读到原来的内容；为避免盖掉它，这次没有保存。请再试一次，不行就重新打开程序')
    write_bytes_atomic(path, raw)
    _observe(path, raw, committed=True)
    if private:
        for fuller in path.parent.glob(path.name + '.last-good-fuller-*'):
            fuller.unlink(missing_ok=True)
        good_path(path).unlink(missing_ok=True)
    remember(path, raw)
    if aside is not None:
        leave_notice(path, aside, restored=False)
        _log.warning('%s 已重新建立，读不出来的原件在 %s', path, aside)
    return path


def write_json(path, payload, decode=json_object, *, indent=2, private=False) -> Path:
    return write(path, (json.dumps(payload, ensure_ascii=False, indent=indent) + '\n').encode('utf-8', 'whole-characters'), decode, private=private)
