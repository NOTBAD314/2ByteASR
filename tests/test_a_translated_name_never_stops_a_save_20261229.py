"""``tr()`` gives a ``str`` of its own kind, which ``marshal`` refuses. Once such a name stands in the project or in
its edit history, a long history held packed must not make saving stricter than it is for a short one."""
import json

import pytest

from tests.test_a_history_jump_keeps_the_cut_mark import app  # noqa: F401
from tests.test_a_long_history_stays_packed_20261229 import autosave, save, shown
from tests.test_history_returns_to_every_step import workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.i18n import TranslatedText, tr
from twobyteasr.projects import edit_journal
from twobyteasr.projects.document_read import StudioState, read_records_only, state_copy
from twobyteasr.projects.project_snapshot import copy_json_value
from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker, save_project
from twobyteasr.projects.studio_runtime_state import _json_snapshot
from twobyteasr.projects.subtitle_import import SubtitleImportPlan
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand

KEY = edit_journal.KEY


def translated():
    name = tr('对齐歌词')
    assert type(name) is TranslatedText
    return name


def state(name):
    steps = {'long': {'parent': 'root', 'label': 'cut', 'delta': [[['cues', i, 'start_ms'], [i], [i+1]] for i in range(300)]},
             'short': {'parent': 'long', 'label': 'names', 'delta': [[['speakers', 0, 'name'], [], [name]]]}}
    held = StudioState({'speaker_roles': {'S00': name}}, edit_journal.compact_graph({'head': 'short', 'nodes': steps}))
    assert held.history is not None and isinstance(held.history['nodes']['long']['delta'], edit_journal.JournalRecords)
    return held, {'speaker_roles': {'S00': name}, KEY: {'head': 'short', 'nodes': steps}}


def test_a_copy_for_a_save_takes_it_and_shares_nothing():
    held, plain = state(translated())
    copied = copy_json_value(held)
    assert copied == plain == held
    copied['speaker_roles']['S00'] = 'another'
    copied[KEY]['nodes']['short']['delta'][0][2][0] = 'another'
    assert held == plain


@pytest.mark.parametrize('value', [lambda held: held, lambda held: held.history], ids=['state', 'history'])
def test_a_step_that_can_be_undone_still_refuses_it_by_name(value):
    with pytest.raises(TypeError, match='TranslatedText'):
        _json_snapshot(value(state(translated())[0]))
    held, plain = state('a plain name')
    assert _json_snapshot(held) == plain


def test_the_history_can_be_read_and_kept():
    held, plain = state(translated())
    assert state_copy(held)[KEY] == plain[KEY]


@pytest.mark.parametrize('cut_first', [True, False], ids=['a long history', 'a short one'])
def test_captions_of_a_track_with_such_a_name_are_saved(app, tmp_path, cut_first):  # noqa: F811
    project = recognised(13, 90)
    project.render_settings['_cue_domain'] = 'timeline'
    project = opened(save_project(project, tmp_path/'work.2byteproj'))
    page, stack = workspace(project)
    if cut_first:
        stack.push(ripple_ranges_command(project, [(5_000, 6_000)]))
        assert edit_journal.packed(project.studio_state.peek(KEY))
    plan = SubtitleImportPlan(speakers=[StudioSpeaker('lyrics', translated())])
    plan.tracks['lyrics'] = {'instance_id': 'one', 'role': 'lyrics'}
    plan.instances['one'] = {'kind': 'local_lyrics_alignment', 'range_ms': [200_000, 210_000]}
    plan.cues.append(StudioCue('sung', 200_000, 202_000, 'you and me', speaker_id='lyrics', original_text='you and me'))
    stack.push(ImportSubtitlesCommand(project, plan))
    stack.push(SetCueFieldsCommand(project, read_records_only(project)[7].id, {'text': 'other words'}, 'Edit subtitle'))
    before = shown(project)
    assert ('sung', 200_000, 202_000, 'you and me') in before

    content = autosave(page, tmp_path/'long.2byteproj')
    path = save(page, tmp_path/'long.2byteproj')
    history = json.loads(path.read_bytes())['studio_state'][KEY]
    assert content['studio_state'][KEY] == history and len(history['nodes']) == 2+cut_first
    assert {(cue['id'], cue['text']) for cue in content['cues']} == {(key, text) for key, _start, _end, text in before}
    again = opened(path)
    assert shown(again) == before
    assert [person.name for person in again.speakers if person.id == 'lyrics'] == [str(translated())]
    workspace(again)[1].checkout(next(key for key, node in history['nodes'].items() if node['parent'] == 'root'))
    assert ('sung' not in {row[0] for row in shown(again)}) is cut_first
