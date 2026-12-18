"""Completed audio tails are terminal tiles, not endlessly refreshing partials."""
from collections import OrderedDict
from types import SimpleNamespace

import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainterPath
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.waveform_cache import WaveformCache, WaveformLevel
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.waveform_tiles import build_envelope

APP = QApplication.instance() or QApplication([])


class Cache:
    def __init__(self,count,*,incomplete=False,origin=0):
        self.metadata=SimpleNamespace(incomplete=incomplete,sample_timeline_origin_ms=origin)
        self.level=WaveformLevel(0,count,16.,'lod0.f32')
        self.pairs=np.tile(np.array([[-.5,.5]],dtype=np.float32),(count,1))
    def read_window(self,*args):
        return self.level,self.pairs


def test_finished_short_audio_tail_is_complete_in_worker_and_sync_path():
    cache=Cache(10)
    assert build_envelope(cache,0,1600,100,100)[2] is True
    page=SimpleNamespace(_trace_waveform_lod=lambda *args:None)
    assert WaveformTimeline._build_waveform_envelope(page,cache,0,1600,100,100,60)[2] is True


def test_finished_empty_window_is_cached_as_terminal_silence():
    result=build_envelope(Cache(0),2000,3000,100,100)
    assert result is not None and result[0].isEmpty() and result[2] is True


def test_progressive_uncovered_tail_remains_incomplete():
    assert build_envelope(Cache(10,incomplete=True),0,1600,100,100)[2] is False


def test_progressive_leases_live_until_the_last_snapshot_and_register_final_state(tmp_path,monkeypatch):
    import gc
    import json
    from contextlib import contextmanager
    from twobyteasr.playback import waveform_cache
    from twobyteasr.storage import storage_service

    opened, closed, registrations = [], [], []
    @contextmanager
    def lease(path):
        opened.append(path.name)
        try: yield
        finally: closed.append(path.name)
    monkeypatch.setattr(storage_service, "cache_lease", lease)
    monkeypatch.setattr(storage_service, "register_cache",
                        lambda path,category,**data: registrations.append((path.name,data["protected_reason"])))
    monkeypatch.setattr(waveform_cache, "_retire_storage_leases",
                        lambda leases: [item.__exit__(None,None,None) for item in leases])
    metadata=dict(schema_version=1,source_path="game.flv",source_size=42,source_mtime_ns=2,
                  sample_rate=16000,window_samples=256,duration_ms=16,incomplete=True,
                  levels=[dict(level=0,frames=1,milliseconds_per_frame=16.,file="lod0.f32")])
    (tmp_path/"lod0.f32").write_bytes(bytes(8))
    record=tmp_path/"metadata.json"
    record.write_text(json.dumps(metadata))
    owner=waveform_cache.WaveformPublication()
    first=WaveformCache(tmp_path,publication=owner)
    metadata["incomplete"]=False
    record.write_text(json.dumps(metadata))
    last=WaveformCache(tmp_path,publication=owner)
    assert sorted(opened)==["lod0.f32","metadata.json"]
    assert registrations[-2:]==[("metadata.json",""),("lod0.f32","")]
    del owner,first
    gc.collect()
    assert not closed
    del last
    gc.collect()
    assert sorted(closed)==sorted(opened)


def test_appended_waveform_reuses_only_complete_windows_at_the_same_lod(tmp_path):
    generation = object()
    def reader(frames, *, owner=generation, origin=0, second=False):
        cache = object.__new__(WaveformCache)
        cache.root, cache.publication = tmp_path, owner
        levels = [WaveformLevel(0,frames,16.,'lod0.f32')]
        if second:
            levels.append(WaveformLevel(1,frames//4,64.,'lod1.f32'))
        cache.metadata = SimpleNamespace(levels=levels,incomplete=True,sample_timeline_origin_ms=origin)
        cache._maps, cache._tiles = {}, OrderedDict()
        cache.stats = dict(hits=0,misses=0,points=0)
        return cache
    values = np.random.default_rng(391).uniform(-1,1,(200,2)).astype('f4')
    values.tofile(tmp_path/'lod0.f32')
    old, new = reader(100), reader(200)
    request = (0, 1200, 20)
    assert old.tile_source(*request)==new.tile_source(*request)
    a, b = (build_envelope(c,*request,20) for c in (old,new))
    assert a[0] == b[0] and a[2] and b[2]
    assert old.tile_source(0,2400,20)!=new.tile_source(0,2400,20)
    for other in (reader(200,owner=object()),reader(200,origin=10),reader(200,second=True)):
        assert new.tile_source(*request)!=other.tile_source(*request)


def test_expired_partial_is_drawn_while_refresh_is_queued():
    cache=Cache(10,incomplete=True)
    path=QPainterPath();path.addRect(0,-1,100,2)
    key=(cache,0,0.,1024.,1.)
    page=SimpleNamespace(WAVEFORM_TILE_PX=1024,_waveform_tile_cache=OrderedDict(),
        _waveform_partial_tiles={key:(cache,path,{'buckets':10},0.)},
        _paint_geometry_cache={},_waveform_tile_jobs={})
    pieces=WaveformTimeline._waveform_envelope_tiles(page,cache,0,1024,0,1024,QRectF(0,0,1024,100),0,1024)
    assert len(pieces)==1 and not pieces[0][0].isEmpty()
    assert key in page._waveform_tile_jobs


def test_a_tile_reaches_its_end_so_two_tiles_meet():
    """2026-12-18: the polygon stopped at the start of its last bucket; the gap between two tiles looked like a cut."""
    page = SimpleNamespace(_trace_waveform_lod=lambda *_: None)
    for path in (WaveformTimeline._build_waveform_envelope(page, Cache(100), 0, 1600, 100, 100, 60)[0],
                 build_envelope(Cache(100), 0, 1600, 100, 100)[0]):
        assert path.boundingRect().right() == 100
    assert build_envelope(Cache(50, incomplete=True), 0, 1600, 100, 100)[0].boundingRect().right() == 50    # no further than heard
