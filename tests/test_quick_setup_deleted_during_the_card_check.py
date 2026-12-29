"""The quick chooser can be deleted at the moment its graphics card check ends (2026-12-29).

The check runs on a thread of its own. It used to hand its result over with a signal of an object that
belongs to the window. PySide first looks whether that object still exists, then lets go of Python's
lock and only then calls Qt. When the GUI thread deleted the window in between, the call reached freed
memory and the whole program ended with a segmentation fault, which no ``except`` catches.
"""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
CHECK_THREAD = "quick-setup-cuda"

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
from twobyteasr.app.quick_setup import QuickSetupDialog
from twobyteasr.system import hardware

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


hardware.detect_cuda_runtime = check
for round_ in range(6):
    checking.clear()
    end.clear()
    dialog = QuickSetupDialog(plan_keys=["local", "cloud", "light"], size_of=lambda _backends: 1.0)
    assert checking.wait(30)
    worker = next(thread for thread in threading.enumerate() if thread.name == "quick-setup-cuda")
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


def _open():
    from twobyteasr.app.quick_setup import QuickSetupDialog
    return QuickSetupDialog(plan_keys=["local", "cloud", "light"], size_of=lambda _backends: 1.0)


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
    result = subprocess.run([sys.executable, "-c", DELETE_WHILE_THE_CHECK_ENDS], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0 and "survived" in result.stdout, (
        f"exit {result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-4000:]}")


def test_the_check_thread_calls_nothing_of_qt(monkeypatch):
    """The cause itself, on every system: no Qt call on that thread, whatever the window does meanwhile."""
    from twobyteasr.system import hardware

    app = QApplication.instance() or QApplication([])
    status = hardware.CudaRuntimeStatus(True, "ready", "", "", "NVIDIA GeForce RTX 3090", 24576)
    monkeypatch.setattr(hardware, "detect_cuda_runtime", lambda: status)
    calls = []

    def note(_frame, event, function):
        if event == "c_call" and threading.current_thread().name == CHECK_THREAD:
            owner = getattr(function, "__self__", None)
            calls.append((type(owner).__module__, getattr(function, "__qualname__", repr(function))))

    threading.setprofile(note)
    try:
        dialog = _open()
        assert _wait_until(app, lambda: dialog._cuda is not None)
        assert _wait_until(app, lambda: all(thread.name != CHECK_THREAD for thread in threading.enumerate()))
    finally:
        threading.setprofile(None)
    assert dialog._cuda is status and dialog.cards["local"].isEnabled()
    assert calls, "the check's thread was not watched"
    assert [call for call in calls if call[0].startswith(("PySide6", "shiboken6", "Shiboken"))] == []
    _delete(dialog)


def test_a_check_that_fails_is_answered_with_no_result(monkeypatch):
    from twobyteasr.app.quick_setup import QuickSetupDialog
    from twobyteasr.system import hardware

    app = QApplication.instance() or QApplication([])

    def broken():
        raise OSError("no nvidia-smi")

    answers, checked = [], QuickSetupDialog._cuda_checked
    monkeypatch.setattr(hardware, "detect_cuda_runtime", broken)
    monkeypatch.setattr(QuickSetupDialog, "_cuda_checked",
                        lambda self, status: (checked(self, status), answers.append(status)))
    dialog = _open()
    assert _wait_until(app, lambda: answers)
    assert answers == [None] and dialog._cuda is None and dialog._cuda_answered
    dialog.select("cloud")
    assert dialog.choice == "cloud"
    _delete(dialog)
