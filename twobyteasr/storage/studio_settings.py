"""Serialize settings changes and preserve confirmed corrupt input before recovery."""
from contextlib import contextmanager
import errno
import json
import logging
import os
import sys
from pathlib import Path
import time

from . import kept_copy
from .atomic_files import write_bytes_atomic

_log = logging.getLogger(__name__)


@contextmanager
def _locked(path, required):
    # Never unlink this file. All processes must lock the same filesystem object.
    with path.with_suffix(path.suffix + '.lock').open('a+b') as lock:
        qt = sys.modules.get('PySide6.QtCore')
        app = qt.QCoreApplication.instance() if qt else None
        gui = app is not None and qt.QThread.currentThread() == app.thread()
        deadline = time.monotonic() + (.15 if gui or not required else 4.)
        if os.name == 'nt':
            import msvcrt
            def acquire():
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            def acquire():
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            try:
                acquire()
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) and getattr(error, 'winerror', None) != 33:
                    raise
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError('工作台设置正在由另一进程写入') from error
                time.sleep(min(.005, left))
        try:
            yield
        finally:
            if os.name == 'nt':
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _read(path):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if path.name == "settings.json" and path.parent.name == "SubtitleStudioPreview":
            try:
                return kept_copy.json_object(_external_copy(path).read_bytes()), None
            except FileNotFoundError:
                pass
            except ValueError as exc:
                raise OSError("工作台备份损坏，已保留原件") from exc
        return {}, None
    try:
        payload = json.loads(raw.decode('utf-8-sig'))
        if isinstance(payload, dict):
            return payload, None
    except ValueError:
        pass
    return None, raw


def take_recovery_notice(path):
    """Only the GUI consumes this notice. A worker can leave it for a later launch."""
    found = kept_copy.take_notice(path)
    return found[0] if found else None


def _external_copy(path):
    return path.parent.parent / "settings-backup" / "studio.json"


def _remember_studio(path, raw):
    if path.name == "settings.json" and path.parent.name == "SubtitleStudioPreview":
        try:
            spare = _external_copy(path)
            if not spare.is_file() or spare.read_bytes() != raw:
                write_bytes_atomic(spare, raw)
        except OSError:
            _log.warning("无法备份工作台设置", exc_info=True)


def protect_studio_settings(path):
    """Seed the separate backup on upgrade. Only restore an absent primary under lock."""
    path = Path(path)
    try:
        if not path.is_file() and not _external_copy(path).is_file():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with _locked(path, False):
            try:
                raw = path.read_bytes()
            except FileNotFoundError:
                raw = _external_copy(path).read_bytes()
                kept_copy.json_object(raw)
                write_bytes_atomic(path, raw)
                kept_copy.remember(path, raw)
                _log.info("工作台设置文件缺失，已从独立备份恢复")
            else:
                kept_copy.json_object(raw)
                _remember_studio(path, raw)
    except (OSError, ValueError):
        _log.warning("工作台设置备份或恢复未完成", exc_info=True)


def update_settings(path, mutate, *, required=True):
    """Optional history/cover updates must not turn a successful user action into a failure."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _locked(path, required):
            payload, damaged = _read(path)
            if damaged is not None:
                time.sleep(.025)
                payload, again = _read(path)
                if again is not None and again != damaged:
                    raise OSError('设置文件内容仍在变化，本次保留原文件')
                damaged = again
            backup = spare = None
            if damaged is not None:
                backup = kept_copy.set_aside(path, damaged)
                # The last content that could be read, else a new file.
                spare = kept_copy.good_copy(path)[1]
                payload = spare or {}
            result = mutate(payload)
            if result is not False or backup is not None:
                if payload.get("recent_projects"):
                    payload.pop("recent_projects_cleared", None)
                raw = (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
                write_bytes_atomic(path, raw)
                kept_copy.remember(path, raw)
                _remember_studio(path, raw)
            if backup is not None:
                _log.warning('工作台设置已%s，损坏的原件保存在 %s', '换回上一次能用的内容' if spare else '重建', backup)
                kept_copy.leave_notice(path, backup, restored=spare is not None)
            return result
    except OSError:
        if required:
            raise
        _log.warning('跳过本次工作台附带记录，未覆盖设置 %s', path, exc_info=True)
        return False
