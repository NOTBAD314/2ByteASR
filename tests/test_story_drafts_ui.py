"""Offscreen controls plus the separate headed Studio walk in tests/w17_director_headed.py."""
from __future__ import annotations

from copy import deepcopy
import json
from types import SimpleNamespace
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QLabel

from tests.story_director_fixture import episode, plans, recording
from twobyteasr.automation.director_cli import read_project
from twobyteasr.local_mcp.director_harness_tools import Director
from twobyteasr.studio import ai_actions
from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms


def wait(check, dialog, seconds=15):
    until = time.monotonic() + seconds
    while not check():
        QTest.qWait(20)
        time.sleep(.005)
        if time.monotonic() > until:
            pytest.fail(dialog.status.text() + " " + dialog.empty.text())


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def desk(app, tmp_path):
    source = tmp_path / "studio.mp4"
    recording(source, 144)
    path = episode(source, 50)
    page = QWidget()
    page.session = SimpleNamespace(project_path=path, generation=1)
    page.project = read_project(path)
    page.undo_stack = QUndoStack(page)
    page.timeline = SimpleNamespace(playhead_ms=0, locked_speakers=set(), drop_gone_clips=lambda *_: None,
                                    refresh_media_graph=lambda: None, set_playhead=lambda *_: None)
    page._seek = lambda *_: None
    page._populate_speakers = lambda: None
    page.save_state = QLabel(page)
    page._reload_edit_playback = lambda: None
    page._present_whole_timeline = lambda t: setattr(page.timeline, "playhead_ms", t)
    page.show()
    director = Director(page.project, path)
    ideas = plans(director.dossier)
    ideas[1]["beats"][2]["why"] = "<b>只作普通文字展示</b>"
    assert director.apply(ideas)["ok"]
    assert "story_drafts" in ai_actions.BY_ID
    ai_actions._story_drafts(page, ai_actions.PROJECT)
    dialog = page._story_drafts_dialog
    wait(lambda: dialog.job is None and dialog.draft, dialog)
    yield page, dialog, director
    if page._story_drafts_dialog:
        page._story_drafts_dialog.reject()
    page.close()
    QTest.qWait(80)


def test_switch_evidence_locks_and_undo_without_writing_main(desk):
    page, dialog, director = desk
    old = deepcopy(page.project.to_dict())
    assert dialog.tabs.count() == 3
    for tab in (2, 1, 0):
        dialog.tabs.setCurrentIndex(tab)
        wait(lambda: dialog.still is None, dialog)
        assert dialog.picture.pixmap() and not dialog.picture.pixmap().isNull()
        dialog.list.setCurrentItem(dialog.list.topLevelItem(2))
        assert dialog.cuts[2]["why"] in dialog.audit.toPlainText()
        if tab == 1:
            assert "<b>" in dialog.audit.toPlainText()
    dialog.seek(dialog.cuts[5]["timeline_in_ms"] + 20)
    assert dialog.list.currentItem() is dialog.list.topLevelItem(5)
    for i in (1, 5, 8):
        dialog.list.topLevelItem(i).setCheckState(0, Qt.CheckState.Checked)
    assert len(dialog.draft["locks"]) == 3
    assert not dialog.up.isEnabled() and not dialog.down.isEnabled()
    dialog.copy.click()
    ctx = json.loads(QApplication.clipboard().text())
    assert len(ctx["locked"]) == 3 and ctx["plan"]["locked_event_ids"] == dialog.draft["locks"]
    assert all(row["locked"] and row["removal_impact"]["prohibited"] for row in ctx["locked"])
    dialog.tabs.setCurrentIndex(2)
    dialog.tabs.setCurrentIndex(0)
    assert dialog.list.topLevelItem(5).checkState(0) == Qt.CheckState.Checked
    dialog.undo.click()
    wait(lambda: dialog.job is None, dialog)
    assert director.store.latest() is None and dialog.empty.isVisible()
    assert page.undo_stack.count() == 0 and old == page.project.to_dict()


