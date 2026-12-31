from types import SimpleNamespace


def test_close_retires_pending_review_before_late_reply():
    from twobyteasr.studio.studio_review_ui import StudioReviewMixin

    class Page(StudioReviewMixin):
        pass

    calls = []
    p = Page()
    p.project = p._review_publish_project = object()
    p.session = SimpleNamespace(generation=2)
    p._qc_worker = SimpleNamespace(close=lambda: calls.append("close"),
                                   deleteLater=lambda: calls.append("release"))
    p._review_publish_timer = SimpleNamespace(stop=lambda: calls.append("publish"))
    p._qc_scan_timer = SimpleNamespace(stop=lambda: calls.append("scan"))
    p._qc_scan_token = 3
    token = id(p.project), 2, 1, 3
    assert p._background_qc_current(token)
    p._close_requested = True
    p._retire_review_publication()
    p._queue_review_publication()
    p._publish_review_when_idle()
    p._background_qc_ready(token, None, {})
    p._background_qc_failed(token, "late")
    assert calls == ["publish", "scan", "close", "release"]
    p._close_requested = False
    assert not p._background_qc_current(token)
    assert p._qc_worker is None


def test_close_flush_shares_only_writer(monkeypatch):
    from twobyteasr.system import resident_worker as workers
    import threading
    monkeypatch.setenv("TWOBYTEASR_RESIDENT_WORKER", "1")
    monkeypatch.setattr(workers, "_shared", None)
    monkeypatch.setattr(workers, "_writer", None)
    monkeypatch.setattr(threading.current_thread(), "name", "studio-persistence")
    encoder = workers.persistence_worker(wait=True)
    monkeypatch.setattr(threading.current_thread(), "name", "studio-close-cleanup")
    assert workers.persistence_worker(wait=True) is encoder
    assert workers.persistence_worker(wait=False) is workers.shared_worker()
    assert workers.shared_worker() is not encoder
    monkeypatch.setenv("TWOBYTEASR_RESIDENT_WORKER", "0")
    assert workers.persistence_worker(wait=True) is None
