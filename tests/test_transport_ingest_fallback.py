"""The optional TS timeline copy cannot hold other probes or turn a valid input into a failed import."""
from concurrent.futures import ThreadPoolExecutor
import logging
import threading

import pytest

from twobyteasr.media import indexed_media, transport_clock
from twobyteasr.media.media_ingest import ingest_media
from twobyteasr.media.media_service import MediaService
from .test_transport_clock_joins import make_segment


@pytest.fixture
def ts(tmp_path, monkeypatch):
    media=tmp_path/'part.ts'
    make_segment(media)
    src=tmp_path/'joined.ts'
    src.write_bytes(media.read_bytes()*2)
    cache=indexed_media.IndexedMediaCache(root=tmp_path/'media-cache')
    monkeypatch.setattr(indexed_media,'GLOBAL_INDEXED_MEDIA',cache)
    return src, media, cache


@pytest.mark.parametrize('failure', ['out-of-space', 'invalid-packets', 'changing-file'])
def test_optional_scan_failure_uses_original_and_allows_later_retry(ts, monkeypatch, failure, caplog):
    src, piece, cache=ts
    def no_space(*args, **kwargs):
        raise OSError(28,'fixture disk full')
    def bad_scan(*args, **kwargs):
        raise ValueError('fixture bad packets')
    scan=transport_clock._scan_joins
    def growing(*args, **kwargs):
        got=scan(*args, **kwargs)
        with src.open('ab') as f:
            f.write(piece.read_bytes())
        return got
    with monkeypatch.context() as m:
        if failure=='out-of-space':
            m.setattr(indexed_media.IndexedMediaCache,'_check_space',no_space)
        else:
            m.setattr(transport_clock,'_scan_joins',growing if failure=='changing-file' else bad_scan)
        with caplog.at_level(logging.WARNING):
            first=ingest_media(src,generation=1,project_token='t',discover_subtitles=False)
        assert not first.error and first.has_video and first.has_audio, first.error
        assert any('TS' in r.getMessage() and src.name in r.getMessage() for r in caplog.records)
        assert not list(cache.root.rglob('continuous.ts'))
    again=ingest_media(src,generation=2,project_token='t',discover_subtitles=False)
    assert not again.error and again.duration_ms >= (5900 if failure=='changing-file' else 3900)


def test_slow_ts_does_not_hold_unrelated_metadata_probe(ts, tmp_path, monkeypatch):
    src,_,cache=ts
    other=tmp_path/'plain.mpg'
    other.write_bytes(src.read_bytes())
    start=threading.Event();resume=threading.Event()
    def held(source, **kwargs):
        start.set()
        assert resume.wait(4)
        return src
    monkeypatch.setattr(cache,'transport_source',held)
    svc=MediaService(cache_root=tmp_path/'meta')
    with ThreadPoolExecutor(max_workers=2) as workers:
        slow=workers.submit(svc.metadata,src)
        try:
            assert start.wait(2)
            normal=workers.submit(svc.metadata,other)
            assert normal.result(timeout=1.5).has_video
        finally:
            resume.set()
        assert slow.result(timeout=4).has_audio


@pytest.mark.parametrize('wanted_phase',['scan','remux'])
def test_ingest_can_cancel_and_reports_each_phase(ts, wanted_phase):
    src,_,cache=ts
    stop=threading.Event()
    events=[]
    def progress(phase, percent):
        events.append((phase,percent))
        if phase==wanted_phase:
            stop.set()
    result=ingest_media(src,generation=2,project_token='t',cancelled=stop.is_set,progress=progress)
    assert '取消' in result.error and any(p==wanted_phase for p,_ in events)
    assert not list(cache.root.rglob('continuous.ts')) and not list(cache.root.rglob('original'))


def test_studio_shows_ts_progress_and_replacing_request_stops_old_scan(ts, monkeypatch, tmp_path):
    import time
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    src, _, cache = ts
    app = QApplication.instance() or QApplication([])
    actual = transport_clock._scan_joins
    entered = threading.Event()
    release = threading.Event()
    cancellation_seen = threading.Event()
    def held(container, cancelled, report):
        entered.set()
        until = time.monotonic()+5
        while not cancelled() and not release.is_set() and time.monotonic()<until:
            time.sleep(.005)
        if cancelled():
            cancellation_seen.set()
        return actual(container,cancelled,report)
    monkeypatch.setattr(transport_clock,'_scan_joins',held)
    page = SubtitleStudioPage()
    page.project = SubtitleProject(media=StudioMedia(path=""))
    try:
        page.show()
        page._begin_media_ingest(src)
        deadline = time.monotonic()+4
        while time.monotonic()<deadline:
            app.processEvents()
            if entered.is_set() and '正在检查 TS 时间轴' in page.save_state.text():
                break
            time.sleep(.01)
        assert entered.is_set() and '正在检查 TS 时间轴' in page.save_state.text(), page.save_state.text()
        assert page.save_state.text().startswith('0%') and src.name in page.save_state.text()
        assert not page.save_state.grab().isNull()
        assert page.save_state.grab().save(str(tmp_path/'ts-scan-label.png'))
        worker = page._media_ingest_thread
        assert worker.is_alive()
        start = time.perf_counter()
        page._cancel_media_ingest()
        worker.join(timeout=1)
        assert not worker.is_alive() and cancellation_seen.is_set()
        print('cancelled studio scan after',round((time.perf_counter()-start)*1000,1),'ms')
        app.processEvents()
        assert not list(cache.root.rglob('continuous.ts')) and not page.project.media.path
    finally:
        release.set()
        page.close_page()
        page.hide()
        page.deleteLater()
