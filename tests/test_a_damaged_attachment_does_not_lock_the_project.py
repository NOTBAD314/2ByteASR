"""A damaged recognition attachment is made good from another save, or the window says what else can be opened.

2026-12-27: only a missing attachment was looked for in the other saves. A damaged one (a power cut, a bad copy)
stopped Studio from opening the whole project, although a complete save lay beside it. Elsewhere the project still
opened, and then nothing changed in it could be saved.
"""
import json

import pytest

from twobyteasr.projects import damaged_project, recognition_evidence_store as store
from twobyteasr.projects.project_open_preparation import prepare
from twobyteasr.projects.studio_project import (ProjectValidationError, StudioCue, StudioMedia, StudioSpeaker,
                                                SubtitleProject, load_project, save_autosave, save_project,
                                                studio_data_root)

FIELDS = ('asr_evidence', *sorted(store.FIELDS))
DAMAGE = {'cut': lambda raw: raw[:len(raw) // 2], 'empty': lambda raw: b'', 'zeros': lambda raw: bytes(len(raw)),
          'one byte': lambda raw: raw[:len(raw) // 2] + bytes([raw[len(raw) // 2] ^ 255]) + raw[len(raw) // 2 + 1:]}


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
