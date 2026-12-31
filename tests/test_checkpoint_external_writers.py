"""External writers must preserve the owning Studio document, history and disk version."""
from dataclasses import asdict
from types import MethodType, SimpleNamespace

import pytest

from tests.test_storage10_adoption import local_source, recognition_result, reopen
from tests.test_unified_background import studio
from tests.test_unified_incremental import write
from twobyteasr.projects.durable_proposal import DurableProposal, save_detached
from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard
from twobyteasr.projects.project_disk import release_open, writing
from twobyteasr.projects.studio_project import (
    load_project, project_backup_path, save_project,
)
from twobyteasr.projects.unified_document import release, verify_export
from twobyteasr.projects.unified_storage import save_compatible_copy
from twobyteasr.recognition.processing_recovery import KEY, save_unit_states
from twobyteasr.recognition.recognition_input import adopt_timeline_result
from twobyteasr.recognition.recognition_result import media_identity_for_task, stamp_result


def disk_pair(path):
    return path.read_bytes(), project_backup_path(path).read_bytes()


def close_source(studio):
    page, project, _ = studio
    path = write(page)
    release(project)
    release_open(project)
    return path


def test_progress_undo_cannot_close_as_clean(studio):
    page, project, core = studio
    path = write(page)
    head = core.head
    unit = dict(key='k', project_id=project.project_id, status='running', stage='grouping')
    save_unit_states(project, {}, [unit], path=path)
    saved = core.head
    assert saved != head and page.undo_stack.isClean()
    assert load_project(path).generation_metadata[KEY]['units']['k']['status'] == 'running'
    page.undo_stack.undo()
    assert core.head == head and KEY not in project.generation_metadata
    assert ProjectDirtyGuard(page).is_dirty()
    verify_export(project)
    page.undo_stack.redo()
    assert core.head == saved and not ProjectDirtyGuard(page).is_dirty()
    verify_export(project)


@pytest.mark.parametrize('mismatch', ['origin', 'contents', 'missing', 'other_run'])
def test_preflight_delivery_before_updating_source(recognition_result, studio, mismatch, tmp_path):
    source, before, head, dest, snapshot, version = recognition_result
    page, project, core = studio
    backup = project_backup_path(source).read_bytes()
    delivered = load_project(dest)
    delivery = dict(delivered.generation_metadata['recognition_result'])
    if mismatch == 'origin':
        delivered.generation_metadata['timeline_recognition'].update(
            source_project_path='other', source_project_revision='other', fingerprint='other')
    if mismatch == 'contents':
        delivered.cues[0].text = 'edited after delivery'
    if mismatch == 'other_run':
        other = tmp_path / 'other.mp4'
        other.write_bytes(b'other input')
        delivered.cues[0].text = 'foreign'
        stamp_result(delivered, dest, job_id='other-job', media_identity=media_identity_for_task(other))
    if mismatch == 'missing':
        (tmp_path / 'synthetic.mp4').unlink()
    else:
        save_project(delivered, dest)
    independent = dest.read_bytes()
    with pytest.raises(ValueError), writing(source, version):
        adopt_timeline_result(dest, snapshot, studio=page, delivery=delivery)
    assert disk_pair(source) == (before, backup) and dest.read_bytes() == independent
    assert project._studio_disk_version == version and page.undo_stack.isClean()
    assert core.head == head and project.cues[0].text == 'Line 0'
    verify_export(project)


def test_full_recognition_merge_is_one_saved_undo_step(recognition_result, studio):
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.studio.studio_full_recognition import merge_result

    source, before, head, dest, snapshot, _ = recognition_result
    page, project, core = studio
    count = page.undo_stack.count()
    window = SimpleNamespace(studio_page=page)
    window._adopt_studio_recognition_result = MethodType(MainWindow._adopt_studio_recognition_result, window)
    for name in ('_studio_trace', '_refresh_cue_list_summary', '_populate_speakers', '_changed',
                 'select_cue', '_recognition_chip_parts', '_sync_recognition_zero_state'):
        setattr(page, name, lambda *args, **kwargs: None)
    ref = load_project(dest).generation_metadata['recognition_result']
    merge_result(window, str(dest), dict(snapshot, merge_in_studio=True), {}, ref)
    assert project.cues[0].text == 'New recognition' and page.undo_stack.isClean()
    assert page.undo_stack.count() == count + 1 and project_backup_path(source).read_bytes() == before
    with reopen(source) as (opened, writer):
        assert writer.head == core.head and opened.project.cues[0].text == 'New recognition'
    page.undo_stack.undo()
    assert core.head == head and project.cues[0].text == 'Line 0'
    assert ProjectDirtyGuard(page).is_dirty()
    verify_export(project)


def test_other_copy_cannot_borrow_target_publication(studio, tmp_path):
    path = close_source(studio)
    original = disk_pair(path)
    other = tmp_path / 'other.2byteproj'
    other.write_bytes(original[0])
    candidate = load_project(other)
    candidate.cues[0].text = 'edit of another copy'
    with pytest.raises(ValueError, match='文件|版本'), writing(path, load_project(path)._studio_disk_version):
        save_project(candidate, path)
    assert disk_pair(path) == original and other.read_bytes() == original[0]


