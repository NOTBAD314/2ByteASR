"""A cyclic GUI reader must hand *live* leases to the background reaper."""
from contextlib import contextmanager
import gc
import json
import weakref

import pytest

from twobyteasr.playback import waveform_cache
from twobyteasr.storage import storage_service


@pytest.mark.parametrize("progressive", [False, True])
def test_gc_cannot_finalize_lease_generators_while_reaper_owns_them(tmp_path, monkeypatch, progressive):
    inbox, ended = [], []

    @contextmanager
    def lease(path):
        try:
            yield
        finally:
            ended.append(path.name)

    def enqueue(batch):
        inbox.extend(batch)

    monkeypatch.setattr(storage_service, "cache_lease", lease)
    monkeypatch.setattr(storage_service, "register_cache", lambda *args, **kwargs: None)
    monkeypatch.setattr(waveform_cache, "_retire_storage_leases", enqueue)
    data = dict(schema_version=1, source_path="sample", source_size=8, source_mtime_ns=2,
                sample_rate=16000, window_samples=256, duration_ms=16,
                levels=[dict(level=0, frames=1, milliseconds_per_frame=16., file="lod0.f32")])
    (tmp_path / "lod0.f32").write_bytes(bytes(8))
    (tmp_path / "metadata.json").write_text(json.dumps(data), encoding="utf8")
    reader = waveform_cache.WaveformCache(
        tmp_path, publication=waveform_cache.WaveformPublication() if progressive else None)
    # Same ownership as a timeline that owns a timing tool pointing back to it.
    view = [reader]
    view.append(view)
    ref = weakref.ref(reader)
    del reader, view
    gc.collect()
    assert ref() is None and len(inbox) == 2
    assert not ended
    for item in inbox:
        item.__exit__(None, None, None)
    assert sorted(ended) == ["lod0.f32", "metadata.json"]
