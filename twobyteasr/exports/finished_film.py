"""The last step of an export: a film that is encoded and checked gets its name, and is never thrown away.

2026-12-24: a virus scanner, a sync tool or a player that had the file (or a small check log beside it) open for a
moment made the last rename fail, and hours of encoding were deleted for it.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
import shutil
import threading
import time

from .export_failure import ExportFailure

_log = logging.getLogger(__name__)
HELD = (5, 32, 33)          # Windows: access denied, sharing violation, lock violation
OWN_NAME_SECONDS = 3        # a scanner is done by then; a player that shows the old film is not
ANY_NAME_SECONDS = 60       # a scanner may read a large new film for long
_KEPT = '_kept_failure'
_left: set[Path] = set()    # small files that could not be deleted yet
_left_lock = threading.Lock()


def drop(*paths) -> None:
    """Delete temporary files; one that is held is left for the next call, never a reason to fail."""
    with _left_lock:
        earlier = set(_left)
        _left.clear()
    paths, earlier = {Path(p) for p in paths}, _undeletable(earlier)
    for wait in (0, .05, .2, .5):
        time.sleep(wait)
        paths = _undeletable(paths)
        if not paths:
            break
    else:
        _log.warning('临时文件仍被占用，稍后再删：%s', ', '.join(map(str, paths)))
    with _left_lock:
        _left.update(paths | earlier)


def _undeletable(paths):
    held = set()
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            held.add(path)
    return held


def _commit(staged, output, overwrite):
    if overwrite:
        os.replace(staged, output)
    elif os.name == 'nt':
        # On Windows rename fails atomically if another export created output.
        os.rename(staged, output)
    else:
        # POSIX rename replaces existing files. Same-filesystem hard-link
        # creation provides the required atomic create-if-absent commit instead.
        # All three render routes stage beside/under the output directory.
        os.link(staged, output)


def _held(error) -> bool:
    return isinstance(error, PermissionError) and getattr(error, 'winerror', None) in HELD


def _check_cancelled(cancelled):
    if cancelled and cancelled():
        raise InterruptedError('render cancelled before publication')


def _free_name(output, put, cancelled):
    """``put(path)`` with the first free 「film (2).mp4」; None while the film itself is held."""
    for number in range(2, 1000):
        other = output.with_name(f'{output.stem} ({number}){output.suffix}')
        if other.exists():
            continue
        try:
            _check_cancelled(cancelled)
            put(other)
            return other
        except FileExistsError:
            continue
        except PermissionError as error:
            if _held(error):
                return None
            raise
    return None


def _copy(staged, other):
    try:
        with open(staged, 'rb') as film, open(other, 'xb') as copy:
            shutil.copyfileobj(film, copy, 8 << 20)
    except FileExistsError:
        raise
    except BaseException:
        other.unlink(missing_ok=True)
        raise


def put_in_place(staged, output, *, overwrite, receipt, cancelled=None) -> None:
    """Give the checked film its name. When another program does not let go of it, keep the film under
    another name in the same folder and raise an ``ExportFailure`` that says where it is."""
    staged, output = Path(staged), Path(output)
    began, wait = None, .02
    while True:
        try:
            _check_cancelled(cancelled)
            return _commit(staged, output, overwrite)
        except PermissionError as error:
            if not _held(error):
                raise
            reason = error
        began = began or time.monotonic()
        waited = time.monotonic() - began
        if waited >= OWN_NAME_SECONDS:
            kept = _free_name(output, lambda other: _commit(staged, other, False), cancelled)
            if kept is None and waited >= ANY_NAME_SECONDS:
                try:
                    kept = _free_name(output, lambda other: _copy(staged, other), cancelled)
                except InterruptedError:
                    raise
                except OSError:
                    _log.warning('没能另存成片 %s', staged, exc_info=True)
                if kept is None:
                    raise reason
            if kept is not None:
                break
        _check_cancelled(cancelled)
        time.sleep(wait)
        wait = min(.5, wait * 2)
    from ..i18n import tr
    failure = ExportFailure(
        str(tr('影片已经压好并检查过，但「{name}」正被别的程序占用，没能用这个名字保存。'
               '成片在同一个文件夹里，名字是「{kept}」，可以直接用，不用重新导出。', name=output.name, kept=kept.name)),
        stage='publish', category='output_io', kept_path=str(kept))
    receipt[_KEPT] = failure
    raise failure from reason


def kept_failure(receipt, error):
    """The message that names the kept film, whatever cleaning up behind it ran into."""
    return receipt.get(_KEPT) or error
