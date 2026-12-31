"""Keep the editor's own memory in memory.

While other programs fill the memory, Windows takes it from the editor as well and writes it to the disk. In the
hour-long run of 2026-12-26 the editor went from 670 to 150-300 MB; with the disk busy at the same time, reading some
of it back held the window for up to ten seconds. Windows can be asked to leave a program a certain amount.
It gives way to nothing but a program that empties the editor's memory on purpose.
"""
import ctypes
import sys

MEGABYTES = 512
_HARD_MINIMUM, _SOFT_MAXIMUM = 1, 8


def keep(megabytes=MEGABYTES):
    """True when Windows agreed. On a small machine it takes no more than a sixteenth of the memory."""
    if sys.platform != 'win32':
        return False
    import psutil
    size = min(megabytes << 20, psutil.virtual_memory().total // 16)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    ask = kernel.SetProcessWorkingSetSizeEx
    ask.argtypes = (ctypes.c_void_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_uint32)
    return bool(ask(kernel.GetCurrentProcess(), size, max(size * 4, 2 << 30), _HARD_MINIMUM | _SOFT_MAXIMUM))


__all__ = ['keep']
