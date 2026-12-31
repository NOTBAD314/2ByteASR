"""Synthetic card motion on a QtCore page. No window, renderer or provider."""
from contextlib import nullcontext
from types import SimpleNamespace
import weakref

import pytest
from PySide6.QtCore import QObject, QCoreApplication, QEvent, QTimer
from PySide6.QtGui import QUndoCommand, QUndoStack
from shiboken6 import isValid

from twobyteasr.caption_design import visual_design_graph
from twobyteasr.studio import studio_ai_flow as ai
from twobyteasr.studio import studio_ui as ui


class Layer:
    pass


class Picture:
    def __init__(self, *_):
        pass

    @staticmethod
    def fromImage(_):
        return Picture()

    def isNull(self):
        return False

    def scaled(self, *_):
        return self


class Page(QObject, ai.StudioAIFlowMixin):
    _retire_project_panels = ui.SubtitleStudioPage._retire_project_panels

    def __init__(self):
        super().__init__()
        self._ai_variant_motion_timers = {}
        self._ai_variant_preview_labels = [self]
        self._ai_variant_preview_paths = [""]
        self._ai_variant_preview_generation = 1
        self._ai_variant_preview_done = set()
        self._ai_request_generation = 1
        self._ai_revision_generation = 0
        self._ai_revision_active = False
        self._ai_revision_cancel = None
        self._ai_variant_revisions = {}
        self._close_requested = False
        self._ai_stage_changed = lambda *_: None
        self.shared = QTimer(self)
        self.shared.start(60000)
        self.layers = []
        self.draws = 0
        self.shown = 0
        self.clock = 0
        self.error = False
        self.on_draw = None
        self.on_show = None
        self.project = object()
        self.undo_stack = QUndoStack(self)
        self._interaction_runtime_audit = SimpleNamespace(measure=lambda _: nullcontext())
        self.timeline = SimpleNamespace(cancel_selection_gesture=lambda **_: False)
        self._settle_panels = lambda: None

    def _ai_variant_snapshot(self, *_):
        return SimpleNamespace(start_ms=0, end_ms=300, style_recipe={"visualGraph": {}})

    def layers_for(self, *_args, **_kwargs):
        data = Layer()
        self.layers.append(weakref.ref(data))
        return data

    def composite(self, *_args, **_kwargs):
        self.draws += 1
        if self.error:
            raise ValueError("controlled motion failure")
        if self.on_draw:
            callback, self.on_draw = self.on_draw, None
            callback()
        return None, None

    def setPixmap(self, _):
        self.shown += 1
        if self.on_show:
            callback, self.on_show = self.on_show, None
            callback()

    def width(self):
        return 640

    def height(self):
        return 240

    def play(self):
        self._play_ai_variant_motion(0, object())
        return self._ai_variant_motion_timers.get(0)


def drain():
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def page(monkeypatch):
    app = QCoreApplication.instance() or QCoreApplication([])
    p = Page()
    monkeypatch.setattr(ai, "QPixmap", Picture)
    monkeypatch.setattr(ai, "time", SimpleNamespace(monotonic=lambda: p.clock))
    monkeypatch.setattr(ai, "bind_text", lambda *_a, **_kw: None)
    monkeypatch.setattr(ai, "composition_pivot_for_snapshot", lambda *_: None)
    monkeypatch.setattr(ai, "render_live_layers", p.layers_for)
    monkeypatch.setattr(ai, "composite_live_scene_layers", p.composite)
    monkeypatch.setattr(visual_design_graph, "compile_live_scene", lambda *_a, **_kw: object())
    yield p
    p.deleteLater()
    drain()
    assert not isValid(p) and app is not None


