"""A second highlight comes from the recording with the edits made in the first."""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_speaker_set_aside_comes_back_in_place import film, rows
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_history_returns_to_every_step import head, workspace
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.subtitle_rules import subtitle_translation as translation
from twobyteasr.timeline.studio_caption_timeline import KEY, STASH_KEY
from twobyteasr.timeline.studio_commands import AssignSpeakerCommand, SetCueFieldsCommand, SetCueTranslationCommand
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command

APP = QApplication.instance() or QApplication([])


def recording():
    project = film()
    for cue in project.cues:
        cue.evidence_refs = ['e']
        receipt = project.studio_state[KEY]['instances'][cue.id]
        receipt.update(evidence_refs=['e'], source_path='D:/rec.flv', source_cue_id=cue.id)
        receipt['words'][0]['observation'] = 'measured ' + cue.id
    return project


def snapshot(project):
    return copy.deepcopy((
        rows(project), translation.read_records(project), project.asr_evidence,
        project.studio_state.get('manual_caption_text'), project.studio_state.get(STASH_KEY),
        [(cue.id, cue.evidence_refs, cue.original_text) for cue in project.cues],
    ))


def first(project):
    return generate_edit_command(project, [pick('A1', 4000, 13_000), pick('A2', 20_500, 24_000)])


def second(project):
    return generate_edit_command(project, [pick('B', 28_000, 48_000)])


@pytest.mark.parametrize('reopen_between_cuts', [False, True])
def test_recut_speaker_edit_manual_clear_and_evidence_survive_history_and_disk(tmp_path, reopen_between_cuts):
    project = recording()
    initial = snapshot(project)
    page, stack = workspace(project)
    stack.push(first(project))
    assert [cue.text for cue in project.cues] == ['看这边', '我们开始', '下说话']
    stack.push(AssignSpeakerCommand(project, ['pass1', 'pass2'], 'GUEST'))
    stack.push(SetCueFieldsCommand(project, 'pass1', {'text': '手工修订'}, '改稿'))
    stack.push(SetCueTranslationCommand(project, 'pass1', 'edited by hand'))
    stack.push(SetCueTranslationCommand(project, 'pass2', ''))
    edited = snapshot(project)
    if reopen_between_cuts:
        project = load_project(save_project(project, tmp_path / 'A.2byteproj'))
        page, stack = workspace(project)
        assert snapshot(project) == edited
    position_a = head(project)
    stack.push(second(project))
    cut = snapshot(project)
    position_b = head(project)
    assert [row[:6] for row in cut[0]] == [
        ('guest1', 2000, 2750, '没问题', 'GUEST', 'line guest1'),
        ('pass3', 16_000, 17_000, '走了再见', 'PASSER', 'line pass3')]
    assert {row['cue']['id'] for row in cut[4]['entries']} == {'host1', 'host2', 'pass1', 'pass2'}
    if reopen_between_cuts:
        project = load_project(save_project(project, tmp_path / 'B.2byteproj'))
        page, stack = workspace(project)
        assert snapshot(project) == cut
    stack.push(restore_full_sequence_command(project))
    full = snapshot(project)
    position_full = head(project)
    assert full[4] is None and full[2] == initial[2] and full[5] == initial[5]
    assert full[3] == {'pass1': '手工修订'}
    for before, after in zip(initial[0], full[0], strict=True):
        key = before[0]
        assert before[:3] == after[:3]
        if key == 'pass1':
            assert after[3:6] == ('手工修订', 'GUEST', 'edited by hand')
        elif key == 'pass2':
            assert after[3:] == ('等一下说话', 'GUEST', None, before[-1])
            assert full[1][key]['cleared'] is True
        else:
            assert after == before and full[1][key] == initial[1][key]
        assert full[1][key] == (edited if key in ('pass1', 'pass2') else initial)[1][key]
        receipt = project.studio_state[KEY]['instances'][key]
        assert receipt['source_cue_id'] == key and receipt['evidence_refs'] == ['e']
        if key != 'pass1':
            assert receipt['words'][0]['observation'] == 'measured ' + key
    stack.undo()
    assert snapshot(project) == cut
    stack.redo()
    assert snapshot(project) == full
    project = load_project(save_project(project, tmp_path / 'full.2byteproj'))
    assert snapshot(project) == full and restore_full_sequence_command(project) is None
    page, stack = workspace(project)
    for target, expected in ((position_b, cut), (position_a, edited), (position_full, full)):
        assert stack.checkout(target)
        assert snapshot(project) == expected


