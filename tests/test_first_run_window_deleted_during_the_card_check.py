"""The first-run window can be deleted at the moment its graphics card check ends (2026-12-29).

The check runs on a thread of its own. It used to hand its result over with a signal of an object that
belongs to the window. PySide first looks whether that object still exists, then lets go of Python's
lock and only then calls Qt. When the GUI thread deleted the window in between, the call reached freed
memory and the whole program ended with a segmentation fault, which no ``except`` catches. On Linux
``tests/test_mlx_backend.py`` ended that way in 18 of 48 runs with four at once.
"""
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
PROBE_THREAD = "2ByteASR-CUDA-probe"

# One CPU for the whole process, and the check's thread at the lowest rank right before it hands over
# its result: as soon as it lets go of Python's lock the GUI thread runs, and deletes the window before
# the check's thread gets any further. Only Linux lets a test order the two threads like this; elsewhere
# the same steps run without the order being forced.
DELETE_WHILE_THE_CHECK_ENDS = """
import faulthandler, os, sys, threading, time
faulthandler.enable()
forced = hasattr(os, "sched_setaffinity") and hasattr(os, "SCHED_IDLE")
if forced:
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
from twobyteasr.test_isolation import install
install()
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
app = QApplication([])
from twobyteasr.app import guided_setup_dialog, ui

checking, end = threading.Event(), threading.Event()


def check():
    checking.set()
    end.wait()
    # Keep Python's lock until the GUI thread has woken up and waits for it.
    until = time.perf_counter() + 0.05
    while time.perf_counter() < until:
        pass
    if forced:
        os.sched_setscheduler(threading.get_native_id(), os.SCHED_IDLE, os.sched_param(0))
    return None


guided_setup_dialog.detect_cuda_runtime = check
for round_ in range(6):
    checking.clear()
    end.clear()
    dialog = ui.GuidedSetupDialog()
    assert checking.wait(30)
    worker = next(thread for thread in threading.enumerate() if thread.name == "2ByteASR-CUDA-probe")
    dialog.close()
    dialog.deleteLater()
    # A thread that has Python's lock keeps it until it lets go by itself.
    sys.setswitchinterval(30)
    end.set()
    time.sleep(0.01)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    sys.setswitchinterval(0.005)
    worker.join(30)
    assert not worker.is_alive()
    print("deleted", round_, flush=True)
app.processEvents()
print("survived", flush=True)
"""


def _wait_until(app, reached, seconds=5):
    deadline = time.monotonic() + seconds
    while not reached() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    return reached()


def _delete(dialog):
    dialog.close()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_window_is_deleted_at_the_moment_its_check_ends():
    # A crash ends the interpreter, so this runs in a child process. Freed memory is overwritten there
    # (glibc), so that using it shows at once.
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "MALLOC_PERTURB_": "165"}
    result = subprocess.run([sys.executable, "-c", textwrap.dedent(DELETE_WHILE_THE_CHECK_ENDS)], cwd=ROOT,
                            env=env, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0 and "survived" in result.stdout, (
        f"exit {result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-4000:]}")


def test_the_check_thread_calls_nothing_of_qt(monkeypatch):
    """The cause itself, on every system: no Qt call on that thread, whatever the window does meanwhile."""
    from twobyteasr.app import guided_setup_dialog, ui
    from twobyteasr.system.hardware import CudaRuntimeStatus

    app = QApplication.instance() or QApplication([])
    status = CudaRuntimeStatus(False, "torch_missing", "", "", "NVIDIA GeForce RTX 3090", 24576)
    monkeypatch.setattr(guided_setup_dialog, "detect_cuda_runtime", lambda: status)
    calls = []

    def note(_frame, event, function):
        if event == "c_call" and threading.current_thread().name == PROBE_THREAD:
            owner = getattr(function, "__self__", None)
            calls.append((type(owner).__module__, getattr(function, "__qualname__", repr(function))))

    threading.setprofile(note)
    try:
        dialog = ui.GuidedSetupDialog()
        assert _wait_until(app, lambda: dialog._cuda_status is not None)
        assert _wait_until(app, lambda: all(thread.name != PROBE_THREAD for thread in threading.enumerate()))
    finally:
        threading.setprofile(None)
    assert dialog._cuda_status is status and "RTX 3090" in dialog.gpu_info.text()
    assert calls, "the check's thread was not watched"
    assert [call for call in calls if call[0].startswith(("PySide6", "shiboken6", "Shiboken"))] == []
    _delete(dialog)


def test_a_check_that_fails_leaves_the_window_usable(monkeypatch):
    from twobyteasr.app import guided_setup_dialog, ui

    app = QApplication.instance() or QApplication([])
    asked, answers = threading.Event(), []

    def broken():
        asked.set()
        raise OSError("no nvidia-smi")

    ready = ui.GuidedSetupDialog._cuda_probe_ready
    monkeypatch.setattr(guided_setup_dialog, "detect_cuda_runtime", broken)
    monkeypatch.setattr(ui.GuidedSetupDialog, "_cuda_probe_ready",
                        lambda self, status: (ready(self, status), answers.append(status)))
    dialog = ui.GuidedSetupDialog()
    before = dialog.gpu_info.text()
    assert asked.wait(5) and _wait_until(app, lambda: answers)
    assert answers == [None] and dialog._cuda_status is None
    assert dialog._cuda_answered and dialog.gpu_info.text() != before
    assert "显卡检查失败" in dialog.gpu_info.text() and "CPU" in dialog.gpu_info.text()
    assert "正在后台检查" not in dialog.gpu_info.text()
    dialog._apply_preset("light")
    assert dialog.selected_backends() == ("sensevoice", "off", "off")
    _delete(dialog)
