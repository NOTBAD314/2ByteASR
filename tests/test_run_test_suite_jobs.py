"""CI runs several test files at the same time and stops the ones that always hang sooner: scripts/run_test_suite.py."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

import pytest

from scripts import run_test_suite

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('jobs', [1, 3])
def test_every_file_runs_once_and_never_more_than_jobs_at_a_time(jobs):
    lock = threading.Lock()
    running, most, ran = set(), [], []

    def run(file):
        with lock:
            running.add(file)
            most.append(len(running))
            ran.append(file)
        time.sleep(.02)
        with lock:
            running.discard(file)
        return file.upper()

    files = [f'tests/test_{letter}.py' for letter in 'abcdefghij']
    ended = dict(run_test_suite.run_all(files, jobs, run))
    assert sorted(ran) == files and max(most) == jobs
    assert ended == {place: file.upper() for place, file in enumerate(files)}


def test_a_file_that_must_run_alone_has_nothing_beside_it(monkeypatch):
    monkeypatch.setattr(run_test_suite, 'ALONE', {'test_b': 'why', 'test_d': 'why'})
    lock = threading.Lock()
    running, beside = set(), {}

    def run(file):
        with lock:
            running.add(file)
            for one in running:
                beside.setdefault(one, set()).update(running - {one})
        time.sleep(.05)
        with lock:
            running.discard(file)

    files = [f'tests/test_{letter}.py' for letter in 'abcdef']
    assert sorted(place for place, _ in run_test_suite.run_all(files, 3, run)) == list(range(6))
    assert not beside['tests/test_b.py'] and not beside['tests/test_d.py'] and beside['tests/test_a.py']


def test_the_files_that_run_alone_exist():
    assert all((ROOT / 'tests' / f'{name}.py').is_file() and why for name, why in run_test_suite.ALONE.items())


def test_a_run_that_fails_does_not_start_the_files_that_wait():
    started = []

    def run(file):
        started.append(file)
        time.sleep(.02)
        raise OSError('no space left')

    with pytest.raises(OSError):
        list(run_test_suite.run_all([f'tests/test_{number}.py' for number in range(50)], 2, run))
    assert len(started) < 10


def test_a_file_listed_as_hanging_is_stopped_sooner_and_the_others_keep_their_limit():
    folder = ROOT / 'tmp' / f'suite-jobs-{uuid.uuid4().hex}'
    folder.mkdir(parents=True)
    try:
        names = [(folder / f'test_{name}.py').relative_to(ROOT).as_posix() for name in ('hangs', 'slow', 'fails')]
        for name, body in zip(names, ('time.sleep(300)', 'time.sleep(8)', 'assert False')):
            (ROOT / name).write_text(f'import time\n\n\ndef test_it():\n    {body}\n', 'utf8')
        known = folder / 'known.txt'
        known.write_text(f'hangs {names[0]}\n', 'utf8')
        run = subprocess.run(
            [sys.executable, str(ROOT / 'scripts/run_test_suite.py'), '--files', *names, '--jobs', '3', '--timeout', '100',
             '--hang-timeout', '4', '--known', str(known), '--skip-hygiene', '--output', str(folder / 'out')],
            cwd=ROOT, capture_output=True, text=True, encoding='utf8', timeout=150)
        rows = json.loads((folder / 'out' / 'result.json').read_text('utf8'))['files']
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    assert run.returncode == 1, run.stderr
    assert [(row['file'], row['timed_out'], row['exit_code']) for row in rows] == [
        (names[0], True, 124), (names[1], False, 0), (names[2], False, 1)]
    assert rows[0]['seconds'] < 40
