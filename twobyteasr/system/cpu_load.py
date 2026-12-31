"""How busy the machine is, asked from a background thread without holding the interpreter.

``psutil.cpu_percent`` keeps the interpreter lock through its system call. Asked 20 times a second by a
thread with a lower priority, that stopped the whole window for up to 4.6 s on a busy machine: the thread
was not scheduled while it held the lock the UI thread waited for."""
from __future__ import annotations

import sys


class CpuLoad:
    """Percent of all processors since the last question; 0 the first time."""

    def __init__(self):
        self._last = None
        if sys.platform == 'win32':
            import ctypes
            self._ctypes = ctypes
            self._ask = ctypes.WinDLL('kernel32').GetSystemTimes        # WinDLL gives the lock back meanwhile

    def _times(self):
        """(idle, everything), both growing."""
        if sys.platform == 'win32':
            idle, kernel, user = (self._ctypes.c_uint64() for _ in range(3))
            by = self._ctypes.byref
            if not self._ask(by(idle), by(kernel), by(user)):
                return self._last or (0, 0)
            return idle.value, kernel.value + user.value                # kernel time includes the idle time
        import psutil
        times = psutil.cpu_times()
        return times.idle, sum(times)

    def percent(self):
        now, last = self._times(), self._last
        self._last = now
        if last is None or now[1] <= last[1]:
            return 0.0
        return max(0.0, min(100.0, 100.0 * (1 - (now[0] - last[0]) / (now[1] - last[1]))))
