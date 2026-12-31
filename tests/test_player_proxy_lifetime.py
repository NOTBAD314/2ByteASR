"""Proxy reader shutdown must work even with a stalled or broken decoder."""
import io
import json
import subprocess
import threading
from types import SimpleNamespace

import pytest

from twobyteasr.studio import proxy_decode, proxy_engine


class Pipe:
    def __init__(self, blocked=False):
        self.stdin = io.BytesIO()
        self.stdout = io.BytesIO()
        self.closed = threading.Event()
        self.entered = threading.Event()
        if blocked:
            self.stdout.readline = self.read

    def poll(self):
        return 0 if self.closed.is_set() else None

    def read(self):
        self.entered.set()
        if not self.closed.wait(4):
            raise TimeoutError('fixture deadline')
        return b''

    def wait(self, timeout):
        if not self.closed.wait(min(.02, timeout)):
            raise subprocess.TimeoutExpired('test', timeout)
        return 0

    def terminate(self):
        self.closed.set()

    kill = terminate


@pytest.mark.parametrize('reader', [proxy_engine.Reader, proxy_decode.Reader])
def test_partial_initialization_releases_reader_pipes(reader, monkeypatch, tmp_path):
    proc = Pipe()
    proc.stdin.write = lambda _: (_ for _ in ()).throw(BrokenPipeError())
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kw: proc)
    buf = io.BytesIO()
    monkeypatch.setattr(proxy_engine.mmap, 'mmap', lambda *args, **kw: buf)
    try:
        with pytest.raises(BrokenPipeError):
            reader('unused', tmp_path, {})
        assert proc.closed.is_set() and proc.stdin.closed and proc.stdout.closed
        if reader is proxy_engine.Reader:
            assert buf.closed
    finally:
        proc.terminate()


def test_close_interrupts_read_without_publishing_or_notifying_retired_page(monkeypatch, tmp_path):
    proc = Pipe(blocked=True)
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kw: proc)
    buf = io.BytesIO()
    monkeypatch.setattr(proxy_engine.mmap, 'mmap', lambda *args, **kw: buf)
    notices = []
    frames = []
    engine = proxy_engine.Engine('unused', tmp_path, lambda *a: frames.append(a), notices.append)
    try:
        engine.plans['x'] = {}
        engine.request('pending', 'x', 100, 0, 10000, True)
        assert proc.entered.wait(2)
        engine.close()
        assert proc.closed.is_set()
        assert not any(t.is_alive() for t in engine.threads)
        assert not engine.readers and not frames and not notices
        assert buf.closed
        engine.close()
    finally:
        proc.terminate()
        engine.close()


@pytest.mark.parametrize('reply', [
    [100, 2, 300, 599, 100], [2, 2, 5, 10, 100], [2, 2, 6, 12, 200],
    [2, 2, 6, 12, -2], [0, 2, 6, 12, 100], ['x', 2, 6, 12, 100],
])
def test_incomplete_or_misplaced_frame_falls_back_to_original(reply):
    reader = proxy_engine.Reader.__new__(proxy_engine.Reader)
    reader.buf = bytes(600)
    reader.proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(json.dumps(reply).encode()))
    assert reader.decode(100, 0, 120) is None


def test_valid_row_with_stride_padding_keeps_identical_pixels():
    reader = proxy_engine.Reader.__new__(proxy_engine.Reader)
    reader.buf = bytes(range(64))
    row = [2, 2, 8, 16, 80]
    reader.proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(json.dumps(row).encode()))
    assert reader.decode(100, 80, 120) == ((2, 2, 8, bytes(range(16))), 80)


def test_decoder_close_reaps_and_closes_pipes_on_timeout():
    proc = Pipe()
    proc.terminate = lambda: None
    reader = proxy_decode.Reader.__new__(proxy_decode.Reader)
    reader.proc, reader.movies, reader.frames = proc, {}, {}
    try:
        reader.close()
        assert proc.closed.is_set() and proc.stdin.closed and proc.stdout.closed
    finally:
        proc.kill()
