"""Answer checks for one source tree: JSON lines in, JSON lines out.

    python worker.py <source tree> < requests

Each request is ``{"id": …, "check": …, "input": …}``. Started as a file, never as a module, so
that the tree under test (a released version, or this checkout) is the only ``twobyteasr`` on
the path. All user data goes to ``TWOBYTEASR_TEST_ROOT``; without one, to a temporary folder.
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path


def main():
    tree = Path(sys.argv[1]).resolve()
    here = Path(__file__).resolve().parent
    sys.path[:] = [str(tree)] + [entry for entry in sys.path if entry and Path(entry).resolve() != here]
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    os.environ.setdefault('TWOBYTEASR_EFFECT_GPU', '0')
    os.environ.setdefault('TWOBYTEASR_CAPTION_PROCESS', '0')
    # The app prints while it works; only answers may reach the real stdout.
    answers, sys.stdout = sys.stdout, sys.stderr
    with tempfile.TemporaryDirectory(prefix='issue-regression-') as temporary:
        os.environ.setdefault('TWOBYTEASR_TEST_ROOT', temporary)
        os.chdir(temporary)
        try:
            from twobyteasr.test_isolation import install
            install()
        except ImportError:
            os.environ['LOCALAPPDATA'] = os.environ['2BYTEASR_USER_DATA_ROOT'] = temporary
        import importlib.util
        spec = importlib.util.spec_from_file_location('issue_regression_checks', here / 'checks.py')
        checks = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checks)
        for line in sys.stdin:
            if line.strip():
                request = json.loads(line)
                answer = checks.run_check(request['check'], request['input'])
                print(json.dumps({'id': request['id'], **answer}, ensure_ascii=False), file=answers, flush=True)
        os.chdir(tree)
        shutil.rmtree(temporary, ignore_errors=True)
        # Some versions leave Qt/audio threads running; the answers are already out.
        os._exit(0)


if __name__ == '__main__':
    main()
