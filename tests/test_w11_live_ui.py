"""Actual task-center controls with a blocked worker and app-restart recovery."""
from dataclasses import replace
from pathlib import Path
import sys
from threading import Event
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from tests.test_w11_live_ingest import movie, recognize
from twobyteasr.app.task_center_ui import Panel
from twobyteasr.projects.series_store import SeriesStore
from twobyteasr.projects.studio_project import load_project
from twobyteasr.recognition.live_ingest import LiveIngest, Phase, session_info
from twobyteasr.recognition.overlap_backends import LOCAL_ASR_BACKENDS, PrimaryASR
from twobyteasr.timeline.studio_edit_sequence import sequence_of


class Owner(QWidget):
    opened = None

    def _active_recognition_job(self):
        return None

    def open_studio_project(self, path, **opts):
        self.opened = Path(path), opts


def wait(check, seconds=10):
    end = time.monotonic()+seconds
    while not check():
        assert time.monotonic() < end, "live controls timed out"
        QTest.qWait(20)
        time.sleep(.005)


def click(button):
    assert button.isVisible() and button.isEnabled(), button.text()
    QTest.mouseClick(button, Qt.LeftButton)


@pytest.fixture
def center(monkeypatch, tmp_path):
    monkeypatch.setattr("twobyteasr.runtime_paths.user_data_root", lambda: tmp_path)
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    app = QApplication.instance() or QApplication([])
    owner = Owner()

    def panel():
        owner.panel = Panel(tmp_path/"tasks", owner)
        owner.panel.timer.stop()
        owner.panel.show()
        return owner.panel

    yield panel
    if hasattr(owner, "live_ingest_dialog"):
        dialog = owner.live_ingest_dialog
        if dialog.run:
            dialog.run.pause.set()
            dialog.run.wake.set()
            wait(lambda: not dialog.run)
        dialog.shutdown()
        dialog.close()
    if hasattr(owner, "panel"):
        owner.panel.service.shutdown()
        owner.panel.close()
    owner.close()
    app.processEvents()


@pytest.mark.parametrize("flag", ("0", "yes", "1 ", ""))
def test_closed_flag_does_not_import_new_entry(center, monkeypatch, flag):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", flag)
    before = sys.modules.get("twobyteasr.app.live_ingest_ui")
    assert not center().findChild(QAction, "liveIngest")
    assert sys.modules.get("twobyteasr.app.live_ingest_ui") is before


def show(panel):
    panel.findChild(QAction, "liveIngest").trigger()
    dialog = panel.owner.live_ingest_dialog
    wait(lambda: dialog.isVisible() and not dialog.loading)
    return dialog


