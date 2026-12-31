"""The crash record must not harm a running program. Windows shows faulthandler every exception first, also those
somebody handles; walking the frames of running threads without the GIL then loses references to their code."""
import subprocess
import sys

import pytest

CHILD = """
import ctypes, sys, threading
sys.path.insert(0, sys.argv[1])
from twobyteasr.diagnostics.editor_diagnostics import Recorder
recorder = Recorder(sys.argv[2])
stop = False
def deep(n): return deep(n-1)+1 if n else 1
def work():
    while not stop: deep(8)
sys.setswitchinterval(1e-5)
before = sys.getrefcount(deep.__code__)
threads = [threading.Thread(target=work, daemon=True) for _ in range(3)]
for t in threads: t.start()
raise_exception = ctypes.WinDLL('kernel32').RaiseException
for _ in range(200):
    try: raise_exception(0x8001010d, 0, 0, None)
    except OSError: pass
stop = True
for t in threads: t.join()
assert sys.getrefcount(deep.__code__) == before, (before, sys.getrefcount(deep.__code__))
record = (recorder.directory/'native-fault.txt').read_text('utf8')
assert record.count('code 0x8001010d') == 200 and 'in <module>' in record and ' in deep' not in record
print('unharmed', flush=True)
import os; os._exit(0)
"""


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows exceptions')
def test_a_handled_exception_leaves_the_running_threads_alone(tmp_path):
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', CHILD, str(root), str(tmp_path)], capture_output=True,
                          text=True, encoding='utf8', errors='replace', timeout=120)
    assert done.returncode == 0 and 'unharmed' in done.stdout, (done.returncode, done.stdout[-500:], done.stderr[-1500:])
