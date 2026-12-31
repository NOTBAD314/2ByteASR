"""Recovery ownership tests. Every project and backup is disposable."""
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from twobyteasr.projects import unified_storage as store
from twobyteasr.projects import damaged_project
from tests.test_unified_background import studio, drain

from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard
from twobyteasr.projects.project_recovery_inspection import inspect_recovery, recovery_files
from twobyteasr.projects.studio_revisions import StudioRevisionStore


@pytest.fixture
def pair(tmp_path):
    p = sp.SubtitleProject(sp.StudioMedia('', duration_ms=4000), cues=[sp.StudioCue('first', 50, 430, 'official')])
    a = sp.save_project(p, tmp_path / 'A' / 'same.2byteproj')
    b = tmp_path / 'B' / a.name
    b.parent.mkdir()
    shutil.copyfile(a, b)
    for f in a, b:
        os.utime(f, (100, 100))
    return a, b, sp.load_project(a), sp.load_project(b)


def write(path, p, text, generation=1):
    p.cues[0].text = text
    revision = StudioRevisionStore(p).refresh_persistence(generation)
    return sp.save_autosave_revision(revision, path, session_id='same')[0]


@pytest.mark.parametrize('sidecar', [False, True])
def test_same_id_sync_never_delivers_another_file(pair, sidecar):
    a, b, p, q = pair
    foreign = write(b, q, 'foreign')
    target = sp.session_autosave_path(p.project_id, a, 'same')
    shutil.copy2(foreign, target)
    if sidecar:
        shutil.copy2(recovery_files(foreign)[2], recovery_files(target)[2])
    before = target.read_bytes()
    assert sp.recoverable_autosave(a) is None
    with pytest.raises(sp.ProjectValidationError):
        sp.load_recovery_point(target, a)
    assert sp.recoverable_autosave(b) == foreign
    with pytest.raises(OSError):
        write(a, p, 'mine', 3)
    assert target.read_bytes() == before


@pytest.mark.parametrize('part', [0, 1, 2])
def test_late_arrival_survives_discard_and_dirty_save(pair, part):
    a, b, p, q = pair
    target = write(a, p, 'first edit')
    old = inspect_recovery(a, sp.load_project(a))
    assert old and not old.invalid
    f = recovery_files(target)[part]
    if part == 0:
        stamp = f.stat().st_mtime_ns
        data = f.read_bytes().replace(b'first edit', b'later edit')
        assert data != f.read_bytes()
        f.write_bytes(data)
        os.utime(f, ns=(stamp, stamp))
    else:
        f.write_bytes(b'late independent input')
    before = {k:k.read_bytes() for k in recovery_files(target) if k.is_file()}
    assert not old.matches(a, sp.load_project(a))
    with pytest.raises(OSError):
        write(a, p, 'edited again', 4)
    page = SimpleNamespace(project=p, project_path=a, _autosave_session_id='same')
    ProjectDirtyGuard(page)._discard_autosaves()
    assert all(k.read_bytes()==value for k, value in before.items())


def test_normal_save_discard_stays_available(pair):
    a, b, p, q = pair
    first = write(a, p, 'one')
    other = write(b, q, 'two')
    assert write(a, p, 'three', 3)==first
    assert sp.load_recovery_point(first, a).cues[0].text=='three'
    ProjectDirtyGuard(SimpleNamespace(project=p, project_path=a, _autosave_session_id='same'))._discard_autosaves()
    assert not first.exists()
    assert sp.load_recovery_point(other, b).cues[0].text=='two'





@pytest.mark.parametrize('compact', [False, True])
def test_divergent_backup_survives_native_save(studio, tmp_path, compact):
    page, project, core = studio
    target = page.session.project_path
    page.save()
    drain(page)
    assert not page.errors and target.read_bytes().startswith(store.MAGIC)
    previous = target.read_bytes()
    if compact:
        # Extra link forces a full fresh checkpoint rather than in-place append.
        os.link(target, tmp_path/'other-name')
    independent = sp.SubtitleProject(sp.StudioMedia('', duration_ms=4000),
                                     cues=[sp.StudioCue('first', 50, 430, 'independent human text')])
    independent.project_id = project.project_id
    data = sp.save_project(independent, tmp_path/'input.2byteproj').read_bytes()
    backup = sp.project_backup_path(target)
    backup.write_bytes(data)
    page.undo_stack.undo()
    page.save()
    drain(page)
    assert not page.errors and page.undo_stack.isClean()
    assert backup.read_bytes() == previous
    kept = [p for p in tmp_path.glob('preserved-*.2byteproj') if p.read_bytes()==data]
    assert len(kept) == 1
    assert sp.load_project(kept[0]).cues[0].text == 'independent human text'
    if compact:
        assert (tmp_path/'other-name').read_bytes()==previous


@pytest.mark.parametrize('replace', ['point','formal'])
def test_damage_confirmation_rejects_late_arrival(pair, replace):
    a,b,p,q = pair
    point = write(a,p,'mine')
    a.write_bytes(b'')
    candidate = damaged_project.newest_readable(a)
    assert candidate and candidate.path==point
    dest = a if replace=='formal' else point
    dest.write_bytes(b.read_bytes())
    before = (a.read_bytes(),b.read_bytes(),point.read_bytes())
    with pytest.raises(ValueError):
        damaged_project.put_back(a, candidate)
    assert before==(a.read_bytes(),b.read_bytes(),point.read_bytes())


