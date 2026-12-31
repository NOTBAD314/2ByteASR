"""Rebuilt copies are conditional on immutable source, media, clock and generation."""
import json
import os
from pathlib import Path
from threading import Event

from twobyteasr.media.indexed_media import IndexedMediaCache
from twobyteasr.playback.avsync import (
    AVSyncMap, TimestampGap, continuous_proxy_ready, load_sync_map, save_sync_map,
    write_continuous_proxy_marker,
)
from twobyteasr.system.cache_identity import file_revision
from twobyteasr.system.cache_receipt import read_receipt, write_receipt


def replace_same_stat(path, data):
    original = path.stat()
    assert len(data) == original.st_size
    other = path.with_suffix(".changed")
    other.write_bytes(data)
    os.utime(other, ns=(original.st_atime_ns, original.st_mtime_ns))
    os.replace(other, path)
    assert path.stat().st_mtime_ns == original.st_mtime_ns


def test_clock_map_and_copy_are_a_single_dependency(tmp_path):
    target = tmp_path / "continuous.mkv"
    target.write_bytes(b"content-1")
    gap = TimestampGap(1000, 1700, 700, video=True, audio=True)
    mapping = AVSyncMap([gap], source_duration_ms=3000)
    path = save_sync_map(tmp_path, mapping)
    assert continuous_proxy_ready(tmp_path) is None
    write_continuous_proxy_marker(tmp_path, expected_duration_ms=2300, folded_gaps=1, folded_ms=700)
    assert continuous_proxy_ready(tmp_path) == target
    save_sync_map(tmp_path, AVSyncMap([], source_duration_ms=2300))
    assert continuous_proxy_ready(tmp_path) is None
    save_sync_map(tmp_path, mapping)
    assert continuous_proxy_ready(tmp_path) == target
    replace_same_stat(target, b"content-2")
    assert continuous_proxy_ready(tmp_path) is None
    payload = json.loads(path.read_text("utf8"))
    payload["source_duration_ms"] = 3100
    path.write_text(json.dumps(payload), "utf8")
    assert load_sync_map(tmp_path) is None


def test_bad_or_unrelated_receipt_never_authorizes_a_copy(tmp_path):
    source = tmp_path / "source.flv"
    source.write_bytes(b"recording 1")
    root = tmp_path / "cache"
    cache = IndexedMediaCache(root)
    name = str(source)
    directory = cache._cache_folder(name)
    directory.mkdir(parents=True)
    copy = directory / "optimized.mp4"
    copy.write_bytes(b"closed copy")
    ready = directory / "ready.json"
    fields = dict(source=name, container="mp4", revision=file_revision(source), copy=file_revision(copy))
    write_receipt(ready, "remux-3", fields)
    assert read_receipt(ready, "remux-2") == {}
    assert cache._resolve_blocking(name) == str(copy)
    other = IndexedMediaCache(root)
    replace_same_stat(copy, b"edited copy")
    assert other._resolve_blocking(name) == name
    assert cache._resolve_blocking(name) == name
    write_receipt(ready, "remux-3", dict(fields, copy=file_revision(copy)))
    assert cache._resolve_blocking(name) == str(copy)
    replace_same_stat(source, b"recording 2")
    assert cache.optimized_target(name) is None
    assert cache._resolve_blocking(name) == name
    assert cache._cache_folder(name) != directory
    assert copy.read_bytes() == b"edited copy"


def test_forget_during_remux_retires_the_inflight_result(tmp_path):
    source = tmp_path / "opening.flv"
    source.write_bytes(b"original")
    name = str(source)
    cache = IndexedMediaCache(tmp_path / "seek")
    entered, resume = Event(), Event()
    finished = []
    def fake_prepare(path, cancel):
        copy = tmp_path / f"take-{len(finished)}.mp4"
        copy.write_bytes(Path(path).read_bytes())
        if not finished:
            entered.set()
            assert resume.wait(5)
        finished.append(copy)
        return copy
    cache._prepare = fake_prepare
    try:
        cache._resolve_blocking(name, reason="compatibility")
        assert entered.wait(3)
        replace_same_stat(source, b"new take")
        cache.invalidate_source(name)
    finally:
        resume.set()
    fresh = cache.wait_optimized(name, timeout=5)
    assert len(finished) == 2
    assert Path(fresh) == finished[1] and Path(fresh).read_bytes() == b"new take"
    assert finished[0].read_bytes() == b"original"
    assert cache._resolve_blocking(name) == fresh
    assert name not in cache.errors
