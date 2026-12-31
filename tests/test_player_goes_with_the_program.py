"""The player goes with the program, also when the program is killed.

A healthy player ends by itself when the window it is drawn in goes. One without such a window (the tests run without
a screen; two were left over on 2026-12-25) or one that hangs would stay and hold the film open."""
import os
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows job objects')

EDITOR = '''
import subprocess, sys, time
from twobyteasr.system.processes import popen_hidden_subprocess
child = popen_hidden_subprocess([sys.executable, '-c', 'import time; time.sleep(60)'], purpose='player', ends_with_program=True)
print(child.pid, flush=True)
time.sleep(60)
'''


def running(pid):
    import ctypes
    api = ctypes.windll.kernel32
    handle = api.OpenProcess(0x100000, False, pid)              # SYNCHRONIZE
    if not handle:
        return False
    try:
        return api.WaitForSingleObject(handle, 0) == 0x102      # WAIT_TIMEOUT: it has not ended
    finally:
        api.CloseHandle(handle)


def test_a_child_goes_when_its_program_is_killed():
    editor = subprocess.Popen([sys.executable, '-X', 'utf8', '-c', EDITOR], stdout=subprocess.PIPE, text=True)
    child = int(editor.stdout.readline())
    try:
        assert running(child)
        editor.kill()                           # as the task manager or a crash does
        editor.wait(10)
        until = time.monotonic() + 5
        while running(child) and time.monotonic() < until:
            time.sleep(.05)
        assert not running(child)
    finally:
        editor.kill()
        if running(child):
            subprocess.run(['taskkill', '/F', '/PID', str(child)], capture_output=True)


def test_the_player_is_such_a_child(monkeypatch):
    from twobyteasr.playback import studio_mpv
    asked = []

    def start(command, **options):
        asked.append(options)
        raise OSError('far enough')
    monkeypatch.setattr(studio_mpv, 'popen_hidden_subprocess', start)
    with pytest.raises(OSError, match='far enough'):
        studio_mpv.MpvController(sys.executable).start(1)
    assert asked[0]['purpose'] == 'mpv studio preview' and asked[0]['ends_with_program']
