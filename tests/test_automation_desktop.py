"""Desktop boundary checks supplement (but do not replace) automation_headed.py."""
from __future__ import annotations

import io
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QTextBrowser, QWidget

from twobyteasr.automation import desktop
from twobyteasr.automation.profile import AutomationProfile, bind_series, series_profile
from twobyteasr.automation.profile_dialog import ProfileDialog
from twobyteasr.automation.queue_dialog import QueueDialog
from twobyteasr.automation.queue_store import QueueStore
from twobyteasr.automation.report import write_report
from twobyteasr.projects.series_store import SeriesStore


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    queue = QueueDialog(parent)
    queue.show()
    app.processEvents()
    yield queue
    queue.session.shutdown()
    queue.close()
    parent.close()
    parent.deleteLater()
    app.processEvents()


def test_apply_does_not_bind_and_local_voice_survives_switch(window, monkeypatch):
    from twobyteasr.recognition import speakers
    monkeypatch.setattr(speakers, "load_host_voiceprint_registry",
                        lambda: {"hosts": [dict(id="host_a", name="主播 A", embedding=[1, 0])]})
    first = SeriesStore().create("原有系列")
    second = SeriesStore().create("其他系列")
    recipe = bind_series(first.id, AutomationProfile(name="已有配方"))
    editor = ProfileDialog(recipe, window)
    editor.show()
    editor.voiceprints.item(0).setCheckState(Qt.Checked)
    editor.series.setCurrentIndex(editor.series.findData(second.id))
    assert editor.voiceprints.item(0).checkState() == Qt.Checked
    editor.name.setText("只用于本次")
    editor.name.setFocus()
    QTest.keyClick(editor.name, Qt.Key_Return)
    assert editor.result() == QDialog.DialogCode.Accepted and not editor.bound
    assert editor.profile.host_voiceprint_ids == ("registry:host_a",)
    assert series_profile(first.id).name == "已有配方" and series_profile(second.id).name == "其他系列"


def test_watch_can_be_reopened_and_report_opens_in_app(tmp_path, window):
    store = QueueStore.create(AutomationProfile(), [], watch=tmp_path)
    write_report(store, cancelled=True)
    window._restore(store)
    assert window.run_button.isEnabled() and window.run_button.text() == "继续监听"
    window.report.click()
    assert "已取消" in window.report_view.findChild(QTextBrowser).toPlainText()
    window.report_view.close()
    window.run_button.click()
    try:
        until = time.monotonic() + 20
        while not window.session.process and time.monotonic() < until:
            QTest.qWait(50)
        assert window.session.active and window.session.process
        QTest.qWait(900)
        window.session.shutdown()
        QTest.qWait(180)
        assert not window.session.active and not window.busy
        assert "已取消" in window.note.text()
    finally:
        window.session.shutdown()


def test_cancel_between_spawn_and_registration_still_arms_reclaim(monkeypatch, tmp_path):
    created, release = threading.Event(), threading.Event()
    registered = []
    proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(), poll=lambda: None, wait=lambda timeout: 130)
    def factory(*args, **kwargs):
        created.set()
        assert release.wait(4)
        return proc
    class Timer:
        def __init__(self, seconds, target, args):
            assert args == [proc]
            registered.append(seconds)
        def start(self):
            registered.append("armed")
        def cancel(self):
            registered.append("reaped")
    monkeypatch.setattr(desktop.threading, "Timer", Timer)
    monkeypatch.setattr(desktop, "popen_hidden_subprocess", factory)
    monkeypatch.setattr(desktop, "stop_process_tree", lambda process: None)
    session = desktop.DesktopSession()
    store = QueueStore.create(AutomationProfile(), [], watch=tmp_path)
    session.start(store=store)
    assert created.wait(4)
    session.command("cancel")
    release.set()
    session.thread.join(timeout=5)
    assert not session.active and registered == [25, "armed", "reaped"]


def test_start_watch_from_folder_button_and_cancel(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from tests.automation_fixtures import movie, offline_env
    watch = tmp_path / "watch"
    watch.mkdir()
    env = offline_env(tmp_path / "worker")
    for key in ("PYTHONPATH", "W6_OFFLINE_WORK"):
        monkeypatch.setenv(key, env[key])
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(watch))
    window.watch_button.click()
    assert window.run_button.isEnabled() and window.run_button.text() == "开始监听"
    window.run_button.click()
    try:
        movie(watch / "clip.mp4")
        deadline = time.monotonic() + 30
        while window.rows.get(1, {}).get("state") != "done" and time.monotonic() < deadline:
            QTest.qWait(50)
        assert window.rows.get(1, {}).get("state") == "done", window.note.text()
        window.cancel.click()
        while window.busy and time.monotonic() < deadline:
            QTest.qWait(50)
        assert window.store.watch == str(watch) and window.run_button.text() == "继续监听"
        assert window.report.isEnabled() and not window.session.active
    finally:
        window.session.shutdown()
