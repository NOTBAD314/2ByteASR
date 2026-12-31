"""An update can finish inside the nested Qt event loop of the cancellation question."""
from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from tests.test_home_pairings import window
from twobyteasr.app import update_dialog


@pytest.mark.parametrize("cancel", [True, False])
@pytest.mark.parametrize("error", [False, True])
@pytest.mark.parametrize("deliver_in_dialog", [False, True])
def test_cancel_question_owns_queued_result(window, monkeypatch, cancel, error, deliver_in_dialog):
    started, release = Event(), Event()
    visible = []
    prepared = SimpleNamespace(version="synthetic")

    def prepare(_check, *, progress, **options):
        started.set()
        if not release.wait(4):
            raise TimeoutError("test handoff")
        progress("offline", 2, 2)
        if error:
            raise TimeoutError("offline")
        return prepared

    def decide(*_args):
        release.set()
        assert window.update_download_worker.wait(2000)
        if deliver_in_dialog:
            QApplication.processEvents()
        visible.append("decision")
        return QMessageBox.Yes if cancel else QMessageBox.No

    monkeypatch.setattr(update_dialog, "prepare_update", prepare)
    monkeypatch.setattr(QMessageBox, "question", decide)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_: visible.append("error"))
    monkeypatch.setattr(window, "_offer_prepared_update", lambda _: visible.append("restart"))
    window._download_update(object())
    try:
        assert started.wait(2)
        window._check_updates()
        QTest.qWait(30)
    finally:
        release.set()
        assert window.update_download_worker.wait(3000)
    print("answer", cancel, "error", error, "nested", deliver_in_dialog, visible, flush=True)
    assert visible == ["decision"] + ([] if cancel else ["error" if error else "restart"])
    assert window._prepared_update is (None if cancel or error else prepared)
    assert window.update_button.isEnabled()