def test_finished_slots_release_native_timer_and_signal_payload(page):
    counts = []
    for i in range(3):
        timer = page.play()
        assert timer.interval() == 33 and timer.isActive()
        page.clock += 1
        timer.timeout.emit()
        assert not page._ai_variant_motion_timers
        drain()
        counts.append((len(page.findChildren(QTimer)) - 1,
                       sum(ref() is not None for ref in page.layers)))
        assert page.shared.isActive()
    assert counts == [(0, 0)] * 3
    assert page.shown == 6


def test_superseded_same_slot_timeout_never_paints_or_removes_new_owner(page):
    old = page.play()
    current = page.play()
    page.clock += 1
    old.timeout.emit()
    assert page.draws == page.shown == 2
    assert page._ai_variant_motion_timers[0] is current
    drain()
    assert not isValid(old) and current.isActive()
    assert page.layers[0]() is None


def test_generation_retired_while_timer_active(page):
    old = page.play()
    page._ai_variant_preview_generation += 1
    old.timeout.emit()
    drain()
    assert page.shown == 1
    assert not page._ai_variant_motion_timers and not isValid(old)


def test_undo_replaces_slot_in_final_frame_callback(page):
    class Command(QUndoCommand):
        def undo(self):
            page.play()

    page.undo_stack.push(Command())
    old = page.play()
    page.on_show = lambda: ui.SubtitleStudioPage._undo_interactive(page)
    page.clock += 1
    old.timeout.emit()
    drain()
    assert page.undo_stack.index() == 0
    assert not isValid(old)
    assert page._ai_variant_motion_timers[0].isActive()
    assert page.shared.isActive()


def test_restart_during_initial_frame_does_not_rearm_retired_timer(page):
    retired = []
    def replace():
        retired.append(page._ai_variant_motion_timers[0])
        page.play()
    page.on_show = replace
    current = page.play()
    assert not retired[0].isActive() and current.isActive()
    drain()
    assert not isValid(retired[0])


def test_failed_first_frame_leaves_no_registered_timer(page):
    page.error = True
    with pytest.raises(ValueError, match="controlled motion failure"):
        page.play()
    drain()
    assert not page._ai_variant_motion_timers
    assert page.layers[0]() is None


def test_close_fences_a_late_static_reply_and_timeout(page):
    old = page.play()
    generation = page._ai_variant_preview_generation
    page._close_requested = True
    page._ai_variant_preview_ready(generation, 0, "synthetic", True)
    old.timeout.emit()
    page._play_ai_variant_motion(0, object())
    drain()
    assert page.draws == page.shown == 1
    assert not page._ai_variant_motion_timers and not isValid(old)


def test_logical_close_stops_before_page_cleanup(monkeypatch, page):
    class ReachedCleanup(Exception):
        pass

    def next_step():
        raise ReachedCleanup()

    monkeypatch.setattr(ui, "close_desk", lambda _: None)
    page._listen_shutdown = lambda: None
    page._project_heap = SimpleNamespace(close=next_step)
    old = page.play()
    with pytest.raises(ReachedCleanup):
        ui.SubtitleStudioPage.begin_close_page(page)
    assert page._close_requested and not old.isActive()
    drain()
    assert not isValid(old) and page.shared.isActive()


def test_generation_change_during_composite_cannot_publish(page):
    page.on_draw = lambda: setattr(page, "_ai_variant_preview_generation", 2)
    page.play()
    drain()
    assert page.shown == 0
    assert not page._ai_variant_motion_timers


def test_queued_stills_and_timeouts_dropped_on_switch_but_new_owner_publishes(page):
    from PySide6.QtCore import Qt, Signal

    class Mail(QObject):
        still = Signal(int, int, str, bool)
        tick = Signal()

    mail = Mail(page)
    mail.still.connect(page._ai_variant_preview_ready, Qt.ConnectionType.QueuedConnection)
    old = page.play()
    generation = page._ai_variant_preview_generation
    mail.tick.connect(old.timeout.emit, Qt.ConnectionType.QueuedConnection)
    mail.still.emit(generation, 0, "old", True)
    mail.tick.emit()
    page._retire_ai_variant_previews()
    page.project = object()
    current = page.play()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
    assert page.shown == page.draws == 2
    assert page._ai_variant_preview_paths == [""]
    assert page._ai_variant_motion_timers[0] is current
    mail.still.emit(page._ai_variant_preview_generation, 0, "new", True)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
    assert page.shown == 3 and page._ai_variant_preview_paths == ["new"]
    drain()
    assert not isValid(old) and current.isActive()


