"""2026-12-09 (user): 后台导出、加入队列 — what the user sees of the export queue.

The queue button stays hidden until this session has a background job, follows its percent,
alerts once when it finishes; the panel cancels / removes / continues; jobs the last session
left wait for the user; a running export can move to the background and still finishes.
"""
from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QWidget

from twobyteasr.exports import export_notification, studio_render_queue
from twobyteasr.exports.background_exports_ui import (BackgroundExportButton, QueueWatch,
                                                      confirm_close_with_background_exports)
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import QueuedRenderJob, RenderQueueStore, StudioRenderQueue


def _app():
    return QApplication.instance() or QApplication([])


def _job(tmp_path, name="out.mp4", duration=10.0):
    return RenderJob(str(tmp_path / "source.mp4"), "", str(tmp_path / name),
                     RenderSettings(encoder="libx264"), start_seconds=0.0, duration_seconds=duration)


def _spin(predicate, seconds=5.0):
    app = _app()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture(autouse=True)
def fresh_queue(monkeypatch):
    _app()
    monkeypatch.setattr(studio_render_queue, "_QUEUE", None)
    monkeypatch.setattr(studio_render_queue, "_CREATED_CALLBACKS", [])
    QueueWatch._instance = None
    yield
    queue = studio_render_queue._QUEUE
    if queue is not None:
        queue.stop(timeout=2.0)
    if QueueWatch._instance is not None:
        QueueWatch._instance.deleteLater()
    QueueWatch._instance = None


def _host():
    host = QWidget()
    host.resize(600, 80)
    button = BackgroundExportButton(host)
    button.move(380, 20)
    host.show()
    return host, button


def test_button_follows_the_queue_and_alerts_once_when_done(tmp_path, monkeypatch):
    release = threading.Event()

    def runner(_ffmpeg, job, *, progress, cancelled):
        progress({"stage": "encode", "out_time": "00:00:04.000000"})
        assert release.wait(5)

    alerts = []
    monkeypatch.setattr(export_notification, "notify_export_completed",
                        lambda _parent, output: alerts.append(output.name))
    host, button = _host()
    assert not button.isVisible()
    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=RenderQueueStore(tmp_path / "q.json"), runner=runner)
    monkeypatch.setattr(studio_render_queue, "_QUEUE", queue)
    QueueWatch.instance()._attach(queue)
    queue.enqueue(_job(tmp_path, "film.mp4"))
    assert _spin(lambda: button.isVisible() and "%" in button.text())
    assert button.text() == "后台导出 40%"   # 4 of 10 seconds encoded

    from twobyteasr.exports import background_exports_ui

    shown_as_window = []

    class CheckedBar(background_exports_ui.QProgressBar):
        def showEvent(self, event):
            shown_as_window.append(self.isWindow())
            super().showEvent(event)

    monkeypatch.setattr(background_exports_ui, "QProgressBar", CheckedBar)
    button.click()
    assert _spin(lambda: bool(shown_as_window))
    assert not any(shown_as_window), "a progress bar flashed as its own window"
    button._panel.close()

    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **_kw: asked.append(args) or QMessageBox.StandardButton.No)
    assert not confirm_close_with_background_exports(host), "closing would silently stop the export"
    assert len(asked) == 1

    release.set()
    assert _spin(lambda: button.text() == "后台导出完成 · 1 个")
    _spin(lambda: False, 0.5)
    assert alerts == ["film.mp4"], "one alert per finished export"
    assert confirm_close_with_background_exports(host) and len(asked) == 1

    button.click()
    panel = button._panel
    assert panel is not None and panel.isVisible()
    labels = [b.text() for b in panel.findChildren(QPushButton) if b.isVisibleTo(panel)]
    assert "打开文件夹" in labels and "移除" in labels
    next(b for b in panel.findChildren(QPushButton) if b.text() == "移除").click()
    assert _spin(lambda: not button.isVisible())
    assert queue.summaries() == []
    host.close()


def test_last_sessions_jobs_wait_until_the_user_continues(tmp_path, monkeypatch):
    store = RenderQueueStore(tmp_path / "q.json")
    (tmp_path / "source.mp4").write_bytes(b"source")
    store.save([QueuedRenderJob(job=_job(tmp_path, "old.mp4"), status="Completed"),
                QueuedRenderJob(job=_job(tmp_path, "cut-off.mp4"), status="Rendering")])
    ran = []
    queue = StudioRenderQueue(tmp_path / "ffmpeg.exe", store=store,
                              runner=lambda _f, job, **_k: ran.append(os.path.basename(job.output_path)))
    monkeypatch.setattr(studio_render_queue, "_QUEUE", queue)
    host, button = _host()
    QueueWatch.instance()._attach(queue)
    assert _spin(lambda: button.isVisible())
    assert button.text() == "1 个导出异常中断"
    _spin(lambda: False, 0.3)
    assert ran == [], "last session's job resumed without being asked"
    button.click()
    panel = button._panel
    assert len(panel._row_widgets) == 1, "an old finished job from an earlier session was listed"
    assert not any(b.text() == "继续导出" for b in panel.findChildren(QPushButton))
    next(b for b in panel.findChildren(QPushButton) if b.text() == "重新导出").click()
    assert _spin(lambda: button.text() == "后台导出完成 · 1 个")
    assert ran == ["cut-off.mp4"]
    host.close()


