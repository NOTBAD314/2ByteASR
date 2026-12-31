"""2026-12-25 (FI-1 of the QA list): a project whose history and content disagree is offered, not lost and not taken over silently."""
import json
import os
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from tests.studio_layers import opened
from tests.test_everyday_actions import film, pump, typed
from tests.writer_desk import needs_writer
from twobyteasr.projects.unified_document import attached
from twobyteasr.projects.studio_project import load_project, project_backup_path, save_project, save_project_revision
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.studio.history_drawer_ui import KEY


def texts(project):
    from twobyteasr.projects.document_read import read_cues
    return [cue.text for cue in read_cues(project)]


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """A project of the older format with two steps in its history: ``first``, then ``second``."""
    needs_writer()
    path = film(tmp_path)
    with opened(path, monkeypatch) as page:
        core = attached(page.project)
        assert page.undo_stack.submit_native(core, dict(op='ripple', start=9000, end=10000), 'Q')
        typed(page, 'first')
        typed(page, 'another', 'two')
        typed(page, 'second')
        # What the versions before the sealed file wrote: readable text, with the starting point of the history in it.
        plain, _ = save_project_revision(capture_manual_save(page, page.project, 1), path.with_name('plain.2byteproj'), compact=True)
    data = json.loads(plain.read_text('utf-8'))
    assert len(data['studio_state'][KEY]['nodes']) >= 2 and data['studio_state'][KEY]['rust_anchor_v1'] and data['cues'][0]['text'] == 'second'
    return plain, data


def spoil(data, how):
    journal = data['studio_state'][KEY]
    if how == 'content':
        data['cues'][0]['start_ms'] += 8
    elif how == 'missing step':
        parent = journal['nodes'][journal['head']]['parent']
        journal['nodes'].pop(parent)
    elif how == 'unknown parent':
        journal['nodes'][journal['head']]['parent'] = 'f' * 32
    else:
        journal['nodes'][journal['head']]['delta'] = [[['cues', 'c1', 'text'], ['x'], [12345]], 'not a step']
    return data


def answer(monkeypatch, name, seen):
    def use(box):
        seen.append((box.objectName(), box.text() + box.informativeText(), sorted(b.objectName() for b in box.buttons() if b.objectName())))
        button = next((b for b in box.buttons() if b.objectName() == name), None) or box.button(QMessageBox.StandardButton.Cancel)
        monkeypatch.setattr(box, 'clickedButton', lambda: button, raising=False)
    monkeypatch.setattr(QMessageBox, 'exec', use)


@pytest.mark.parametrize('how', ['content', 'missing step', 'unknown parent', 'nonsense'])
def test_the_content_opens_with_an_empty_history(saved, monkeypatch, how):
    path, data = saved
    path.write_text(json.dumps(spoil(data, how), ensure_ascii=False), 'utf-8')
    broken, seen = path.read_bytes(), []
    answer(monkeypatch, 'unmatchedHistoryContent', seen)
    with opened(path, monkeypatch) as page:
        assert [name for name, _text, _buttons in seen] == ['unmatchedHistory'] and '说不准是哪一边坏了' in seen[0][1]
        assert texts(page.project)[0] == 'second' and path.read_bytes() == broken
        typed(page, 'third')
        done = []
        page.project_controller.save(on_finished=lambda _path, error: done.append(error))
        assert pump(40, lambda: done) and done == [None]
        page.undo_stack.undo()
        assert texts(page.project)[0] == 'second'
        assert not attached(page.project).client.lost
    assert texts(load_project(path))[0] == 'third'


def test_the_save_before_it_can_be_taken_instead(saved, monkeypatch):
    path, data = saved
    project = load_project(path)
    project.studio_state.pop(KEY)
    project.cues[0].text = 'the save before'
    before = save_project(project, path.with_name('before.2byteproj'))
    project_backup_path(path).write_bytes(before.read_bytes())
    path.write_text(json.dumps(spoil(data, 'content'), ensure_ascii=False), 'utf-8')
    broken, seen = path.read_bytes(), []
    answer(monkeypatch, 'unmatchedHistoryOther', seen)
    with opened(path, monkeypatch) as page:
        assert '上一次保存' in seen[0][1] and texts(page.project)[0] == 'the save before'
    assert any(p.read_bytes() == broken for p in path.parent.iterdir() if p.is_file() and p != path)


def test_leaving_it_closed_changes_nothing(saved, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    path, data = saved
    path.write_text(json.dumps(spoil(data, 'content'), ensure_ascii=False), 'utf-8')
    broken, seen = path.read_bytes(), []
    answer(monkeypatch, None, seen)
    QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        page.open_project(path)
        assert pump(20, lambda: seen)
        pump(.5)
        assert page.project is None and page._project_view_state == 'hub' and path.read_bytes() == broken
    finally:
        page.close_page()
        page.close()


@pytest.mark.parametrize('how', ['content', 'cut short'])
def test_a_damaged_recovery_point_does_not_hide_the_saved_project(saved, monkeypatch, how):
    from twobyteasr.projects.studio_project import save_autosave
    path, data = saved
    later = load_project(path)
    later.cues[0].text = 'not saved yet'
    later.studio_state[KEY] = data['studio_state'][KEY]
    point = Path(save_autosave(later, path))
    if how == 'cut short':
        point.write_bytes(point.read_bytes()[:-200])
    at = path.stat().st_mtime + 60
    os.utime(point, (at, at))
    kept, seen = path.read_bytes(), []
    answer(monkeypatch, 'unmatchedHistoryOther', seen)
    with opened(path, monkeypatch) as page:
        assert texts(page.project)[0] == 'second'
        if how == 'content':
            assert '自动恢复点' in seen[0][1]
        else:
            assert not seen and '自动恢复点坏了' in page.save_state.text()
    assert path.read_bytes() == kept and point.is_file()