def test_same_slot_reenters_while_layers_are_built(monkeypatch, page):
    replacements = []

    def layers(*args, **kwargs):
        monkeypatch.setattr(ai, "render_live_layers", page.layers_for)
        replacements.append(page.play())
        return page.layers_for()

    monkeypatch.setattr(ai, "render_live_layers", layers)
    page.play()
    assert page._ai_variant_motion_timers[0] is replacements[0]
    assert sum(t.isActive() for t in page.findChildren(QTimer)) == 2
    drain()
    assert page.draws == 1 and len(page.findChildren(QTimer)) == 2


def test_one_frame_can_complete_without_restarting_timer(monkeypatch, page):
    moments = iter((0, 1))
    monkeypatch.setattr(ai, "time", SimpleNamespace(monotonic=lambda: next(moments)))
    assert page.play() is None
    assert page.shown == 1
    drain()
    assert page.layers[0]() is None
    assert page.findChildren(QTimer) == [page.shared]


def test_ignoring_a_suggestion_releases_registered_timers(monkeypatch, page):
    page.ai_preview = SimpleNamespace(clear=lambda: None)
    page.ai_suggestion_title = page.ai_confidence = object()
    monkeypatch.setattr(ui, "bind_text", lambda *_a, **_kw: None)
    old = page.play()
    ui.SubtitleStudioPage._ignore_ai_preview(page)
    old.timeout.emit()
    drain()
    assert not isValid(old)
    assert page.draws == 1 and page.shared.isActive()


def test_failed_rebuild_cannot_republish_previous_slot(monkeypatch, page):
    old = page.play()

    def broken(*_, **__):
        raise ValueError("invalid graph")

    monkeypatch.setattr(visual_design_graph, "compile_live_scene", broken)
    assert page.play() is None
    old.timeout.emit()
    drain()
    assert page.shown == 1 and not isValid(old)
    assert not page._ai_variant_motion_timers


def test_late_tick_during_switch_cannot_write_the_previous_project(page):
    old = page.play()
    generation = page._ai_variant_preview_generation
    page._closing_project = True
    old.timeout.emit()
    page._ai_variant_preview_ready(generation, 0, "previous", True)
    page._play_ai_variant_motion(0, object())
    assert page.shown == 1 and page.draws == 1
    assert not page._ai_variant_motion_timers


def _combined(tmp_path):
    from tests.test_reopen_ass_preview import Page as AssPage
    from twobyteasr.projects.studio_session import StudioSession
    # Use the real close method. Only unrelated UI, audio and video endpoints
    # are replaced. Both generations live on the same page.
    class Combined(AssPage, Page):
        def __init__(self):
            Page.__init__(self)
            AssPage.__init__(self, tmp_path)
            self.video.unload_project_media = lambda: None
            self._retire_review_publication = lambda: None
            self._cancel_media_ingest = lambda: None
            self._stop_current_cue_loop = lambda *_: None
            self._revoke_advanced_preview = lambda **_: None
            self._resource_governor = SimpleNamespace(set_dragging=lambda _: None,
                                                      set_playback=lambda _: None)
            self._ai_provider_probe_generation = 0
            self._advanced_preview_generation = self._autosave_generation = 0
            self._advanced_prefetch_queue = []
            self._autosave_timer = self.shared
            self.session = StudioSession(undo_stack=self.undo_stack)
            self._readiness = SimpleNamespace(active=True)

    return Combined()


