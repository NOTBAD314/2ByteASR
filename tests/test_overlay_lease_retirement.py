"""The storage worker and the final native reader must not pin one another."""
from contextlib import contextmanager
import queue
import threading
import time
import weakref

import pytest

from twobyteasr.rendering import overlay_session


def _run_next(jobs):
    callback, args = jobs.get_nowait()
    callback(*args)


def test_abandoned_pixel_lease_returns_on_the_storage_queue(monkeypatch, tmp_path):
    # The handoff can be abandoned by the actor without a terminal callback.
    # Neither the dropping thread nor a finalizing generator may do SQLite I/O.
    jobs = queue.Queue()
    closed = []

    @contextmanager
    def lease():
        try:
            yield
        finally:
            closed.append(threading.get_ident())

    def acquire(*_):
        held = lease()
        held.__enter__()
        return held

    monkeypatch.setattr(overlay_session, "_storage_queue", lambda: jobs)
    monkeypatch.setattr(overlay_session, "lease_overlay", acquire)
    frame = overlay_session.lease_overlay_deferred(tmp_path / "frame.rgba", "test")
    _run_next(jobs)
    reader = frame
    del frame
    assert not closed and jobs.empty()
    del reader
    assert not closed and jobs.qsize() == 1
    storage = threading.Thread(target=_run_next, args=(jobs,))
    storage.start()
    storage.join(2)
    assert not storage.is_alive() and closed == [storage.ident]
    assert jobs.empty()


def test_release_during_acquisition_returns_once(monkeypatch, tmp_path):
    jobs = queue.Queue()
    seen = []
    entering, release = threading.Event(), threading.Event()

    class Lease:
        def __exit__(self, *_):
            seen.append(threading.get_ident())

    def acquire(*_):
        entering.set()
        assert release.wait(3)
        return Lease()

    monkeypatch.setattr(overlay_session, "_storage_queue", lambda: jobs)
    monkeypatch.setattr(overlay_session, "lease_overlay", acquire)
    frame = overlay_session.lease_overlay_deferred(tmp_path / "frame.rgba", "test")
    storage = threading.Thread(target=_run_next, args=(jobs,))
    storage.start()
    try:
        assert entering.wait(2)
        frame.__exit__(None, None, None)
        frame.__exit__(None, None, None)
        assert not seen
    finally:
        release.set()
        storage.join(2)
    assert not storage.is_alive() and seen == [storage.ident] and jobs.empty()


@pytest.mark.parametrize("error", [False, True])
def test_idle_storage_queue_does_not_retain_last_reader(error):
    jobs = overlay_session._storage_queue()
    ran = threading.Event()

    class Reader:
        def consume(self, arg):
            ran.set()
            if error:
                raise OSError("cancelled write")

    reader = Reader()
    ref = weakref.ref(reader)
    jobs.put((reader.consume, (reader,)))
    del reader
    assert ran.wait(2)
    deadline = time.monotonic() + .6
    while ref() is not None and time.monotonic() < deadline:
        time.sleep(.005)
    assert ref() is None
