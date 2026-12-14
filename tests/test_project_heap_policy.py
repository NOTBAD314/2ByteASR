"""Loading defers full collections; the deferred one runs once the page is idle."""
import gc

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.playback_gc_budget import (
    PlaybackGcBudget, ProjectHeapPolicy, hold_full_collections, release_full_collections,
)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_load_defers_full_collections_then_collects_when_idle(app):
    before = gc.get_threshold()
    busy = [False]
    policy = ProjectHeapPolicy(busy=lambda: busy[0])
    try:
        policy.load_started()
        assert gc.get_threshold()[2] >= 1_000_000 and gc.get_threshold()[:2] == before[:2]
        policy.load_finished()
        assert gc.get_threshold()[2] >= 1_000_000  # first paint/input still protected
        assert policy.settle_timer.isActive() and policy.settles == 0
        busy[0] = True
        policy.settle()  # pointer down or playing: wait, never collect mid-gesture
        assert policy.settles == 0 and policy.settle_timer.isActive()
        busy[0] = False
        policy.settle()
        assert policy.settles == 1 and gc.get_freeze_count() == 0  # nothing is frozen
    finally:
        policy.close()
    assert gc.get_threshold() == before


def test_failed_or_cancelled_load_restores_policy_without_collecting(app):
    before = gc.get_threshold()
    policy = ProjectHeapPolicy()
    try:
        policy.load_started()
        policy.load_started()  # a second open while loading keeps one hold
        policy.load_finished(settle=False)
        assert gc.get_threshold() == before and not policy.settle_timer.isActive()
    finally:
        policy.close()


@pytest.mark.parametrize('due,available,expected', [(False, 2**31, 0), (True, 2**31, 1), (False, 2**29, 1)])
def test_settle_defers_to_active_collector_only_below_growth_and_pressure(app, monkeypatch, due, available, expected):
    from twobyteasr.playback import playback_gc_budget as budget
    collector = budget.GuiThreadCollector(memory_reader=lambda: 100)
    collector.active = True
    calls = []
    monkeypatch.setattr(budget, '_collector', collector)
    monkeypatch.setattr(budget.gc, 'isenabled', lambda: False)
    monkeypatch.setattr(collector, 'full_due', lambda: due)
    monkeypatch.setattr(budget, 'recent_gui_interaction', lambda seconds: False)
    monkeypatch.setattr(budget, '_collect_observed', lambda **kw: calls.append(kw))
    monkeypatch.setattr('twobyteasr.system.memory_budget.memory_status', lambda: {'available': available})
    thresholds = gc.get_threshold()
    policy = ProjectHeapPolicy()
    try:
        policy.load_started()
        policy.load_finished()
        policy.settle()
        assert len(calls) == expected == policy.settles
        assert gc.get_threshold() == thresholds and not policy.settle_timer.isActive()
    finally:
        policy.close()


def test_first_settle_avoids_a_panel_frame_even_if_growth_ended_the_input_hold(app, monkeypatch):
    from twobyteasr.playback import playback_gc_budget as budget
    monkeypatch.setattr(budget, "input_collection_deferred", lambda: False)
    monkeypatch.setattr(budget, "recent_gui_interaction", lambda seconds: True, raising=False)
    monkeypatch.setattr(budget, "_collect_observed", lambda **kw: None)
    monkeypatch.setattr('twobyteasr.system.memory_budget.memory_status', lambda: {'available': 2**31})
    policy = ProjectHeapPolicy()
    try:
        policy.load_started()
        policy.load_finished()
        policy.settle()
        assert policy.settles == 0
        assert policy.settle_timer.interval() < policy.SETTLE_MS
        policy.settle()
        assert policy.settles == 0
        policy._frame_grace_until = 0  # bounded even if a control keeps moving
        policy.settle()
        assert policy.settles == 1
    finally:
        policy.close()


def test_playback_and_loading_share_one_deferral(app):
    before = gc.get_threshold()
    budget = PlaybackGcBudget(memory_reader=lambda: 1000)
    policy = ProjectHeapPolicy()
    try:
        policy.load_started()
        budget.set_playing(True)
        policy.load_finished(settle=False)
        assert gc.get_threshold()[2] >= 1_000_000  # playback still defers
        budget.set_playing(False)
        assert gc.get_threshold() == before
    finally:
        budget.close()
        policy.close()
    assert hold_full_collections("probe") and release_full_collections("probe")
    assert gc.get_threshold() == before


def test_recent_text_commit_does_not_shift_load_collection_into_undo(app, monkeypatch):
    from twobyteasr.playback import playback_gc_budget as budget
    monkeypatch.setattr(budget, "input_collection_deferred", lambda: False)
    monkeypatch.setattr(budget, "recent_gui_interaction", lambda seconds: False)
    monkeypatch.setattr(budget, "_collect_observed", lambda **kw: None)
    monkeypatch.setattr('twobyteasr.system.memory_budget.memory_status', lambda: {'available': 2**31})
    policy = ProjectHeapPolicy()
    try:
        policy.load_started()
        policy.load_finished()
        policy._frame_grace_until = budget.time.monotonic() - .1
        policy.note_caption_commit()
        policy.settle()
        assert policy.settles == 0 and policy.settle_timer.isActive()
        policy._frame_grace_until -= 1
        policy.note_caption_commit()
        policy.settle()
        assert policy.settles == 1
    finally:
        policy.close()
