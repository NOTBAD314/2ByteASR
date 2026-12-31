"""Speaker identity across track reconstruction and manual attribution."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.app.bunny_readback import assign
from twobyteasr.projects.speaker_organization import organization_command, speaker_edit_command
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
)
from twobyteasr.timeline.studio_commands import AssignSpeakerCommand
from twobyteasr.timeline.studio_track_delete import AddSubtitleTrackCommand, DeleteSubtitleTracksCommand


@pytest.fixture
def page():
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(StudioMedia('', duration_ms=6000),
                        speakers=[StudioSpeaker(f'S0{i}', f'voice{i}') for i in range(3)],
                        cues=[StudioCue(f'q{i}', i * 1000, i * 1000 + 700, f'line{i}', f'S0{i % 3}')
                              for i in range(6)])
    p.validate()
    p.render_settings['_cue_domain'] = 'timeline'
    p.studio_state['speaker_track_order'] = ['S02', 'S00', 'S01']
    def noop(*args, **kwargs):
        pass
    return SimpleNamespace(app=app, project=p, _speaker_structure_changed=None,
                           _populate_speakers=noop, ensure_active_subtitle_renderer=noop,
                           timeline=SimpleNamespace(selected_track_header=None, reindex_project=noop,
                                                    setFocus=noop, update=noop))


def state(p):
    ids = [s.id for s in p.speakers]
    assert len(set(ids)) == len(ids)
    assert all(c.speaker_id in ids for c in p.cues)
    return (deepcopy(p.speakers), list(p.studio_state['speaker_track_order']),
            [(c.id, c.speaker_id, c.text) for c in p.cues])


@pytest.mark.parametrize('removed', [['S01'], ['S01', 'S02']])
def test_track_reconstruction_owns_its_history(page, tmp_path, removed):
    p = page.project
    stack = QUndoStack()
    expected = [state(p)]
    stack.push(AssignSpeakerCommand(p, ['q1'], 'S00'))
    expected.append(state(p))
    stack.push(DeleteSubtitleTracksCommand(p, removed))
    expected.append(state(p))
    for _ in range(2):
        stack.push(AddSubtitleTrackCommand(page))
        expected.append(state(p))
    for i in [3, 2, 1, 0, 1, 2, 3, 4, 2, 1, 4]:
        stack.setIndex(i)
        assert state(p) == expected[i]
        assert state(load_project(save_project(p, tmp_path / 'walk.2byteproj'))) == expected[i]


@pytest.mark.parametrize('reopen', [False, True])
def test_merged_id_not_recycled_and_manual_line_survives_restore(page, tmp_path, reopen):
    p = page.project
    p.studio_state['subtitle_track_visibility'] = {'S01': False}
    speaker_edit_command(p, {'S01'}, target='S00').redo()
    if reopen:
        page.project = p = load_project(save_project(p, tmp_path / 'group.2byteproj'))
    target, cmd = assign(page, p.cues[1], 'Guest')
    assert target.id == 'S03'
    cmd.redo()
    assert p.cues[1].speaker_id == 'S03'
    assert p.studio_state['subtitle_track_visibility'].get(target.id, True)
    cmd.undo()
    assert p.cues[1].speaker_id == 'S00'
    cmd.redo()
    restore = organization_command(p, {'S00'}, 'restore')
    restore.redo()
    assert p.cues[1].speaker_id == 'S03' and p.cues[4].speaker_id == 'S01'
    assert {s.id:s.name for s in p.speakers}['S01'] == 'voice1'
    assert state(load_project(save_project(p, tmp_path / 'new.2byteproj'))) == state(p)
    restore.undo()
    assert p.cues[1].speaker_id == 'S03' and p.cues[4].speaker_id == 'S00'


@pytest.mark.parametrize('field,value', [
    ('subtitle_track_visibility', {'S03':False}),
    ('locked_speakers', ['S03']),
    ('speaker_labels', {'S03':False}),
    ('caption_ripple_disabled_speakers', ['S03']),
])
def test_orphan_settings_do_not_attach_to_new_identity(page, field, value):
    page.project.studio_state[field] = deepcopy(value)
    target, _ = assign(page, page.project.cues[0], 'Guest')
    assert target.id == 'S04'
    assert page.project.studio_state[field] == value


def test_nested_merges_and_explicit_assignment(page):
    p = page.project
    speaker_edit_command(p, {'S01'}, target='S00').redo()
    speaker_edit_command(p, {'S00'}, target='S02').redo()
    target, _ = assign(page, p.cues[0], 'Guest')
    assert target.id == 'S03'
    existing, cmd = assign(page, p.cues[0], 'voice2')
    assert existing.id == 'S02' and cmd is None


def test_free_gap_and_reserved_aliases_are_project_local(page):
    p = page.project
    p.generation_metadata['speaker_organization'] = {
        'current_speaker_ids': {'S03':'S02'}, 'cue_origins': {'q0':'S04'},
        'original_speakers': {'S06':{'id':'S06'}}}
    p.generation_metadata['speaker_names'] = {'entries':{'S07':{'name':'Past'}}}
    target, _ = assign(page, p.cues[0], 'Guest')
    assert target.id == 'S05'
