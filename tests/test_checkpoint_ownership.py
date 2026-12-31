"""Studio commands belong to a live writer, not merely to a project id or head."""
from contextlib import contextmanager, nullcontext

import pytest

from tests.test_caption_proposals import command
from tests.test_media_proposals import build
from tests.test_storage10_adoption import reopen
from tests.test_unified_background import studio
from tests.test_unified_incremental import write
from twobyteasr.caption_style.bilingual_layout import BilingualSettings
from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard
from twobyteasr.projects.save_ownership import access
from twobyteasr.projects.studio_project import load_project, project_backup_path
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.projects.unified_document import verify_export
from twobyteasr.projects.unified_storage import save_shutdown_recovery
from twobyteasr.recognition.processing_recovery import save_unit_states
from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand, SetBilingualDisplayCommand
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command
from twobyteasr.timeline.clip_gain import clip_gains_command
from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand, MutationOrigin


@contextmanager
def macro(stack):
    stack.beginMacro('compound edit')
    try:
        yield
    finally:
        stack.endMacro()


def disk_pair(path):
    return path.read_bytes(), project_backup_path(path).read_bytes()


def test_retry_progress_cannot_publish_recovered_autosave(studio):
    page, project, _ = studio
    path = write(page)
    before = disk_pair(path)
    page.undo_stack.undo()
    recovery, _ = save_shutdown_recovery(capture_background(page, project, 3), path, 'audit')
    saved_recovery = recovery.read_bytes()
    with reopen(recovery) as (opened, writer):
        # Match StudioProjectController's load of a recovery against the formal disk version.
        opened.project._studio_disk_version = project._studio_disk_version
        opened.session.project_path = path
        opened.undo_stack.clear()
        opened.undo_stack.setClean()
        opened._recovered_autosave_pending = True
        assert ProjectDirtyGuard(opened).is_dirty() and opened.undo_stack.isClean()
        assert opened.project.cues[0].start_ms == 60000 and load_project(path).cues[0].start_ms == 58000
        head = writer.head
        unit = dict(project_id=project.project_id, status='running', key='k', stage='grouping')
        with pytest.raises(RuntimeError, match='未保存'):
            save_unit_states(opened.project, {}, [unit], path=path, stack=opened.undo_stack)
        assert disk_pair(path) == before and recovery.read_bytes() == saved_recovery
        assert writer.head == head and opened.undo_stack.count() == 0
        verify_export(opened.project)


@pytest.mark.parametrize('kind', ['manual', 'review', 'av', 'move', 'vault', 'library', 'gain', 'curve', 'native'])
def test_foreign_command_cannot_cross_same_history_head(studio, tmp_path, monkeypatch, kind):
    page, project, core = studio
    path = write(page)
    head, before, count = core.head, disk_pair(path), page.undo_stack.count()
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'movie.mp4').touch()
    with reopen(path) as (other, writer):
        assert writer is not core and writer.head == head
        assert other.project is not project and other.project.project_id == project.project_id
        seen = []
        with access(other.project):
            if kind in ('manual', 'review'):
                cmd = command(other.project, kind, seen)
            elif kind == 'gain':
                cmd = clip_gains_command(other.project, {('A1', 'a1'): -3.})
            elif kind == 'curve':
                curve = GainCurve((Keyframe(1000, -3.),))
                cmd = replace_curve_command(other.project, 'A1', 'manual', curve)
            elif kind != 'native':
                cmd = build(kind, other.project, tmp_path, monkeypatch)
        grouped = kind in ('vault', 'library', 'gain', 'curve')
        with pytest.raises(ValueError, match='工程'), macro(page.undo_stack) if grouped else nullcontext():
            if kind == 'native':
                page.undo_stack.submit_native(writer, dict(op='ripple', start=0, end=1000), 'Q')
            else:
                page.undo_stack.push(cmd)
        assert not seen and core.head == head == writer.head
        assert page.undo_stack.count() == count and not other.undo_stack.count()
        assert page.undo_stack.isClean() and disk_pair(path) == before
        verify_export(other.project)
        verify_export(project)


