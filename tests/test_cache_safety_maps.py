"""Reader lifecycle and protection without accepting the existence of a file as proof."""
from pathlib import Path
import json
import time
from types import SimpleNamespace

import pytest

from twobyteasr.media.indexed_media import IndexedMediaCache
from twobyteasr.playback import avsync
from twobyteasr.storage import storage_service


def _wait(ready):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if ready():
            return
        time.sleep(.02)
    assert ready()


def test_verified_scan_can_repopulate_an_evicted_map_in_the_same_process(tmp_path, monkeypatch):
    source = tmp_path / "same.flv"
    source.write_bytes(b"synthetic source")
    cache = IndexedMediaCache(tmp_path / "cache")
    scans = []
    def scan(path, probe):
        scans.append(str(path))
        return SimpleNamespace(scanned_packets=22, negative_jumps=0,
                               map=avsync.AVSyncMap([], source_duration_ms=1800),
                               status="ok", event_count=0)
    monkeypatch.setattr(avsync, "scan_timestamp_gaps", scan)
    path = str(source)
    root = cache._cache_folder(path)
    cache._scan_sync_map(path, source, root)
    assert cache._sync_map_blocking(path).source_duration_ms == 1800
    assert len(scans) == 1
    (root / "sync-map.json").unlink()
    assert cache._sync_map_blocking(path) is None
    _wait(lambda: avsync.load_sync_map(root) is not None)
    assert len(scans) == 2 and cache._sync_map_blocking(path).source_duration_ms == 1800


def test_untrusted_only_copy_is_protected_without_automatic_relink(tmp_path, monkeypatch):
    service = storage_service.StorageService(roots=(tmp_path,), state_root=tmp_path / "state")
    monkeypatch.setattr(storage_service, "StorageService", lambda: service)
    path = str(tmp_path / "no-longer-available.flv")
    cache = IndexedMediaCache(tmp_path / "cache")
    root = cache.root / "v2" / "identity"
    root.mkdir(parents=True)
    only = root / "optimized.mp4"
    only.write_bytes(b"unique available copy")
    (root / "ready.json").write_text(json.dumps(dict(source=path, container="mp4")), "utf8")
    assert cache._resolve_blocking(path) == path
    item = next(i for i in service.scan(include_models=False).items if i.path == str(only))
    assert not item.cleanable and item.reason
    assert only.read_bytes() == b"unique available copy"
    assert cache.optimized_target(path) is None


@pytest.mark.parametrize("valid", [False, True])
def test_legacy_gap_proxy_is_rebuilt_once_and_only_adopted_with_proof(tmp_path, monkeypatch, valid):
    source = tmp_path / "one.flv"
    source.write_bytes(b"stream")
    path = str(source)
    cache = IndexedMediaCache(tmp_path / "cache")
    root = cache._cache_folder(path)
    gap = avsync.TimestampGap(1000, 1700, 700, video=True, audio=True)
    mapping = avsync.AVSyncMap([gap], source_duration_ms=3000,
                               stream_indices={"video": 0, "audio": 1})
    avsync.save_sync_map(root, mapping)
    target = root / "continuous.mkv"
    target.write_bytes(b"wrong but same duration")
    builds = []
    def build(source, clock, target, **kwargs):
        builds.append(str(source))
        target.write_bytes(b"newly folded")
        return target
    monkeypatch.setattr(avsync, "build_continuous_proxy", build)
    monkeypatch.setattr(avsync, "validate_continuous_proxy", lambda *a, **kw: (valid, "control"))
    assert cache._playback_source_blocking(path) == (None, "original")
    _wait(lambda: builds and path not in cache._proxy_builds)
    for _ in range(2):
        result = cache._playback_source_blocking(path)
        assert result == ((target, "proxy") if valid else (None, "original"))
    assert builds == [path]
    if valid:
        assert target.read_bytes() == b"newly folded"
    else:
        assert path in cache._proxy_failures and avsync.continuous_proxy_ready(root) is None
