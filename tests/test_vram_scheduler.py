import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from twobyteasr.system import vram_scheduler as vram


def test_priority_fifo_and_no_bypass():
    scheduler = vram.VramScheduler(8, empty_cache=None)
    order = []

    def run(name, size, priority):
        with scheduler.lease(name, size, priority, timeout=2):
            order.append(name)

    with ThreadPoolExecutor(3) as pool:
        with scheduler.lease('active', 6):
            jobs = []
            for name, size, priority in [('low', 8, 0), ('first', 8, 3), ('second', 2, 3)]:
                jobs.append(pool.submit(run, name, size, priority))
                limit = time.monotonic() + 1
                while len(scheduler.snapshot()['waiting']) < len(jobs) and time.monotonic() < limit:
                    time.sleep(.001)
                assert len(scheduler.snapshot()['waiting']) == len(jobs)
            assert not order
        for job in jobs:
            job.result(2)
    assert order == ['first', 'second', 'low']
    assert scheduler.snapshot()['used_mb'] == 0


def test_timeout_release_and_exception_cleanup():
    hooks = []
    scheduler = vram.VramScheduler(8, empty_cache=lambda: hooks.append(scheduler.snapshot()['used_mb']))
    with scheduler.lease('ASR', 5):
        with pytest.raises(TimeoutError), scheduler.lease('large', 4, timeout=0):
            pytest.fail('overcommitted')
        assert not scheduler.snapshot()['waiting']
        with pytest.raises(RuntimeError), scheduler.lease('OCR', 3, timeout=0):
            raise RuntimeError('model error')
        assert scheduler.snapshot()['used_mb'] == 5
    assert hooks == [8, 5]


def test_unknown_capacity_serializes_and_hook_failure_does_not_leak():
    def faulty():
        raise OSError('unavailable backend')
    scheduler = vram.VramScheduler(empty_cache=faulty)
    with scheduler.lease('matting', 64000):
        with pytest.raises(TimeoutError), scheduler.lease('encode', 1, timeout=0):
            pytest.fail('unknown budget may not admit concurrent leases')
    assert scheduler.snapshot()['active'] == ()


def test_default_is_shared_and_rejects_impossible_requests(monkeypatch):
    monkeypatch.setattr(vram, '_default', None)
    monkeypatch.setenv('TWOBYTEASR_VRAM_BUDGET_MB', '7')
    with vram.vram_lease('encoder', 6) as lease:
        assert vram.shared_scheduler().snapshot()['active'] == (lease,)
        with pytest.raises(ValueError), vram.vram_lease('ASR', 8):
            pytest.fail('impossible request may not wait forever')


def test_timed_out_head_releases_smaller_waiter():
    scheduler = vram.VramScheduler(4, empty_cache=None)
    def enter(size, deadline):
        with scheduler.lease(str(size), size, timeout=deadline):
            return size
    with ThreadPoolExecutor(2) as pool, scheduler.lease('resident', 3):
        head = pool.submit(enter, 4, .25)
        until = time.monotonic() + .15
        while not scheduler.snapshot()['waiting'] and time.monotonic() < until:
            time.sleep(.001)
        assert scheduler.snapshot()['waiting']
        smaller = pool.submit(enter, 1, 1)
        with pytest.raises(TimeoutError):
            head.result(1)
        assert smaller.result(1) == 1
