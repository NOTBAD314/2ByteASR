"""Qt interaction regression; tests/w11_director_headed.py checks desktop pixels."""
from __future__ import annotations

from importlib import reload
from types import SimpleNamespace
import time

import pytest
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_w11_director import episode, movie, replay
from twobyteasr.providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
from twobyteasr.studio import director_panel as panel
from twobyteasr.studio.director_agent_ui import open_dialog
from twobyteasr.studio.director_scan import project_key
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio import ai_actions
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(app, tmp_path, monkeypatch):
    monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", "1")
    owner = QWidget()
    owner.project = episode(movie(tmp_path))
    owner.session = SimpleNamespace(generation=4)
    owner.undo_stack = HistoryStack(owner)
    owner.timeline = SimpleNamespace(locked_speakers=set())
    owner._speaker_structure_changed = owner._changed = owner._sequence_changed = lambda *_: None
    owner.cue_controller = SimpleNamespace(current_cue_id=lambda: "")
    owner.selected_cue_ids = lambda: []
    owner._seek = lambda seconds, **kw: setattr(owner, "at", seconds)
    owner.show()
    yield owner
    if getattr(owner, "_director_dialog", None):
        owner._director_dialog.close()
    assert QThreadPool.globalInstance().waitForDone(25000)
    owner.undo_stack.clear()
    owner.deleteLater()
    app.processEvents()


def wait_for(dialog):
    until = time.monotonic() + 30
    while dialog.token and time.monotonic() < until:
        QTest.qWait(30)
        time.sleep(.01)
    assert not dialog.token, dialog.status.text()


def start(page):
    dialog = open_dialog(page)
    dialog.ocr.setChecked(False)
    dialog.analyze.click()
    wait_for(dialog)
    assert dialog.plan, dialog.status.text()
    assert dialog.table.topLevelItemCount() and not dialog.apply.isEnabled()
    return dialog


def test_menu_opt_in_and_disabled_entry(app, page, monkeypatch):
    for value in ("true", "0", "1"):
        monkeypatch.setenv("TWOBYTEASR_ASR_NEXTGEN", value)
        reload(ai_actions)
        if value != "1":
            assert "director" not in ai_actions.BY_ID
            assert open_dialog(page) is None
        else:
            action = ai_actions.BY_ID["director"]
            assert action in ai_actions.search("声纹")
            assert action in dict(ai_actions.grouped())[ai_actions.PICTURE]
            assert not ai_actions.run_action(page, action, ai_actions.SELECTED)
            assert ai_actions.run_action(page, action, ai_actions.PROJECT)
            assert page._director_dialog.isVisible()
            assert open_dialog(page) is page._director_dialog
            assert page._director_dialog.tabs.count() == 3
            page._director_dialog.close()
            assert page._director_dialog is None


def test_full_window_preview_confirm_ai_subset_undo_and_redo(page, monkeypatch):
    original = project_key(page.project)
    dialog = start(page)
    assert dialog.scan.sound
    assert dialog.plan.origin == "local"
    assert project_key(page.project) == original
    calls = []
    provider = replay(dialog.scan.dossier, calls)
    monkeypatch.setattr(panel, "configured_provider", lambda _: provider)
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY, "selection", lambda *a, **kw: SimpleNamespace(
        model="replay", credential_ready=True))
    monkeypatch.setattr(dialog, "_confirmed", lambda *_: False)
    dialog.ai.click()
    assert not calls
    monkeypatch.setattr(dialog, "_confirmed", lambda *_: True)
    dialog.ai.click()
    wait_for(dialog)
    assert len(calls) == 1 and dialog.plan.origin == "ai", dialog.status.text()
    assert dialog.table.topLevelItemCount() == 4
    for i in (0, 1, 2, 3):
        row = dialog.table.topLevelItem(i)
        assert row.checkState(0) == Qt.Unchecked
        dialog.table.setCurrentItem(row)
        row.setCheckState(0, Qt.Checked)
    dialog.locate.click()
    assert page.at > 0
    assert dialog.apply.isEnabled()
    dialog.apply.click()
    assert dialog.undo.isEnabled() and page.undo_stack.count() == 1, dialog.status.text()
    assert len(sequence_of(page.project).clip_candidates) == 1
    assert len(sequence_of(page.project).markers) > 2
    after = project_key(page.project)
    assert original != after
    dialog.undo.click()
    assert project_key(page.project) == original
    page.undo_stack.redo()
    assert project_key(page.project) == after


def test_late_reply_and_cancel_leave_draft_untouched(page, monkeypatch):
    dialog = open_dialog(page)
    dialog.ocr.setChecked(False)
    dialog.analyze.click()
    page.project.cues[0].text = "用户改过"
    wait_for(dialog)
    assert dialog.plan is None and "变化" in dialog.status.text()
    assert page.project.cues[0].text == "用户改过"
    dialog.analyze.click()
    dialog.cancel.click()
    wait_for(dialog)
    assert not dialog.token and dialog.plan is None and not page.undo_stack.count()
    assert "停止" in dialog.status.text()


def test_undo_never_consumes_an_unrelated_user_edit(page):
    from twobyteasr.timeline.timeline_markers import marker_command
    from twobyteasr.timeline.studio_edit_sequence import TimelineMarker

    dialog = start(page)
    row = dialog.table.topLevelItem(0)
    row.setCheckState(0, Qt.Checked)
    dialog.apply.click()
    assert dialog.undo.isEnabled(), dialog.status.text()
    page.undo_stack.push(marker_command(page.project, TimelineMarker("user", 6800, "keep")))
    dialog._undo()
    assert page.undo_stack.index() == 2 and not dialog.undo.isEnabled()
    assert any(m.label == "keep" for m in sequence_of(page.project).markers)

@pytest.mark.parametrize("kind", ["draft", "translation", "composing", "inline", "timeline", "ime", "generation"])
def test_uncommitted_edits_block_all_delayed_writes_and_undo(page, kind):
    dialog = start(page)
    dialog.table.topLevelItem(0).setCheckState(0, Qt.Checked)
    if kind == "draft":
        page._caption_draft = object()
    elif kind in ("translation", "composing"):
        page.translation_text = SimpleNamespace(dirty=kind == "translation", composing=kind == "composing")
    elif kind == "inline":
        page._list_inline_editor = SimpleNamespace(is_open=True)
    elif kind == "timeline":
        page.timeline._inline_editor = SimpleNamespace(isVisible=lambda: True)
    elif kind == "ime":
        page._studio_ime_composing = True
    else:
        page.session.generation += 1
    dialog._apply()
    assert not page.undo_stack.count()
    assert not dialog.picture._current()


def test_moving_lock_after_commit_cannot_undo_over_it(page):
    dialog = start(page)
    dialog.table.topLevelItem(0).setCheckState(0, Qt.Checked)
    dialog.apply.click()
    assert dialog.undo.isEnabled()
    page.project.video_tracks[0].locked = True
    dialog._undo()
    assert page.project.video_tracks[0].locked and page.undo_stack.index() == 1
