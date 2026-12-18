"""Cancellable work shared by chat previews and private Studio job receipts."""
from __future__ import annotations

import time
from concurrent.futures import Future, TimeoutError

from PySide6.QtCore import QThread, QTimer, Signal


def interrupted(worker, check):
    if worker.isInterruptionRequested():
        return True
    try:
        check()
    except PermissionError:
        return True
    return False


class Job(QThread):
    progress = Signal(str)
    delivered = Signal(object)
    failed = Signal(str)

    def __init__(self, work, check, *, label):
        super().__init__()
        self.work = work
        self.check = check
        self.label = label

    def cancelled(self):
        return interrupted(self, self.check)

    def run(self):
        try:
            if self.cancelled():
                raise PermissionError('没有读取字幕的权限')
            result = self.work(self.progress.emit, self.cancelled)
            if self.cancelled():
                raise PermissionError('已取消' + self.label)
            self.delivered.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc)[:120] if isinstance(exc, (ValueError, PermissionError))
                             else self.label + '失败，工程未修改。' + type(exc).__name__)


def watch(owner, read, check, cancel, progress):
    """Watch an already dispatched job in the GUI thread, without a nested event loop."""
    future = Future()
    timer = QTimer(owner)
    previous = None

    def poll():
        nonlocal previous
        try:
            if future.cancelled():
                cancel()
                return
            check()
            result = read()
            if result.get('status') not in ('running', 'queued', 'cancelling'):
                future.set_result(result)
                return
            detail = result.get('progress') or {}
            line = str(detail.get('stage') or detail.get('message') or '等待工作台处理')[:60]
            if detail.get('total'):
                line += f" {detail.get('done', 0)}/{detail['total']}"
            if line != previous:
                progress(line)
                previous = line
        except Exception as exc:
            try:
                if not future.done():
                    cancel()
            except Exception as error:
                exc = RuntimeError(f'{exc} (cancel: {type(error).__name__})')
            finally:
                if not future.done():
                    future.set_exception(exc)
        finally:
            if future.done():
                timer.stop()
                timer.deleteLater()

    timer.destroyed.connect(lambda *_: future.cancel())
    timer.timeout.connect(poll)
    timer.start(150)
    poll()
    return future


def wait(worker, future):
    """A background worker waits only for a local result. No new AI round is sent."""
    start = time.monotonic()
    try:
        while not worker.isInterruptionRequested():
            try:
                return future.result(timeout=.08)
            except TimeoutError:
                if future.done():
                    raise
        future.cancel()
        raise InterruptedError('已取消等待工作台任务')
    finally:
        worker._job_wait_seconds = getattr(worker, '_job_wait_seconds', 0.) + time.monotonic() - start