def test_editing_only_a_slice_does_not_replace_the_hidden_prefix(tmp_path):
    project = recording()
    first(project).redo()
    SetCueFieldsCommand(project, 'pass2', {'text': '再聊'}, '改稿').redo()
    SetCueTranslationCommand(project, 'pass2', 'talk later').redo()
    second(project).redo()
    project = load_project(save_project(project, tmp_path / 'edited.2byteproj'))
    restore_full_sequence_command(project).redo()
    assert [row[:6] for row in rows(project) if row[0] == 'pass2'] == [
        ('pass2', 20_000, 21_250, '等一再聊', 'PASSER', 'talk later')]
    assert project.studio_state['manual_caption_text']['pass2'] == '等一再聊'
    assert project.studio_state[KEY]['instances']['pass2']['evidence_refs'] == ['e']


def pieces(project):
    generate_edit_command(project, [pick('left', 19_000, 20_500), pick('right', 20_750, 26_000)]).redo()
    assert [cue.text for cue in project.cues] == ['等一', '说话']
    return project.cues[1]


@pytest.mark.parametrize('value', ['revised', ''])
@pytest.mark.parametrize('again', [False, True])
def test_translation_on_a_later_piece_replaces_the_shared_parent_record(value, again, tmp_path):
    project = recording()
    right = pieces(project)
    SetCueTranslationCommand(project, right.id, value).redo()
    edited = snapshot(project)
    step = generate_edit_command(project, [pick('B', 19_000, 26_000)]) if again else restore_full_sequence_command(project)
    step.redo()
    assert translation.read_records(project)['pass2'] == edited[1][right.id]
    assert project.generation_metadata['translations'].get('pass2') == (value or None)
    assert right.id not in translation.read_records(project)
    after = snapshot(project)
    step.undo()
    assert snapshot(project) == edited
    step.redo()
    assert snapshot(project) == after
    if again:
        restore_full_sequence_command(project).redo()
    project = load_project(save_project(project, tmp_path / 'whole.2byteproj'))
    assert translation.read_records(project)['pass2'] == edited[1][right.id]


def test_hand_moved_piece_changes_its_own_clock():
    project = recording()
    right = pieces(project)
    SetCueFieldsCommand(project, right.id, {'start_ms': 1750, 'end_ms': 2250}, '移动字幕').redo()
    second(project).redo()
    restore_full_sequence_command(project).redo()
    restored = next(row for row in rows(project) if row[0] == 'pass2')
    assert restored[1:4] == (20_000, 21_500, '等一下说话')
    assert [word[1] for word in restored[-1]] == [20_000, 20_250, 20_500, 21_000, 21_250]


def test_deleted_piece_does_not_come_back_in_place_of_the_hidden_words():
    from twobyteasr.timeline.studio_commands import delete_cues_command
    project = recording()
    right = pieces(project)
    delete_cues_command(project, [right.id]).redo()
    second(project).redo()
    restore_full_sequence_command(project).redo()
    assert [cue.text for cue in project.cues if cue.id == 'pass2'] == ['等一下']


@pytest.mark.parametrize('key', ['locked_speakers', 'subtitle_track_locks'])
def test_a_locked_caption_lane_does_not_follow_another_highlight(key):
    project = recording()
    first(project).redo()
    project.studio_state[key] = ['PASSER']
    before = rows(project, 'PASSER')
    second(project).redo()
    assert rows(project, 'PASSER') == before
    restore_full_sequence_command(project).redo()
    assert rows(project, 'PASSER') == before
    assert restore_full_sequence_command(project) is None
    del project.studio_state[key]
    restore_full_sequence_command(project).redo()
    assert rows(project, 'PASSER') == rows(recording(), 'PASSER')