def test_compatible_copy_edit_keeps_replayable_history(studio, tmp_path):
    source = close_source(studio)
    original = disk_pair(source)
    path = save_compatible_copy(source, tmp_path / 'portable.2byteproj')
    before = path.read_bytes()
    candidate = load_project(path)
    candidate.cues[0].text = 'standalone correction'
    with writing(path, candidate._studio_disk_version):
        save_project(candidate, path)
    assert disk_pair(source) == original and project_backup_path(path).read_bytes() == before
    with reopen(path) as (opened, _):
        assert opened.project.cues[0].text == 'standalone correction'


def test_detached_editor_cannot_rebase_during_load(studio, tmp_path, monkeypatch):
    from twobyteasr.projects import studio_project

    path = close_source(studio)
    backup = project_backup_path(path).read_bytes()
    candidate = load_project(path)
    candidate.cues[0].text = 'local edit'
    rival = load_project(path)
    rival.cues[1].text = 'second writer'
    incoming = save_detached(rival, path, tmp_path / 'incoming.2byteproj')
    winner = incoming.read_bytes()

    def replace_before_load(source, *args, **kwargs):
        if incoming.exists():
            incoming.replace(path)
        return load_project(source, *args, **kwargs)

    monkeypatch.setattr(studio_project, 'load_project', replace_before_load)
    with pytest.raises((OSError, ValueError)), writing(path, candidate._studio_disk_version):
        save_project(candidate, path)
    assert disk_pair(path) == (winner, backup)
    with reopen(path) as (opened, _):
        assert [row.text for row in opened.project.cues[:2]] == ['Line 0', 'second writer']


@pytest.mark.parametrize('locked', ['S00', 'translation'])
def test_standalone_editor_respects_saved_locks(studio, locked):
    from twobyteasr.studio.unified_caption_lock import _SetCaptionLocks

    page, project, _ = studio
    page.undo_stack.push(_SetCaptionLocks(project, None, [locked], True))
    path = close_source(studio)
    original = disk_pair(path)
    candidate = load_project(path)
    assert locked in candidate.studio_state['locked_speakers']
    if locked == 'S00':
        candidate.cues[0].text = 'blocked text'
    else:
        candidate.generation_metadata['translation_records'] = {'c0': {'text': 'blocked translation'}}
    with pytest.raises((ValueError, RuntimeError), match='锁定|locked'):
        save_project(candidate, path)
    assert disk_pair(path) == original


def test_new_stage_never_overwrites_concurrent_file(studio, tmp_path, monkeypatch):
    path = close_source(studio)
    original = disk_pair(path)
    candidate = load_project(path)
    candidate.cues[0].text = 'local edit'
    stage = tmp_path / 'new.2byteproj'
    submit = DurableProposal.submit

    def concurrent_submit(self, stack):
        stage.write_bytes(b'another incoming file')
        return submit(self, stack)

    monkeypatch.setattr(DurableProposal, 'submit', concurrent_submit)
    with pytest.raises(OSError):
        save_detached(candidate, path, stage)
    assert stage.read_bytes() == b'another incoming file'
    assert disk_pair(path) == original


def test_two_standalone_proofread_saves_keep_first_step(studio):
    from twobyteasr.glossary.glossary_proofread import _SaveThread

    path = close_source(studio)
    working = load_project(path)
    heads = []
    for rank in (0, 1):
        previous = path.read_bytes()
        working.cues[rank].text = f'review-{rank}'
        thread = _SaveThread(working, path)
        thread.start()
        assert thread.wait(6000)
        assert not thread.error and thread.disk_version
        working._studio_disk_version = thread.disk_version
        assert project_backup_path(path).read_bytes() == previous
        with reopen(path) as (opened, core):
            heads.append(core.head)
            assert opened.project.cues[rank].text == f'review-{rank}'
            assert opened.project.cues[0].text == 'review-0'
            if rank:
                assert opened.undo_stack.checkout(heads[0])
                verify_export(opened.project)
                assert [row.text for row in opened.project.cues[:2]] == ['review-0', 'Line 1']
            release_open(opened.project)


def test_repair_single_undo_redo_and_original_restore(studio):
    from twobyteasr.app import completion_ai_repair as repair

    path = close_source(studio)
    original = path.read_bytes()
    candidate = load_project(path)
    old = asdict(candidate.cues[0])
    candidate.cues[0].text = 'AI correction'
    change = repair.Change('c1', 'kind', [old], [asdict(candidate.cues[0])], 0)
    plan = repair.RepairPlan([], {}, str(path), {}, repair.file_identity(path))
    result = repair.RepairResult(candidate, {'kind': repair.CategoryResult('kind', 1, 1, changes=[change])})
    repair.commit_repair(plan, result)
    record = repair.read_record(str(path))
    assert record and not repair.edited_since(record)
    for undo, text in ((None, 'AI correction'), (True, 'Line 0'), (False, 'AI correction')):
        if undo is not None:
            assert repair.set_change_undone(record, 'c1', undo)
        with reopen(path) as (opened, _):
            assert opened.project.cues[0].text == text
            release_open(opened.project)
    repair.restore_before_repair(record)
    assert path.read_bytes() == original
