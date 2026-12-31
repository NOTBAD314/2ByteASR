"""Teardown ordering and ownership checks in addition to the live renderer tests."""
import ctypes
import os
import threading
from ctypes import wintypes

import pytest

from twobyteasr.system.process_job import RequestProcessJob


pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows Job ABI')


class JobAPI:
    def __init__(self):
        self.closed = []
        self.terminated = []
        self.waited = []
        self.result = 0

    def QueryInformationJobObject(self, job, kind, buf, size, _written):
        assert job == 55
        if kind == 3:
            if size < 8 + 17 * ctypes.sizeof(ctypes.c_size_t):
                ctypes.set_last_error(234)
                return False
            wintypes.DWORD.from_buffer(buf, 4).value = 3
            (ctypes.c_size_t * 3).from_buffer(buf, 8)[:] = [11, 12, 13]
        else:
            assert kind == 1  # accounting buffer is zeroed
        return True

    def OpenProcess(self, access, inherit, pid):
        assert access == 0x101000 and not inherit  # no terminate rights
        if pid == 13:
            ctypes.set_last_error(87)
            return None
        return pid + 100

    def IsProcessInJob(self, handle, job, member):
        assert job == 55
        ctypes.cast(member, ctypes.POINTER(wintypes.BOOL))[0] = handle == 111
        return True

    def TerminateJobObject(self, job, code):
        self.terminated.append((job, code))
        return True

    def WaitForSingleObject(self, handle, milliseconds):
        assert 0 <= milliseconds <= 3000
        self.waited.append(handle)
        return self.result

    def CloseHandle(self, handle):
        self.closed.append(handle)
        return True


def _job():
    job = RequestProcessJob.__new__(RequestProcessJob)
    job.api = JobAPI()
    job.handle = 55
    job._closing = threading.Lock()
    return job


def test_job_waits_only_for_verified_members_and_releases_all_handles():
    job = _job()
    job.close()
    job.close()
    assert job.api.terminated == [(55, 0)]
    assert job.api.waited == [111]
    assert sorted(job.api.closed) == [55, 111, 112]


def test_wait_timeout_keeps_job_for_retry_but_releases_process_handles():
    job = _job()
    job.api.result = 258
    with pytest.raises(TimeoutError):
        job.close()
    assert job.handle == 55 and sorted(job.api.closed) == [111, 112]
    job.api.result = 0
    job.close()
    assert job.handle is None and job.api.closed.count(55) == 1
