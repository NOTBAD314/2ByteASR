"""No timer or geometry of a user document is touched until discard is confirmed."""
from concurrent.futures import Future
from types import SimpleNamespace
import threading
import time

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QUndoCommand
from PySide6.QtWidgets import QApplication

from tests.test_studio_manual_save import app, page  # noqa: F401
from twobyteasr.projects import save_refused, version_service
from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard


def until(predicate, seconds=2):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.004)
    assert predicate()


@pytest.fixture
def leaving(page, monkeypatch):
    page.show()
    page._versions_enabled = True
    page._autosave_timer.start(5000)
    events = []
    future = Future()
    def freeze(page, title, *, important, progress):
        assert important is True
        events.append('capture')
        progress('writing')
        return future
    monkeypatch.setattr(version_service, 'snapshot', freeze)
    monkeypatch.setattr(ProjectDirtyGuard, '_discard_autosaves', lambda *args: events.append('discard'))
    def go():
        if ProjectDirtyGuard(page).confirm('close', on_saved=go,
                choice_provider=lambda _: DirtyGuardChoice.DISCARD):
            events.append('leave')
    return SimpleNamespace(page=page, go=go, future=future, events=events)


def test_gui_keeps_servicing_events_and_one_continuation_only(leaving):
    s = leaving
    ticks = []
    timer = QTimer(s.page)
    timer.timeout.connect(lambda: ticks.append(time.monotonic()))
    timer.start(10)
    # An unfinished future must never be waited on, even for a short timeout.
    real = s.future.result
    def ready_only(*a, **kw):
        assert s.future.done() and not a and not kw
        return real()
    s.future.result = ready_only
    s.go()
    s.go()
    until(lambda: len(ticks) >= 6)
    assert s.events == ['capture'] and s.page._autosave_timer.isActive()
    assert s.page._discard_progress.isVisible() and s.page._discard_progress.message.text() == 'writing'
    assert not hasattr(s.page, '_discarded_recovery_stamp')
    s.future.set_result('kept')
    until(lambda: 'leave' in s.events)
    assert s.events == ['capture', 'discard', 'leave']
    assert not s.page._autosave_timer.isActive()
    assert not s.page.undo_stack.isClean()
    assert '_discard_resume' not in vars(s.page)


@pytest.mark.parametrize('change', ['cancel', 'branch', 'project', 'session', 'late_cancel'])
def test_stale_or_cancelled_discard_never_cleans_recovery(leaving, change):
    s = leaving
    s.future.set_running_or_notify_cancel()
    s.go()
    if change == 'cancel':
        s.page._discard_progress.cancel_button.click()
    elif change == 'late_cancel':
        s.future.set_result('kept')
        s.page._discard_progress.reject()
    elif change == 'branch':
        s.page.undo_stack.push(QUndoCommand('new work'))
    elif change == 'project':
        s.page.session.project = None
    else:
        s.page.session.generation += 1
    if not s.future.done():
        s.future.set_result('kept')
    until(lambda: not s.page._discard_progress)
    assert s.events == ['capture'] and s.page._autosave_timer.isActive()
    assert not hasattr(s.page, '_discarded_recovery_stamp')


@pytest.mark.parametrize('choice', ['cancel', 'proceed', 'edit'])
def test_failure_asks_on_gui_and_rechecks_after_the_second_question(leaving, monkeypatch, choice):
    s = leaving
    owner = threading.get_ident()
    def again(page):
        assert threading.get_ident() == owner
        s.events.append('ask')
        if choice == 'edit':
            s.page.undo_stack.push(QUndoCommand('new work'))
        return choice != 'cancel'
    monkeypatch.setattr(save_refused, 'drop_anyway', again)
    s.go()
    s.future.set_exception(OSError('disk full'))
    until(lambda: not s.page._discard_progress)
    assert s.events == ['capture', 'ask'] + (['discard', 'leave'] if choice == 'proceed' else [])


def test_hidden_window_does_not_authorize_an_unprotected_discard(leaving):
    s = leaving
    s.page.hide()
    s.future.set_exception(OSError('offline'))
    s.go()
    assert s.events == ['capture'] and s.page._autosave_timer.isActive()


def test_legacy_reload_caller_can_cancel_without_waiting_for_disk(leaving):
    s = leaving
    QTimer.singleShot(30, lambda: s.page._discard_progress.cancel_button.click())
    assert not ProjectDirtyGuard(s.page).confirm('reload', choice_provider=lambda _: DirtyGuardChoice.DISCARD)
    assert s.future.cancelled() and s.events == ['capture']


def test_full_queue_does_not_sleep_or_lose_a_slot_on_cancellation(monkeypatch):
    class Slots:
        def acquire(self, *, blocking):
            assert not blocking
            return False
    monkeypatch.setattr(version_service, '_slots', Slots())
    assert version_service.enqueue(lambda _: pytest.fail('queue is full')) is None
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(version_service, '_slots', slots)
    monkeypatch.setattr(version_service, '_writer', SimpleNamespace(submit=lambda run: Future()))
    waiting = version_service.enqueue(lambda _: None)
    assert waiting.cancel() and slots.acquire(blocking=False)
    slots.release()

def test_a_second_exit_prompt_may_still_cancel_before_consuming_permission(leaving):
    s = leaving
    guard = ProjectDirtyGuard(s.page)
    def other_gate():
        s.events.append('cancel export close')
    assert not guard.confirm('exit', on_saved=other_gate, choice_provider=lambda _: DirtyGuardChoice.DISCARD)
    s.future.set_result('kept')
    until(lambda: not s.page._discard_progress)
    assert s.events == ['capture', 'cancel export close']
    assert s.page._autosave_timer.isActive() and '_discard_resume' not in vars(s.page)
    assert not guard.confirm('next', choice_provider=lambda _: DirtyGuardChoice.CANCEL)

@pytest.mark.parametrize('changed', [True, False])
def test_inline_text_is_never_silently_lost_after_archiving_committed_rows(leaving, monkeypatch, changed):
    s = leaving
    pending = ['pending']
    field = SimpleNamespace(composing=False, toPlainText=lambda: pending[0])
    s.page._list_inline_editor = SimpleNamespace(cue_id='cue-a', visible_fields=lambda: [field],
        has_pending_changes=lambda: True, cancel=lambda: pytest.fail('unconfirmed draft discarded'))
    monkeypatch.setattr(save_refused, 'drop_uncommitted', lambda page: s.events.append('draft') or False)
    s.go()
    if changed:
        pending[0] = 'further work'
    s.future.set_result('kept')
    until(lambda: not s.page._discard_progress)
    assert s.events == (['capture'] if changed else ['capture', 'draft'])
    assert s.page._autosave_timer.isActive()
