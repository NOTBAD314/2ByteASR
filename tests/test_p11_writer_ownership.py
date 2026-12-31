"""A delayed formal result never authorizes another document or hides a conflict."""
from contextlib import contextmanager
import os
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from tests.test_studio_manual_save import drain
from tests.test_unified_background import studio
from twobyteasr.i18n import tr
from twobyteasr.projects import persistence_queue, studio_save
from twobyteasr.projects.autosave_deadline import AutosaveDeadline
from twobyteasr.projects.project_disk import SaveConflictError
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.projects.unified_document import attached
from twobyteasr.storage.durable import CannotSave
from twobyteasr.studio.studio_ui import SubtitleStudioPage


def test_interprocess_lock_timeout_names_occupation(tmp_path):
    error = CannotSave(tmp_path / 'a.2byteproj', 'busy', 'busy')
    text = studio_save._why_not_saved(error)
    assert '占用' in text and ('未保存' in text or '没有保存' in text)
    assert 'Ctrl+S' in text
    assert studio_save._why_not_saved(OSError('other')) != text


@pytest.mark.parametrize('stale', [False, True])
def test_checkpoint_message_retains_only_current_session_conflict(stale):
    app = QApplication.instance() or QApplication([])
    project = object()
    page = SimpleNamespace(project=project, session=SimpleNamespace(generation=5),
                           _autosave_deadline=AutosaveDeadline(), _autosave_generation=7,
                           _formal_save_error=(id(project), 5, 'error'), save_state=QLabel(),
                           _save_conflict=(id(project), 4 if stale else 5))
    SubtitleStudioPage._autosave_ready(page, 7)
    if stale:
        assert page.save_state.text() == tr('恢复点已保存，正式保存仍需按 Ctrl+S 重试')
        assert page.save_state.toolTip() == 'error'
    else:
        assert page.save_state.text() == tr('保存冲突 Ctrl+S')
        assert tr('磁盘文件已更改，按 Ctrl+S 另存副本或重新加载') in page.save_state.toolTip()
    page.save_state.deleteLater()
    app.processEvents()


def test_writer_keeps_exclusive_ownership_for_both_direct_destinations(studio, tmp_path):
    page, project, core = studio
    official = page.session.project_path
    alternate = tmp_path / 'direct-copy.2byteproj'
    before = official.read_bytes()
    head, snapshot = core.head, core.client.request('studio_snapshot')
    for destination in (official, alternate):
        with pytest.raises(RuntimeError, match='已绑定工程必须通过工作台提交并保存'):
            save_project(project, destination)
        assert not alternate.exists() and official.read_bytes() == before
        assert attached(project) is core and core.head == head
        assert core.client.request('studio_snapshot') == snapshot
        assert not page.undo_stack.isClean()


def test_replacement_after_unlock_before_callback_cannot_clean_editor(studio, tmp_path, monkeypatch):
    page, project, core = studio
    path = page.session.project_path
    page.save()
    drain(page)
    first = path.read_bytes()
    assert first.startswith(b'2BYTES01') and page.undo_stack.isClean()
    incoming = tmp_path / 'other.2byteproj'
    incoming.write_bytes(first)
    page.undo_stack.undo()
    second_head = core.head
    assert not page.undo_stack.isClean()
    original = persistence_queue.writing
    landed = []

    @contextmanager
    def switch_on_unlock(*args, **kwargs):
        with original(*args, **kwargs) as ticket:
            yield ticket
        assert path.read_bytes() != first
        os.replace(incoming, path)
        landed.append(ticket.incoming)

    monkeypatch.setattr(persistence_queue, 'writing', switch_on_unlock)
    done = []
    page.project_controller.save(on_finished=lambda name, error: done.append((name, error)))
    drain(page)
    assert len(landed) == len(done) == 1 and landed[0]
    assert path.read_bytes() == first and load_project(path).cues[0].start_ms == 58000
    assert isinstance(done[0][1], SaveConflictError)
    assert not page.undo_stack.isClean() and page._save_conflict == (id(project), page.session.generation)
    assert attached(project) is core and core.head == second_head
    assert core.client.request('studio_snapshot')['cues'][0]['start_ms'] == 60000