def test_panel_shows_first_rows_while_worker_is_busy(tmp_path, monkeypatch):
    store = RenderQueueStore(tmp_path / "q.json")
    store.save([QueuedRenderJob(job=_job(tmp_path, f"{i}.mp4"), status="Queued") for i in range(24)])
    queue = StudioRenderQueue("ffmpeg", store=store)
    monkeypatch.setattr(studio_render_queue, "_QUEUE", queue)
    host, button = _host()
    watch = QueueWatch.instance()
    watch._attach(queue)
    watch.refresh()
    held, release = threading.Event(), threading.Event()

    def hold_queue():
        with queue._condition:
            held.set()
            release.wait(3)

    worker = threading.Thread(target=hold_queue)
    worker.start()
    try:
        assert held.wait(1)
        watch.refresh()
        button.click()
        panel = button._panel
        assert panel.isVisible() and 0 < len(panel._row_widgets) < 24
        assert next(iter(panel._row_widgets.values()))["status"].text()
        assert _spin(lambda: len(panel._row_widgets) == 24, 2)
        assert worker.is_alive()
    finally:
        release.set()
        worker.join(1)
        host.close()


def test_read_only_panel_refreshes_owner_after_showing(tmp_path, monkeypatch):
    store = RenderQueueStore(tmp_path / "q.json")
    store.save([QueuedRenderJob(job=_job(tmp_path), status="Paused")])
    owner = StudioRenderQueue("ffmpeg", store=store)
    observer = StudioRenderQueue("ffmpeg", store=RenderQueueStore(store.path))
    monkeypatch.setattr(studio_render_queue, "_QUEUE", observer)
    host, button = _host()
    watch = QueueWatch.instance()
    watch._attach(observer)
    watch.refresh()
    owner.stop(timeout=1)
    calls = []
    refresh = observer.refresh_owner

    def check():
        calls.append(threading.current_thread())
        refresh()

    monkeypatch.setattr(observer, "refresh_owner", check)
    button.click()
    assert button._panel.isVisible()
    assert _spin(lambda: not observer.read_only and not button._panel._read_only)
    assert len(calls) == 1 and calls[0] is not threading.current_thread()
    host.close()


def test_a_running_export_moves_to_the_background_and_still_finishes(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_export_ui
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject

    monkeypatch.setattr(studio_export_ui, "QSettings",
                        lambda *a: QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "media.mp4"), duration_ms=10_000,
                                                width=1280, height=720),
                              cues=[StudioCue("a", 0, 2_000, "你好", style_id="Default")])
    ui = studio_export_ui.StudioExportWorkspace(project, str(tmp_path / "preview.ass"))
    ffmpeg = tmp_path / "ffmpeg.exe"
    ffmpeg.write_bytes(b"")
    ui.ffmpeg = ffmpeg
    destination = tmp_path / "exports"
    destination.mkdir()
    ui.directory.setText(str(destination))

    def request(output, settings=None):
        job = RenderJob(str(tmp_path / "media.mp4"), "", str(output), RenderSettings(encoder="libx264"),
                        start_seconds=0.0, duration_seconds=10.0)
        return SimpleNamespace(project=project, project_path="", effective=10.0, advanced=False, static_captions=False,
                               composes=False, build=lambda cancelled=None: job)

    release, started = threading.Event(), threading.Event()

    def render(_ffmpeg, job, *, progress, cancelled, trace=None):
        started.set()
        progress({"stage": "encode", "out_time": "00:00:04.000000"})
        while not release.wait(0.01):
            if cancelled():
                raise InterruptedError
        return job.output_path

    monkeypatch.setattr(ui, "_request", request)
    monkeypatch.setattr(studio_export_ui, "run_render_job", render)
    monkeypatch.setattr(studio_export_ui, "validate_export_config", lambda _job: None)
    saved, back = [], []
    ui.on_queued_video_success = lambda: saved.append(True)
    ui.back_requested.connect(lambda: back.append(True))
    ui._start()
    assert started.wait(5) and ui._running
    assert ui.exporting_page.background_button.isVisibleTo(ui.exporting_page)
    running_flag = ui._cancelled
    ui._send_to_background()
    assert back == [True] and not ui._running
    queue = studio_render_queue.existing_render_queue()
    row = queue.summaries()[-1]
    assert row["status"] == "Rendering" and row["adopted"]
    assert not running_flag.is_set(), "leaving the export page cancelled the background export"
    release.set()
    assert _spin(lambda: queue.summaries()[-1]["status"] == "Completed")
    assert saved == [True], "the project is not saved after a finished background export"
    ui.close()


def test_queue_click_does_not_pass_checked_as_a_completion_callback(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_export_ui
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject

    monkeypatch.setattr(studio_export_ui, "QSettings",
                        lambda *a: QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    calls = []

    def enqueue(self, then=None):
        calls.append(then)

    monkeypatch.setattr(studio_export_ui.StudioExportWorkspace, "_enqueue", enqueue)
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "media.mp4"), duration_ms=10000,
                                                width=1280, height=720))
    ui = studio_export_ui.StudioExportWorkspace(project, str(tmp_path / "preview.ass"))
    try:
        ui.queue_button.click()
        assert calls == [None]
    finally:
        ui.close()


