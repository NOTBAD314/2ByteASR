"""Packet index cache races, invalidation, cancellation and capacity."""
from concurrent.futures import ProcessPoolExecutor
import os
from pathlib import Path

import pytest

from twobyteasr.exports import precise_cache as cache


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, '_directory', lambda: tmp_path/'windows')
    src = tmp_path/'外接 1.mp4'
    src.write_bytes(b'a'*65536)
    return src


def miss():
    raise AssertionError('expected a disk hit')


def test_reuse_and_change(source, monkeypatch):
    assert cache.cached(source, 'probe', lambda: {'fps': '60000/1001'})
    assert cache.cached(source, 'probe', miss)['fps'] == '60000/1001'
    assert cache.cached(source, 'gop-30', lambda: [30]) == [30]
    stamp = source.stat().st_mtime_ns
    with source.open('r+b') as f:
        f.seek(32768)
        f.write(b'!')
    os.utime(source, ns=(stamp, stamp))
    assert cache.cached(source, 'probe', lambda: [2]) == [2]
    replacement = source.with_suffix('.new')
    replacement.write_bytes(source.read_bytes())
    os.utime(replacement, ns=(stamp, stamp))
    os.replace(replacement, source)
    assert cache.cached(source, 'probe', lambda: [3]) == [3]
    monkeypatch.setattr(cache, '_SCHEMA', 120)
    assert cache.cached(source, 'probe', lambda: [4]) == [4]
    source.unlink()
    with pytest.raises(FileNotFoundError):
        cache.cached(source, 'probe', miss)
    source.write_bytes(b'new')
    assert cache.cached(source, 'probe', lambda: [5]) == [5]


def test_corruption_eviction_and_size(source, monkeypatch):
    monkeypatch.setattr(cache, '_BUCKETS', 1)
    cache.cached(source, 'p', lambda: [1])
    slot = next(cache._directory().glob('*.window'))
    slot.write_bytes(slot.read_bytes()[:-1]+b'2')
    assert cache.cached(source, 'p', lambda: [2]) == [2]
    for i in range(8):
        cache.cached(source, str(i), lambda: [i])
    assert len(list(cache._directory().iterdir())) == cache._WAYS
    assert cache.cached(source, '7', miss) == [7]
    cache.cached(source, 'big', lambda: ['z'*cache._LIMIT])
    assert cache.cached(source, 'big', lambda: [4]) == [4]


def test_no_negative_results(source):
    with pytest.raises(InterruptedError):
        cache.cached(source, 'one', miss, lambda: True)
    stop = []
    def cancel():
        stop.append(True)
        return [1]
    with pytest.raises(InterruptedError):
        cache.cached(source, 'one', cancel, lambda: bool(stop))
    with pytest.raises(ZeroDivisionError):
        cache.cached(source, 'one', lambda: 1/0)
    def rewrite():
        source.write_bytes(b'changed')
        return [3]
    with pytest.raises(OSError):
        cache.cached(source, 'one', rewrite)
    assert not cache._directory().exists()


def _reader(path):
    cache._directory = lambda: Path(path).parent/'windows'
    return cache.cached(path, 'shared', miss), cache.cached(path, 'another', lambda: [9])


def test_cross_process(source):
    cache.cached(source, 'shared', lambda: [7])
    with ProcessPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_reader, str(source)) for _ in range(4)]
        assert all(f.result(timeout=20) == ([7], [9]) for f in futures)
    assert cache.cached(source, 'another', miss) == [9]
