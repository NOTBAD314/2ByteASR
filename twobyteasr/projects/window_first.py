"""Heavy Python work on a background thread, beside a window that needs the same interpreter."""
import threading
import time
from contextlib import contextmanager


class Superseded(RuntimeError):
    """The document moved on while a check for its own purposes ran; nothing was found wrong."""


class _Turns(threading.local):
    resume = 0.0
    stopped = None
    until = 0.0


_turns = _Turns()


@contextmanager
def after_the_window(stopped, *, patience=1.5):
    """A check nobody waits for: it ends when ``stopped()``, and rests while somebody works in the window."""
    held = _turns.stopped, _turns.until
    _turns.stopped, _turns.until = stopped, time.monotonic() + patience
    try:
        yield
    finally:
        _turns.stopped, _turns.until = held


def breathe():
    """Between two steps on a background thread. The window needs the interpreter after every call into Qt; one
    check in long steps next to it held an edit of 90 ms for 300 to 600 ms."""
    if threading.current_thread() is threading.main_thread():
        return
    if _turns.stopped is not None:
        from ..playback.playback_gc_budget import recent_gui_interaction
        while not _turns.stopped() and time.monotonic() < _turns.until and recent_gui_interaction(.3):
            time.sleep(.012)
        if _turns.stopped():
            raise Superseded()
    if time.perf_counter() - _turns.resume >= .004:
        time.sleep(.001)            # sleep(0) on Windows can take the interpreter again at once
        _turns.resume = time.perf_counter()
