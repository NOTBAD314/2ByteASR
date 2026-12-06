from types import SimpleNamespace
from twobyteasr.app.recognition_entry import DeferredModule
from twobyteasr.app.ui import MainWindow


class ColdWindow:
    _prewarm_recognition_when_ready = MainWindow._prewarm_recognition_when_ready
    _startup_document_ready = MainWindow._startup_document_ready

    def __init__(self, calls, pending):
        self._wait_for_startup_project = pending
        self.legacy = DeferredModule(SimpleNamespace(prewarm=lambda: calls.append('warm')), 0)


def test_direct_open_waits_for_both_ready_and_paint():
    for ready_first in (False, True):
        calls = []
        window = ColdWindow(calls, True)
        if ready_first:
            window._startup_document_ready()
        window._prewarm_recognition_when_ready()
        assert calls == []
        window._startup_has_painted = True
        window._prewarm_recognition_when_ready()
        if not ready_first:
            assert calls == []
            window._startup_document_ready()
        window._startup_document_ready()
        assert calls == ['warm']


def test_home_keeps_first_paint_prewarm():
    calls = []
    window = ColdWindow(calls, False)
    window._startup_has_painted = True
    window._prewarm_recognition_when_ready()
    assert calls == ['warm']
