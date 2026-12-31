from types import SimpleNamespace as NS

import pytest
from PySide6.QtWidgets import QApplication, QTableView
from tests.test_ui_selection_p6 import desk
from twobyteasr.studio.studio_cue_controller import StudioCueController
from twobyteasr.timeline.selection_scope import SelectionScope

APP = QApplication.instance() or QApplication([])


@pytest.mark.parametrize("ranged", [False, True])
def test_only_ranges_query_chronological_rank(ranged):
    class Counter(dict):
        calls = 0
        def get(self, key):
            self.calls += 1
            return 0
    lookup = Counter()
    scope = SelectionScope.row_range(0, 1, active_id='a') if ranged else SelectionScope.explicit(['a','b'], 'a')
    timeline = NS(selected_audio_clip_ids=set(), selected_segment_ids=set(), selection_count_changed=NS(emit=lambda *_:None),
                  selection_scope=scope, selected_id='a', _timeline_row_by_id=lookup)
    page = NS(timeline=timeline, selection_model=NS(scope=scope))
    controller = object.__new__(StudioCueController)
    controller.page = page
    controller.session = NS(selected_cue_id='a', project=object(), choose=lambda *_:None)
    controller._timeline_commit = 'a'
    controller._select_cue_ui('a',timeline_published=True)
    assert lookup.calls == (2 if ranged else 0)
    assert page.selection_model.scope is scope


@pytest.mark.parametrize("mode", ["paused", "playing", "hidden", "off", "invalidated", "switch"])
def test_only_the_live_paused_row_settles_visible_controls(desk, monkeypatch, mode):
    page, session, ctrl = desk
    page.video = NS(_paused=mode != "playing", playback_intended=mode == "playing")
    monkeypatch.setenv("TWOBYTE_LIST_SETTLE", "0" if mode == "off" else "1")

    def settle():
        page.events.append(("refresh", "a"))
        if mode == "switch":
            session.generation += 1

    panel = NS(pending=True, shown=lambda: mode != "hidden", settle=settle,
               timer=NS(stop=lambda: page.events.append(("timer", 0))))
    page._style_selection_refresh = panel
    page._motion_selection_refresh = panel
    ctrl.table_activated(page.cue_model.index(0, 3))
    if mode == "invalidated":
        page.cue_model.set_query("bravo")
    ctrl.flush_table_activation(settle_panels=True)
    count = 2 if mode == "paused" else 1 if mode == "switch" else 0
    expected = [] if mode == "invalidated" else [("bind", "a"), ("seek", .1)]
    assert page.events == expected + [("timer", 0), ("refresh", "a")] * count


@pytest.mark.parametrize("mode", ["ordinary", "shifted", "pending", "decode"])
def test_panel_schedule_respects_priority_and_pending_frames(desk, monkeypatch, mode):
    from PySide6.QtTest import QTest

    page, session, ctrl = desk
    page.cue_table = QTableView(page)
    page.cue_table.setModel(page.cue_model)
    page.video = NS(_paused=True, playback_intended=False)
    phase = {"pending": "seek", "decode": "decode"}.get(mode)
    page._caption_seek_preparation = NS(pending={"phase": phase} if phase else None)
    monkeypatch.setenv("TWOBYTE_SELECTION_FIRST", "1")
    monkeypatch.setenv("TWOBYTE_SELECTION_SHIFT", "1")
    monkeypatch.setenv("TWOBYTE_LIST_SETTLE", "1")
    monkeypatch.setattr(type(ctrl), "_first_in_shifted_view", lambda *_: mode == "shifted")
    page.show()
    APP.processEvents()
    page._style_selection_refresh = NS(
        pending=True, shown=lambda: True, timer=NS(stop=lambda: None),
        settle=lambda: page.events.append(("settle", "a")),
    )
    ctrl.table_activated(page.cue_model.index(0, 3))
    assert not page.events
    QTest.qWait(70)
    assert page.events == [("bind", "a"), ("seek", .1)] + ([("settle", "a")] if mode == "ordinary" else [])
