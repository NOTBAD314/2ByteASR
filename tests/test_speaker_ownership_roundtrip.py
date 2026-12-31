"""Restoration tracks the last intentional assignment across editorial groups."""
from types import SimpleNamespace
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication
from twobyteasr.projects.studio_project import (
    SubtitleProject, StudioMedia, StudioCue, StudioSpeaker, load_project, save_project,
)
from twobyteasr.projects.speaker_organization import BACKGROUND, organization_command, speaker_edit_command
from twobyteasr.timeline.studio_commands import AssignSpeakerCommand, split_cue_command
from twobyteasr.timeline.studio_track_delete import AddSubtitleTrackCommand

APP = QApplication.instance() or QApplication([])


def sample():
    p = SubtitleProject(StudioMedia('', duration_ms=6000), speakers=[
        StudioSpeaker(k, name=k) for k in 'ABC'], cues=[
        StudioCue('a', 100, 900, 'alpha', 'A'),
        StudioCue('b', 1000, 3000, 'beta', 'B'),
        StudioCue('c', 3200, 4500, 'gamma', 'C')])
    p.validate()
    p.render_settings['_cue_domain'] = 'timeline'
    p.studio_state['speaker_track_order'] = ['C', 'B', 'A']
    return p


def owners(p):
    return {c.text: c.speaker_id for c in p.cues}


def group(p, mode):
    if mode == 'merge':
        return speaker_edit_command(p, {'B'}, target='A')
    return organization_command(p, {'B'}, mode)


@pytest.mark.parametrize('mode,target', [('merge', 'A'), ('background', BACKGROUND)])
def test_split_persists_and_restores_only_the_group(mode, target, tmp_path):
    p = sample()
    group(p, mode).redo()
    split_cue_command(p, 'b', 2000, 'be', 'ta').redo()
    right = next(c for c in p.cues if c.text == 'ta')
    split_cue_command(p, right.id, 2500, 't', 'a').redo()
    p = load_project(save_project(p, tmp_path / 'group.2byteproj'))
    prior = owners(p)
    cmd = organization_command(p, {target}, 'restore')
    cmd.redo()
    assert owners(p) == {'alpha':'A', 'be':'B', 't':'B', 'a':'B', 'gamma':'C'}
    cmd.undo()
    assert owners(p) == prior
    cmd.redo()
    assert owners(load_project(save_project(p, tmp_path / 'restored.2byteproj'))) == owners(p)


@pytest.mark.parametrize('mode', ['background', 'merge'])
def test_manual_owner_survives_regroup(mode):
    p = sample()
    group(p, 'background').redo()
    organization_command(p, {BACKGROUND}, 'restore').redo()
    assign = AssignSpeakerCommand(p, {'b'}, 'C')
    assign.redo()
    if mode == 'merge':
        speaker_edit_command(p, {'C'}, target='A').redo()
    else:
        organization_command(p, {'C'}, 'background').redo()
    organization_command(p, {'A' if mode == 'merge' else BACKGROUND}, 'restore').redo()
    assert owners(p) == {'alpha':'A', 'beta':'C', 'gamma':'C'}


def test_nested_merge_keeps_earliest_ungrouped_owner():
    p = sample()
    group(p, 'merge').redo()
    speaker_edit_command(p, {'A'}, target='C').redo()
    organization_command(p, {'C'}, 'restore').redo()
    assert owners(p) == {'alpha':'A', 'beta':'B', 'gamma':'C'}


def test_right_half_given_away_is_not_reclaimed():
    p = sample()
    group(p, 'merge').redo()
    split_cue_command(p, 'b', 2000, 'be', 'ta').redo()
    right = next(c for c in p.cues if c.text == 'ta')
    AssignSpeakerCommand(p, {right.id}, 'C').redo()
    organization_command(p, {'A'}, 'restore').redo()
    assert owners(p)['ta'] == 'C'
    organization_command(p, {'C'}, 'background').redo()
    organization_command(p, {BACKGROUND}, 'restore').redo()
    assert owners(p)['ta'] == 'C'


def test_unrelated_id_is_not_a_split():
    p = sample()
    group(p, 'merge').redo()
    p.cues.append(StudioCue('b-split-12345678', 5000, 5500, 'new', 'A'))
    organization_command(p, {'A'}, 'restore').redo()
    assert owners(p)['new'] == 'A'