def test_background_button_on_the_setup_page_queues_and_returns(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_export_ui
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject

    monkeypatch.setattr(studio_export_ui, "QSettings",
                        lambda *a: QSettings(str(tmp_path / "qt.ini"), QSettings.Format.IniFormat))
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / "media.mp4"), duration_ms=10_000,
                                                width=1280, height=720))
    ui = studio_export_ui.StudioExportWorkspace(project, str(tmp_path / "preview.ass"))
    ui.ffmpeg = tmp_path / "ffmpeg.exe"
    ui.directory.setText(str(tmp_path))
    queued, back = [], []

    class Queue:
        def summaries(self):
            return [{"output_path": path, "status": "Queued"} for path in queued]

        def enqueue(self, job, on_success=None):
            queued.append(job.output_path)
            return type("Queued", (), {"id": "x"})()

        def position(self, _id):
            return len(queued)

    monkeypatch.setattr(ui, "_request", lambda output, settings=None: SimpleNamespace(
        build=lambda: _job(tmp_path, os.path.basename(str(output)))))
    monkeypatch.setattr(studio_export_ui, "validate_export_config", lambda _job: None)
    monkeypatch.setattr(studio_export_ui, "get_render_queue", lambda *_a, **_k: Queue())
    ui.back_requested.connect(lambda: back.append(True))
    assert ui.background_button.isEnabled() == ui.queue_button.isEnabled()
    ui.queue_button.setEnabled(False)
    assert not ui.background_button.isEnabled()
    ui.queue_button.setEnabled(True)
    ui._export_in_background()
    assert not ui.queue_button.isEnabled()          # being prepared by a worker; the window stays usable
    assert _spin(lambda: back) and len(queued) == 1 and back == [True]
    ui._released = False
    ui._export_in_background()        # same name again: refused, stays here
    assert len(queued) == 1 and back == [True]
    assert "同名" in ui.status.text()
    ui.close()


def test_panel_records_open_and_first_paint_once_without_export_paths(monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.diagnostics import editor_diagnostics

    events = []
    monkeypatch.setattr(editor_diagnostics, "record",
                        lambda kind, **fields: events.append((kind, fields)))
    host, button = _host()
    try:
        button.show()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        panel = button._panel
        assert _spin(lambda: any(name == 'background_queue.paint' for name, _ in events))
        panel.repaint()
        messages = [(name, fields) for name, fields in events if name.startswith('background_queue.')]
        assert [name for name, _ in messages] == ['background_queue.open', 'background_queue.paint']
        assert all(fields['native_tid'] == threading.get_native_id() for _, fields in messages)
        assert messages[-1][1]['duration_ms'] >= 0
        panel.close()
    finally:
        host.close()


def test_an_entry_on_its_way_is_seen_and_asked_about(monkeypatch):
    host, button = _host()
    watch = QueueWatch.instance()
    asked = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No)
    assert confirm_close_with_background_exports(host) and not asked
    entry = watch.prepare_entry(lambda: False)
    assert button.isVisible() and button.text() == "正在准备导出"
    assert not confirm_close_with_background_exports(host) and "1" in asked[0]
    threading.Thread(target=lambda: watch.entry_ended.emit(entry, "")).start()
    assert _spin(lambda: not watch.preparing) and not watch.refused and not button.isVisible()
    assert confirm_close_with_background_exports(host)
    host.close()


def test_an_entry_that_failed_after_its_page_was_left_is_told_until_it_is_read():
    host, button = _host()
    watch = QueueWatch.instance()
    watch.entry_ended.emit(watch.prepare_entry(lambda: True), "字幕超出画布")      # its page says it
    assert _spin(lambda: not watch.preparing) and not watch.refused
    watch.entry_ended.emit(watch.prepare_entry(lambda: False), "字幕超出画布")
    assert _spin(lambda: bool(watch.refused)) and button.isVisible() and button.text() == "有导出没能开始"
    button.click()
    panel = button._panel
    assert "字幕超出画布" in panel.empty.text() and panel.empty.isVisible()
    panel.close()
    assert _spin(lambda: not button.isVisible())
    host.close()


def test_what_the_user_asked_for_goes_on_once_the_film_is_in_the_background(monkeypatch):
    from twobyteasr.exports import foreground_export_leave as leave

    class Box(QMessageBox):
        def exec(self):
            pass

        def clickedButton(self):
            return next(b for b in self.buttons() if self.buttonRole(b) == QMessageBox.ButtonRole.ActionRole)
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox", Box)

    class Page(QWidget):
        _running, _leave_when_ready, _after_leaving = True, False, None

        def _adopt_foreground(self):
            self._leave_when_ready = True
            return False
    page, went = Page(), []
    assert not leave.prepare_to_leave(page, then=lambda: went.append(1))
    page._after_leaving()
    assert went == [1]