def test_real_project_switch_retires_ass_motion_and_undo_together(page, tmp_path):
    from tests.test_reopen_ass_preview import document
    from twobyteasr.studio.studio_project_flow import StudioProjectFlowMixin

    both = _combined(tmp_path)
    try:
        first, second = document("PRIOR"), document("CURRENT")
        both.session.project = first.project
        both.session.project_path = both.project_path
        both.resume(first)
        old = both.play()
        both.undo_stack.push(QUndoCommand("synthetic"))
        both.start(first)
        assert both._ass_actor.wait_idle(20)
        delayed = both.ready.pop()
        previous = both._ai_variant_preview_generation
        StudioProjectFlowMixin._close_project_session(both, "project_switch")
        assert both._readiness.active and both.session.project is None
        assert both.undo_stack.count() == 0 and not both._ai_variant_motion_timers
        assert not both.shared.isActive() and not both._ass_actor.diagnostic_state()["cached_chars"]
        assert not both.resume(second)["cache_hit"]
        current = both.play()
        both._ass_ready(*delayed)
        old.timeout.emit()
        both._ai_variant_preview_ready(previous, 0, "retired", True)
        drain()
        assert both.shown == 2 and both._ai_variant_preview_paths == [""]
        assert not isValid(old) and current.isActive() and isValid(both.shared)
        assert len(both.displayed) == 2 and b"CURRENT" in both.displayed[-1]
        assert b"PRIOR" not in both.displayed[-1]
    finally:
        if both._ass_actor is not None:
            both._ass_actor.close()
        both.deleteLater()
        drain()


def test_static_reply_cannot_mark_the_replacement_as_finished(page, monkeypatch):
    writes = []
    monkeypatch.setattr(ai, "bind_text", lambda *_a, **_kw: writes.append("late"))
    page.on_show = page._retire_ai_variant_previews
    page._ai_variant_preview_ready(page._ai_variant_preview_generation, 0, "cached", True)
    assert not page._ai_variant_preview_done and not writes


def test_snapshot_reentry_cannot_cancel_newer_motion(page):
    first = page._ai_variant_snapshot
    new = []

    def reenter(*args):
        page._ai_variant_snapshot = first
        new.append(page.play())
        return first(*args)

    page._ai_variant_snapshot = reenter
    page.play()
    drain()
    assert page._ai_variant_motion_timers[0] is new[0]
    assert page.shown == 1 and new[0].isActive()


def test_superseded_error_cannot_write_tooltip_to_retired_label(page, monkeypatch):
    class InvalidPicture(Picture):
        def isNull(self):
            return True

    late = []
    monkeypatch.setattr(ai, "QPixmap", InvalidPicture)
    monkeypatch.setattr(ai, "bind_text", lambda *_a, **_kw: page._retire_ai_variant_previews())
    page.setToolTip = late.append
    page._ai_variant_preview_ready(1, 0, "stale failure", False)
    assert not late and not page._ai_variant_preview_done


def test_cached_final_frame_is_restored_exactly_once(page):
    page._ai_variant_preview_paths[0] = "still"
    timer = page.play()
    page.clock = 1
    timer.timeout.emit()
    timer.timeout.emit()
    drain()
    assert page.draws == 2 and page.shown == 3
    assert page._ai_variant_preview_done == {0}
    assert not isValid(timer)


def test_two_slots_have_independent_owners(page):
    page._ai_variant_preview_labels.append(page)
    page._ai_variant_preview_paths.append("")
    first = page.play()
    page._play_ai_variant_motion(1, object())
    other = page._ai_variant_motion_timers[1]
    replacement = page.play()
    first.timeout.emit()
    drain()
    assert isValid(replacement) and other.isActive()
    assert page.draws == 3
    page._retire_ai_variant_previews()
    page._retire_ai_variant_previews()
    drain()
    assert not isValid(other) and not isValid(replacement) and page.shared.isActive()


