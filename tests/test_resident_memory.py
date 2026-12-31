"""The editor's memory is not handed to other programs (2026-12-26: up to ten seconds to read it back)."""
import subprocess
import sys

import pytest

SCRIPT = '''
import ctypes
from twobyteasr.system import resident_memory
kernel = ctypes.WinDLL('kernel32'); kernel.GetCurrentProcess.restype = ctypes.c_void_p
read = kernel.GetProcessWorkingSetSizeEx
read.argtypes = [ctypes.c_void_p] + [ctypes.c_void_p] * 3
def limits():
    low, high, flags = ctypes.c_size_t(), ctypes.c_size_t(), ctypes.c_uint32()
    assert read(kernel.GetCurrentProcess(), ctypes.byref(low), ctypes.byref(high), ctypes.byref(flags))
    return low.value >> 20, high.value >> 20, flags.value
before = limits()
assert resident_memory.keep(200)
low, high, flags = limits()
assert before[0] < 200 and low == 200 and high >= 2048 and flags & 1, (before, low, high, flags)
'''


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows only')
def test_windows_is_asked_to_leave_the_editor_its_memory():
    subprocess.run([sys.executable, '-c', SCRIPT], check=True, timeout=60)