def test_move_in_free_slot_saves_another_batch_and_can_be_undone(desk):
    page, dialog, director = desk
    before = dialog.draft["draft_id"]
    old = dialog.cuts[4]["event_id"]
    dialog.list.setCurrentItem(dialog.list.topLevelItem(4))
    assert dialog.up.isEnabled()
    dialog.up.click()
    wait(lambda: dialog.job is None and dialog.draft and dialog.draft["draft_id"] != before, dialog)
    assert dialog.cuts[3]["event_id"] == old and dialog.tabs.count() == 1
    dialog.undo.click()
    wait(lambda: dialog.job is None and dialog.draft, dialog)
    assert dialog.tabs.count() == 3 and dialog.cuts[4]["event_id"] == old
    assert director.store.latest()["drafts"][0]["draft_id"] == before


def test_adoption_is_native_and_undo_restores(desk):
    page, dialog, _ = desk
    before = timeline_duration_ms(page.project)
    expected = dialog.draft["solution"]["duration_ms"]
    dialog.adopt.click()
    wait(lambda: page.undo_stack.index() == 1, dialog)
    assert timeline_duration_ms(page.project) == expected and not page._story_drafts_dialog
    page.undo_stack.undo()
    assert timeline_duration_ms(page.project) == before


def test_stale_project_during_adoption_cannot_change_the_main_timeline(desk):
    page, dialog, director = desk
    dialog.adopt.click()
    page.project.cues[1].text = "新的人工修改"
    wait(lambda: dialog.job is None, dialog)
    assert page.undo_stack.count() == 0 and page.project.cues[1].text == "新的人工修改"
    assert director.store.latest() is not None
    assert "刷新" in dialog.status.text()


def test_close_cancels_pending_preview(desk):
    page, dialog, director = desk
    original = director.path.read_bytes()
    dialog.preview.click()
    job = dialog.job
    dialog.close()
    assert job.cancelled
    job.thread.join(10)
    assert not job.thread.is_alive() and page.undo_stack.count() == 0
    assert director.path.read_bytes() == original


@pytest.mark.parametrize("group", ["render_settings", "studio_state"])
def test_concurrent_non_transcript_edit_survives_adopt_preparation(desk, group):
    page, dialog, _ = desk
    dialog.adopt.click()
    getattr(page.project, group)["creator_preference"] = "manual"
    wait(lambda: dialog.job is None, dialog)
    assert page.undo_stack.count() == 0 and "刷新" in dialog.status.text()
    assert getattr(page.project, group)["creator_preference"] == "manual"


def test_closing_while_moving_cannot_commit_the_cancelled_batch(desk, monkeypatch):
    from threading import Event
    page, dialog, director = desk
    batch = director.store.latest()
    go, started = Event(), Event()
    original = Director.prepare_batch

    def delayed(self, plans):
        started.set()
        assert go.wait(4)
        return original(self, plans)

    monkeypatch.setattr(Director, "prepare_batch", delayed)
    dialog.list.setCurrentItem(dialog.list.topLevelItem(3))
    dialog.up.click()
    job = dialog.job
    assert started.wait(3)
    dialog.reject()
    go.set()
    job.thread.join(5)
    QTest.qWait(100)
    assert not job.thread.is_alive() and director.store.latest() == batch
    assert page.undo_stack.index() == 0


def test_following_playback_updates_lock_target_without_recursively_seeking(desk):
    page, dialog, director = desk
    dialog._follow(dialog.cuts[7]["timeline_in_ms"] + 1)
    assert dialog.row == 7 and dialog.cuts[7]["event_id"] in dialog.audit.toPlainText()
    QTest.keyClick(dialog.list, Qt.Key_Space)
    assert dialog.draft["locks"] == [dialog.cuts[7]["event_id"]]
    page.session.generation += 1
    dialog.undo.click()
    assert director.store.latest() is not None and not dialog.workspace.isVisible()
