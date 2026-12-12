"""Serialize settings changes and preserve confirmed corrupt input before recovery."""
from contextlib import contextmanager
from datetime import datetime
import errno
import json
import logging
import os
import sys
from pathlib import Path
import time

from .atomic_files import write_text_atomic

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
        return {}, None
    try:
        payload = json.loads(raw.decode('utf-8-sig'))
        if isinstance(payload, dict):
            return payload, None
    except ValueError:
        pass
    return None, raw


def _notice_path(path):
    return path.with_name(path.name + '.recovery-notice')


def take_recovery_notice(path):
    """Only the GUI consumes this notice. A worker can leave it for a later launch."""
    path = Path(path)
    notice = _notice_path(path)
    try:
        name = notice.read_text(encoding='utf-8')
        if not name.startswith(path.name + '.damaged-') or Path(name).name != name:
            return None
        notice.unlink()
        return path.with_name(name)
    except FileNotFoundError:
        return None
    except OSError:
        _log.warning('暂时无法读取设置恢复提示', exc_info=True)
        return None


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
            backup = None
            if damaged is not None:
                backup = path.with_name(path.name + '.damaged-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
                with backup.open('xb') as saved:
                    saved.write(damaged)
                    saved.flush()
                    os.fsync(saved.fileno())
                payload = {}
            result = mutate(payload)
            if result is not False or backup is not None:
                write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + '\n')
            if backup is not None:
                _log.warning('工作台设置已重建，损坏的原件保存在 %s', backup)
                try:
                    write_text_atomic(_notice_path(path), backup.name)
                except OSError:
                    _log.warning('无法保存设置恢复提示', exc_info=True)
            return result
    except OSError:
        if required:
            raise
        _log.warning('跳过本次工作台附带记录，未覆盖设置 %s', path, exc_info=True)
        return False
