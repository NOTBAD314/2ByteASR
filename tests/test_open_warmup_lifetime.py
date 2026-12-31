"""QtCore only: exercise the real delayed handoff, without a desktop or media player."""
from time import perf_counter
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, QTimer
from shiboken6 import isValid

from tests.test_studio_loading_edge_cases import Loading
from twobyteasr.media.media_availability import apply_availability
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, SubtitleProject, load_project, save_project,
)
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.studio_readiness import StudioReadiness
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture(scope="module", autouse=True)
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def make_gate():
    page, loading = QObject(), Loading()
    page.window = lambda: NS(_studio_loading_session=loading)
    page.timeline = QObject(page)
    page.timeline.setUpdatesEnabled = lambda _: None
    page._event_filter_installed = True
    page.video = NS(set_paused=lambda _: None)
    page.undo_stack = HistoryStack(page)
    page.undo_stack.memory_observer = None
    loading.attach_surface = lambda _: None
    loading.view = NS(**dict.fromkeys("card icon project_name bar steps_view label retry copy_error back".split()))
    gate = StudioReadiness(page)
    log = []

    def record(action):
        log.append((action, page.project.project_id, gate.generation))

    page._studio_trace = lambda event, **kw: record(event)
    page._reclaim_window_focus = lambda: record("focus")
    page.video.resume_requested_playback = lambda: record("play")
    gate.finished.connect(lambda: record("finished"))
    return gate, log


def open_at_handoff(gate, project, epoch, callback):
    page = gate.page
    page.project = project
    gate.generation = gate.loading_generation = gate.loading.generation = epoch
    gate.path = gate.loading.path = project.project_id
    gate.loading.state, gate.loading.active = "preparing", True
    gate.active, gate.ready = True, False
    gate.completed = set(gate.TASKS)
    gate.painted = True
    gate.started = perf_counter()
    gate.profile = {}
    gate.requested_file_identity = gate.expected_result_ref = None
    gate.on_ready = callback
    gate._finish_hydrated(set())


def document(name):
    return SubtitleProject(StudioMedia(""), project_id=name)


def let_timers_run():
    loop = QEventLoop()
    QTimer.singleShot(2000, loop.quit)
    loop.exec()


def retire(page):
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(page)


def test_reentrant_B_does_not_inherit_A_warmup():
    gate, log = make_gate()
    fired = []
    gate._warm_text_analysis = lambda epoch: fired.append(epoch)

    def switch():
        gate.cancel(navigate=False)
        open_at_handoff(gate, document("B"), 3, lambda: None)

    open_at_handoff(gate, document("A"), 1, switch)
    let_timers_run()
    assert sorted(fired) == [1, 3]  # the stale callback must still carry A's identity
    assert [(action, key) for action, key, _ in log if action in ("finished", "play", "focus")] == [
        ("finished", "B"), ("play", "B"), ("focus", "B")]
    retire(gate.page)


def test_retired_page_drops_its_real_timer_but_live_page_keeps_its_own():
    a, _ = make_gate()
    b, _ = make_gate()
    fired = []
    a._warm_text_analysis = lambda epoch: fired.append(("A", epoch))
    b._warm_text_analysis = lambda epoch: fired.append(("B", epoch))
    open_at_handoff(a, document("A"), 1, lambda: None)
    open_at_handoff(b, document("B"), 4, lambda: None)
    retire(a.page)
    assert not isValid(a) and isValid(b)
    let_timers_run()
    assert fired == [("B", 4)]
    retire(b.page)


def test_late_A_after_cancel_cannot_change_B_delivery_or_offline_save(tmp_path):
    gate, log = make_gate()
    late = []

    def pending(epoch, callback):
        gate.loading.state = "finishing"
        late.append(callback)

    gate.loading.complete = pending
    a = document("A")
    open_at_handoff(gate, a, 1, lambda: log.append(("callback", "A", 1)))
    gate.cancel(navigate=False)
    path = str(tmp_path / "missing.mp4")
    b = SubtitleProject(StudioMedia(path, duration_ms=2000), project_id="B",
                        cues=[StudioCue("locked", 0, 800, "keep"), StudioCue("free", 900, 1700, "before")])
    b.validate()
    b.studio_state["locked_cue_ids"] = ["locked"]
    apply_availability(b, {path: dict(status="missing", reason="offline")})
    assert b.media_pool[0].offline
    open_at_handoff(gate, b, 3, lambda: log.append(("callback", gate.page.project.project_id, gate.generation)))
    finish_a, finish_b = late
    assert gate.loading.deliver(3)
    finish_b()
    gate._loaded(1, a, "")
    finish_a()
    assert gate.page.project is b
    # cancel() advances the generation before it traces the cancellation.
    assert log == [("STUDIO_OPEN_CANCELLED", "A", 2), ("STUDIO_READY_GATE", "B", 3),
                   ("callback", "B", 3), ("finished", "B", 3), ("play", "B", 3), ("focus", "B", 3)]
    stack = gate.page.undo_stack
    stack.push(SetCueFieldsCommand(b, "locked", {"text": "wrong"}, "locked"))
    assert stack.count() == 0 and b.cues[0].text == "keep"
    stack.push(SetCueFieldsCommand(b, "free", {"text": "after"}, "edit"))
    assert stack.count() == 1 and b.cues[1].text == "after"
    saved = load_project(save_project(b, tmp_path / "B.2byteproj"))
    assert saved.project_id == "B"
    assert [c.text for c in saved.cues] == ["keep", "after"]
    assert saved.studio_state["locked_cue_ids"] == ["locked"]
    assert saved.media.path == path and not (tmp_path / "missing.mp4").exists()
    retire(gate.page)