def test_pause_unknown_response_explicit_retry_and_reopen(center, tmp_path, monkeypatch):
    path = movie(tmp_path/"clip")
    series = SeriesStore().create("连麦第一季")
    panel = center()
    dialog = show(panel)
    assert set(dialog.model.itemData(i) for i in range(dialog.model.count())) == set(LOCAL_ASR_BACKENDS)
    assert not dialog.action.isEnabled()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    click(dialog.file)
    dialog.window_s.setValue(2)
    dialog.series.setCurrentIndex(dialog.series.findData(series.id))
    heard = []
    gate = Event()

    def local(model, samples, rate):
        heard.append((model.backend, len(samples)))
        if len(heard) == 1:
            assert gate.wait(4)
        if len(heard) == 2:
            raise RuntimeError("unknown result")
        return recognize(samples, rate)

    monkeypatch.setattr(PrimaryASR, "__call__", local)
    click(dialog.action)
    wait(lambda: bool(heard))
    assert not dialog.file.isEnabled() and not dialog.track.isEnabled()
    click(dialog.action)
    assert not dialog.action.isEnabled()
    gate.set()
    wait(lambda: not dialog.run)
    folder = dialog.record.folder
    status = session_info(folder)
    assert folder.parent == tmp_path/"asr-nextgen"/"live"
    assert status["count"] == 1 and status["draft"].is_file() and not status["pending"]
    assert dialog.record.phase == "paused" and len(heard) == 1
    assert dialog.table.topLevelItem(0).text(1) == "到桥上集合"
    assert dialog.table.topLevelItem(0).text(2)
    click(dialog.action)
    wait(lambda: not dialog.run)
    assert dialog.record.progress.reason == "recognition_unconfirmed"
    assert session_info(folder)["pending"] and len(heard) == 2
    dialog.close()
    panel.owner.live_ingest_dialog = None
    restored = show(panel)
    restored.sources.setCurrentIndex(1)
    assert restored.record.phase == "blocked"
    assert restored.series.currentData() == series.id and restored.window_s.value() == 2
    assert not restored.model.isEnabled()
    QTest.qWait(250)
    assert len(heard) == 2
    original_poll = LiveIngest.poll
    retries = []

    def poll(job, *, finish, retry):
        retries.append(retry)
        if len(retries) <= 2:
            phase = Phase.LOCKED if len(retries) == 1 else Phase.WAITING
            return replace(restored.record.progress, phase=phase, reason="busy")
        return original_poll(job, finish=finish, retry=retry)

    monkeypatch.setattr(LiveIngest, "poll", poll)
    click(restored.action)
    click(restored.finish)
    wait(lambda: not restored.run)
    assert restored.record.phase == "complete"
    final = session_info(folder)
    assert final["complete"] and final["captions"] == final["count"] == len(heard)-1
    assert all(item[0] == "sensevoice" for item in heard)
    assert heard[1] == heard[2]
    assert retries[:3] == [True, True, True] and not any(retries[3:])
    project = load_project(final["project"])
    assert sequence_of(project).markers and project.studio_state["series_binding"]["series_id"] == series.id
    click(restored.action)
    assert panel.owner.opened == (final["project"], {"mode": "edit", "source": "live-ingest"})
    assert not restored.isVisible()


def test_folder_background_reuse_finish_and_reopen_without_recognizing_again(center, tmp_path, monkeypatch):
    source = tmp_path/"OBS"
    source.mkdir()
    panel = center()
    dialog = show(panel)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(source))
    calls = []

    def local(model, samples, rate):
        calls.append(model.backend)
        return recognize(samples, rate)

    monkeypatch.setattr(PrimaryASR, "__call__", local)
    click(dialog.folder)
    dialog.model.setCurrentIndex(dialog.model.findData("qwen_local"))
    click(dialog.action)
    wait(lambda: dialog.record.phase == "waiting")
    dialog.close()
    assert dialog.run and not dialog.isVisible()
    movie(source, seconds=2)
    assert show(panel) is dialog
    click(dialog.finish)
    wait(lambda: not dialog.run)
    assert dialog.record.phase == "complete" and calls == ["qwen_local"]
    dialog.close()
    panel.owner.live_ingest_dialog = None
    restored = show(panel)
    restored.sources.setCurrentIndex(1)
    assert restored.record.phase == "complete"
    click(restored.action)
    assert panel.owner.opened[0].is_file() and calls == ["qwen_local"]

def test_broken_voice_bank_still_finishes_and_explains_the_fallback(center, tmp_path, monkeypatch):
    path = movie(tmp_path / "voice-fallback", seconds=2)
    dialog = show(center())

    def missing():
        raise OSError("private path")

    monkeypatch.setattr("twobyteasr.recognition.nextgen_delivery.voice_bank", missing)
    monkeypatch.setattr(PrimaryASR, "__call__", lambda self, pcm, rate: recognize(pcm, rate))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    click(dialog.file)
    click(dialog.action)
    click(dialog.finish)
    wait(lambda: not dialog.run)
    assert dialog.record.phase == "complete"
    assert "声纹暂不可用" in dialog.note.text() and "private path" not in dialog.note.text()
    assert len(load_project(dialog.record.progress.project).cues) == 1
