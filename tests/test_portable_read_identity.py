"""The checked document input used by import, archive verification and concurrent library reads."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import threading

import pytest

from twobyteasr.projects import project_read_cache as cache
from twobyteasr.projects import project_recovery_inspection as clocks


@pytest.mark.parametrize('clock', [True, False])
def test_same_size_replacement_not_reused_after_inspection(tmp_path, monkeypatch, clock):
    path = tmp_path/'original.2byteproj'
    path.write_bytes(b'{"cues":[{"text":"first"}]}')
    if not clock:
        monkeypatch.setattr(clocks, '_changed_at', lambda *_: None)
    old = path.stat()
    first = cache.identity(path)
    assert first[-1] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert cache.read_payload(path)['cues'][0]['text'] == 'first'
    path.write_bytes(b'{"cues":[{"text":"other"}]}')
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert cache.identity(path)[-1] != first[-1]
    assert cache.read_payload(path)['cues'][0]['text'] == 'other'


def test_concurrent_transfer_reads_are_owned_and_unrelated_projects_do_not_wait(tmp_path, monkeypatch):
    paths = [tmp_path/f'p-{n}.2byteproj' for n in range(2)]
    for n, path in enumerate(paths):
        path.write_text(json.dumps(dict(cues=[dict(text=str(n))])), encoding='utf8')
    original = Path.open
    start, release = threading.Event(), threading.Event()
    def slow(file, *args, **kwargs):
        if file == paths[0] and not release.is_set():
            start.set()
            assert release.wait(5)
        return original(file, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', slow)
    cache.clear()
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = [pool.submit(cache.read_payload, paths[0]) for _ in range(3)]
        try:
            assert start.wait(3)
            independent = pool.submit(cache.read_payload, paths[1]).result(timeout=3)
            assert independent['cues'][0]['text'] == '1'
        finally:
            release.set()
        results = [f.result(timeout=3) for f in tasks]
    results[0]['cues'][0]['text'] = 'edit'
    assert [r['cues'][0]['text'] for r in results[1:]] == ['0', '0']
    assert cache.stats()['inflight'] == 0
    assert cache._identify(paths[0])[1].first_read is None


def test_renamed_input_during_read_does_not_seed_the_cache(tmp_path, monkeypatch):
    path = tmp_path/'project.2byteproj'
    old = b'{"cues":[{"text":"first"}]}'
    path.write_bytes(old)
    replacement = path.with_suffix('.other')
    replacement.write_bytes(old.replace(b'first', b'other'))
    version = path.stat()
    os.utime(replacement, ns=(version.st_atime_ns, version.st_mtime_ns))
    original = Path.open
    def swap(file, mode='r', *args, **kwargs):
        if file == path and mode == 'rb' and replacement.is_file():
            replacement.replace(path)
        return original(file, mode, *args, **kwargs)
    cache.clear()
    with monkeypatch.context() as m:
        m.setattr(Path, 'open', swap)
        with pytest.raises(OSError, match='改变'):
            cache.read_payload(path)
    assert cache.read_payload(path)['cues'][0]['text'] == 'other'
    assert cache.stats()['inflight'] == 0