@pytest.mark.parametrize('disabled_at_start', [False, True])
def test_ripple_disabled_keeps_display_until_explicit_return_to_full(disabled_at_start):
    project = recording()
    if disabled_at_start:
        project.studio_state['caption_ripple_disabled_speakers'] = ['PASSER']
    first(project).redo()
    project.studio_state['caption_ripple_disabled_speakers'] = ['PASSER']
    before = rows(project, 'PASSER')
    second(project).redo()
    assert rows(project, 'PASSER') == before
    restore_full_sequence_command(project).redo()
    assert rows(project, 'PASSER') == rows(recording(), 'PASSER')


def test_an_ignored_speaker_can_be_the_only_one_missing_from_a_cut(tmp_path):
    from tests.test_a_speaker_set_aside_comes_back_in_place import give, OWN
    project = recording()
    before = rows(project)
    give(project, ('PASSER', 'ignore'))
    generate_edit_command(project, [pick('early', 0, 32_000)]).redo()
    give(project, ('PASSER', OWN))
    assert [row[0] for row in rows(project, 'PASSER')] == ['pass1', 'pass2']
    project = load_project(save_project(project, tmp_path / 'only-hidden.2byteproj'))
    restore_full_sequence_command(project).redo()
    assert rows(project) == before


def test_repeated_cut_keeps_original_evidence_when_an_edit_no_longer_aligns():
    from twobyteasr.recognition.cue_word_alignment import cue_words
    project = recording()
    original = copy.deepcopy(project.studio_state[KEY]['instances']['pass1']['words'])
    first(project).redo()
    SetCueFieldsCommand(project, 'pass1', {'text': '手工修订'}, '改稿').redo()
    generate_edit_command(project, [pick('same_line', 4500, 9000)]).redo()
    restore_full_sequence_command(project).redo()
    cue = next(cue for cue in project.cues if cue.id == 'pass1')
    assert cue.text == '手工修订' and not cue_words(project, cue)[0]
    assert project.studio_state[KEY]['instances']['pass1']['words'] == original


def test_an_edited_suffix_does_not_leak_into_a_cut_of_only_the_prefix(tmp_path):
    project = recording()
    first(project).redo()
    SetCueFieldsCommand(project, 'pass2', {'text': '本人改过'}, '改稿').redo()
    generate_edit_command(project, [pick('B', 19_000, 20_500)]).redo()
    assert rows(project)[0][3] == '等一'
    assert rows(project)[0][-1] == [('等', 1000, 1250), ('一', 1250, 1500)]
    project = load_project(save_project(project, tmp_path / 'altered.2byteproj'))
    generate_edit_command(project, [pick('C', 20_500, 21_500)]).redo()
    assert rows(project)[0][3] == '本人改过' and rows(project)[0][-1] == []
    restore_full_sequence_command(project).redo()
    assert next(c.text for c in project.cues if c.id == 'pass2') == '等一本人改过'


def test_a_deleted_track_keeps_its_name_and_colour_until_a_later_cut_needs_it(tmp_path):
    from tests.test_a_speaker_set_aside_comes_back_in_place import people
    from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand
    project = recording()
    original = people(project)
    first(project).redo()
    DeleteSubtitleTracksCommand(project, {'PASSER'}).redo()
    generate_edit_command(project, [pick('B', 28_000, 31_000)]).redo()
    assert 'PASSER' not in people(project)
    project = load_project(save_project(project, tmp_path / 'later.2byteproj'))
    step = restore_full_sequence_command(project)
    step.redo()
    assert people(project) == original and [row[0] for row in rows(project, 'PASSER')] == ['pass2', 'pass3']
    step.undo()
    assert 'PASSER' not in people(project)
    step.redo()
    assert people(project) == original


