"""Studio destruction is different from suspending a live project on Home."""
import gc
import json
import os
import weakref
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_runtime_state import DirtyDomain
from twobyteasr.projects.timing_journal import journal_path
from twobyteasr.studio import shortcut_registry
from twobyteasr.studio.studio_ui import SubtitleStudioPage


def _drain(app):
    for _ in range(2):
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _exercise(app):
    window = QMainWindow()
    page = SubtitleStudioPage()
    window.setCentralWidget(page)
    ref = weakref.ref(page)
    hidden = {
        name: weakref.ref(getattr(page, name))
        for name in (
            "position_slider", "cue_editor", "end_ms", "mono_button", "bilingual_button",
            "style_fill_color", "style_outline_color", "style_outline2_color", "style_back_color",
            "style_shadow_color", "style_glow_color", "style_shadow", "style_shadow_offset_x",
            "style_shadow_offset_y",
        )
    }
    try:
        page._maybe_schedule_web_renderer_warm()
        page.project = SubtitleProject(StudioMedia(""))
        old = page.session.runtime
        page.project = SubtitleProject(StudioMedia(""))
        old_slots = [cb.__qualname__ for cb in old._subscribers]
        active = page.session.runtime
        assert active._subscribers.count(page._history_grew) == 1
        _drain(app)
    finally:
        page.close_page()
        worker = page._close_thread
        page.close_page()
        assert page._close_thread is worker and page._close_complete
        window.close()
        window.deleteLater()
        _drain(app)
    assert not shiboken6.isValid(page)
    surviving = [name for name, r in hidden.items() if r() is not None and shiboken6.isValid(r())]
    return ref, surviving, old_slots, [cb.__qualname__ for cb in active._subscribers]


def test_late_destruction_does_not_unhook_the_new_watchdog_owner():
    from twobyteasr.diagnostics.gui_stall_watchdog import GuiStallWatchdog

    app = QApplication.instance() or QApplication([])
    watchdog = GuiStallWatchdog()
    first = QMainWindow()
    last = QMainWindow()
    for owner, value in ((first, 1), (last, 2)):
        def probe(value=value):
            return {"owner": value}
        watchdog.add_context("studio", probe, owner=owner)
        watchdog.add_native_probe("embedded_video", probe, owner=owner)
    first.deleteLater()
    _drain(app)
    assert watchdog._context["studio"]() == {"owner": 2}
    assert watchdog._run_native_probes()["embedded_video"] == {"owner": 2}
    last.deleteLater()
    _drain(app)
    assert not watchdog._context and not watchdog._run_native_probes()
    watchdog.deleteLater()
    _drain(app)


def test_shortcut_owner_only_removes_its_own_registration():
    app = QApplication.instance() or QApplication([])
    first, last = QMainWindow(), QMainWindow()
    before = len(shortcut_registry._listeners)
    seen = []
    shortcut_registry.keep_keys({"mark_in": lambda key: seen.append(1)}, owner=first)
    shortcut_registry.keep_keys({"mark_in": lambda key: seen.append(2)}, owner=last)
    first.deleteLater()
    _drain(app)
    seen.clear()
    shortcut_registry._notify()
    assert seen == [2]
    last.deleteLater()
    _drain(app)
    assert len(shortcut_registry._listeners) == before


def test_replaced_runtime_cannot_restart_history_and_close_finishes_pending_journal(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    journal = None
    try:
        page.project = SubtitleProject(StudioMedia(""))
        old = page.session.runtime
        page.live_audio_meter.bind(page.project)
        seen = []
        old.subscribe(seen.append)
        page.project = SubtitleProject(StudioMedia("", duration_ms=2000),
                                       cues=[StudioCue("a", 0, 800, "original")])
        page._history_timer.stop()
        page.session.project_path = tmp_path / "life.2byteproj"
        journal = page._timing_journal
        page.project.cues[0].end_ms = 600
        journal.consume(SimpleNamespace(action_id="trim", revision=1, dirty=DirtyDomain.CUE_TIMING,
                                        affected_cue_ids=frozenset({"a"})))
        assert journal._writer.is_alive()
        stale = [cb for cb in old._subscribers if cb != seen.append]
        for callback in stale:
            if callback == page._history_grew:
                callback(None)
        history_restarted = page._history_timer.isActive()
        page.close_page()
        journal._writer.join(timeout=1)
        assert not journal._writer.is_alive(), "timing journal worker survived page.close_page"
        assert not history_restarted and old._subscribers == [seen.append]
        rows = journal_path(page.project_path).read_text(encoding="utf8").splitlines()
        assert len(rows) == 1 and json.loads(rows[0])["after"] == [0, 600]
    finally:
        page.close_page()
        if journal is not None:
            journal.close()
        page.deleteLater()
        _drain(app)


def test_real_page_close_flushes_dirty_text_and_keeps_formal_file_unchanged(tmp_path):
    from twobyteasr.projects.studio_project import load_project, recoverable_autosave, save_project

    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    path = tmp_path / "dirty.2byteproj"
    try:
        original = SubtitleProject(StudioMedia("", duration_ms=2000),
                                   cues=[StudioCue("a", 0, 800, "original")])
        save_project(original, path)
        before = path.read_bytes()
        page.project = load_project(path)
        page.project_path = path
        page.cue_controller.set_text("a", "keep my edit")
        assert not page.undo_stack.isClean()
        page.close_page()
        assert page.last_close_profile["autosave_status"] == "saved"
        assert path.read_bytes() == before
        recovered = recoverable_autosave(path)
        assert recovered is not None and load_project(recovered).cues[0].text == "keep my edit"
    finally:
        page.close_page()
        page.deleteLater()
        _drain(app)


def test_destroyed_before_cleanup_never_detaches_new_window(monkeypatch):
    from twobyteasr.studio import page_lifetime

    app = QApplication.instance() or QApplication([])
    window = QMainWindow()
    old = QWidget(window)
    new = QWidget(window)
    assert old.window() is new.window() is window
    window._studio_page_instance = new
    window._studio_loading_session = SimpleNamespace(origin_widget=old)
    old.last_close_profile = {}
    called = []
    monkeypatch.setattr(page_lifetime, "_release_view", lambda page, _: called.append(id(page)))
    retirement = page_lifetime.PageRetirement(old)
    old.deleteLater()
    _drain(app)
    assert not called
    retirement.cleanup_finished()
    retirement.cleanup_finished()
    _drain(app)
    assert called == [id(old)]
    assert window._studio_page_instance is new
    assert window._studio_loading_session.origin_widget is None
    window.deleteLater()
    _drain(app)


def test_full_page_destruction_releases_hidden_widgets_and_callbacks():
    app = QApplication.instance() or QApplication([])
    before = len(shortcut_registry._listeners)
    first = _exercise(app)
    last = _exercise(app)
    _drain(app)
    assert first[0]() is None and last[0]() is None, "normal close retained the page"
    # Diagnostic only. Distinguish collectable Python cycles from roots in
    # native slots, class closures and module-level callback registries.
    gc.collect()
    _drain(app)
    report = {
        "widgets": [row[1] for row in (first, last)],
        "replaced": [row[2] for row in (first, last)],
        "closed": [row[3] for row in (first, last)],
        "shortcut_delta": len(shortcut_registry._listeners) - before,
        "wrappers": [row[0]() is not None for row in (first, last)],
    }
    assert report == {
        "widgets": [[], []], "replaced": [[], []], "closed": [[], []],
        "shortcut_delta": 0, "wrappers": [False, False],
    }, report
