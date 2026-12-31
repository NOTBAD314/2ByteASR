"""Jobs that need the graphics card's memory, and who gives some back for them.

2026-12-23: SAM 2.1 waits in video memory (about 1.5 GB) while a film is open. The recognition models run in
processes of their own and take no reservation from ``vram_scheduler``, so on a 6 or 8 GB card they could run
out of memory beside it; FireRed LLM needs 15.5 GB, so a 16 GB card is no exception. A job that loads a large
model runs inside ``wanted(...)``: whoever keeps something loaded for convenience lets go before the job goes
on, and loads nothing again until ``busy()`` is over. Standard library only; the recognition child process has
a state of its own, the application's is held by the thread that waits for it.
"""
from __future__ import annotations

import functools
import logging
import threading
from contextlib import contextmanager
from time import monotonic

SETTLE = 15.            # one caption after another, one model after another: not loaded again in between

_lock = threading.Lock()
_jobs = {}
_ended = None
_givers = []


def on_wanted(give):
    """``give()`` is called on the job's thread before the job loads its model. Registered once."""
    with _lock:
        if give not in _givers:
            _givers.append(give)


def busy(clock=monotonic) -> bool:
    """A job that needs the card runs, or ended a moment ago."""
    with _lock:
        return bool(_jobs) or _ended is not None and clock() - _ended < SETTLE


@contextmanager
def wanted(name):
    """Around the job, on its own thread (also usable as a decorator)."""
    global _ended
    job = object()
    with _lock:
        _jobs[job] = name
        givers = tuple(_givers)
    try:
        if threading.current_thread() is threading.main_thread():
            # Letting go can take seconds and must not hold the window.
            threading.Thread(target=_ask, args=(givers,), name='gpu-room', daemon=True).start()
        else:
            _ask(givers)
        yield
    finally:
        with _lock:
            del _jobs[job]
            _ended = monotonic()


def _ask(givers):
    for give in givers:
        try:
            give()
        except Exception:
            logging.getLogger(__name__).warning('video memory was not given back', exc_info=True)


def for_models(run):
    """Decorates the launcher of the isolated model workers. The one that talks to an online service and the
    small voice detector need no room."""
    @functools.wraps(run)
    def launch(*args, **options):
        name = options.get('model_id')
        if name in ('PRIMARY_API', 'firered_vad'):
            return run(*args, **options)
        with wanted(str(name or 'model')):
            return run(*args, **options)
    return launch
