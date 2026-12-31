"""Final recovery flush on the existing Studio close-cleanup thread."""
from __future__ import annotations

import threading
from time import perf_counter


def confirm_retry(message):
    """Called only on the GUI thread after an application close was requested."""
    from PySide6.QtWidgets import QMessageBox
    from ..i18n import tr
    box = QMessageBox(QMessageBox.Icon.Critical, tr("未能保存退出前的修改"),
                      tr("最新修改尚未写入恢复点。请检查磁盘空间和文件权限后重试。"))
    box.setDetailedText(str(message))
    retry = box.addButton(tr("重试保存"), QMessageBox.ButtonRole.AcceptRole)
    discard = box.addButton(tr("放弃这次修改并退出"), QMessageBox.ButtonRole.DestructiveRole)
    box.setDefaultButton(retry)
    box.exec()
    return box.clickedButton() is not discard


def retry_from_cleanup(page, message):
    """The main window remains hidden until the GUI has made a decision."""
    from PySide6.QtCore import QTimer
    answer = []
    ready = threading.Event()

    def ask():
        try:
            answer.append(confirm_retry(message))
        finally:
            ready.set()

    QTimer.singleShot(0, page, ask)
    ready.wait()
    return answer[0]


def finish_recovery(previous, write_lock, write, session_id, phases, *, retry=None):
    """Keep the session's text/checkpoint caches alive until the last write.

    The main-window dirty guard normally drains the queue before teardown.
    A direct page close can still race an older recovery. Never let its
    elapsed time decide whether the final revision is durable.
    """
    from ..diagnostics.save_trace import SaveTrace
    from .studio_project import release_autosave_session
    started = perf_counter()
    if previous is not None and previous.is_alive() and previous is not threading.current_thread():
        previous.join()
    phases['autosave_wait_ms'] = (perf_counter() - started) * 1000
    try:
        if write is None:
            phases.setdefault('autosave_status', 'clean')
            return
        while True:
            trace = SaveTrace()
            started = perf_counter()
            try:
                with write_lock, trace.activate(), trace.observe_gc():
                    phases['autosave_lock_ms'] = (perf_counter() - started) * 1000
                    timings = write()
                for key, value in timings.items():
                    if isinstance(value, (float, int)):
                        phases['autosave_' + key] = value
                phases['autosave_status'] = 'saved'
                phases['autosave_ipc_bytes'] = trace.counters.get('ipc_request_bytes', 0)
                phases['autosave_worker_ms'] = sum(e['duration_ms'] for e in trace.events
                                                   if e['stage'] == 'worker.compute')
                return
            except Exception as exc:
                phases['autosave_status'] = f'failed:{type(exc).__name__}'
                if retry is None:
                    return
                if not retry(str(exc)):
                    phases['autosave_discard_confirmed'] = True
                    return
                phases['autosave_retries'] = phases.get('autosave_retries', 0) + 1
    finally:
        started = perf_counter()
        release_autosave_session(session_id)
        phases['autosave_release_ms'] = (perf_counter() - started) * 1000
