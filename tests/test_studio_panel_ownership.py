"""Panels can be hidden for the entire next project. Retirement cannot wait for refresh."""
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QTimer
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.studio.studio_ui import SubtitleStudioPage


@pytest.mark.parametrize("action", ["switch", "hub", "close"])
def test_project_change_retires_hidden_inspector_without_editing_files(tmp_path, action):
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.project = first = SubtitleProject(StudioMedia(""))
        card = page.code_card
        card.refresh()
        assert card._project is first and card.card.isHidden()
        path = tmp_path / "scratch.html"
        path.write_bytes(b"saved by the editor")
        assert card._watcher.addPath(str(path))
        card._editing[str(path)] = ("clip", "previous")
        card._typed["clip"] = {"size": 1}
        card._pages["clip"] = "previous"
        card._base["clip"] = {"size": 2}
        job = SimpleNamespace(clip_id="clip", project=first, stop=threading.Event())
        card._jobs["clip"] = job
        card._timer.start(60000)
        page._finish_panel_owner = page._finish_edit_owner = first
        page._finish_edit_timer = QTimer(page)
        page._finish_edit_timer.start(60000)
        page.project = first
        assert card._typed and not job.stop.is_set() and card._timer.isActive()
        if action == "close":
            page.close_page()
        else:
            page.project = None if action == "hub" else SubtitleProject(StudioMedia(""))
        assert card._project is not first and not card._timer.isActive()
        assert job.stop.is_set() and not card._jobs
        assert not card._editing and not card._watcher.files()
        assert not card._typed and not card._pages and not card._base
        assert page._finish_panel_owner is not first and page._finish_edit_owner is not first
        assert not page._finish_edit_timer.isActive()
        assert path.read_bytes() == b"saved by the editor"
        if action != "close":
            page.project = first
        card._arrived(job, "failed", "late error")
        card._saved(str(path))
        assert not card._wrong and not card._editing
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_rough_cut_controls_let_go_before_a_parked_project_expires():
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.project = first = SubtitleProject(StudioMedia(""))
        panel = page._highlight_surface
        initialized = panel.controls_ready
        panel.set_project_status(first)
        assert (panel.cut_panel.project is first or panel._pending_project_status[0] is first)
        page.project = None
        assert panel.cut_panel.project is None and not panel.cut_panel.tune.host
        assert panel._project is None
        assert not panel._pending_project_status or panel._pending_project_status[0] is None
        assert panel.controls_ready is initialized
        page.project = second = SubtitleProject(StudioMedia(""))
        panel.set_project_status(second)
        assert (panel.cut_panel.project is second or panel._pending_project_status[0] is second)
        page.close_page()
        assert panel.cut_panel.project is None and not panel.cut_panel.tune.host
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_delayed_editor_notice_cannot_replay_against_the_same_clip_path(monkeypatch):
    from twobyteasr.studio import code_clip_ui

    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.project = first = SubtitleProject(StudioMedia(""))
        card = page.code_card
        card.refresh()
        callbacks, calls = [], []
        monkeypatch.setattr(code_clip_ui, "QTimer", SimpleNamespace(
            singleShot=lambda delay, parent, callback: callbacks.append(callback)))
        monkeypatch.setattr(card, "_saved", calls.append)
        card._queue_saved("shared.html")
        page.project = None
        page.project = first
        card.refresh()
        card._queue_saved("shared.html")
        callbacks[0]()
        assert not calls
        callbacks[1]()
        assert calls == ["shared.html"]
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_leave_retires_media_jobs_and_unvisited_video_panel_owners():
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.project = first = SubtitleProject(StudioMedia(""))
        pool = page.media_pool_panel
        pool.refresh(first)
        page._refresh_video_transform_panel()
        pointers = ("_canvas_background_project", "_chapter_bar_project", "_transition_defaults_project")
        assert all(getattr(page, name) is first for name in pointers)
        epoch = pool._epoch
        assert pool._bound_project is first and pool._bin_project is first
        assert pool.canvas_guides.project is first
        pool._visible_metadata.append((epoch, first, "old", []))
        pool._metadata_timer.start(60000)
        page.project = None
        assert all(getattr(page, name) is None for name in pointers)
        assert pool._bound_project is None and pool._bin_project is None
        assert pool.canvas_guides.project is None and pool._epoch > epoch
        assert not pool._visible_metadata and not pool._metadata_timer.isActive()
        page.project = first
        pool.refresh(first)
        page._refresh_video_transform_panel()
        assert all(getattr(page, name) is first for name in pointers)
        assert pool._bound_project is first and pool.canvas_guides.project is first
        pool._metadata_ready((epoch, first, "old", [("old", {}, "")]))
        assert not pool._visible_metadata
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_idle_pool_probe_is_not_an_owner_after_delivery(monkeypatch):
    from collections import OrderedDict
    import time
    import weakref
    from twobyteasr.studio import studio_media_pool_ui as pool_ui

    delivered = threading.Event()

    class Project:
        pass

    class Receiver:
        def emit(self, payload):
            assert payload[1] is ref()
            delivered.set()

    project = Project()
    ref = weakref.ref(project)
    pool = SimpleNamespace(_jobs=OrderedDict(first=(0, project, "asset", ("a",))),
                           _condition=threading.Condition(), _closed=False, _epoch=0,
                           metadata_ready=Receiver())
    monkeypatch.setattr(pool_ui, "probe_media_identity", lambda path: {})
    worker = threading.Thread(target=pool_ui.StudioMediaPoolPanel._metadata_work, args=(pool,), daemon=True)
    del project
    worker.start()
    try:
        assert delivered.wait(2)
        deadline = time.monotonic() + .5
        while ref() is not None and time.monotonic() < deadline:
            time.sleep(.005)
        assert ref() is None and worker.is_alive()
    finally:
        with pool._condition:
            pool._closed = True
            pool._condition.notify_all()
        worker.join(2)
        assert not worker.is_alive()


def test_hidden_nested_picture_requests_cannot_survive_reopening_same_document(monkeypatch):
    from unittest.mock import Mock
    from twobyteasr.studio import nested_sequence_ui as nested

    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.project = first = SubtitleProject(StudioMedia(""))
        page._highlight_surface.cut_panel.set_project(first)
        manager = nested.nested_pictures(page)
        monkeypatch.setattr(manager, "_opened", lambda project: None)
        manager.notice()
        jobs = Mock(running={})
        monkeypatch.setattr(nested, "_drawings", lambda: jobs)
        monkeypatch.setattr(nested.nests, "record_of", lambda *args: {"name": "test"})
        manager.queue(first, "inner", "cached", object())
        cancelled = jobs.start.call_args.args[-1]
        manager.failed[(id(first), "x")] = "failed"
        assert not cancelled()
        page.project = None
        assert manager.project is None and not manager.waiting and not manager.failed
        assert page._highlight_surface.cut_panel.project is None
        page.project = first
        manager.notice()
        assert manager.project is first and cancelled()
        manager.queue(first, "inner", "cached", object())
        replacement = jobs.start.call_args.args[-1]
        assert cancelled() and not replacement()
        page.close_page()
        assert replacement() and manager.project is None and not manager.waiting
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