def _arm_revision(page):
    import threading
    page._ai_revision_generation = 17
    page._ai_revision_active = True
    page._ai_revision_cancel = threading.Event()
    page._ai_variant_revisions = {0: ["previous"]}
    page.ai_confidence = object()
    return page._ai_revision_cancel


@pytest.mark.parametrize("outcome", ["success", "failure"])
def test_old_revision_reply_after_actual_project_switch(page, tmp_path, monkeypatch, outcome):
    from dataclasses import dataclass
    from twobyteasr.studio.studio_project_flow import StudioProjectFlowMixin

    @dataclass
    class Suggestion:
        variants: tuple
        recipe: str = "current"
        art_directions: tuple = ()

    both = _combined(tmp_path)
    both.project = None
    cancel = _arm_revision(both)
    writes = []
    monkeypatch.setattr(ai, "bind_text", lambda *_a, **_kw: writes.append("failure"))
    both._ai_ready = lambda _: writes.append("success")
    try:
        StudioProjectFlowMixin._close_project_session(both, "project_switch")
        both.project = object()
        current = Suggestion(("current",))
        both._pending_suggestion = current
        both._ai_history = []
        if outcome == "success":
            both._ai_revision_ready(17, 0, SimpleNamespace(to_style_recipe=lambda: "old"), None, "")
        else:
            both._ai_revision_failed(17, "old failure")
        assert not writes and both._pending_suggestion is current
        assert cancel.is_set() and not both._ai_revision_active
        assert both._ai_revision_cancel is None and not both._ai_variant_revisions
    finally:
        both.deleteLater()
        drain()


def test_old_feedback_dialog_must_not_start_a_revision_on_another_project(page, monkeypatch):
    _arm_revision(page)
    page._ai_revision_active = False
    page._ai_needs_key = lambda *_: False
    monkeypatch.setattr(ai, "GLOBAL_PROVIDER_REGISTRY", SimpleNamespace(settings=lambda: {}))
    started = []
    monkeypatch.setattr(ai, "threading", SimpleNamespace(
        Event=lambda: object(), Thread=lambda **_: SimpleNamespace(start=lambda: started.append(1))))

    def switch(*_):
        page.project = object()
        page._ai_variant_preview_generation += 1
        return "synthetic", True

    monkeypatch.setattr(ai, "_revision_feedback_dialog", switch)
    recipe = SimpleNamespace(visual_graph={})
    page._request_ai_revision(0, SimpleNamespace(to_style_recipe=lambda: recipe),
                              SimpleNamespace(art_directions=()))
    assert not started and not page._ai_revision_active


def test_real_switch_drops_card_objects_and_their_actions(page, tmp_path):
    from twobyteasr.studio.studio_project_flow import StudioProjectFlowMixin

    both = _combined(tmp_path)
    both.project = None
    _arm_revision(both)
    card = QObject(both)
    card.hide = lambda: None
    label = QObject(card)
    items = [SimpleNamespace(widget=lambda: card), SimpleNamespace(widget=lambda: None)]
    both.ai_variant_row = SimpleNamespace(count=lambda: len(items), takeAt=items.pop)
    both.ai_variant_cards = [card]
    both._ai_variant_preview_labels = [label]
    both._ai_variant_preview_paths = ["old"]
    both._ai_variant_preview_done = {0}
    try:
        StudioProjectFlowMixin._close_project_session(both, "project_switch")
        drain()
        assert not isValid(card) and not isValid(label)
        assert not items and not both.ai_variant_cards
        assert not both._ai_variant_preview_labels and not both._ai_variant_preview_paths
        assert not both._ai_variant_preview_done
    finally:
        both.deleteLater()
        drain()


