"""A damaged recognition attachment is made good from another save, or the window says what else can be opened.

2026-12-27: only a missing attachment was looked for in the other saves. A damaged one (a power cut, a bad copy)
stopped Studio from opening the whole project, although a complete save lay beside it. Elsewhere the project still
opened, and then nothing changed in it could be saved.
"""
import json
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from twobyteasr.projects import damaged_project, recognition_evidence_store as store
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.studio_project import (ProjectValidationError, StudioCue, StudioMedia, StudioSpeaker,
                                                SubtitleProject, load_project, save_autosave, save_project,
                                                studio_data_root)

FIELDS = ('asr_evidence', *sorted(store.FIELDS))
DAMAGE = {'cut': lambda raw: raw[:len(raw) // 2], 'empty': lambda raw: b'', 'zeros': lambda raw: bytes(len(raw)),
          'one byte': lambda raw: raw[:len(raw) // 2] + bytes([raw[len(raw) // 2] ^ 255]) + raw[len(raw) // 2 + 1:]}


@pytest.fixture(scope='module', autouse=True)
def app():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def _project():
    p = SubtitleProject(StudioMedia('fixture.wav', duration_ms=600000), speakers=[StudioSpeaker('s')])
    p.cues = [StudioCue(f'c{n}', n * 2000, n * 2000 + 1500, f'第 {n} 句', speaker_id='s') for n in range(4)]
    long = '填' * 30000
    p.asr_evidence = {f'e{n}': dict(text='x', words=[], pad='y' * 2000) for n in range(60)}
    p.generation_metadata.update(
        speaker_recovery=dict(needs_confirmation=False, note=long), independent_asr_runs=dict(runs=[dict(note=long)]),
        speech_coverage=dict(version=1, status='ok', gaps=[], note=long),
        transcript_acceptance=dict(status='accepted', note=long),
        segmentation_source_spans=dict(cues={c.id: dict(parts=[dict(raw_text=c.text)]) for c in p.cues}, note=long))
    return p


def _value(project, field):
    return project.asr_evidence if field == 'asr_evidence' else project.generation_metadata[field]


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """The project file, and a save of it from before 1.2.2 that still holds everything itself."""
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local' / '2ByteASR'))
    folder = tmp_path / '工程'
    folder.mkdir()
    path = save_project(_project(), folder / 'task.2byteproj')
    whole = store.restore(json.loads(path.read_text('utf-8')), path)
    return path, json.dumps(whole, ensure_ascii=False).encode('utf-8')


def _attachment(path, field):
    return path.parent / json.loads(path.read_text('utf-8'))[store.KEY]['fields'][field]['file']


def _damage(path, field, kind='cut'):
    blob = _attachment(path, field)
    good = blob.read_bytes()
    blob.write_bytes(DAMAGE[kind](good))
    return blob, good


@pytest.mark.parametrize('kind', DAMAGE)
@pytest.mark.parametrize('field', FIELDS)
def test_studio_opens_and_saves_with_the_attachment_of_another_save(saved, field, kind):
    path, whole = saved
    path.with_name(path.name + '.bak').write_bytes(whole)
    blob, good = _damage(path, field, kind)
    broken, before = blob.read_bytes(), path.read_bytes()
    project = load_project(path)
    prepare(project)
    assert _value(project, field) == _value(_project(), field)
    assert blob.read_bytes() == good and path.read_bytes() == before     # only the attachment was written again
    aside, = path.parent.glob('*.damaged-*')
    assert aside.read_bytes() == broken                                  # and the damaged one is kept
    project.cues[0].text = '改过的字幕'
    save_project(project, path)
    again = load_project(path)
    assert again.cues[0].text == '改过的字幕' and _value(again, field) == _value(_project(), field)


def test_every_attachment_damaged_at_once_comes_back(saved):
    path, whole = saved
    copy = studio_data_root() / 'ai-repair' / json.loads(whole)['project_id'] / '20261227-010203-x'
    copy.mkdir(parents=True)
    (copy / 'before.2byteproj').write_bytes(whole)
    for field in FIELDS:
        _damage(path, field)
    project = load_project(path)
    prepare(project)
    assert all(_value(project, field) == _value(_project(), field) for field in FIELDS)


def test_a_save_with_other_content_is_never_used(saved):
    path, whole = saved
    other = json.loads(whole)
    other['asr_evidence']['e0']['text'] = '别的内容'
    path.with_name(path.name + '.bak').write_text(json.dumps(other, ensure_ascii=False), 'utf-8')
    blob, _good = _damage(path, 'asr_evidence')
    broken = blob.read_bytes()
    with pytest.raises(ProjectValidationError, match='识别证据附件损坏'):
        prepare(load_project(path))
    assert blob.read_bytes() == broken and not list(path.parent.glob('*.damaged-*'))


def test_an_attachment_in_use_is_not_taken_for_a_damaged_one(saved, monkeypatch):
    path, whole = saved
    path.with_name(path.name + '.bak').write_bytes(whole)

    def held(*args, **kwargs):
        raise PermissionError(13, 'held')
    monkeypatch.setattr(store.gzip, 'open', held)
    with pytest.raises(PermissionError):
        load_project(path).asr_evidence
    assert not list(path.parent.glob('*.damaged-*'))


def test_the_window_offers_the_autosave_and_skips_a_save_with_the_same_damaged_attachment(saved):
    path, _whole = saved
    project = load_project(path)
    project.cues[0].text = '上一次保存'
    save_project(project, path)                      # .bak now names the same attachments
    _damage(path, 'asr_evidence')
    with pytest.raises(ProjectValidationError):      # what makes the window look for another save
        prepare(load_project(path))
    assert damaged_project.newest_readable(path) is None
    project.cues[0].text = '还没正式保存的修改'
    save_autosave(project, path)
    found = damaged_project.newest_readable(path)
    assert found.kind == damaged_project.AUTOSAVE
    damaged_project.put_back(path, found)
    opened = load_project(path)
    prepare(opened)
    assert opened.cues[0].text == '还没正式保存的修改' and len(opened.asr_evidence) == 60


@pytest.mark.parametrize('kind', DAMAGE)
def test_putting_a_save_back_replaces_a_damaged_attachment_of_the_same_name(saved, kind, tmp_path):
    path, _whole = saved
    project = load_project(path)
    prepare(project)
    staged = save_project(project, tmp_path / 'staged' / path.name)
    blob, _good = _damage(path, 'asr_evidence', kind)
    store.publish_staged(staged.parent, path)
    assert load_project(path).asr_evidence == _project().asr_evidence


# ---- 沒有完整的副本：使用者按下按鈕，就不帶這份辨識紀錄打開 -------------------------------------------------------

def _recording(folder, *, opened=True):
    """A recognised project with word times; ``opened``: Studio has opened and saved it before, as nearly always."""
    from tests.test_managed_recognition_project_20261207 import recognised
    project = recognised(13, 160)
    for cue, following in zip(project.cues, project.cues[1:]):
        cue.end_ms = min(cue.end_ms, following.start_ms - 40)
        cue.transform.pop('display_handoff', None)
    project.validate()
    folder.mkdir()
    path = save_project(project, folder / 'task.2byteproj')
    if opened:
        project = load_project(path)
        prepare(project)
        save_project(project, path)
    return path


def _captions(project):
    from twobyteasr.recognition.cue_word_alignment import cue_words
    return {cue.id: (cue.start_ms, cue.end_ms, cue.text, cue.speaker_id,
                     [(word.text, word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]]) for cue in project.cues}


def _no_copy(path):
    path.with_name(path.name + '.bak').unlink(missing_ok=True)


def _answer(monkeypatch, path, name):
    """Let the project fail to open as in Studio, answer the window by a button's name; returns what it said and opened."""
    from PySide6.QtWidgets import QMessageBox, QWidget
    from twobyteasr.projects.subtitle_consistency_ui import show_load_failure
    said, opened = [], []

    def run(box):
        said.append((box.text(), box.informativeText(), {b.objectName(): b.text() for b in box.buttons() if b.objectName()}))
        box._answer = next((b for b in box.buttons() if b.objectName() == name), None)
    monkeypatch.setattr(QMessageBox, 'exec', run)
    monkeypatch.setattr(QMessageBox, 'clickedButton', lambda box: box._answer)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: pytest.fail(str(args[1:])))

    def reopen():
        project = load_project(path)
        prepare(project)
        opened.append(project)
    with pytest.raises(ProjectValidationError) as failed:
        prepare(load_project(path))
    owner = QWidget()
    show_load_failure(owner, path, failed.value, reopen)
    return said[0], opened


@pytest.mark.parametrize('kind', [*DAMAGE, 'gone'])
def test_without_any_copy_the_captions_open_without_their_record(saved, tmp_path, monkeypatch, kind):
    path = _recording(tmp_path / '錄影')
    project = load_project(path)
    prepare(project)
    before = _captions(project)
    assert all(row[4] for row in before.values())
    _no_copy(path)
    if kind == 'gone':
        _attachment(path, 'asr_evidence').unlink()
    else:
        blob, _good = _damage(path, 'asr_evidence', kind)
        broken = blob.read_bytes()
    file = path.read_bytes()
    (text, extra, buttons), (opened,) = _answer(monkeypatch, path, 'damagedProjectWithoutRecord')
    assert buttons['damagedProjectWithoutRecord'] == '不带这份识别记录打开' and 'damagedProjectUse' not in buttons
    assert '160 条字幕' in text and '不会删除' in extra and '逐字时间' not in extra
    assert _captions(opened) == before and not opened.asr_evidence
    aside, = path.parent.glob('task.2byteproj.damaged-*')
    assert aside.read_bytes() == file                                     # the project as it was
    if kind != 'gone':
        assert blob.read_bytes() == broken                                # and the damaged record are both kept
    opened.cues[0].text = '改过的字幕'
    save_project(opened, path)
    again = load_project(path)
    prepare(again)
    after = _captions(again)
    assert again.cues[0].text == '改过的字幕' and {k: v for k, v in after.items() if k != 'c0'} == {k: v for k, v in before.items() if k != 'c0'}


def test_the_original_opens_again_with_its_record_once_that_is_found(saved, tmp_path, monkeypatch):
    path = _recording(tmp_path / '錄影')
    _no_copy(path)
    blob, good = _damage(path, 'asr_evidence')
    _answer(monkeypatch, path, 'damagedProjectWithoutRecord')
    aside, = path.parent.glob('task.2byteproj.damaged-*')
    blob.write_bytes(good)
    aside.replace(path)
    project = load_project(path)
    prepare(project)
    assert len(project.asr_evidence) == 160


@pytest.mark.parametrize('field', sorted(store.FIELDS))
def test_only_the_damaged_record_is_left_out(saved, monkeypatch, field):
    path, _whole = saved
    _no_copy(path)
    _damage(path, field)
    _said, (opened,) = _answer(monkeypatch, path, 'damagedProjectWithoutRecord')
    assert field not in opened.generation_metadata
    assert all(_value(opened, other) == _value(_project(), other) for other in FIELDS if other != field)
    opened.cues[0].text = '改过的字幕'
    save_project(opened, path)
    assert load_project(path).cues[0].text == '改过的字幕'


def test_the_edit_history_leads_to_the_same_captions_without_the_record(saved, tmp_path):
    from tests.test_history_returns_to_every_step import STEPS, workspace
    from twobyteasr.studio import history_drawer_ui as history
    path = _recording(tmp_path / '錄影')
    project = load_project(path)
    prepare(project)
    page, stack = workspace(project)
    for step in STEPS.values():
        step(stack, project)
    save_project(project, path)

    def every_step(project):
        page, stack = workspace(project)
        seen = {}
        for node in (history.ROOT, *history.journal(project)['nodes']):
            try:
                stack.push(history._Checkout(project, history.journal(project), node))
            except ValueError as refused:                                 # as it also is with the record
                seen[node] = str(refused)
            else:
                seen[node] = _captions(project)
                project.to_dict()
                save_project(project, tmp_path / 'every step.2byteproj')
        return seen
    project = load_project(path)
    prepare(project)
    expected = every_step(project)
    assert sum(isinstance(row, dict) for row in expected.values()) >= 5
    _no_copy(path)
    _damage(path, 'asr_evidence')
    damaged_project.put_back(path, damaged_project.without_record(path))
    project = load_project(path)
    prepare(project)
    assert every_step(project) == expected


@pytest.mark.parametrize('field', ['asr_evidence', 'speech_coverage'])
def test_a_step_that_changed_a_lost_record_still_leads_back(saved, tmp_path, field):
    from PySide6.QtGui import QUndoCommand
    from tests.test_history_returns_to_every_step import workspace
    from tests.test_managed_recognition_project_20261207 import opened as studio
    from twobyteasr.projects.studio_runtime_state import CUE_DOMAINS, DirtyDomain, state_for
    from twobyteasr.studio import history_drawer_ui as history
    path = _recording(tmp_path / '錄影')
    project = load_project(path)
    project.generation_metadata['speech_coverage'] = dict(version=1, status='ok', gaps=[], note='填' * 30000)
    save_project(project, path)
    project = studio(path)
    before = _captions(project)

    class Recognise(QUndoCommand):
        """New words, their sources and what was heard there, as one step."""
        def redo(self):
            with state_for(project).transaction(project, action_id='test.recognise', replace_cues=True,
                                                dirty=CUE_DOMAINS | DirtyDomain.PROJECT_METADATA):
                cues = [StudioCue(**{**vars(cue)}) for cue in project.cues]
                cues[1].text, cues[1].evidence_refs = '重新识别', ['segment:1', 'segment:9']
                cues[2].evidence_refs = ['segment:9']
                project.cues = cues
                project.asr_evidence['segment:9'] = dict(project.asr_evidence['segment:9'], note='重新识别')
                project.generation_metadata['speech_coverage'] = dict(project.generation_metadata['speech_coverage'], status='again')

        def undo(self):
            pytest.fail('the history leads back, not the command')
    page, stack = workspace(project)
    stack.push(Recognise())
    changed = {tuple(record[0][:4]) for node in history.journal(project)['nodes'].values() for record in node['delta']}
    assert {('cues', 1, 'evidence_refs'), ('cues', 2, 'evidence_refs', 0), ('generation_metadata', 'speech_coverage', 'status')} <= changed
    save_project(project, path)
    _no_copy(path)
    _damage(path, field)
    damaged_project.put_back(path, damaged_project.without_record(path))
    opened = studio(path)
    page, stack = workspace(opened)
    assert opened.cues[1].text == '重新识别'
    stack.push(history._Checkout(opened, history.journal(opened), history.ROOT))
    assert _captions(opened) == before
    save_project(opened, path)
    again = load_project(path)
    prepare(again)
    assert _captions(again) == before
    assert not (again.asr_evidence if field == 'asr_evidence' else field in again.generation_metadata)


def test_word_times_that_only_the_record_had_are_said_to_go(saved, tmp_path, monkeypatch):
    path = _recording(tmp_path / '錄影', opened=False)
    rows = [(cue.start_ms, cue.end_ms, cue.text) for cue in load_project(path).cues]
    _damage(path, 'asr_evidence')
    (_text, extra, _buttons), (opened,) = _answer(monkeypatch, path, 'damagedProjectWithoutRecord')
    assert '逐字时间也只记在那份识别记录里' in extra
    assert [(cue.start_ms, cue.end_ms, cue.text) for cue in opened.cues] == rows


@pytest.mark.parametrize('name', [None, '', 'subtitleConsistencyRescue'], ids=['Esc', 'close', 'rescue'])
def test_nothing_is_left_out_without_the_click(saved, monkeypatch, name):
    path, _whole = saved
    from twobyteasr.exports import subtitle_rescue_ui
    monkeypatch.setattr(subtitle_rescue_ui.SubtitleRescueDialog, '__init__', lambda *a, **k: None)
    monkeypatch.setattr(subtitle_rescue_ui.SubtitleRescueDialog, 'show', lambda *a, **k: None)
    _no_copy(path)
    _damage(path, 'asr_evidence')
    files = {file.name: file.read_bytes() for file in path.parent.iterdir()}
    said, opened = _answer(monkeypatch, path, name)
    assert 'damagedProjectWithoutRecord' in said[2] and not opened
    assert {file.name: file.read_bytes() for file in path.parent.iterdir()} == files


def test_a_complete_copy_is_still_offered_first(saved, monkeypatch):
    path, _whole = saved
    save_autosave(load_project(path), path)
    _no_copy(path)
    _damage(path, 'asr_evidence')
    said, (opened,) = _answer(monkeypatch, path, 'damagedProjectUse')
    assert 'damagedProjectWithoutRecord' not in said[2] and len(opened.asr_evidence) == 60


def test_a_project_that_is_damaged_itself_is_not_opened_that_way(saved):
    path, _whole = saved
    assert damaged_project.without_record(path) is None                   # nothing is lost
    _damage(path, 'asr_evidence')
    path.write_bytes(path.read_bytes()[:-40])
    assert damaged_project.without_record(path) is None


def test_a_record_in_use_is_not_left_out(saved, monkeypatch):
    path, _whole = saved
    _no_copy(path)

    def held(*args, **kwargs):
        raise PermissionError(13, 'held')
    monkeypatch.setattr(store.gzip, 'open', held)
    assert damaged_project.without_record(path) is None
