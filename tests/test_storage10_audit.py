"""Safety of older editing entry points on an already saved Rust timeline."""
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from tests.test_unified_background import studio, drain
from tests.test_unified_incremental import write
from twobyteasr.app.stage_retry_commit import commit_unit_result
from twobyteasr.projects.project_disk import release_open
from twobyteasr.projects.save_ownership import access
from twobyteasr.projects.studio_project import load_project, project_backup_path
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.projects.unified_storage import MAGIC
from twobyteasr.recognition.processing_recovery import KEY, save_unit_states


def reopened(path, head):
    saved = load_project(path)
    try:
        assert bind(saved).head == head
        verify_export(saved)
        return saved
    finally:
        release(saved)


def test_running_stage_survives_reopen_and_save(studio):
    page, project, core = studio
    path = write(page)
    unit = dict(key='k', project_id=project.project_id, status='running', stage='grouping')
    save_unit_states(project, {}, [unit], path=path)
    restored = reopened(path, core.head)
    assert restored.generation_metadata[KEY]['units']['k']['status'] == 'running'
    assert path.read_bytes().startswith(MAGIC)
    write(page)
    verify_export(project)


def test_rejected_retry_does_not_publish_candidate(studio, monkeypatch):
    page, project, core = studio
    path = write(page)
    before, backup = path.read_bytes(), project_backup_path(path).read_bytes()
    head, count = core.head, page.undo_stack.count()
    with access(project):
        old = project.cues[0]
        unit = dict(key='k', project_id=project.project_id, status='completed', stage='grouping',
                    cue_ids=[old.id], replacements={old.id: [dict(asdict(old), text='replacement')]})

    def refuse(*args, **kwargs):
        raise RuntimeError('mock Rust rejection')

    monkeypatch.setattr(core, 'commit', refuse)
    with pytest.raises(RuntimeError, match='mock Rust rejection'):
        commit_unit_result(page, {}, unit)
    assert core.head == head and page.undo_stack.count() == count
    assert page.undo_stack.isClean() and project.cues[0].text == old.text
    assert path.read_bytes() == before
    assert project_backup_path(path).read_bytes() == backup
    assert reopened(path, head).cues[0].text == old.text


def test_retry_publish_and_undo(studio):
    page,p,c=studio
    path=write(page)
    with access(p):
        old=p.cues[0]
        unit=dict(key='k',project_id=p.project_id,status='completed',stage='grouping',cue_ids=[old.id],
                  replacements={old.id:[dict(asdict(old),text='replacement')]})
    original=c.head
    commit_unit_result(page,{},unit)
    assert reopened(path,c.head).cues[0].text=='replacement'
    assert page.undo_stack.isClean()
    page.undo_stack.undo()
    assert not page.undo_stack.isClean()
    assert c.head==original
    verify_export(p)


def test_progress_rejects_other_target(studio,tmp_path):
    page,p,c=studio
    target=write(page)
    foreign=tmp_path/'other.2byteproj'
    foreign.write_bytes(b'{"project_id":"other"}')
    before=target.read_bytes(),foreign.read_bytes(),c.head,p._studio_disk_version
    with pytest.raises(ValueError,match='保存路径'):
        save_unit_states(p,{},[dict(key='k',project_id=p.project_id,status='running',stage='grouping')],path=foreign)
    assert before==(target.read_bytes(),foreign.read_bytes(),c.head,p._studio_disk_version)


def test_retry_does_not_commit_unsaved_visuals(studio):
    from tests.test_core_clip_proposal import group
    page,p,c=studio
    target=write(page)
    before=target.read_bytes()
    with access(p):
        cmd=group(p)
    page.undo_stack.push(cmd)
    head=c.head
    with pytest.raises(RuntimeError,match='尚未保存'):
        save_unit_states(p,{},[dict(key='k',project_id=p.project_id,status='running',stage='grouping')],path=target)
    assert c.head==head and not page.undo_stack.isClean() and target.read_bytes()==before
    verify_export(p)


def test_failed_retry_write_rolls_back(studio,monkeypatch):
    page,p,c=studio
    path=write(page)
    before,head,count=path.read_bytes(),c.head,page.undo_stack.count()
    def fail(*args,**kw):
        raise OSError('disk full')
    monkeypatch.setattr('twobyteasr.projects.unified_storage.save',fail)
    with pytest.raises(OSError,match='disk full'):
        save_unit_states(p,{},[dict(key='k',project_id=p.project_id,status='running',stage='grouping')],path=path)
    assert not c.broken and path.read_bytes()==before and c.head==head and page.undo_stack.count()==count
    verify_export(p)


def test_library_rename_preserves_checkpoint(studio, monkeypatch):
    from twobyteasr.studio.studio_hub import StudioHubMixin, QInputDialog

    page, project, core = studio
    path = write(page)
    before, head = path.read_bytes(), core.head
    release(project)
    release_open(project)
    actions = [object() for _ in range(5)]
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **kw: ('new name', True))
    owner = SimpleNamespace(_refresh_studio_empty_state=lambda: None)
    StudioHubMixin._run_recent_action(owner, path, actions[1], actions)
    assert project_backup_path(path).read_bytes() == before
    assert path.read_bytes().startswith(MAGIC)
    saved=load_project(path)
    try:
        core=bind(saved)
        assert core.head!=head
        assert saved.studio_state['project_name']=='new name'
        verify_export(saved)
        core.checkout(head)
    finally:
        release(saved)


def test_borrowed_clip_change_does_not_report_save_success(studio):
    page, project, core = studio
    path = write(page)
    before = path.read_bytes()
    project.video_tracks[0].clips[0].transform.scale_x = 1.17
    with pytest.raises(RuntimeError, match='video_tracks'):
        verify_export(project)
    page.save()
    drain(page)
    assert page.errors
    assert path.read_bytes() == before


@pytest.mark.parametrize('stage',[False,True])
def test_standalone_review_writes_a_rust_step(studio,tmp_path,stage):
    from twobyteasr.projects.durable_proposal import save_detached
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.projects.project_disk import writing
    page,p,c=studio
    source=write(page)
    head=c.head
    before=source.read_bytes()
    release(p)
    release_open(p)
    candidate=load_project(source)
    candidate.cues[0].text='reviewed'
    if stage:
        target=tmp_path/'review.2byteproj'
        save_detached(candidate,source,target)
        assert source.read_bytes()==before
    else:
        target=source
        with writing(target,candidate._studio_disk_version) as pub:
            save_project(candidate,target)
            pub.receipt()
        assert project_backup_path(target).read_bytes()==before
    assert target.read_bytes().startswith(MAGIC)
    saved=load_project(target)
    try:
        writer=bind(saved)
        assert writer.head!=head
        verify_export(saved)
        assert saved.cues[0].text=='reviewed'
        writer.checkout(head)
        assert writer.client.request('studio_snapshot')['cues'][0]['text']=='Line 0'
    finally:
        release(saved)
