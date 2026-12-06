"""Finish the start's own work under the launch screen, then show Home (2026-12-01).

User (2026-12-01): entering the software, Home still stutters and twitches; from the moment Home
shows everything should work and be smooth — a longer loading is fine.

Until now the launch screen went at Home's first frame and the work of the start went on in front of
the user: the stage cover, 兔白's modules and her arrival, the workshop / term library / history built
while Home idled (≈180 ms each on the GUI thread), Studio's modules, the settings window and Studio's
sheet. Each step held the GUI thread between the user's clicks and her frames.

Now, while the launch screen is up (it draws from its own thread, so it keeps moving), the window is
``_startup_warming``: that work runs back to back without its idle gates (pointer, motion), 兔白 does
not start errands, and the launch screen goes only when it is all done and the GUI thread has been
quiet for ``QUIET_MS`` — or after ``WARM_MAX_S`` whatever is left (the old idle path finishes it).
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QTimer

WARM_MAX_S = 15.0       # never keep the launch screen longer than this after Home's first frame
QUIET_MS = 450          # the GUI thread this long without a stall before Home shows
STALL_MS = 45           # a beat this much late is a stall
POLL_MS = 30
AFTER_S = 10.0          # Home's first seconds are measured too (HOME_FIRST_SECONDS)


def warming(window) -> bool:
    """True while the start's work runs under the launch screen."""
    try:
        return bool(window.__dict__.get('_startup_warming', False))
    except Exception:  # noqa: BLE001 - a window going away is not warming
        return False


class StartupWarmup(QObject):
    """Poll ``ready()`` and the GUI thread's beat; call ``done(reason)`` once."""

    def __init__(self, window, ready, done, *, max_s: float = WARM_MAX_S):
        super().__init__(window)
        self.window, self.ready, self.done = window, ready, done
        self.max_s = max_s
        self.finished = ''
        self.stalls = 0
        self.longest_ms = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)

    def start(self) -> None:
        self.window._startup_warming = True
        self._t0 = self._last = self._quiet_since = time.perf_counter()
        self._timer.start()

    def _poll(self) -> None:
        now = time.perf_counter()
        late_ms = (now - self._last) * 1000 - POLL_MS
        self._last = now
        if late_ms > STALL_MS:
            self.stalls += 1
            self.longest_ms = max(self.longest_ms, late_ms)
            self._quiet_since = now
        if now - self._t0 >= self.max_s:
            self._finish('timeout')
            return
        try:
            ready = bool(self.ready())
        except Exception:  # noqa: BLE001 - a check that fails never keeps the screen up
            ready = True
        if ready and (now - self._quiet_since) * 1000 >= QUIET_MS:
            self._finish('ready')

    def _finish(self, reason: str) -> None:
        if self.finished:
            return
        self.finished = reason
        self._timer.stop()
        self.window._startup_warming = False
        try:
            from ..diagnostics.startup_trace import mark
            mark('STARTUP_WARMED', reason=reason, duration_ms=round((time.perf_counter() - self._t0) * 1000, 1),
                 stalls=self.stalls, longest_stall_ms=round(self.longest_ms, 1),
                 waiting=str(self.window.__dict__.get('_startup_warm_waiting', '')))
        except Exception:  # noqa: BLE001 - tracing is optional
            pass
        self.done(reason)
        # The first seconds of Home, measured the same way: the evidence that it is smooth.
        self.after_stalls, self.after_longest_ms = 0, 0.0
        self._after_t0 = self._last = time.perf_counter()
        self._timer.timeout.disconnect(self._poll)
        self._timer.timeout.connect(self._watch_after)
        self._timer.start()

    def _watch_after(self) -> None:
        now = time.perf_counter()
        late_ms = (now - self._last) * 1000 - POLL_MS
        self._last = now
        if late_ms > STALL_MS:
            self.after_stalls += 1
            self.after_longest_ms = max(self.after_longest_ms, late_ms)
        if now - self._after_t0 < AFTER_S:
            return
        self._timer.stop()
        try:
            from ..diagnostics.startup_trace import mark
            mark('HOME_FIRST_SECONDS', seconds=AFTER_S, stalls=self.after_stalls,
                 longest_stall_ms=round(self.after_longest_ms, 1))
        except Exception:  # noqa: BLE001
            pass


__all__ = ['QUIET_MS', 'STALL_MS', 'StartupWarmup', 'WARM_MAX_S', 'warming']