def test_hidden_speaker_keeps_their_film_across_two_ripples_and_reopen(tmp_path):
    """The current writer logs each edit once and does not overwrite the source arrangement."""
    from tests.test_a_speaker_set_aside_comes_back_in_place import give, OWN
    from tests.test_captions_set_aside_follow_the_film import long_film, named
    from tests.test_managed_recognition_project_20261207 import opened
    from twobyteasr.timeline import caption_revision
    from twobyteasr.timeline.set_aside_captions import FILM, KEY as EDITS
    from twobyteasr.timeline.studio_edit_sequence import caption_projection_sequence
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

    def film_of(p):
        sequence = caption_projection_sequence(p)
        return [(s.source_path or sequence.source_path, s.source_in_ms, s.source_out_ms,
                 s.timeline_in_ms, s.timeline_out_ms) for s in sequence.segments]

    reference = long_film(tmp_path / 'reference.2byteproj')
    project = long_film(tmp_path / 'hidden.2byteproj')
    before = film_of(project)
    give(project, ('S01', 'ignore'))
    project = opened(save_project(project, tmp_path / 'away.2byteproj'))
    steps = []
    for ranges in ([(20_000, 23_000)], [(700, 900), (60_000, 61_000), (90_500, 99_000)]):
        ripple_ranges_command(reference, ranges).redo()
        assert caption_revision.available(project) is not None
        step = ripple_ranges_command(project, ranges)
        step.redo()
        steps.append(step)
    for step in reversed(steps):
        step.undo()
    assert film_of(project) == before
    for step in steps:
        step.redo()
    project = opened(save_project(project, tmp_path / 'trimmed.2byteproj'))
    assert FILM not in project.generation_metadata['speaker_recovery']
    assert [edit['ranges'] for edit in project.studio_state[EDITS]['edits']] == [
        [[20_000, 23_000]], [[700, 900], [60_000, 61_000], [90_500, 99_000]]]
    assert film_of(project) == film_of(reference) != before
    give(project, ('S01', OWN))
    actual = [row for row in named(project) if row[4] == 'S01']
    assert actual and actual == [row for row in named(reference) if row[4] == 'S01']
    assert FILM not in project.generation_metadata['speaker_recovery']


def test_new_recognition_has_no_previous_hidden_speaker_clock():
    from tests.test_a_speaker_set_aside_comes_back_in_place import give
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.recognition.recognition_input import attach_timeline_result, capture_recognition_snapshot
    from twobyteasr.timeline.set_aside_captions import FILM, KEY as EDITS
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

    project = recording()
    give(project, ('PASSER', 'ignore'))
    ripple_ranges_command(project, [(8000, 10_000), (25_000, 28_000)]).redo()
    source = recording()
    heard = SubtitleProject(StudioMedia('D:/mix.wav', duration_ms=55_000),
                            cues=source.cues, speakers=source.speakers, asr_evidence=source.asr_evidence)
    recognised = attach_timeline_result(heard, capture_recognition_snapshot(project))
    assert FILM not in recognised.generation_metadata.get('speaker_recovery', {})
    assert EDITS not in recognised.studio_state
    assert project.studio_state[EDITS]['edits'][0]['ranges'] == [[8000, 10_000], [25_000, 28_000]]


def test_a_rewritten_span_is_not_duplicated_by_disjoint_excerpts():
    project = recording()
    first(project).redo()
    SetCueFieldsCommand(project, 'pass2', {'text': '本人改过'}, '改稿').redo()
    generate_edit_command(project, [pick('B', 20_500, 20_750), pick('C', 21_000, 21_500)]).redo()
    assert [cue.text for cue in project.cues] == ['本人改过']
    restore_full_sequence_command(project).redo()
    assert next(c.text for c in project.cues if c.id == 'pass2') == '等一本人改过'


@pytest.mark.parametrize('side', ['left', 'right'])
def test_explicit_clear_survives_rejoining_two_manually_translated_pieces(tmp_path, side):
    project = recording()
    right = pieces(project)
    SetCueTranslationCommand(project, 'pass2', 'first half').redo()
    SetCueTranslationCommand(project, right.id, 'second half').redo()
    SetCueTranslationCommand(project, right.id if side == 'right' else 'pass2', '').redo()
    restore_full_sequence_command(project).redo()
    project = load_project(save_project(project, tmp_path / 'clear.2byteproj'))
    record = translation.read_records(project)['pass2']
    assert record['cleared'] and not record['text']
    assert not project.generation_metadata['translations'].get('pass2')
    assert {'first half', 'second half', 'line pass2'} <= {r['text'] for r in record['previous']}
