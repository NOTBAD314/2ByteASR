from contextlib import nullcontext
from types import SimpleNamespace

from twobyteasr.exports import encoding_observer as observer
from twobyteasr.system import process_snapshot


def _process(cpu, pid=21):
    def forbidden():
        raise AssertionError("unexpected process-table scan")

    return SimpleNamespace(pid=pid, oneshot=nullcontext, cpu_percent=lambda _: cpu,
                           io_counters=lambda: SimpleNamespace(read_bytes=12, write_bytes=24),
                           memory_info=lambda: SimpleNamespace(rss=100),
                           num_threads=forbidden, status=forbidden)


def test_native_sample_shares_thread_counts_and_labels_interval_activity(monkeypatch):
    monkeypatch.setattr(observer, 'os', SimpleNamespace(name='nt', getpid=lambda: 14))
    monkeypatch.setattr(process_snapshot, 'process_snapshot', lambda: {14: (2, 9), 21: (14, 45)})
    census = observer._windows_census()
    worker = observer._resource_sample(_process(0, 14), census)
    encoder = observer._resource_sample(_process(800), census)
    assert (worker['threads'], worker['status_source']) == (9, 'observer_thread')
    assert encoder == dict(pid=21, threads=45, status='running', status_source='cpu_interval',
                           cpu_percent=800, rss=100, read_bytes=12, write_bytes=24)


def test_idle_encoder_still_checks_suspended_state():
    process = _process(0)
    process.status = lambda: 'stopped'
    sample = observer._resource_sample(process, {21: (14, 45)})
    assert (sample['threads'], sample['status'], sample['status_source']) == (45, 'stopped', 'psutil')


def test_missing_pid_and_snapshot_failure_preserve_psutil_path(monkeypatch):
    def failed():
        raise OSError('Toolhelp unavailable')

    monkeypatch.setattr(observer, 'os', SimpleNamespace(name='nt'))
    monkeypatch.setattr(process_snapshot, 'process_snapshot', failed)
    process = _process(125)
    process.num_threads = lambda: 17
    process.status = lambda: 'running'
    for census in ({}, observer._windows_census()):
        sample = observer._resource_sample(process, census)
        assert (sample['threads'], sample['status_source']) == (17, 'psutil')
