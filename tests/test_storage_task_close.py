import threading
from types import SimpleNamespace

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QDialog

from twobyteasr.local_models import model_storage
from twobyteasr.storage.storage_ui import StoragePanel


def test_storage_scan_cancelled_on_settings_close(tmp_path):
    app = QApplication.instance() or QApplication([])
    dialog = QDialog()
    panel = StoragePanel(dialog)
    stop = threading.Event()
    gate = threading.Event()
    panel._run(lambda cancel: gate.wait(2), lambda _: None)
    stop = panel.worker.cancel
    dialog.show()
    dialog.reject()
    assert stop.is_set()
    stop.clear()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert stop.is_set()
    gate.set()
    panel.worker.thread.join(3)


def test_hash_checks_notice_cancellation_before_scanning(tmp_path, monkeypatch):
    def slow(*args, **kwargs):
        raise AssertionError("should not scan after cancel")
    monkeypatch.setattr(model_storage, "scan_model_registry", slow)
    ok, reason = model_storage.verify_model_files(tmp_path, "x", cancelled=lambda: True)
    assert not ok and "取消" in reason


def test_close_waits_for_permanent_deletion_without_blocking_gui():
    import time
    from PySide6.QtWidgets import QWidget
    from twobyteasr.local_models import model_removal_jobs as jobs
    app = QApplication.instance() or QApplication([])
    gate = threading.Event()
    class Window(QWidget):
        def closeEvent(self, event):
            if jobs.defer_close(self):
                event.ignore()
            else:
                event.accept()
    window = Window()
    window.show()
    jobs.start('synthetic', 2, lambda advance: (advance(), gate.wait(3), advance()))
    try:
        started = time.monotonic()
        assert not window.close()
        assert time.monotonic() - started < .1 and window.isVisible()
        assert jobs.status()[1:] == (1, 2)
    finally:
        gate.set()
    deadline = time.monotonic()+3
    while window.isVisible() and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.005)
    assert not window.isVisible()

def test_file_hash_can_stop_mid_file(tmp_path, monkeypatch):
    import json
    import hashlib
    data = b'x' * (5 * 1024 * 1024)
    (tmp_path/'x.bin').write_bytes(data)
    spec = dict(path='.', required_files=['x.bin'], sha256={'x.bin': hashlib.sha256(data).hexdigest()})
    (tmp_path/'dependencies.lock.json').write_text(json.dumps(dict(models={'x':spec})))
    monkeypatch.setattr(model_storage, 'scan_model_registry', lambda **kw: SimpleNamespace(record=lambda key: None))
    calls = iter([False, False, False, True])
    ok, reason = model_storage.verify_model_files(tmp_path, 'x', cancelled=lambda: next(calls))
    assert not ok and '取消' in reason
