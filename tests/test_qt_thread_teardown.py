"""Ending a worker's QThread while the GUI thread builds a page (2026-12-11).

``thread.finished.connect(worker.deleteLater)`` deletes the worker in the ending thread: Qt's destructor holds a lock of
its connection table and PySide asks for the GIL in the middle of it. The GUI thread, with the GIL, connecting a signal
behind the same lock, waits for it: both for ever. Seen when a Studio page was opened right after another had closed.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = '''
import faulthandler, sys, time
faulthandler.dump_traceback_later(40, exit=True)
from PySide6.QtCore import QCoreApplication, QObject, QThread, Signal, Slot
from PySide6.QtWidgets import QApplication, QComboBox, QWidget
app = QApplication([])

def build():
    """What opening a page does: many widgets, each connecting signals inside one call."""
    page, until = QWidget(), time.perf_counter()+.04
    while time.perf_counter() < until:
        for _ in range(20):
            QComboBox(page).setEditable(True)
'''
ENGINE = BUILD + '''
from twobyteasr.playback.audio_engine import StudioAudioEngine
for _ in range(12):
    engine = StudioAudioEngine()
    app.processEvents()
    engine.request_shutdown()
    build()
    assert engine.wait_for_shutdown(5)
    del engine
print('moved on')
'''
WORKER = BUILD + '''
import shiboken6
from twobyteasr.system.qt_threads import delete_after

class Worker(QObject):
    done = Signal(int)

    @Slot()
    def run(self):
        self.done.emit(7)
        self.thread().quit()

for number in range(12):
    thread, worker, heard = QThread(), Worker(), []
    worker.moveToThread(thread)
    worker.done.connect(heard.append)
    thread.started.connect(worker.run)
    delete_after(thread, worker)
    thread.start()
    build()
    until = time.perf_counter()+5
    while shiboken6.isValid(worker) and time.perf_counter() < until:
        app.processEvents()
    assert heard == [7] and thread.isFinished() and not shiboken6.isValid(worker), (heard, number)
print('moved on')
'''
SLOW_END = '''
import sys, time
import shiboken6
from PySide6.QtCore import QObject, QThread
from PySide6.QtWidgets import QApplication
from twobyteasr.playback import audio_process
from twobyteasr.playback.audio_engine import StudioAudioEngine
app = QApplication([])

def shutdown(self):
    """An endpoint process that takes its time."""
    time.sleep(.6)
    QThread.currentThread().quit()
audio_process.AudioProcessBridge.shutdown = shutdown

def ended(thread):
    until = time.perf_counter()+5
    while shiboken6.isValid(thread) and not thread.isFinished() and time.perf_counter() < until:
        app.processEvents()
    for _ in range(20):
        app.processEvents(); app.sendPostedEvents(None, 52); time.sleep(.005)

page = QObject()
engine = StudioAudioEngine(page)
thread = engine._thread
engine.request_shutdown()
shiboken6.delete(page)                  # closed while the sound is still ending: this ended the whole program
assert thread.isRunning()
ended(thread)
assert not shiboken6.isValid(thread)

page = QObject()
engine = StudioAudioEngine(page)
assert engine.wait_for_shutdown(5)
ended(engine._thread)
assert engine._thread.parent() is engine and not engine.telemetry_snapshot()['engine_thread_alive']
shiboken6.delete(page)
print('moved on')
'''


LAST_PAGE = '''
import atexit
import threading
import shiboken6
from PySide6.QtCore import QCoreApplication, QObject, QThread
from twobyteasr.system.qt_threads import outlives

app = QCoreApplication([])
started = threading.Event()
finish = threading.Event()


class Retiring(QThread):
    def run(self):
        started.set()
        assert finish.wait(5)
        self.msleep(80)
        print('moved on', flush=True)


page = QObject()
thread = Retiring(page)
thread.start()
assert started.wait(3)
outlives(thread, page)
shiboken6.delete(page)
assert thread.isRunning()
# No more GUI events: the final window closed while its endpoint was retiring.
atexit.register(finish.set)
'''

FAILED_RETIRE = '''
import subprocess, time
from PySide6.QtCore import QCoreApplication
from twobyteasr.playback.audio_engine import StudioAudioEngine
from twobyteasr.system import processes
app = QCoreApplication([])
engine = StudioAudioEngine()
calls = []

class Endpoint:
    pid = 123
    def poll(self):
        return None
    def wait(self, timeout):
        assert 0 <= timeout <= 1.5
        raise subprocess.TimeoutExpired('endpoint', timeout)

def refuse(process, *, deadline_monotonic=None):
    calls.append(deadline_monotonic)
    raise OSError('closing')

processes.stop_process_tree = refuse
engine._worker.process = Endpoint()
before = time.monotonic()
engine.request_shutdown()
assert engine.wait_for_shutdown(4)
assert len(calls) == 1 and before < calls[0] <= before + 8.5
print('moved on')
'''


@pytest.mark.parametrize('script', [ENGINE, WORKER, SLOW_END, LAST_PAGE, FAILED_RETIRE],
                         ids=['audio engine', 'worker', 'a page gone before its sound', 'last-page', 'failed-retire'])
def test_the_gui_thread_goes_on_while_a_worker_ends(script, tmp_path):
    environment = dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONPATH=str(ROOT), PYTHONIOENCODING='utf-8')
    try:
        done = subprocess.run([sys.executable, '-X', 'utf8', '-c', script], cwd=ROOT, env=environment, capture_output=True,
                              text=True, encoding='utf-8', errors='replace', timeout=70)
    except subprocess.TimeoutExpired as stuck:
        pytest.fail(f'the GUI thread stopped: {stuck.stderr}'[-1500:])
    assert done.returncode == 0 and 'moved on' in done.stdout, done.stderr[-3000:]


def test_no_worker_is_deleted_by_its_ending_thread():
    """``delete_after`` takes it away, except where the GUI thread joins the thread (without the GIL) right away."""
    joined = {'audio_output_worker.py', 'secondary_video_legacy.py'}
    found = {path.name for path in (ROOT/'twobyteasr').rglob('*.py')
             if re.search(r'[.]moveToThread[(]', source := path.read_text(encoding='utf-8'))
             and re.search(r'thread[.]finished[.]connect[(][\w.]*(worker|runner|converter)[.]deleteLater[)]', source)}
    assert found <= joined, found - joined
