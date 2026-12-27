"""Windows 不能刪除別人正在讀的檔案。影片快取的鎖用完時剛好有人在讀，也要放得掉，下一個不能乾等半小時。

Windows 的規則用「刪除鎖檔時回報檔案使用中」模擬；鎖、執行緒和另一個程序都是真的。
"""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from twobyteasr.media import indexed_media
from twobyteasr.media.indexed_media import GenerationLockTimeout, IndexedMediaCache

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def folder(tmp_path):
    (tmp_path / 'identity').mkdir()
    return tmp_path / 'identity'


class Windows:
    """Deleting ``generation.lock`` is refused while ``busy()`` says that somebody has it open."""

    def __init__(self, monkeypatch, busy):
        self.refused = 0
        unlink = Path.unlink

        def held(path, *args, **kwargs):
            if path.name == 'generation.lock' and path.exists() and busy():
                self.refused += 1
                error = PermissionError(13, 'in use', str(path))
                error.winerror = 32
                raise error
            return unlink(path, *args, **kwargs)
        monkeypatch.setattr(Path, 'unlink', held)


def hold(folder, **more):
    return IndexedMediaCache(folder.parent)._generation_lock(folder, threading.Event(), **more)


def seconds_until_mine(folder, limit=4.0):
    started = time.monotonic()
    with hold(folder, wait_limit=limit):
        return time.monotonic() - started


def test_a_lock_that_is_being_read_when_it_is_let_go_is_deleted_a_moment_later(folder, monkeypatch):
    first_tries = iter([True] * 3)
    windows = Windows(monkeypatch, lambda: next(first_tries, False))
    with hold(folder):
        pass
    assert windows.refused == 3 and not (folder / 'generation.lock').exists()


def test_the_next_one_gets_the_lock_when_the_file_stays_open_for_longer(folder, monkeypatch):
    until = time.monotonic() + 1.5
    windows = Windows(monkeypatch, lambda: time.monotonic() < until)
    with hold(folder):
        pass
    assert windows.refused and (folder / 'generation.lock').exists()
    assert seconds_until_mine(folder) < 2.5
    assert not (folder / 'generation.lock').exists()


def test_threads_of_this_program_know_it_even_when_nothing_can_be_written(folder, monkeypatch):
    until = time.monotonic() + 1.2
    Windows(monkeypatch, lambda: time.monotonic() < until)
    write_text = Path.write_text

    def refused(path, *args, **kwargs):
        if path.name == 'generation.lock':
            raise PermissionError(13, 'in use', str(path))
        return write_text(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'write_text', refused)
    with hold(folder):
        pass
    assert 'released' not in json.loads((folder / 'generation.lock').read_text('utf8'))
    assert seconds_until_mine(folder) < 2.5


def test_many_in_a_row_that_read_the_lock_all_the_time_never_get_stuck(folder, monkeypatch):
    """A thread that waits reads the file every 50 ms; here each read keeps it open for 20 ms."""
    reading, guard = [0], threading.Lock()
    Windows(monkeypatch, lambda: reading[0] > 0)
    read_text = Path.read_text

    def slow(path, *args, **kwargs):
        if path.name != 'generation.lock' or threading.current_thread().name == 'owner':
            return read_text(path, *args, **kwargs)
        with guard:
            reading[0] += 1
        try:
            time.sleep(.02)
            return read_text(path, *args, **kwargs)
        finally:
            with guard:
                reading[0] -= 1
    monkeypatch.setattr(Path, 'read_text', slow)
    for _ in range(12):
        held, done = threading.Event(), []

        def own():
            with hold(folder):
                held.set()
                time.sleep(.11)
        owner = threading.Thread(target=own, name='owner')
        owner.start()
        assert held.wait(2)
        waiter = threading.Thread(target=lambda: done.append(seconds_until_mine(folder, 3.0)))
        waiter.start()
        owner.join(5)
        waiter.join(8)
        assert done and done[0] < 2


