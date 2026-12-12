"""Track already confirmed permanent removals until all filesystem work has ended."""
import threading

from ..i18n import tr

_lock = threading.Lock()
_jobs = {}
_idle = threading.Condition(_lock)


def _wait_for_quit():
    # A programmatic app.quit() bypasses the window's closeEvent.
    with _idle:
        _idle.wait_for(lambda: not _jobs)


def start(name, total, action):
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance()
    if app is not None and not getattr(app, '_waits_for_model_removals', False):
        app.aboutToQuit.connect(_wait_for_quit)
        app._waits_for_model_removals = True
    token = object()
    with _lock:
        _jobs[token] = [name, 0, total]

    def advanced():
        with _lock:
            _jobs[token][1] += 1

    def run():
        try:
            action(advanced)
        finally:
            with _idle:
                _jobs.pop(token, None)
                _idle.notify_all()
    worker = threading.Thread(target=run, name='model-permanent-removal', daemon=False)
    try:
        worker.start()
    except BaseException:
        with _idle:
            _jobs.pop(token, None)
            _idle.notify_all()
        raise


def status():
    with _lock:
        return ('、'.join(str(v[0]) for v in _jobs.values()),
                sum(v[1] for v in _jobs.values()), sum(v[2] for v in _jobs.values()))


def defer_close(owner):
    names, done, total = status()
    if not names:
        return False
    if getattr(owner, '_removal_wait_dialog', None) is not None:
        return True
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QProgressDialog
    dialog = owner._removal_wait_dialog = QProgressDialog(owner)
    dialog.setWindowModality(Qt.WindowModality.WindowModal)
    dialog.setCancelButton(None)
    dialog.setWindowTitle(tr('正在完成模型删除'))
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)
    timer = QTimer(dialog)
    def refresh():
        names, done, total = status()
        if not names:
            timer.stop()
            dialog.close()
            dialog.deleteLater()
            owner._removal_wait_dialog = None
            QTimer.singleShot(0, owner.close)
            return
        dialog.setRange(0, max(1, total))
        dialog.setValue(done)
        dialog.setLabelText(tr('正在删除 {names}，处理完毕后退出（{done}/{total}）', names=names, done=done, total=total))
    refresh()
    dialog.show()
    timer.timeout.connect(refresh)
    timer.start(100)
    return True
