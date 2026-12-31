"""Has a silent player's process run lately, and has its core?

A player that answers nothing may be stopped, or may be waiting for its turn on
a crowded machine. Windows counts the cycles every thread has run: a process
that is stopped runs none, and a core that waits inside a driver call or for a
file runs none while the threads of its connections still do.
"""
from __future__ import annotations

import ctypes
import os

# An idle player runs about 2.5 million cycles a second, one at work hundreds.
RAN = 1_000_000


class ProcessActivity:
    """Cycles since the last look. ``None`` where the system does not tell."""

    def __init__(self, process):
        self._handle = getattr(process, '_handle', None)
        self._pid = getattr(process, 'pid', None)
        self._kernel = self._core = None
        self._last = None
        if os.name == 'nt' and self._handle is not None:
            try:
                self._kernel = _kernel()
                self._core = _first_thread(self._kernel, self._pid)
            except (OSError, AttributeError):
                self._kernel = None

    def ran(self):
        """(the process ran, its core ran) since the last call; None while there is nothing to compare."""
        if self._kernel is None:
            return None
        now = self._read()
        before, self._last = self._last, now
        if before is None or now is None:
            return None
        return now[0] - before[0] >= RAN, now[1] - before[1] >= RAN

    def _read(self):
        whole, core = ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not self._kernel.QueryProcessCycleTime(int(self._handle), ctypes.byref(whole)):
            return None                               # the process handle was closed meanwhile
        if self._core is not None:
            self._kernel.QueryThreadCycleTime(self._core, ctypes.byref(core))
        return whole.value, core.value

    def close(self):
        core, self._core = self._core, None
        kernel, self._kernel = self._kernel, None
        if core is not None:
            kernel.CloseHandle(core)


def _kernel():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    handle, dword = ctypes.c_void_p, ctypes.c_ulong
    kernel.QueryProcessCycleTime.argtypes = kernel.QueryThreadCycleTime.argtypes = [handle, ctypes.c_void_p]
    kernel.CreateToolhelp32Snapshot.restype = kernel.OpenThread.restype = handle
    kernel.OpenThread.argtypes = [dword, ctypes.c_int, dword]
    kernel.Thread32First.argtypes = kernel.Thread32Next.argtypes = [handle, ctypes.c_void_p]
    kernel.GetThreadTimes.argtypes = [handle] + [ctypes.c_void_p] * 4
    kernel.CloseHandle.argtypes = [handle]
    return kernel


def _first_thread(kernel, pid):
    """mpv runs its core on the thread its process began with."""
    class Entry(ctypes.Structure):
        _fields_ = [('size', ctypes.c_ulong), ('usage', ctypes.c_ulong), ('thread', ctypes.c_ulong),
                    ('owner', ctypes.c_ulong), ('base', ctypes.c_long), ('delta', ctypes.c_long),
                    ('flags', ctypes.c_ulong)]
    snapshot = kernel.CreateToolhelp32Snapshot(4, 0)
    if snapshot in (None, ctypes.c_void_p(-1).value):
        raise OSError(ctypes.get_last_error(), 'thread list unavailable')
    first = None
    try:
        entry = Entry(size=ctypes.sizeof(Entry))
        more = kernel.Thread32First(snapshot, ctypes.byref(entry))
        while more:
            if entry.owner == pid:
                thread = kernel.OpenThread(0x0800, False, entry.thread)      # limited information
                times = (ctypes.c_ulonglong * 4)()
                if thread and kernel.GetThreadTimes(thread, *(ctypes.byref(times, 8 * at) for at in range(4))) \
                        and (first is None or times[0] < first[0]):
                    thread, first = (first[1] if first else None), (times[0], thread)
                if thread:
                    kernel.CloseHandle(thread)
            more = kernel.Thread32Next(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return first[1] if first else None