OTHER = '''
import sys, threading, time
from pathlib import Path
from twobyteasr.media.indexed_media import IndexedMediaCache
folder, scanned = Path(sys.argv[1]), sys.argv[2] == "scanned"
unlink = Path.unlink
def held(path, *args, **kwargs):
    if path.name == "generation.lock":
        raise PermissionError(13, "in use", str(path))
    return unlink(path, *args, **kwargs)
with IndexedMediaCache(folder.parent)._generation_lock(folder, threading.Event()):
    print("held", flush=True)
    sys.stdin.readline()
    if scanned:
        Path.unlink = held
print("done", flush=True)
sys.stdin.readline()
'''


@pytest.fixture
def other(folder):
    """Another copy of the program, still running after it is done with the film."""
    started = []

    def start(scanned):
        process = subprocess.Popen([sys.executable, '-c', OTHER, str(folder), 'scanned' if scanned else ''], cwd=ROOT,
                                   env={**os.environ, 'PYTHONPATH': str(ROOT)}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        started.append(process)
        assert process.stdout.readline().strip() == 'held'
        return process
    yield start
    for process in started:
        process.kill()
        process.wait(10)


def go_on(process):
    process.stdin.write('\n')
    process.stdin.flush()


def test_another_copy_of_the_program_gets_the_film_too(folder, other):
    process = other(scanned=True)
    go_on(process)
    assert process.stdout.readline().strip() == 'done'
    assert (folder / 'generation.lock').exists() and process.poll() is None
    assert seconds_until_mine(folder) < 1
    assert not (folder / 'generation.lock').exists()


def test_a_lock_that_another_copy_still_holds_is_never_taken(folder, other):
    process = other(scanned=False)
    before = (folder / 'generation.lock').read_bytes()
    with pytest.raises(GenerationLockTimeout):
        seconds_until_mine(folder, .4)
    assert (folder / 'generation.lock').read_bytes() == before
    go_on(process)
    assert process.stdout.readline().strip() == 'done'
    assert seconds_until_mine(folder) < 1


def test_a_lock_that_this_program_holds_is_never_taken(folder):
    with hold(folder):
        before = (folder / 'generation.lock').read_bytes()
        with pytest.raises(GenerationLockTimeout):
            seconds_until_mine(folder, .4)
        assert (folder / 'generation.lock').read_bytes() == before
    assert not (folder / 'generation.lock').exists()


def test_a_lock_of_an_older_version_counts_while_that_program_runs(folder, other):
    process = other(scanned=False)
    lock = folder / 'generation.lock'
    record = {key: value for key, value in json.loads(lock.read_text('utf8')).items() if key in ('pid', 'create_time')}
    lock.write_text(json.dumps(record), 'utf8')
    with pytest.raises(GenerationLockTimeout):
        seconds_until_mine(folder, .4)
    process.kill()
    process.wait(10)
    assert seconds_until_mine(folder) < 1


def test_a_left_over_lock_that_can_never_be_deleted_is_reported_soon(folder, monkeypatch):
    """A file nobody can delete is a real problem: say so after some seconds, not after half an hour."""
    (folder / 'generation.lock').write_text(json.dumps({'pid': 2 ** 22 + 1, 'create_time': 1.0}), 'utf8')
    Windows(monkeypatch, lambda: True)
    started = time.monotonic()
    with pytest.raises(PermissionError):
        seconds_until_mine(folder, 60)
    assert 1 < time.monotonic() - started < 20


def test_letting_go_leaves_a_lock_alone_that_belongs_to_somebody_else(folder):
    lock, stranger = folder / 'generation.lock', {'pid': 1, 'create_time': 2.0, 'token': 'other'}
    with hold(folder):
        lock.write_text(json.dumps(stranger), 'utf8')
    assert json.loads(lock.read_text('utf8')) == stranger


def test_nothing_is_kept_in_memory_about_locks_that_are_over(folder):
    before = set(getattr(indexed_media, '_HELD_LOCKS', ()))
    for _ in range(5):
        with hold(folder):
            pass
    with pytest.raises(RuntimeError, match='in between'):
        with hold(folder):
            raise RuntimeError('in between')
    assert set(getattr(indexed_media, '_HELD_LOCKS', ())) == before and not (folder / 'generation.lock').exists()
