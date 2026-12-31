"""A failed recovery is a dirty document, never an immediate idle write loop."""
from pathlib import Path
import time
from types import SimpleNamespace

import pytest
from PySide6.QtTest import QTest

from tests.test_studio_manual_save import drain
from tests.test_caption_copy_in_the_real_workbench import bench
from twobyteasr.projects import unified_storage
from twobyteasr.projects.autosave_deadline import AutosaveDeadline
from twobyteasr.projects.persistence_queue import PersistenceQueue, queue_for
from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.unified_document import attached


def test_idle_after_failure_respects_cooldown_and_preserves_dirty_age(monkeypatch):
    from twobyteasr.projects import persistence_queue as queue
    now = SimpleNamespace(value=41.)
    monkeypatch.setattr(queue, "time", SimpleNamespace(monotonic=lambda: now.value))
    deadline = AutosaveDeadline()
    starts = []
    page = SimpleNamespace(_autosave_deadline=deadline, _autosave_timer=SimpleNamespace(start=starts.append))
    owner = SimpleNamespace(page=page)
    deadline.mark_dirty(0)
    deadline.mark_started()
    assert deadline.mark_failed(now.value) == 5
    PersistenceQueue._schedule_recovery(owner)
    assert starts == [5000]
    assert deadline.mark_dirty(42) == 4 and deadline.dirty_since == 0
    now.value = 44
    PersistenceQueue._schedule_recovery(owner)
    assert starts == [5000, 2000]
    assert not deadline.due(45.99) and deadline.due(46)
    deadline.mark_started()
    deadline.mark_succeeded()
    assert deadline.dirty_since is None and deadline.mark_dirty(50) == 3


def test_write_error_undo_retry_and_reopen(bench, tmp_path, monkeypatch):
    page = bench
    project = page.project
    path = Path(page.project_path)
    original = path.read_bytes()
    assert attached(project) is not None
    with pytest.raises(RuntimeError):
        save_project(project, tmp_path/'direct.2byteproj')
    assert not (tmp_path/'direct.2byteproj').exists()
    assert page.cue_controller.set_text('a', '人工修正一')
    real = unified_storage.save
    calls, notices, results = [], [], []
    blocked = tmp_path / 'occupied'
    blocked.mkdir()

    def cannot_write(background, request, ticket):
        calls.append(request.kind)
        # A real OS-level refusal, confined to this test's directory.
        with blocked.open('xb') as out:
            out.write(b'unreachable')

    def save():
        page.project_controller.save(message_box_fn=lambda *args: notices.append(str(args[-1])),
                                     on_finished=lambda p, e: results.append((p, e)))
        drain(page)

    monkeypatch.setattr(unified_storage, 'save', cannot_write)
    save()
    assert results and isinstance(results[0][1], OSError)
    assert page._formal_save_error and not page.undo_stack.isClean()
    assert path.read_bytes() == original
    assert not ProjectDirtyGuard(page).confirm('close', choice_provider=lambda action: DirtyGuardChoice.CANCEL)
    assert len(notices) == 1
    page._autosave_deadline.dirty_since = time.monotonic() - 60
    page._autosave_deadline.last_edit_at = time.monotonic() - 60
    page._autosave_timer.stop()
    page._autosave()
    drain(page)
    assert calls == ['formal', 'recovery']
    assert page._autosave_timer.isActive()
    assert page._autosave_timer.interval() >= 4500
    for _ in range(3):
        queue_for(page).idle.emit()
    QTest.qWait(460)
    assert calls == ['formal', 'recovery'] and len(notices) == 1
    assert page._formal_save_error and not page.undo_stack.isClean()
    assert path.read_bytes() == original
    assert page.cue_controller.set_text('b', '人工修正二')
    assert page._autosave_timer.interval() > 1000
    monkeypatch.setattr(unified_storage, 'save', real)
    save()
    assert len(results) == 2 and results[-1][1] is None
    assert page.undo_stack.isClean() and not page._formal_save_error
    assert not page._autosave_timer.isActive()
    assert [c.text for c in load_project(path).cues[:2]] == ['人工修正一', '人工修正二']
    page.undo_stack.undo()
    assert not page.undo_stack.isClean()
    page.undo_stack.redo()
    assert page.undo_stack.isClean()
    assert page.cue_controller.set_text('b', '下一版')
    assert page.flush_autosave()
    assert not page.undo_stack.isClean()
    save()
    assert results[-1][1] is None and load_project(path).cues[1].text == '下一版'