def test_user_review_confirmations_stay_separate(studio):
    page, project, _ = studio
    write(page)
    count = page.undo_stack.count()
    for index in (1, 2):
        with access(project):
            cmd = AdoptReviewCandidateCommand(project, 'c0', f'new {index}', str(index),
                                              origin=MutationOrigin.USER_EDIT)
        assert cmd.id() == -1
        page.undo_stack.push(cmd)
    assert page.undo_stack.count() == count + 2
    page.undo_stack.undo()
    assert project.cues[0].text == 'new 1' and project.studio_state['review_confirmations']['c0'] == '1'
    verify_export(project)


@pytest.mark.parametrize('resolve', [False, True])
def test_review_macro_rejection_restores_banks_and_suppresses_callbacks(studio, monkeypatch, resolve):
    page, project, core = studio
    path = write(page)
    head, before, count = core.head, disk_pair(path), page.undo_stack.count()
    seen = []
    cmd = AdoptReviewCandidateCommand(project, 'c0', 'new', 'now', resolve_review=resolve, text_applied=seen.append)
    commit = core.commit

    def reject(parent, target, records, decision):
        # Reject the last row in the actual Rust worker.
        return commit(parent, target, [*records, [['cues', 1, 'text'], ['stale'], ['foreign']]], decision)

    monkeypatch.setattr(core, 'commit', reject)
    with pytest.raises(RuntimeError, match='conflict'), macro(page.undo_stack):
        page.undo_stack.push(cmd)
    assert core.head == head and project.cues[0].text == 'Line 0' and not seen
    assert disk_pair(path) == before and page.undo_stack.count() == count
    assert not {'cue_statuses', 'review_confirmations'}.intersection(project.studio_state)
    verify_export(project)


def test_review_macro_notifies_once_per_accepted_move(studio):
    page, project, core = studio
    seen = []
    cmd = AdoptReviewCandidateCommand(project, 'c0', 'new', '', resolve_review=False, text_applied=seen.append)
    with macro(page.undo_stack):
        page.undo_stack.push(cmd)
        assert not seen
    assert seen == ['new']
    page.undo_stack.undo()
    assert seen == ['new', 'Line 0']
    page.undo_stack.redo()
    assert seen == ['new', 'Line 0', 'new']
    verify_export(project)
    with reopen(write(page)) as (opened, writer):
        assert writer.head == core.head and opened.project.cues[0].text == 'new'


@pytest.mark.parametrize('blocked', ['undeclared', 'locked'])
def test_translation_refusal_rolls_back_entire_macro(studio, blocked):
    page, project, core = studio
    path = write(page)
    head, original, count = core.head, disk_pair(path), page.undo_stack.count()
    before = dict(translation_records=None, translations=None)
    record = st._record('new', 'Line 1', origin='manual')
    after = dict(translation_records=dict(st._empty_container(), records={'c1': record}), translations={'c1': 'new'})
    if blocked == 'locked':
        page.timeline.locked_speakers = ['translation']
    targets = ['c0'] if blocked == 'undeclared' else ['c1']
    cmd = ApplyTranslationSnapshotCommand(project, before, after, targets)
    scope = pytest.raises(ValueError, match='已变化') if blocked == 'undeclared' else nullcontext()
    with scope, macro(page.undo_stack):
        page.undo_stack.push(SetBilingualDisplayCommand(project, BilingualSettings(mode='bilingual')))
        page.undo_stack.push(cmd)
    assert not cmd.outcome['applied'] and core.head == head
    assert page.undo_stack.count() == count and page.undo_stack.isClean()
    assert disk_pair(path) == original and 'bilingual' not in project.studio_state
    assert 'translations' not in project.generation_metadata
    verify_export(project)
