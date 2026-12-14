"""2026-12-12: a project that cannot be opened gives way to its newest readable save, on one click."""
import os
from pathlib import Path

import pytest

from twobyteasr.projects import damaged_project
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                project_backup_path, save_autosave, save_project)


def _project(*texts, evidence=0):
    p = SubtitleProject(StudioMedia('clip.wav', duration_ms=60000), speakers=[StudioSpeaker('s')],
                        cues=[StudioCue(f'c{n}', n * 2000, n * 2000 + 1500, text, speaker_id='s')
                              for n, text in enumerate(texts)])
    for n in range(evidence):
        p.asr_evidence[f'segment:{n}'] = dict(start_ms=0, end_ms=1500, text=f'识别证据 {n} ' * 12)
    return p


@pytest.fixture
def saved(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local' / '2ByteASR'))
    p = _project('第一版', evidence=600)
    path = save_project(p, tmp_path / 'work' / 'task.2byteproj')
    p.cues[0].text = '第二版'
    save_project(p, path)
    assert project_backup_path(path).is_file()
    return p, Path(path)


def _later(path, seconds):
    at = path.stat().st_mtime + seconds
    os.utime(path, (at, at))


DAMAGE = {'empty': lambda raw: b'', 'zeros': lambda raw: b'\0' * len(raw), 'cut': lambda raw: raw[:len(raw) // 2]}


@pytest.mark.parametrize('damage', DAMAGE)
def test_the_previous_save_takes_the_damaged_files_place(saved, damage):
    p, path = saved
    broken = DAMAGE[damage](path.read_bytes())
    path.write_bytes(broken)
    good = project_backup_path(path).read_bytes()
    assert damaged_project.state(path) == 'damaged'
    found = damaged_project.newest_readable(path)
    assert found.kind == '上一次保存' and [c.text for c in found.project.cues] == ['第一版']
    assert path.read_bytes() == broken                       # looking changes nothing
    aside = damaged_project.put_back(path, found)
    assert aside.read_bytes() == broken and aside.parent == path.parent
    assert project_backup_path(path).read_bytes() == good    # the good save is not pushed out by the bad one
    again = load_project(path)
    assert [c.text for c in again.cues] == ['第一版'] and len(again.asr_evidence) == 600
    assert not list(path.parent.glob('.restore-*'))


def test_a_newer_autosave_is_offered_first(saved):
    p, path = saved
    p.cues[0].text = '还没正式保存的修改'
    autosave = save_autosave(p, path)
    _later(autosave, 60)
    path.write_bytes(b'')
    found = damaged_project.newest_readable(path)
    assert found.kind == '自动保存'
    damaged_project.put_back(path, found)
    assert load_project(path).cues[0].text == '还没正式保存的修改'
    assert len(load_project(path).asr_evidence) == 600


def test_a_damaged_autosave_is_skipped_and_another_project_is_not_taken(saved):
    p, path = saved
    autosave = save_autosave(p, path)
    _later(autosave, 60)
    autosave.write_bytes(b'{')
    _later(autosave, 60)
    raw = path.read_bytes()
    path.write_bytes(raw[:-40])
    assert damaged_project.newest_readable(path).kind == '上一次保存'
    other = save_project(_project('别的工程'), path.parent / 'other' / 'task.2byteproj')
    project_backup_path(path).write_bytes(Path(other).read_bytes())
    assert damaged_project.newest_readable(path) is None


def test_a_held_file_is_not_called_damaged(saved, monkeypatch):
    _p, path = saved
    real = Path.open
    monkeypatch.setattr(Path, 'open', lambda self, *a, **k: (_ for _ in ()).throw(PermissionError(13, 'held'))
                        if self == path else real(self, *a, **k))
    assert damaged_project.state(path) == 'busy'


def _click(monkeypatch, name):
    """Answer the box by object name; returns what it said."""
    from PySide6.QtWidgets import QMessageBox
    said = []
    def run(box):
        said.append((box.text(), box.informativeText(), [b.objectName() for b in box.buttons()]))
        box._answer = next((b for b in box.buttons() if b.objectName() == name), None)
    monkeypatch.setattr(QMessageBox, 'exec', run)
    monkeypatch.setattr(QMessageBox, 'clickedButton', lambda box: box._answer)
    return said


def test_one_click_puts_it_back_and_opens_it(saved, monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.projects.studio_project import ProjectValidationError
    from twobyteasr.projects.subtitle_consistency_ui import show_load_failure
    app = QApplication.instance() or QApplication([])
    _p, path = saved
    path.write_bytes(b'')
    said, opened = _click(monkeypatch, 'damagedProjectUse'), []
    with pytest.raises(ProjectValidationError) as failed:
        load_project(path)
    owner = QWidget()
    show_load_failure(owner, path, failed.value, lambda: opened.append(load_project(path).cues[0].text))
    assert opened == ['第一版']
    text, extra, _buttons = said[0]
    assert '上一次保存' in text and '1 条字幕' in text and '不会删除' in extra and 'Expecting' not in text + extra


def test_nothing_is_replaced_without_the_click(saved, monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.projects.subtitle_consistency_ui import show_load_failure
    app = QApplication.instance() or QApplication([])
    _p, path = saved
    path.write_bytes(b'')
    said = _click(monkeypatch, 'close')
    show_load_failure(QWidget(), path, ValueError('x'), lambda: pytest.fail('opened'))
    assert path.read_bytes() == b'' and not list(path.parent.glob('*.damaged-*'))
    project_backup_path(path).unlink()
    show_load_failure(QWidget(), path, ValueError('x'), lambda: pytest.fail('opened'))
    assert '旁边也没有能用的' in said[1][0] and 'damagedProjectUse' not in said[1][2]