def test_stale_revision_cannot_clear_a_new_cancel_handle(page, monkeypatch):
    _arm_revision(page)
    page._retire_ai_variant_previews()
    import threading
    latest = page._ai_revision_cancel = threading.Event()
    page._ai_revision_active = True
    monkeypatch.setattr(ai, "bind_text", lambda *_a, **_kw: pytest.fail("stale message"))
    page._ai_revision_failed(17, "previous project")
    assert page._ai_revision_active and page._ai_revision_cancel is latest
    assert not latest.is_set()


@pytest.fixture
def cards(page, monkeypatch):
    """Run the real card wiring with signal endpoints and no QWidget construction."""
    from dataclasses import dataclass
    from unittest.mock import Mock

    @dataclass
    class Suggestion:
        variants: tuple
        recipe: object = None
        art_directions: tuple = ()
        quality_scores: tuple = ()
        cue_id: str = "cue"
        provider_succeeded: bool = True
        design_intent: str = "test"
        motion_reason: str = "test"

    def variant(name):
        recipe = SimpleNamespace(name=name, visual_graph={}, name_hint=name)
        return SimpleNamespace(name=name, to_style_recipe=lambda: recipe)

    connections = []

    def control(*_):
        widget = Mock()
        widget.clicked.connect.side_effect = connections.append
        return widget

    for kind in ("QPushButton", "AIDesignVariantCard"):
        monkeypatch.setattr(ai, kind, control)
    for kind in ("QLabel", "QHBoxLayout", "QVBoxLayout"):
        monkeypatch.setattr(ai, kind, lambda *_: Mock())
    monkeypatch.setattr(ai, "route_recipe", lambda *_: None)
    monkeypatch.setattr(ai, "bind_text", lambda target, *_, **__: target)
    for name in ("ai_variant_row", "ai_empty_state", "ai_generate", "ai_confidence",
                 "ai_suggestion_title", "ai_preview"):
        setattr(page, name, Mock())
    page.ai_variant_row.count.return_value = 0
    page._finish_ai_progress_bar = lambda: None
    page._normalize_ai_variants_for_cue = lambda variants, _: variants
    page._ai_variant_tags = lambda *_: ""
    page._ai_history = []
    page._start_ai_variant_previews = lambda *_: None
    page._select_ai_variant = lambda *_: None
    return Suggestion, variant, connections


def test_card_slots_reject_delayed_clicks_and_accept_current_ones(page, cards):
    suggestion, variant, callbacks = cards
    actions = ("_select_ai_variant", "_play_ai_variant_motion", "_apply_ai_variant",
               "_request_ai_revision", "_save_ai_variant", "_restore_ai_variant_revision")
    calls = []
    for name in actions:
        setattr(page, name, lambda *args, key=name: calls.append((key, args)))
    page._ai_ready(suggestion((variant("before"),)))
    old = callbacks[:]
    callbacks.clear()
    page._ai_ready(suggestion((variant("first"), variant("second"))))
    calls.clear()
    assert len(old) == 6 and len(callbacks) == 12
    for callback in old:
        callback()
    assert not calls
    for callback in callbacks[6:]:
        callback(False)
    assert [name for name, _ in calls] == list(actions)
    assert calls[0][1][0].name == "second" and calls[1][1][0] == 1
    assert calls[3][1][0] == 1 and calls[5][1] == (1,)


def test_valid_revision_and_undo_keep_the_correct_card_history(page, cards):
    suggestion, variant, _ = cards
    original, replacement = variant("original"), variant("replacement")
    page._ai_ready(suggestion((original,)))
    generation = page._ai_revision_generation
    page._ai_revision_ready(generation, 0, replacement, None, "")
    assert page._pending_suggestion.variants == (replacement,)
    assert page._ai_variant_revisions == {0: [original]}
    page._restore_ai_variant_revision(0)
    assert page._pending_suggestion.variants == (original,)
    assert not page._ai_variant_revisions[0]
    page._ai_revision_ready(generation, 0, replacement, None, "")
    assert page._pending_suggestion.variants == (original,)
