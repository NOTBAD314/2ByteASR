"""Asking a widget for its thread must not cost Qt its main thread object (2026-12-27).

PySide makes the thread a child of the object that was asked. Collected with it in a reference cycle, Qt's object for the
main thread was deleted, and a later Studio page crashed. The check runs in a process of its own: a failure would take
Qt down with it.
"""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CHECK = '''
import gc
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication, QWidget
from twobyteasr.design.widget_teardown import thread_of

gc.disable()
app = QApplication([])
app.thread()                    # the app has asked before: the wrapper is older than the page and is cleared first
for _ in range(20):
    page = QWidget()
    page.itself = page          # a cycle, like the ones of a Studio page
    assert thread_of(page) == QThread.currentThread()
    del page
    gc.collect()
    assert isinstance(QThread.currentThread(), QThread), 'the main thread object is gone'
print('kept')
'''


def test_a_collected_widget_leaves_the_main_thread_object_alone():
    done = subprocess.run([sys.executable, '-c', CHECK], cwd=ROOT, capture_output=True, text=True, timeout=120,
                          env=dict(os.environ, QT_QPA_PLATFORM='offscreen'))
    assert done.returncode == 0 and done.stdout.strip().endswith('kept'), done.stdout + done.stderr


def test_the_answer_is_the_widgets_own_thread():
    from twobyteasr.design.widget_teardown import thread_of

    class Elsewhere:
        def thread(self):
            return 'another thread'
    assert thread_of(Elsewhere()) == 'another thread'