def test_autosave_rejects_new_sidecar_before_first_write(pair):
    path, _, project, _ = pair
    target = sp.session_autosave_path(project.project_id,path,'same')
    target.parent.mkdir(parents=True, exist_ok=True)
    overlay = recovery_files(target)[1]
    overlay.write_bytes(b'in transit')
    with pytest.raises(OSError):
        write(path,project,'mine')
    assert overlay.read_bytes()==b'in transit' and not target.exists()


def test_deferred_rotation_survives_full_disk(studio, tmp_path, monkeypatch):
    page, project, _ = studio
    target = page.session.project_path
    page.save()
    drain(page)
    assert not page.errors
    previous = target.read_bytes()
    os.link(target, tmp_path/'linked')
    backup = sp.project_backup_path(target)
    original = b'{"project_id":"different","manual":"unique"}'
    backup.write_bytes(original)
    page.undo_stack.undo()

    def full(*args, **kwargs):
        raise OSError(28, 'no space for rescue')

    with monkeypatch.context() as m:
        m.setattr(store, '_preserve_divergent', full)
        page.save()
        drain(page)
        assert not page.errors and page.undo_stack.isClean()
        pending = sp._pending_previous(target, target)
        assert backup.read_bytes() == original and pending.read_bytes() == previous
        sp.load_project(target)
        assert backup.read_bytes() == original and pending.exists()
    sp.load_project(target)
    assert backup.read_bytes() == previous and not pending.exists()
    assert any(f.read_bytes() == original for f in tmp_path.glob('preserved-*.2byteproj'))


@pytest.mark.parametrize('exists', [False, True])
def test_late_foreign_arrival_during_native_encoding(studio, monkeypatch, tmp_path, exists):
    from twobyteasr.projects.unified_background import capture_background
    page, project, _ = studio
    path = page.session.project_path
    other = tmp_path/'elsewhere'/path.name
    other.parent.mkdir()
    shutil.copyfile(path, other)
    foreign, _ = store.save_shutdown_recovery(capture_background(page, project, 7), other, 'same')
    before = foreign.read_bytes()
    target = sp.session_autosave_path(project.project_id, path, 'same')
    if exists:
        store.save_shutdown_recovery(capture_background(page, project, 1), path, 'same')
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(project, project.cues[0].id, {'text': 'manual pending'}, 'edit'))
    assert not page.undo_stack.isClean() and project.cues[0].text == 'manual pending'
    original = sp._clip_documents
    seen = []
    def arriving(*args, **kwargs):
        result = original(*args, **kwargs)
        if not seen:
            seen.append(True)
            shutil.copyfile(foreign, target)
        return result
    monkeypatch.setattr(sp, '_clip_documents', arriving)
    with pytest.raises(OSError):
        store.save_shutdown_recovery(capture_background(page, project, 9), path, 'same')
    assert seen and target.read_bytes()==before==foreign.read_bytes()
    assert project.cues[0].text == 'manual pending'
    assert not page.undo_stack.isClean()



@pytest.mark.parametrize('answer', ['recover','ignore'])
@pytest.mark.parametrize('arrival', ['new candidate','new official','new independent point'])
def test_recovery_consent_does_not_follow_a_changed_project(pair, answer, arrival):
    from twobyteasr.projects.studio_project_controller import StudioProjectController
    a,b,p,q = pair
    source = write(a, p, 'draft')
    official = sp.load_project(a)
    official._recovery_inspection = inspect_recovery(a, official)
    page = SimpleNamespace(_studio_trace=lambda *args, **kwargs: None,
                           _studio_preferences=lambda: {'recovery_policy': 'ask', 'recovery_policy_chosen': True})
    controller = StudioProjectController(page, SimpleNamespace())
    steps = controller._resolve_project_recovery_steps(a, official, single_shot_fn=lambda *args: None)
    request = next(steps)
    if arrival == 'new official':
        q.cues[0].text = 'other copy'
        sp.save_project(q,b)
        shutil.copyfile(b,a)
    elif arrival == 'new candidate':
        shutil.copyfile(write(b,q,'another input'),source)
    else:
        p.cues[0].text = 'independent edit'
        sp.save_autosave_revision(StudioRevisionStore(p).refresh_persistence(2),a,session_id='later')
    before = {f:f.read_bytes() for f in [a,b,*sp.recovery_points(p.project_id,a)]}
    request.choice = answer
    with pytest.raises(StopIteration) as done:
        next(steps)
    assert all(f.is_file() and f.read_bytes()==value for f,value in before.items())
    assert done.value.value == (official,False)
    assert official._unreadable_recovery_point == str(source)



@pytest.mark.parametrize('part', [0, 1, 2])
def test_json_arrival_between_selection_and_replace(pair, monkeypatch, part):
    a,b,p,q = pair
    target = write(a,p,'first')
    other = write(b,q,'foreign')
    keep = recovery_files(target)[part]
    payload = other.read_bytes() if part == 0 else b'independent'
    before = target.read_bytes()
    original = sp._check_json_recovery_target

    def sync(location):
        original(location)
        assert location == target
        keep.write_bytes(payload)

    monkeypatch.setattr(sp, '_check_json_recovery_target', sync)
    with pytest.raises(OSError):
        write(a,p,'second',2)
    assert keep.read_bytes()==payload
    assert part==0 or target.read_bytes()==before


def test_matching_overlay_still_roundtrips(pair):
    a,_,p,_ = pair
    p.asr_evidence={'source':{'words':['retained'*30000]}}
    target=write(a,p,'first')
    before=target.read_bytes()
    assert write(a,p,'second',2)==target and target.read_bytes()==before
    assert recovery_files(target)[1].is_file()
    assert sp.load_recovery_point(target,a).cues[0].text=='second'
