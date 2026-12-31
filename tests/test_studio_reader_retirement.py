"""Closing a view must respect the worker already inside a waveform read."""
import threading
from collections import OrderedDict

from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.playback.waveform_cache import WaveformCache
from twobyteasr.studio import waveform_tiles


def test_active_tile_reader_keeps_its_owner_until_it_returns(monkeypatch):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    worker = waveform_tiles.WaveformTileWorker(parent)
    cache = object.__new__(WaveformCache)
    cache._maps = {}
    cache._tiles = OrderedDict()
    cache.stats = {}
    cache._storage_leases = []
    entered, finish = threading.Event(), threading.Event()
    rows = []

    def blocked(reader, *args):
        entered.set()
        assert finish.wait(timeout=4)
        rows.append(reader)
        return None

    monkeypatch.setattr(waveform_tiles, "build_envelope", blocked)
    signals = []
    worker.ready.connect(lambda *args: signals.append(True))
    try:
        worker.submit({"tile": (cache, 0, 1000, 10, 10)}, object())
        assert entered.wait(timeout=2)
        in_use = worker.readers
        worker.close()
        assert not worker.readers
        assert in_use[id(cache)][0] is cache
        finish.set()
        worker.work.thread.join(timeout=2)
        assert not worker.work.thread.is_alive()
        assert rows == [in_use[id(cache)][1]]
        app.processEvents()
        assert not signals
    finally:
        finish.set()
        worker.close()
        worker.work.thread.join(timeout=2)
        parent.deleteLater()
        app.processEvents()


def test_closed_web_cache_releases_owner():
    from twobyteasr.rendering.caption_scene import WebSceneCache

    cache = WebSceneCache(lambda: None)
    cache.close()
    cache.close()
    assert cache.closed and cache.changed is None


def test_queued_media_refresh_cannot_resubscribe_closed_meter():
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.project = SubtitleProject(StudioMedia(""))
        panel = page.media_pool_panel
        runtime = page.session.runtime
        panel.refresh(page.project)
        assert panel.audio_panel._changed in runtime._subscribers
        seen = []

        def late_refresh():
            seen.append("delivered")
            panel.refresh(page.project)

        QTimer.singleShot(0, panel, late_refresh)
        page.close_page()
        assert page._close_complete and not runtime._subscribers
        app.processEvents()
        assert seen == ["delivered"]
        assert not runtime._subscribers
        assert panel.audio_panel.detacher is None
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_closing_one_filmstrip_preserves_the_other_link_and_retires_last_owner(monkeypatch, tmp_path):
    import weakref

    from twobyteasr.studio import index_backend
    from twobyteasr.studio.video_filmstrip import FilmstripCache

    class Pool:
        def __init__(self):
            self.owners = weakref.WeakSet()
            self.playing = weakref.WeakSet()
            self.closed = False
            self.aborts = 0

        def abort(self):
            self.aborts += 1

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(index_backend, "_service", None)
    monkeypatch.setattr(index_backend, "enabled", lambda: True)
    monkeypatch.setattr(index_backend, "Service", Pool)
    a = FilmstripCache(cache_root=tmp_path / "a")
    b = FilmstripCache(cache_root=tmp_path / "b")
    try:
        pool = a.index_link.pool
        assert b.index_link.pool is pool
        old = a.index_link
        a.close()
        a.close()
        assert a.index_link is None and old.closed
        assert index_backend._service is pool and not pool.closed and not b.index_link.closed
        b.close()
        assert b.index_link is None and pool.closed and pool.aborts == 1
        assert index_backend._service is None
    finally:
        for film in (a, b):
            film.close()
            film.thread.join(timeout=2)
            film.deleteLater()
        app.processEvents()
