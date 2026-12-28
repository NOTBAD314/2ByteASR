"""Looking at a thread's stack must not keep the function it is in alive: a paintEvent's QPainter has to end with it."""
from __future__ import annotations

import sys
import threading
import time
import weakref

import pytest
from PySide6.QtCore import QEventLoop, QTimer

from twobyteasr.diagnostics import gui_stall_watchdog as watchdog_module
from twobyteasr.diagnostics.gui_stall_watchdog import GuiStallWatchdog
from twobyteasr.diagnostics.thread_stacks import ThreadStacks


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class Painter:
    """Stands for a QPainter: a local that has to be gone when its function returns."""


def paint(refs) -> None:
    painter = Painter()
    refs.append(weakref.ref(painter))
    sum(range(300))


def test_the_watchdog_keeps_no_local_of_the_gui_thread_alive(app, monkeypatch):
    emitted = []
    monkeypatch.setattr(GuiStallWatchdog, '_emit', lambda self, record: emitted.append(dict(record)))
    monkeypatch.setattr(watchdog_module, 'BEAT_MS', 2)      # many samples in a short stall
    monkeypatch.setattr(watchdog_module, 'STALL_MS', 100.0)
    switch = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)                             # the threads take turns often, as on a busy computer
    watchdog = GuiStallWatchdog()
    watchdog.start()
    kept = calls = 0
    try:
        until = time.perf_counter() + 2.0                   # the GUI thread is busy: a stall
        while time.perf_counter() < until:
            refs = []
            paint(refs)
            kept += refs[0]() is not None
            calls += 1
        loop = QEventLoop()
        QTimer.singleShot(300, loop.quit)
        loop.exec()
    finally:
        sys.setswitchinterval(switch)
        watchdog.stop()
    samples = sum(record.get('samples', 0) for record in emitted if record['kind'] == 'GUI_STALL')
    assert samples >= 10, (samples, calls)
    assert kept == 0, f'{kept} of {calls} calls ended with their local still alive ({samples} samples)'


def test_stacks_name_the_calls_of_every_thread_from_the_innermost_out():
    ready, end = threading.Event(), threading.Event()

    def inner():
        ready.set()
        end.wait(20)

    def outer():
        inner()

    thread = threading.Thread(target=outer)
    thread.start()
    try:
        assert ready.wait(20)
        reader = ThreadStacks()
        for _ in range(2):                                  # the second reading starts afresh
            stacks = reader.read()
            names = [name for _path, _line, name in stacks[thread.ident]]
            assert names.index('inner') < names.index('outer')
            path, line, _name = stacks[thread.ident][names.index('outer')]
            assert path.endswith('test_stacks_without_held_frames.py')
            assert line == outer.__code__.co_firstlineno + 1
            assert any(name == 'test_stacks_name_the_calls_of_every_thread_from_the_innermost_out'
                       for _path, _line, name in stacks[threading.get_ident()])
    finally:
        end.set()
        thread.join()
