"""Reclaim only proven stale and disposable entries, in isolated data roots."""
import hashlib
import json
import os
from pathlib import Path
from threading import Event
import time

import pytest

from twobyteasr.runtime_paths import RuntimePaths
from twobyteasr.storage.storage_service import StorageService


@pytest.fixture
def service(tmp_path):
    data = tmp_path / 'data'
    cache = data / 'cache'
    cache.mkdir(parents=True)
    paths = RuntimePaths(tmp_path, data, data/'models', cache, data/'projects',
                         data, data/'logs', tmp_path/'renderer', data/'tmp')
    return StorageService(paths, roots=[cache, data/'SubtitleStudioPreview'])


def test_forget_pages_rechecks_lease_and_live_paths(service):
    root = service.paths.cache_root
    names = [str(root / f'{i:05}.bin') for i in range(1100)]
    with service._db() as db:
        db.executemany("INSERT INTO entries VALUES (?, 'preview','fixture','','local','',123)",
                       [(path,) for path in names])
    Path(names[1]).write_bytes(b'new')
    cancel = Event()
    cancel.set()
    assert service.forget_missing(cancel=cancel) == 0
    with service.lease(names[0]):
        assert service.forget_missing(limit=3, missing_paths=names[:20]) == 3
        assert service.forget_missing() == len(names) - 5
        assert set(service._registered()[0]) == set(names[:2])
    assert service.forget_missing(missing_paths=names[:2]) == 1
    assert service.forget_missing() == 0


def test_forget_skips_uncertain_and_new_registration(service, monkeypatch):
    path = service.paths.cache_root / 'unknown'
    assert service.register(path, 'preview', producer='fixture')
    old = os.lstat
    def unavailable(name, *args, **kw):
        if str(name) == str(path):
            raise PermissionError()
        return old(name, *args, **kw)
    with monkeypatch.context() as patch:
        patch.setattr(os, 'lstat', unavailable)
        assert service.forget_missing() == 0
    assert service.forget_missing(missing_paths=[]) == 0
    assert str(path) in service._registered()[0]
    from twobyteasr.storage import storage_reclaim
    check = storage_reclaim.missing
    changed = False
    def concurrent_registration(name):
        nonlocal changed
        if not changed:
            changed = True
            assert service.register(path, 'preview', producer='new')
        return check(name)
    monkeypatch.setattr(storage_reclaim, 'missing', concurrent_registration)
    assert service.forget_missing() == 0
    assert service._registered()[0][str(path)][1] == 'new'


def add(service, path, source, category, producer, *, age=8, protection=''):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(b'cache')
    stamp = time.time() - age*86400
    os.utime(path, (stamp, stamp))
    assert service.register(path, category, producer=producer, source=str(source),
                            protected_reason=protection)
    with service._db() as db:
        db.execute('UPDATE entries SET used=? WHERE path=?', (stamp, str(path)))
    return path


def wave(service, key, **kwargs):
    path = service.roots[1]/'waveform-cache'/(key*32 + '-a1')/'lod0.f32'
    return add(service, path, service.paths.user_data_root/'deleted.mov',
               'waveform', 'waveform_cache', **kwargs)


def test_expired_registered_aux_only_after_retention_and_not_if_in_use(service, monkeypatch):
    from twobyteasr.recognition import task_journal
    expired = wave(service, 'a')
    fresh = wave(service, 'b', age=3)
    blocked = wave(service, 'c', protection='波形正在生成')
    task = wave(service, 'd')
    leased = wave(service, 'e')
    unknown = wave(service, 'z')
    thumb = add(service, service.roots[1]/'filmstrip-v3'/('a'*24+'-t50-128x72-lod1-srgb3.jpg'),
                service.paths.user_data_root/'gone.mp4', 'thumbnail', 'video_filmstrip')
    service.save_policy({'budget_bytes': 1})
    monkeypatch.setattr(task_journal, 'protected_paths', lambda: {str(task.parent)})
    scan = service.scan(include_models=False)
    with service.lease(leased):
        result = service.clean(service.recommended(scan), automatic=True)
    assert {record['path'] for record in result.deleted} == {str(expired), str(thumb)}
    assert result.empty_dirs_removed == 1
    assert not expired.parent.exists() and thumb.parent.is_dir()
    assert all(p.is_file() for p in [fresh, blocked, task, leased, unknown])


def test_only_empty_unleased_generator_leaf_removed(service):
    first, second, third = [wave(service, k) for k in 'abc']
    (first.parent/'notes').write_bytes(b'user')
    with service.lease(second.parent/'future-file'):
        result = service.clean(service.recommended(service.scan(include_models=False)), automatic=True)
    assert result.empty_dirs_removed == 1
    assert first.parent.exists() and second.parent.exists() and not third.parent.exists()


def audio(service, source, age=8):
    import numpy as np
    data = source.read_bytes()
    identity = dict(path=os.path.normcase(str(source)), size=len(data), mtime_ns=source.stat().st_mtime_ns,
                    sha256=hashlib.sha256(data).hexdigest())
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    folder = service.paths.cache_root/key[:24]
    folder.mkdir()
    meta = folder/'audio_meta.json'
    meta.write_text(json.dumps(dict(schema=3, identity=identity, dependency_hash=key, sample_rate=16000, samples=4)), 'utf8')
    payload = folder/'audio_16k.npy'
    np.save(payload, np.zeros(4, dtype='float32'))
    for path in (meta, payload):
        add(service, path, source, 'audio', 'cache_shared_audio', age=age)
    return payload


@pytest.mark.parametrize('alternate', ['none', 'changed', 'exact', 'unrelated'])
def test_missing_audio_requires_verified_independent_source(service, tmp_path, alternate):
    source = tmp_path/'old.wav'
    source.write_bytes(b'original')
    payload = audio(service, source)
    source.unlink()
    if alternate != 'none':
        moved = tmp_path/'moved.wav'
        moved.write_bytes(b'original')
        audio(service, moved, age=1)
        if alternate == 'changed':
            moved.write_bytes(b'replaced')
    if alternate == 'unrelated':
        payload.write_bytes(b'user-notes')
        stamp = time.time() - 10*86400
        os.utime(payload, (stamp, stamp))
    scan = service.scan(include_models=False)
    service.clean(service.recommended(scan), automatic=True)
    assert payload.is_file() == (alternate != 'exact')
    assert payload.with_name('audio_meta.json').is_file() == payload.is_file()


def test_long_paths_keep_receipt_within_settings_reader_limit(service):
    from twobyteasr.storage.storage_service import CacheItem
    service.busy = lambda: True
    items = [CacheItem(str(service.roots[0]/('字幕'*350+str(i))), 'preview', 1, None, 'fixture')
             for i in range(200)]
    service.clean(items, automatic=True)
    receipt = service.state_root/'last-cleanup.json'
    assert receipt.stat().st_size <= 256 * 1024
    payload = json.loads(receipt.read_text('utf8'))
    assert payload['counts']['skipped'] == 200 and payload['details_truncated']
