"""A Studio page can survive many projects. Retire readers, not reusable pixels."""
from collections import OrderedDict
from contextlib import contextmanager
from fractions import Fraction
import threading
import time
from types import SimpleNamespace
import weakref

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.waveform_cache import WaveformCache
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.rendering.latest_work import LatestWork
from twobyteasr.studio import waveform_tiles
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.video_filmstrip import FilmstripView


def _wait(predicate, seconds=2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(.005)
    assert predicate()


def _project():
    return SubtitleProject(StudioMedia("", duration_ms=2000))


@pytest.fixture
def timeline(tmp_path):
    app = QApplication.instance() or QApplication([])
    view = WaveformTimeline()
    view._thumbnails.root = tmp_path
    view.set_project(_project())
    try:
        yield view
    finally:
        tile = getattr(view, "_waveform_tile_worker", None)
        if tile is not None:
            tile.close()
            tile.work.thread.join(2)
            assert not tile.work.thread.is_alive()
        view._thumbnails.close()
        view._thumbnails.thread.join(2)
        assert not view._thumbnails.thread.is_alive()
        view.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("fail", [False, True])
def test_idle_worker_does_not_hold_last_finished_callback(fail):
    work = LatestWork("test-life-last-owner")
    done = threading.Event()

    class Owner:
        def __call__(self):
            done.set()
            if fail:
                raise ValueError("failed decode")

    try:
        job = Owner()
        ref = weakref.ref(job)
        work.submit(job)
        del job
        assert done.wait(2)
        _wait(lambda: ref() is None, .6)
        assert work.thread.is_alive()
    finally:
        work.close()
        work.thread.join(2)


def _tiles(view):
    worker = waveform_tiles.WaveformTileWorker(view)
    view._waveform_tile_worker = worker
    return worker


def _cache():
    c = object.__new__(WaveformCache)
    c._maps, c._tiles, c._storage_leases, c.stats = {}, OrderedDict(), [], {}
    return c


def test_switch_drops_old_readers_after_last_read_even_if_new_project_has_no_audio(timeline, monkeypatch):
    tile = _tiles(timeline)
    entered, finish, returned = threading.Event(), threading.Event(), threading.Event()
    delivered = []
    tile.ready.connect(lambda *args: delivered.append(args[1]))

    def read(reader, *_):
        entered.set()
        try:
            assert finish.wait(3)
            return object()
        finally:
            returned.set()

    monkeypatch.setattr(waveform_tiles, "build_envelope", read)
    cache = _cache()
    ref = weakref.ref(cache)
    try:
        tile.submit({"old": (cache, 0, 80, 10, 10)}, timeline.project)
        assert entered.wait(2)
        del cache
        timeline.set_project(_project())
        timeline.set_project(None)
        assert ref() is not None and not returned.is_set()
        assert not tile.readers
        finish.set()
        assert returned.wait(2)
        _wait(lambda: ref() is None)
        assert not delivered and tile.work.thread.is_alive()
    finally:
        finish.set()


def test_failed_tile_can_be_resubmitted_and_same_project_keeps_its_reader(timeline, monkeypatch):
    tile = _tiles(timeline)
    seen, signals = [], []
    tile.ready.connect(lambda *args: signals.append(args[1]))

    def read(reader, *_):
        seen.append(id(reader))
        if len(seen) == 1:
            raise RuntimeError("decoder raised")
        return object()

    monkeypatch.setattr(waveform_tiles, "build_envelope", read)
    jobs = {"tile": (_cache(), 0, 50, 10, 10)}
    tile.submit(jobs, timeline.project)
    _wait(lambda: seen and tile.signature is None)
    timeline.set_project(timeline.project)
    tile.submit(jobs, timeline.project)
    _wait(lambda: signals == ["tile"])
    assert seen[0] == seen[1] and len(tile.readers) == 1
    timeline.set_project(None)
    assert not tile.readers


def _film(monkeypatch, *, fail_at="", block=False):
    import av
    from twobyteasr.playback import video_decode_worker
    from twobyteasr.storage import storage_service

    log = []
    started, finish = threading.Event(), threading.Event()

    @contextmanager
    def lease(source):
        log.append(("enter", source, threading.get_ident()))
        try:
            yield
        finally:
            log.append(("release", source, threading.get_ident()))

    class Media:
        start_time = 0

        def __init__(self, source, **_):
            self.source = source
            if fail_at == "open":
                raise OSError("open failed")
            stream = SimpleNamespace(codec_context=SimpleNamespace(), time_base=Fraction(1, 1000),
                                     sample_aspect_ratio=1)
            self.streams = SimpleNamespace(video=[] if fail_at == "stream" else [stream])

        def seek(self, *_, **kwargs):
            pass

        def decode(self, stream):
            try:
                started.set()
                if block:
                    assert finish.wait(4)
                if fail_at == "decode":
                    raise OSError("read failed")
                yield SimpleNamespace(pts=0, time_base=stream.time_base)
            finally:
                log.append(("decoder", self.source, threading.get_ident()))

        def close(self):
            log.append(("close", self.source, threading.get_ident()))
            if fail_at == "close":
                raise OSError("close failed")

    monkeypatch.setattr(av, "open", Media)
    monkeypatch.setattr(storage_service, "cache_lease", lease)
    monkeypatch.setattr(storage_service, "register_cache", lambda *a, **kw: None)
    monkeypatch.setattr(video_decode_worker, "display_bgra", lambda *args: (8, 8, bytes([255]) * 256))
    return log, started, finish


def _want(film, source):
    # A prefetch is exact, so its paused decoder survives until retirement.
    film.set_view([FilmstripView(source, (), (0,))])


@pytest.mark.parametrize("busy", ["playing", "paused", "idle"])
def test_hub_releases_decoders_without_evicting_reusable_pixels(timeline, tmp_path, monkeypatch, busy):
    log, _, _ = _film(monkeypatch)
    film = timeline._thumbnails
    source = str(tmp_path / "clip.mp4")
    _want(film, source)
    _wait(lambda: len(film.memory) == 1)
    key, image = next(iter(film.memory.items()))
    timeline.set_project(timeline.project)
    assert not any(kind == "release" for kind, *_ in log)
    if busy == "playing":
        film.set_playing(True)
    if busy == "paused":
        film.set_paused(True)
    timeline.set_project(None)
    _wait(lambda: any(kind == "release" for kind, *_ in log))
    assert [(kind, path) for kind, path, _ in log] == [
        ("enter", source), ("decoder", source), ("close", source), ("release", source)]
    assert all(tid == film.thread.ident for _, _, tid in log)
    assert not film.wanted and film.memory[key] is image
    assert film.get(source, 0) is image
    assert film.thread.is_alive()


@pytest.mark.parametrize("failure", ["open", "stream", "decode", "close"])
def test_failed_reader_returns_its_lease_exactly_once(timeline, tmp_path, monkeypatch, failure):
    log, _, _ = _film(monkeypatch, fail_at=failure)
    film = timeline._thumbnails
    source = str(tmp_path / "error.mp4")
    _want(film, source)
    if failure == "close":
        _wait(lambda: len(film.memory) == 1)
    else:
        _wait(lambda: film.metrics["errors"] > 0)
    timeline.set_project(None)
    _wait(lambda: any(kind == "release" for kind, *_ in log))
    assert [row[1:] for row in log if row[0] == "enter"] == [
        row[1:] for row in log if row[0] == "release"]
    assert sum(row[0] == "close" for row in log) == (0 if failure == "open" else 1)
    assert film.thread.is_alive()


def test_switch_mid_decode_retires_only_the_old_owner(timeline, tmp_path, monkeypatch):
    log, started, finish = _film(monkeypatch, block=True)
    film = timeline._thumbnails
    old, new = (str(tmp_path / name) for name in ("old.mp4", "new.mp4"))
    try:
        _want(film, old)
        assert started.wait(2)
        timeline.set_project(_project())
        timeline.set_project(_project())
        _want(film, new)
        assert not any(row[0] == "release" for row in log)
        finish.set()
        _wait(lambda: film.get(new, 0) is not None)
        assert film.get(old, 0) is None
        assert [path for kind, path, _ in log if kind == "release"] == [old]
        timeline.set_project(None)
        _wait(lambda: sum(kind == "release" for kind, *_ in log) == 2)
        assert [path for kind, path, _ in log if kind == "release"] == [old, new]
    finally:
        finish.set()


@pytest.mark.parametrize("progressive", [False, True])
def test_real_waveform_lease_lives_through_last_native_read_only(timeline, tmp_path, monkeypatch, progressive):
    """A retired job can finish its mmap read; a replaced waiting job cannot run."""
    import json
    from twobyteasr.playback import waveform_cache
    from twobyteasr.storage import storage_service

    acquired, released = [], []

    @contextmanager
    def lease(path):
        acquired.append(path.name)
        try:
            yield
        finally:
            released.append(path.name)

    monkeypatch.setattr(storage_service, "cache_lease", lease)
    monkeypatch.setattr(storage_service, "register_cache", lambda *a, **kw: None)
    data = dict(schema_version=1, source_path="sample", source_size=8, source_mtime_ns=2,
                sample_rate=16000, window_samples=256, duration_ms=16,
                levels=[dict(level=0, frames=1, milliseconds_per_frame=16., file="lod0.f32")])
    (tmp_path / "lod0.f32").write_bytes(bytes(8))
    (tmp_path / "metadata.json").write_text(json.dumps(data), encoding="utf8")
    cache = WaveformCache(tmp_path, publication=waveform_cache.WaveformPublication() if progressive else None)
    tile = _tiles(timeline)
    entered, finish = threading.Event(), threading.Event()
    results = []
    sent = []
    tile.ready.connect(lambda *args: sent.append(args[1]))

    def read(reader, *args):
        if reader is replacement:
            return object()
        entered.set()
        if not finish.wait(4):
            raise TimeoutError("release handshake")
        results.append(reader.read_window(0, 16, 1)[1].tolist())
        return object()

    replacement = object()
    monkeypatch.setattr(waveform_tiles, "build_envelope", read)
    try:
        tile.submit({"active": (cache, 0, 16, 1, 1)}, timeline.project)
        assert entered.wait(2)
        waiting = _cache()
        old = weakref.ref(waiting)
        tile.submit({"obsolete": (waiting, 0, 16, 1, 1)}, timeline.project)
        del waiting, cache
        timeline.set_project(_project())
        assert old() is None and not released
        tile.submit({"new": (replacement, 0, 16, 1, 1)}, timeline.project)
        finish.set()
        _wait(lambda: len(released) == 2 and sent == ["new"])
        assert sorted(released) == sorted(acquired) == ["lod0.f32", "metadata.json"]
        assert results == [[[0.0, 0.0]]]
    finally:
        finish.set()


def test_fifth_source_evicts_one_reader_and_hub_releases_the_rest(timeline, tmp_path, monkeypatch):
    log, _, _ = _film(monkeypatch)
    film = timeline._thumbnails
    sources = [str(tmp_path / f"media-{i}.mp4") for i in range(5)]
    for i, source in enumerate(sources):
        _want(film, source)
        _wait(lambda: len(film.memory) == i + 1)
    assert [path for kind, path, _ in log if kind == "release"] == sources[:1]
    timeline.set_project(None)
    _wait(lambda: sum(kind == "release" for kind, *_ in log) == 5)
    assert [path for kind, path, _ in log if kind == "release"] == sources
    assert len(film.memory) == 5 and film.metrics["errors"] == 0


def test_real_filmstrip_file_is_free_on_hub_and_second_open_reuses_pixels(timeline, tmp_path):
    import os
    import av
    import numpy as np

    source = tmp_path / "sample.mkv"
    with av.open(str(source), "w") as out:
        stream = out.add_stream("mpeg4", rate=8)
        stream.width, stream.height = 160, 90
        stream.pix_fmt = "yuv420p"
        stream.codec_context.thread_count = 1
        for i in range(16):
            frame = av.VideoFrame.from_ndarray(np.full((90, 160, 3), 115+i, dtype="uint8"), format="rgb24")
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)

    def exclusive():
        if os.name != "nt":
            import psutil
            from pathlib import Path
            return not any(Path(f.path) == source for f in psutil.Process().open_files())
        import win32con
        import win32file
        try:
            handle = win32file.CreateFile(str(source), win32con.GENERIC_READ, 0, None,
                                          win32con.OPEN_EXISTING, win32con.FILE_ATTRIBUTE_NORMAL, None)
        except win32file.error as error:
            if error.winerror != 32:
                raise
            return False
        handle.Close()
        return True

    film = timeline._thumbnails
    _want(film, str(source))
    _wait(lambda: len(film.memory) == 1)
    assert not exclusive()
    signature = film.get(str(source), 0).cacheKey()
    assert film.metrics["opens"] == 1
    timeline.set_project(None)
    _wait(exclusive)
    timeline.set_project(_project())
    _want(film, str(source))
    assert film.get(str(source), 0).cacheKey() == signature
    assert film.completed.issuperset(film.wanted)
    assert film.metrics["opens"] == 1 and exclusive()
