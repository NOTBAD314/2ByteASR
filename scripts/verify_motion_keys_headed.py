"""Run transform gestures with the Windows platform plugin and a fresh profile."""
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    out = root / 'tmp' / 'motion-keys' / uuid4().hex
    out.mkdir(parents=True)
    print(out, flush=True)
    env = dict(os.environ, QT_QPA_PLATFORM='windows', TWOBYTEASR_TEST_ROOT=str(out),
               MOTION_CAPTURE=str(out), PYTHONUTF8='1')
    subprocess.run([sys.executable, 'scripts/isolated_pytest.py', '-s', '--tb=short', 'tests/test_motion_key_gestures.py'],
                   cwd=root, env=env, check=True, timeout=25)
