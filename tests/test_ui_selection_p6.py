"""P6 selection intents are scoped to a real row and may not outlive its binding."""
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, StudioSpeaker
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.projects.studio_session import StudioSession
from twobyteasr.studio.studio_cue_controller import StudioCueController
from twobyteasr.studio.studio_cue_table import CueTableModel


def document(offset=0):
    project = SubtitleProject(StudioMedia("synthetic.mp4", duration_ms=10_000),
        speakers=[StudioSpeaker("s", "A")],
        cues=[StudioCue("a", 100+offset, 300+offset, "alpha", "s"),
              StudioCue("b", 700+offset, 950+offset, "bravo", "s")])
    project.validate()
    return project


@pytest.fixture
def desk(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("TWOBYTE_TABLE_ACTIVATION", "1")
    project = document()
    state = state_for(project)
    session = StudioSession(project=project, runtime=state, _cue_lookup=state.cue_by_id)
    session.choose("a")
    page = QWidget()
    page.cue_model = CueTableModel(project)
    page._close_requested = False
    page.events = []
    page._seek = lambda seconds: page.events.append(("seek", seconds))

    class Controller(StudioCueController):
        def select_cue(self, cue_id, **_):
            self._table_refresh_serial += 1
            session.choose(cue_id)
            page.events.append(("bind", cue_id))
            if getattr(page, "reenter", None):
                page.reenter()

    ctrl = Controller(page, session)
    yield page, session, ctrl
    page.close()
    page.deleteLater()
    app.processEvents()


def test_activation_does_not_seek_after_result_reset_even_with_same_id(desk):
    page, session, ctrl = desk
    ctrl.table_activated(page.cue_model.index(0, 3))
    page.cue_model.set_query("bravo")
    page.cue_model.set_query("")
    ctrl.flush_table_activation()
    assert page.events == []


def test_activation_rechecks_owner_after_reentrant_binding(desk):
    page, session, ctrl = desk
    def replace():
        session.project = document(5000)
        session.runtime = state_for(session.project)
        session.generation += 1
        page.cue_model.set_project(session.project)
    page.reenter = replace
    ctrl.table_activated(page.cue_model.index(0, 3))
    ctrl.flush_table_activation()
    assert page.events == [("bind", "a")]


def test_activation_rejects_foreign_index_at_identical_row(desk):
    page, session, ctrl = desk
    other = CueTableModel(document(1100))
    ctrl.table_activated(other.index(0, 3))
    ctrl.flush_table_activation()
    assert not page.events


def test_latest_activation_runs_in_next_turn_without_a_fixed_frame_wait(desk):
    page, session, ctrl = desk
    ctrl.table_activated(page.cue_model.index(0, 3))
    session.choose("b")
    ctrl.table_activated(page.cue_model.index(1, 3))
    assert not page.events
    QCoreApplication.processEvents()
    assert page.events == [("bind", "b"), ("seek", .7)]
    ctrl.flush_table_activation()
    assert len(page.events) == 2


@pytest.mark.parametrize("switch", ["0", "1"])
def test_flush_for_typing_hits_the_final_target_exactly_once(desk, monkeypatch, switch):
    page, session, ctrl = desk
    monkeypatch.setenv("TWOBYTE_TABLE_ACTIVATION", switch)
    ctrl.table_activated(page.cue_model.index(0, 3))
    ctrl.flush_table_activation()
    QCoreApplication.processEvents()
    assert page.events == [("bind", "a"), ("seek", .1)]


def test_deletion_or_close_invalidates_queued_row(desk):
    page, session, ctrl = desk
    ctrl.table_activated(page.cue_model.index(0, 3))
    session.close("test")
    ctrl.flush_table_activation()
    assert not page.events


def test_visible_click_yields_to_the_highlight_before_seeking(desk):
    from PySide6.QtCore import QEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QTableView
    page, session, ctrl = desk

    class Table(QTableView):
        def paintEvent(self, event):
            super().paintEvent(event)
            if self.selectionModel().isRowSelected(0, self.rootIndex()):
                page.events.append(("paint", "a"))

    table = page.cue_table = Table(page)
    table.setModel(page.cue_model)
    table.resize(640, 220)
    page.resize(660, 240)
    page.show()
    QCoreApplication.processEvents()
    page.events.clear()
    table.selectRow(0)
    ctrl.table_activated(page.cue_model.index(0, 3))
    # A queued callback can run before QWidget receives its UpdateRequest.
    QCoreApplication.sendPostedEvents(None, QEvent.Type.MetaCall)
    assert page.events == []
    QTest.qWait(50)
    assert page.events[0] == ("paint", "a")
    assert [e for e in page.events if e[0] != "paint"] == [("bind", "a"), ("seek", .1)]


def test_click_timer_does_not_survive_a_later_filter_reset(desk):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QTableView
    page, session, ctrl = desk
    page.cue_table = QTableView(page)
    page.cue_table.setModel(page.cue_model)
    page.show()
    QCoreApplication.processEvents()
    ctrl.table_activated(page.cue_model.index(0, 3))
    page.cue_model.set_query("bravo")
    QTest.qWait(40)
    assert page.events == [] and ctrl._pending_table_activation is None


@pytest.mark.parametrize("state", ["inflight", "settled", "playing", "fallback", "superseded"])
def test_pending_frame_does_not_hide_the_next_table_click(desk, monkeypatch, state):
    from types import SimpleNamespace
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QTableView
    page, session, ctrl = desk
    monkeypatch.setenv("TWOBYTE_SELECTION_FIRST", "0" if state == "fallback" else "1")
    prior = {"phase": "seek", "target": 700} if state != "settled" else None
    page._caption_seek_preparation = SimpleNamespace(pending=prior)
    page.video = SimpleNamespace(_paused=state != "playing", playback_intended=state == "playing")

    class Table(QTableView):
        def paintEvent(self, event):
            super().paintEvent(event)
            if self.selectionModel().isRowSelected(0, self.rootIndex()):
                page.events.append(("paint", "a"))

    view = page.cue_table = Table(page)
    view.setModel(page.cue_model)
    view.resize(640, 220)
    page.resize(660, 240)
    page.show()
    QCoreApplication.processEvents()
    page.events.clear()
    view.selectRow(0)
    QTimer.singleShot(0, page, lambda: page.events.append(("previous", "frame")))
    ctrl.table_activated(page.cue_model.index(0, 3))
    assert not page.events   # the mouse callback must remain short
    if state == "superseded":
        page.cue_model.set_query("bravo")
    QTest.qWait(60)
    assert page._caption_seek_preparation.pending is prior
    assert page.events.count(("previous", "frame")) == 1
    if state == "superseded":
        assert not any(k in ("bind", "seek") for k, _ in page.events)
        return
    assert [e for e in page.events if e[0] in ("bind", "seek")] == [("bind", "a"), ("seek", .1)]
    if state == "inflight":
        assert page.events.index(("paint", "a")) < page.events.index(("seek", .1))
        assert page.events.index(("seek", .1)) < page.events.index(("previous", "frame"))
    else:
        assert page.events.index(("previous", "frame")) < page.events.index(("seek", .1))


@pytest.mark.parametrize("state", ["shift", "ordinary", "closed", "other_view", "off", "playing", "preparing"])
def test_first_click_on_a_shifted_view_can_start_its_real_seek_in_the_first_turn(desk, monkeypatch, state):
    from types import SimpleNamespace as NS
    from weakref import ref
    from PySide6.QtCore import QRect
    from twobyteasr.projects import document_read
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.studio import studio_cue_controller
    from twobyteasr.studio.published_caption_edit import TableRows
    from twobyteasr.timeline.caption_interval_tree import CaptionTree

    page, session, ctrl = desk
    monkeypatch.setenv("TWOBYTE_SELECTION_SHIFT", "0" if state == "off" else "1")
    monkeypatch.setenv("TWOBYTE_SELECTION_FIRST", "1")
    page.video = NS(_paused=state != "playing", playback_intended=state == "playing")
    page._caption_seek_preparation = NS(pending={"phase": "decode"} if state == "preparing" else None)
    page.cue_table = NS(isVisible=lambda: True, viewport=lambda: page, visualRect=lambda _: QRect(0, 0, 20, 30))
    actual = []

    def scheduled(*args, pending_frame):
        actual.append(pending_frame)

    monkeypatch.setattr(studio_cue_controller, "_AfterSelectionPaint", scheduled)

    class Root:
        pass

    def shifted(delta):
        item = Root()
        item.tree = CaptionTree.capture(RenderCueDTO.capture(row) for row in session.project.cues)
        item.native_translate = delta
        object.__setattr__(item.tree, "_transport_owner", ref(item))
        return item

    shown = shifted(None if state == "ordinary" else (2000, -2000))
    active = None if state == "closed" else shifted((2000, -2000)) if state == "other_view" else shown
    monkeypatch.setattr(document_read, "root_of", lambda project: active)
    page.cue_model._view_cues = TableRows(shown.tree)
    for _ in range(2):
        ctrl.table_activated(page.cue_model.index(0, 3))
    assert actual == [state == "shift", False]
    assert not page.events
    if state == "shift":
        active = shifted((0, 2000))
        page.cue_model._view_cues = TableRows(active.tree)
        ctrl.table_activated(page.cue_model.index(0, 3))
        assert actual == [True, False, True]
