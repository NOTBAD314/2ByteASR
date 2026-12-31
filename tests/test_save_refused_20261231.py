"""「保存」 on the way out of a project may not end in silence (2026-12-31, a user's lost cuts).

The reason used to go to a line inside the workbench while the window was on Home; every further press looked dead
and 「不保存」 was the only way on.
"""
import time

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel

from tests.test_studio_manual_save import app, drain, page  # noqa: F401 - fixtures
from twobyteasr.design.soft_message import SoftMessage
from twobyteasr.projects import save_refused, unified_document
from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
from twobyteasr.projects.studio_project import load_project


@pytest.fixture
def asked(monkeypatch):
    """Every window that would have been shown: its words; ``answer`` is what the user presses."""
    shown = []
    shown_answer = {'accept': True}

    def exec_(box):
        shown.append((box.objectName(), [w.text() for w in box.findChildren(QLabel) if w.text()],
                      box.accept_button.text(), box.reject_button.text() if box.reject_button else ''))
        accept = shown_answer['accept']
        return SoftMessage.DialogCode.Accepted if accept else SoftMessage.DialogCode.Rejected
    monkeypatch.setattr(SoftMessage, 'exec', exec_)
    shown_answer['shown'] = shown
    return shown_answer


def edit(page, text='edited'):
    from PySide6.QtGui import QUndoCommand
    page.project.cues[0].text = text
    page.undo_stack.push(QUndoCommand('edit'))


def leave(page, monkeypatch, choice=DirtyGuardChoice.SAVE):
    left = []
    monkeypatch.setattr(ProjectDirtyGuard, '_prompt', lambda self, _action: choice)

    def go():
        if page.project_controller.dirty_guard.confirm('关闭当前工程', on_saved=go):
            left.append(str(page.session.project_path))
    go()
    for _ in range(6):
        QApplication.processEvents()
        time.sleep(.01)
    drain(page)
    for _ in range(6):
        QApplication.processEvents()
    return left


def refuse(monkeypatch, original):
    def check(path):
        if str(path) == str(original):
            raise PermissionError('不能覆盖旧版工程，请另存 2.0 副本。')
    monkeypatch.setattr(unified_document, 'check_destination', check)


def test_a_project_that_may_not_be_replaced_goes_on_in_a_copy(page, monkeypatch, asked):
    page.show()
    original = page.session.project_path
    before = original.read_bytes() if original.exists() else None
    edit(page)
    refuse(monkeypatch, original)
    left = leave(page, monkeypatch)
    name, words, accept, reject = asked['shown'][0]
    assert name == 'saveRefused' and accept == '另存一份' and reject == '先不存'
    assert any('不是现在的格式' in w for w in words)
    copy = original.with_name(f'{original.stem} - 副本.2byteproj')
    assert left == [str(copy)] and len(asked['shown']) == 1
    assert load_project(copy).cues[0].text == 'edited'
    assert (original.read_bytes() if original.exists() else None) == before


def test_not_now_keeps_the_project_and_its_edits(page, monkeypatch, asked):
    page.show()
    edit(page)
    refuse(monkeypatch, page.session.project_path)
    asked['accept'] = False
    assert leave(page, monkeypatch) == []
    assert len(asked['shown']) == 1 and not page.undo_stack.isClean()
    assert page.project.cues[0].text == 'edited'


def test_a_failed_write_is_said_on_the_way_out(page, monkeypatch, asked, tmp_path):
    import twobyteasr.projects.studio_project as persistence
    page.show()
    edit(page)
    original, target = persistence._atomic_json_blob_write, page.session.project_path
    monkeypatch.setattr(persistence, '_atomic_json_blob_write', lambda path, content: (
        (_ for _ in ()).throw(PermissionError('denied')) if str(path) == str(target) else original(path, content)))
    from twobyteasr.design.studio_theme import studio_message_box
    page.save = lambda: page.project_controller.save(message_box_fn=studio_message_box)
    elsewhere = tmp_path / 'elsewhere.2byteproj'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: (str(elsewhere), ''))
    assert leave(page, monkeypatch) == [str(elsewhere)]
    assert any('文件夹不能写入' in w for w in asked['shown'][0][1])
    assert load_project(elsewhere).cues[0].text == 'edited'


def test_a_save_that_does_not_start_is_said_too(page, monkeypatch, asked):
    page.show()
    edit(page)
    page.save = lambda: None                    # an editor would not give up its text
    assert leave(page, monkeypatch) == []
    assert [s[0] for s in asked['shown']] == ['saveRefused']


def test_a_hidden_window_is_never_asked(page, monkeypatch, asked):
    edit(page)
    refuse(monkeypatch, page.session.project_path)
    assert leave(page, monkeypatch) == [] and not asked['shown']


def test_the_copy_takes_a_free_name(tmp_path):
    path = tmp_path / 'film.2byteproj'
    path.touch()
    first = save_refused.free_copy(path)
    assert first.name == 'film - 副本.2byteproj'
    first.touch()
    assert save_refused.free_copy(path).name == 'film - 副本 2.2byteproj'


def test_dont_save_waits_until_the_history_has_the_work(page, monkeypatch, asked):
    """The recovery points are deleted only after the version history took the content."""
    from concurrent.futures import Future
    from twobyteasr.projects import version_service
    order, taken = [], Future()
    taken.set_result(None)
    page._versions_enabled = True
    monkeypatch.setattr(version_service, 'snapshot', lambda _page, title, *a, **k: order.append(title) or taken)
    monkeypatch.setattr(ProjectDirtyGuard, '_discard_autosaves', lambda self, mirrors=(): order.append('discarded'))
    edit(page)
    assert len(leave(page, monkeypatch, DirtyGuardChoice.DISCARD)) == 1
    assert order == ['按「不保存」时的修改', 'discarded']


@pytest.mark.parametrize('sure', [True, False])
def test_dont_save_asks_again_when_the_history_did_not_take_it(page, monkeypatch, asked, sure):
    from twobyteasr.projects import version_service
    page.show()
    page._versions_enabled = True
    monkeypatch.setattr(version_service, 'snapshot', lambda *a, **k: None)
    asked['accept'] = sure
    edit(page)
    assert bool(leave(page, monkeypatch, DirtyGuardChoice.DISCARD)) is sure
    assert len(asked['shown']) == 1 and asked['shown'][0][2] == '仍然不保存'
    assert not page.undo_stack.isClean()


@pytest.mark.parametrize('daily', [True, False])
def test_a_recovery_point_is_written_for_a_project_that_may_not_be_replaced(page, monkeypatch, daily):
    """Daily mode: the project file is refused, what was done since must still survive a crash."""
    from twobyteasr.diagnostics.save_trace import SaveTrace
    from twobyteasr.projects.persistence_queue import SaveRequest, queue_for
    from twobyteasr.projects.studio_save import capture_manual_save
    from twobyteasr.system import studio_mode
    edit(page)
    target, outcomes = page.session.project_path, []
    monkeypatch.setattr(studio_mode, 'daily', lambda: daily)
    refuse(monkeypatch, target)
    page._autosave_session_id = 'sessiona'
    queue_for(page).submit(SaveRequest('recovery', capture_manual_save(page, page.project, 1), target, SaveTrace(),
                                       session_id='sessiona'), outcomes.append)
    drain(page)
    outcome = outcomes[0]
    if daily:
        assert outcome.error is None and outcome.path.is_file() and str(outcome.path) != str(target)
    else:
        assert isinstance(outcome.error, PermissionError)