def test_merge_does_not_lend_its_history_to_track_add(tmp_path):
    p = sample()
    noop = lambda *args, **kwargs: None
    page = SimpleNamespace(project=p, _populate_speakers=noop,
        ensure_active_subtitle_renderer=noop,
        timeline=SimpleNamespace(selected_track_header=None, reindex_project=noop,
                                 setFocus=noop, update=noop))
    stack = QUndoStack()
    stack.push(group(p, 'merge'))
    stack.push(AddSubtitleTrackCommand(page))
    stack.setIndex(0)
    assert [s.id for s in p.speakers] == list('ABC')
    stack.setIndex(1)
    assert [s.id for s in p.speakers] == ['A', 'C']
    stack.setIndex(2)
    assert len({s.id for s in p.speakers}) == len(p.speakers) == 3
    assert load_project(save_project(p, tmp_path / 'redo.2byteproj')).speakers == p.speakers

@pytest.mark.parametrize('mode', ['merge','background'])
def test_split_the_left_again(mode):
    p=sample()
    group(p,mode).redo()
    split_cue_command(p,'b',2000,'be','ta').redo()
    split_cue_command(p,'b',1500,'b','e').redo()
    organization_command(p,{'A' if mode=='merge' else BACKGROUND},'restore').redo()
    assert [c.speaker_id for c in p.cues if 1000<=c.start_ms<3000]==['B']*3


def test_subsequent_batch_merge():
    p=sample()
    group(p,'merge').redo()
    organization_command(p,{'A'},'merge','C').redo()
    organization_command(p,{'C'},'restore').redo()
    assert owners(p)=={'alpha':'A','beta':'B','gamma':'C'}


def test_preexisting_similar_id_never_belongs_to_a_group():
    p=sample()
    p.cues.insert(2,StudioCue('b-split-12345678',3000,3100,'extra','A'))
    group(p,'merge').redo()
    organization_command(p,{'A'},'restore').redo()
    assert owners(p)['extra']=='A'


def test_manual_move_while_parent_is_grouped():
    p=sample()
    group(p,'merge').redo()
    AssignSpeakerCommand(p,{'b'},'C').redo()
    organization_command(p,{'C'},'background').redo()
    organization_command(p,{BACKGROUND},'restore').redo()
    assert owners(p)['beta']=='C'


@pytest.mark.parametrize('key,locked',[('locked_speakers','A'),('locked_speakers','B'),('locked_cue_ids','b')])
def test_merge_preflight(key,locked):
    from twobyteasr.timeline.caption_locks import command_blocked
    p=sample()
    cmd=group(p,'merge')
    p.studio_state[key]=[locked]
    assert command_blocked(p,cmd)


def test_correct_after_background_before_restore():
    p = sample()
    group(p, 'background').redo()
    AssignSpeakerCommand(p, {'b'}, 'C').redo()
    organization_command(p, {'C'}, 'background').redo()
    organization_command(p, {BACKGROUND}, 'restore').redo()
    assert owners(p)['beta'] == 'C'


@pytest.mark.parametrize('role', ['game', 'merge:A'])
def test_role_command_recovers_split_and_undo(role):
    from twobyteasr.recognition.speaker_recovery import (
        apply_candidate_roles, candidate_snapshot, load_candidate_snapshot,
    )
    from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand
    p = sample()
    p.generation_metadata['speaker_recovery'] = candidate_snapshot([
        dict(speaker=c.speaker_id, start=c.start_ms / 1000, end=c.end_ms / 1000, text=c.text)
        for c in p.cues], source='filetrans')

    def change(value):
        result = apply_candidate_roles(p, load_candidate_snapshot(p), [('B', value)])
        cmd = SetCandidateRoleCommand(p, result)
        cmd.redo()
        assert not cmd.error
        return cmd

    change(role)
    split_cue_command(p, 'b', 2000, 'be', 'ta').redo()
    before = owners(p)
    cmd = change('unconfirmed')
    assert owners(p)['be'] == owners(p)['ta'] == 'B'
    cmd.undo()
    assert owners(p) == before
    cmd.redo()
    assert owners(p)['be'] == owners(p)['ta'] == 'B'
