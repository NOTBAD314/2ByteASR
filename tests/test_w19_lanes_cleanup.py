"""Linked audio damage, asynchronous mascot teardown, and idle worker protocol."""
import io
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from tests.test_storage_maintenance_ui import service  # noqa: F401
from twobyteasr.app.bunny_loop_player import _Helper
from twobyteasr.storage import maintenance_process


def test_close_does_not_wait_or_clean_on_the_calling_thread():
    helper = _Helper()
    waiting = threading.Event()
    release = threading.Event()
    waits = []

    def wait(timeout):
        waits.append((threading.get_ident(), timeout))
        waiting.set()
        assert release.wait(2)
        return 0

    pipe = io.BytesIO()
    helper.process = SimpleNamespace(stdin=pipe, wait=wait)
    caller = threading.get_ident()
    try:
        helper.close()
        helper.close()
        assert waiting.wait(1) and pipe.closed and Path(helper.folder).exists()
        assert waits == [(waits[0][0], .5)] and waits[0][0] != caller
        assert not helper.alive()
    finally:
        release.set()
    _gone(helper)


def _gone(helper):
    until = time.monotonic() + 5
    while Path(helper.folder).exists() and time.monotonic() < until:
        time.sleep(.01)
    assert not Path(helper.folder).exists()


def test_close_during_launch_cannot_leave_a_late_helper(monkeypatch):
    helper = _Helper()
    started = threading.Event()
    resume = threading.Event()
    stopped = threading.Event()

    def launch():
        started.set()
        assert resume.wait(2)
        helper.process = SimpleNamespace(stdin=io.BytesIO(), wait=lambda timeout: stopped.set())

    monkeypatch.setattr(helper, '_start', launch)
    loop = SimpleNamespace(key='pose', size=(1, 1), frames=[bytes(4)], blinks={})
    helper.load(loop)
    try:
        assert started.wait(2)
        helper.close()
        helper.load(loop)
        assert helper._number == 1
    finally:
        resume.set()
    _gone(helper)
    assert stopped.is_set()


def test_helper_that_ignores_eof_is_reaped():
    from twobyteasr.system.processes import hidden_subprocess_kwargs, stop_process_tree

    helper = _Helper()
    child = helper.process = subprocess.Popen(
        [sys.executable, '-c', 'import time; time.sleep(15)'], stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **hidden_subprocess_kwargs())
    try:
        helper.close()
        _gone(helper)
        assert child.poll() is not None
    finally:
        if child.poll() is None:
            stop_process_tree(child)


@pytest.mark.parametrize(('word', 'status'), [(b'idle\n', 'completed'), (b'busy\n', 'interrupted'),
                                             (b'stop\n', 'interrupted'), (b'', 'interrupted')])
def test_real_idle_worker_normal_protocol_is_quiet(word, status, tmp_path, monkeypatch):
    import json
    from twobyteasr.system.processes import stop_process_tree

    profile = tmp_path / 'isolated'
    monkeypatch.setenv('TWOBYTEASR_TEST_ROOT', str(profile))
    worker = maintenance_process.start_helper()
    try:
        if word:
            worker.stdin.write(word)
            worker.stdin.flush()
        else:
            worker.stdin.close()
        assert worker.wait(timeout=25) == 0
        receipts = list(profile.rglob('maintenance-result.json'))
        assert len(receipts) == 1
        assert json.loads(receipts[0].read_text('utf8'))['status'] == status
    finally:
        if worker.poll() is None:
            stop_process_tree(worker)
        worker.stdin.close()


def test_worker_does_not_silence_partial_failure_or_exception(monkeypatch):
    monkeypatch.setenv('TWOBYTEASR_PROCESS_ROLE', 'test')
    monkeypatch.setattr(maintenance_process, '_stdin_lines', lambda: ())
    monkeypatch.setattr(maintenance_process, 'run', lambda lines: 'partial')
    assert maintenance_process.main() == 2

    def fail(lines):
        raise OSError('cannot inspect storage')

    monkeypatch.setattr(maintenance_process, 'run', fail)
    assert maintenance_process.main() == 1


def test_clean_interruption_retries_without_erroneous_exit_message(service, monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.storage import storage_ui as ui

    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    monkeypatch.setattr(ui, 'StorageService', lambda: service)

    def start(worker):
        worker.process = SimpleNamespace(poll=lambda: 0)
        service.write_state_json('maintenance-result.json', dict(status='interrupted', time=time.time()))

    monkeypatch.setattr(ui.StorageMaintenanceProcess, 'start', start)
    task = ui.IdleStorageMaintenance(owner)
    try:
        task.check()
        task.worker.finished.emit()
        row = ui._read_receipt(service, task.STATE)
        assert row['status'] == 'interrupted' and not row['error']
        assert not row['last_success'] and 0 < task.retry_after - time.time() <= task.RETRY
    finally:
        task.stop()
        owner.deleteLater()
        app.processEvents()
