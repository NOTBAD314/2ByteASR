"""The recognition evidence beside a project survives 兔白处理, and comes back when it is lost.

2026-12-12: 兔白处理 saved the project inside a temporary folder and moved only
the .2byteproj back. Evidence files written by that save were deleted with the
folder, so the project could never be opened again.
"""
import json

import pytest

from twobyteasr.app import completion_ai_repair as repair
from twobyteasr.projects import recognition_evidence_store as store
from twobyteasr.projects.studio_project import (ProjectValidationError, StudioCue, StudioMedia, StudioSpeaker,
                                                SubtitleProject, load_project, save_project, studio_data_root)
from twobyteasr.recognition import speech_coverage as coverage

REPORT = dict(job_id='job', status='success', review_items=[])


def _project(evidence=True, gaps=0):
    p = SubtitleProject(StudioMedia('fixture.wav', duration_ms=600000), speakers=[StudioSpeaker('s')])
    p.cues = [StudioCue('short', 1000, 1200, '好的', speaker_id='s'),
              StudioCue('next', 5000, 7000, '下一条字幕', speaker_id='s')]
    p.generation_metadata['language'] = {'code': 'zh'}
    if evidence:
        p.asr_evidence = {f'e{i}': dict(text='x', words=[], pad='y' * 2000) for i in range(60)}
        p.cues[0].evidence_refs = ['e0']
    if gaps:
        p.generation_metadata[coverage.KEY] = coverage.make_state(
            [dict(start=10 + i * .1, end=10.05 + i * .1) for i in range(gaps)], [], duration=600)
    return p


def _inline(path):
    """A project from before 2026-12-06 keeps its evidence inside the file."""
    value = store.restore(json.loads(path.read_text('utf-8')), path)
    for blob in path.parent.glob('recognition_evidence.*'):
        blob.unlink()
    path.write_text(json.dumps(value, ensure_ascii=False), 'utf-8')


def _repair(path, change=None):
    plan = repair.plan_repair(load_project(path), REPORT, path, settings={'models': {}})
    result = repair.run_repair(plan, {'short'})
    assert result.fixed == 1
    if change:
        change(result.project)
    return repair.commit_repair(plan, result)


@pytest.fixture
def folder(tmp_path):
    target = tmp_path / '工程'
    target.mkdir()
    return target


def test_repairing_a_project_with_inline_evidence_keeps_it_openable(folder):
    path = save_project(_project(), folder / 'task.2byteproj')
    _inline(path)
    _repair(path)
    reopened = load_project(path)
    assert reopened.cues[0].end_ms > 1200
    assert reopened.asr_evidence['e0']['text'] == 'x'
    assert repair.read_record(path) is not None      # the undo entry still works
    assert not list(folder.glob('.ai-repair-*'))


def test_repairing_when_the_evidence_changed_keeps_both_versions(folder):
    path = save_project(_project(evidence=False, gaps=4000), folder / 'task.2byteproj')
    before = {p.name for p in folder.glob('recognition_evidence.*')}
    assert before

    def decide(project):
        state = project.generation_metadata[coverage.KEY]
        state.setdefault('decisions', {})['gap'] = dict(status='non_speech')
        project.generation_metadata[coverage.KEY] = state
    record = _repair(path, decide)
    assert load_project(path).generation_metadata[coverage.KEY]['decisions']['gap']
    # The file that was there before still has its own evidence after 还原.
    assert before <= {p.name for p in folder.glob('recognition_evidence.*')}
    record = repair.read_record(path)
    repair.restore_before_repair(record)
    assert 'gap' not in load_project(path).generation_metadata[coverage.KEY].get('decisions', {})


def test_nothing_is_replaced_when_the_evidence_cannot_be_kept(folder, monkeypatch):
    path = save_project(_project(), folder / 'task.2byteproj')
    _inline(path)
    before = path.read_bytes()

    def full(*args, **kwargs):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(store, 'publish_staged', full)
    with pytest.raises(OSError):
        _repair(path)
    assert path.read_bytes() == before
    assert load_project(path).asr_evidence['e0']


def _broken_by_the_old_version(folder):
    """What 1.2.3 and 1.3.0 left behind: the file refers to evidence nobody has."""
    path = save_project(_project(), folder / 'task.2byteproj')
    _inline(path)
    original = path.read_bytes()
    project = load_project(path)
    project.cues[0].end_ms = 1700
    save_project(project, path)
    for blob in folder.glob('recognition_evidence.*'):
        blob.unlink()
    (folder / 'task.2byteproj.bak').unlink(missing_ok=True)
    return path, project.project_id, original


def test_a_project_already_broken_gets_its_evidence_back_from_the_repair_backup(folder):
    path, project_id, original = _broken_by_the_old_version(folder)
    backup = studio_data_root() / 'ai-repair' / str(project_id) / '20261212-010203-x'
    backup.mkdir(parents=True)
    (backup / 'before.2byteproj').write_bytes(original)
    saved = path.read_bytes()
    reopened = load_project(path)
    assert reopened.cues[0].end_ms == 1700            # the repaired captions, not the old ones
    assert reopened.asr_evidence['e0']['text'] == 'x'
    assert path.read_bytes() == saved                 # only the attachment came back


def test_the_previous_save_can_also_give_the_evidence_back(folder):
    path, _project_id, original = _broken_by_the_old_version(folder)
    (folder / 'task.2byteproj.bak').write_bytes(original)
    assert load_project(path).asr_evidence['e0']['text'] == 'x'


def test_evidence_that_does_not_match_is_never_used(folder):
    path, project_id, original = _broken_by_the_old_version(folder)
    other = json.loads(original.decode('utf-8'))
    other['asr_evidence']['e0']['text'] = '别的内容'
    backup = studio_data_root() / 'ai-repair' / str(project_id) / '20261212-010203-x'
    backup.mkdir(parents=True)
    (backup / 'before.2byteproj').write_text(json.dumps(other, ensure_ascii=False), 'utf-8')
    with pytest.raises(ProjectValidationError, match='缺少识别证据附件'):
        load_project(path)
    assert not list(folder.glob('recognition_evidence.*'))


def test_a_damaged_attachment_is_rewritten_when_the_project_still_holds_it(folder):
    path = save_project(_project(), folder / 'task.2byteproj')
    project = load_project(path)
    assert project.asr_evidence['e0']                  # read while it was still good
    blob, = folder.glob('recognition_evidence.*')
    good = blob.read_bytes()
    blob.write_bytes(good[:200])
    project.cues[1].text = '改过的字幕'
    save_project(project, path)
    assert blob.read_bytes() == good
    assert [p.name for p in folder.glob('*.damaged-*')]      # the bad file is kept for a person
    assert load_project(path).asr_evidence['e0']['text'] == 'x'
