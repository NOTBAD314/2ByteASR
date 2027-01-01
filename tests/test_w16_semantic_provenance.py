"""Studio commands and persistence, including copies, old drafts and real task receipts."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, asdict, replace
from fractions import Fraction
from random import Random

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_highlight_recut_state import recording
from tests.test_highlights_make_the_cut_they_promise import pick
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.subtitle_rules import subtitle_translation as translations
from twobyteasr.timeline.clip_speed import clip_speed_command, clip_timing_command
from twobyteasr.timeline.media_clipboard import capture, paste_command
from twobyteasr.timeline.semantic_provenance import (
    EditMapping, FrameGrid, SemanticCue, SemanticTimeline, SourceEvidence, SourceIndex,
    SourceSpan, Use, Word, source_span_for,
)
from twobyteasr.timeline.studio_caption_timeline import KEY
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import AssignSpeakerCommand, SetCueFieldsCommand, SetCueTranslationCommand
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, delete_selection_command

APP = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def no_paid_replay(monkeypatch):
    from twobyteasr.providers import ai_providers

    def unexpected(*args, **kwargs):
        pytest.fail('a re-cut attempted to issue a paid request')
    monkeypatch.setattr(translations, 'translate', unexpected)
    monkeypatch.setattr(translations, '_call_provider', unexpected)
    monkeypatch.setattr(ai_providers, 'provider_for_stage', unexpected)


def copies(project, keys='ABC', left=4000, right=8000):
    return generate_edit_command(project, [pick(k, left, right) for k in keys])


def reopen(project, tmp_path, name='draft'):
    return load_project(save_project(project, tmp_path / (name + '.2byteproj')))


def visible(project):
    records = translations.read_records(project)
    return [(c.id, c.text, c.speaker_id, (records.get(c.id) or {}).get('text')) for c in project.cues]


def review(project):
    return {c.id: entry['needs_review'] for c in project.cues
            if (entry := project.studio_state[KEY]['instances'][c.id]).get('needs_review')}


def assert_whole(project):
    assert not review(project)
    idx = SourceIndex(project)
    for cue in project.cues:
        span = idx.span_for(cue)
        assert (span.start_ms, span.end_ms) == (5000, 5750)
        assert cue.evidence_refs == ['e']


def personalize(project):
    for k, cue in zip('ABC', project.cues, strict=True):
        SetCueFieldsCommand(project, cue.id, {'text': '手改' + k}, '改稿').redo()
        SetCueTranslationCommand(project, cue.id, '' if k == 'B' else 'revision-' + k).redo()
    AssignSpeakerCommand(project, [project.cues[-1].id], 'GUEST').redo()


def test_immutable_media_identity_and_independent_copy():
    obs = SourceEvidence('k', SourceSpan('asset', 100, 300, 'old.wav'), 'host', (Word('剑', 150, 240),))
    cue = SemanticCue(obs, '剑', '', ('剑',), 'host', 'noise', (100, 200), True)
    with pytest.raises(FrozenInstanceError):
        obs.span.path = 'changed'
    assert obs.span == replace(obs.span, path='relocated.wav')
    assert obs.span != replace(obs.span, media_id='same-name-different-asset')
    timeline = SemanticTimeline([cue])
    uses = [Use(EditMapping(str(i), obs.span, i*300, 300)) for i in range(3)]
    uses[2] = uses[2].revise(replace(cue, text='单独手改'))
    first, second, third = timeline.project_all(uses)
    assert first.cue.evidence is third.cue.evidence is obs
    assert first.cue.text == second.cue.text == '剑' and third.cue.text == '单独手改'
    assert all(c.cue.translation == '' for c in (first, second, third))
    assert (third.words[0].start_ms, third.words[0].end_ms) == (675, 810)
    assert third.key_times_ms == (600, 750)
    with pytest.raises(ValueError):
        timeline.project(uses[0].revise(replace(cue, evidence=replace(obs, speaker='intruder'))))
    with pytest.raises(ValueError):
        list(timeline.project_all([uses[0], uses[0]]))


@pytest.mark.parametrize('kind', ['negative', 'empty', 'zero-rate', 'freeze', 'clock', 'vfr'])
def test_reject_non_invertible_clocks(kind):
    with pytest.raises(ValueError):
        if kind == 'negative':
            SourceSpan('a', -1, 1)
        elif kind == 'empty':
            SourceSpan('a', 40, 40)
        elif kind == 'zero-rate':
            FrameGrid(Fraction(0))
        elif kind == 'freeze':
            EditMapping('h', SourceSpan('a',0,100),0,200,((0,0,'linear'),(100,0,'linear'),(200,2,'linear')))
        elif kind == 'clock':
            EditMapping('s', SourceSpan('a',0,100),0,200,((0,.2,'linear'),(200,2,'linear')))
        else:
            FrameGrid(pts_ms=(0, 19, 18))


def test_three_complete_uses_are_not_three_pieces_of_one_translation(tmp_path):
    p = recording()
    c = p.cues[1]
    c.appearance_override = {'color': '#BCFE12'}
    c.transform = {'caption_keys': {'x': [[0, 0, 'linear'], [111, 1, 'linear'], [750, 0, 'smooth']]}}
    p.studio_state.update(cue_statuses={'pass1': 'done'}, review_confirmations={'pass1': '2027-01-01'},
                          glossary_proofread_decisions={'pass1': [{'name': '月影剑', 'accepted': True}]})
    raw = deepcopy(p.asr_evidence)
    before = deepcopy(p.to_dict())
    step = copies(p)
    assert before == p.to_dict()
    stack = QUndoStack()
    stack.push(step)
    initial = deepcopy(p.to_dict())
    assert len(p.cues) == 3 and len(set(c.id for c in p.cues)) == 3
    for use in p.cues:
        assert p.studio_state['review_confirmations'][use.id] == '2027-01-01'
        assert p.studio_state['glossary_proofread_decisions'][use.id][0]['name'] == '月影剑'
        assert use.appearance_override == c.appearance_override and use.transform == c.transform
        assert translations.read_records(p)[use.id] == translations.read_records(p)['pass1']
    assert_whole(p)
    stack.undo()
    assert p.to_dict() == before
    stack.redo()
    assert p.to_dict() == initial
    personalize(p)
    versions = visible(p)
    assert len(set(r[1] for r in versions)) == 3
    assert translations.read_records(p)[versions[1][0]]['cleared']
    stack.push(copies(p, 'CAB'))
    assert visible(p) == [versions[2], versions[0], versions[1]]
    assert copies(p, 'CAB') is None
    stack.undo()
    assert visible(p) == versions
    stack.redo()
    generate_edit_command(p, [pick('elsewhere', 27500, 46500)]).redo()
    p = reopen(p, tmp_path)
    copies(p, 'BCA').redo()
    assert visible(p) == [versions[1], versions[2], versions[0]]
    assert translations.read_records(p)[versions[1][0]]['cleared']
    restore_full_sequence_command(p).redo()
    assert visible(p)[1] == versions[0]
    p = reopen(p, tmp_path, 'recording')
    copies(p).redo()
    assert visible(p) == versions and p.asr_evidence == raw
    assert_whole(p)


@pytest.mark.parametrize('how', ['first', 'middle', 'ripple', 'inside', 'first-word', 'one-side'])
def test_deleting_or_bisecting_one_use_never_spreads_another(tmp_path, how):
    p = recording()
    copies(p).redo()
    if how in ('first', 'middle', 'ripple'):
        personalize(p)
    expected = visible(p)
    if how in ('first', 'middle'):
        clip = sequence_of(p).segments[int(how == 'middle')]
        command = delete_selection_command(p, ClipSelection(video_ids={clip.id}))
    else:
        span = {'ripple': (4000, 8000), 'inside': (1250, 1500), 'first-word': (1150, 1550),
                'one-side': (850, 1300)}[how]
        command = ripple_ranges_command(p, [span])
    command.redo()
    after = visible(p)
    command.undo()
    assert visible(p) == expected
    command.redo()
    assert visible(p) == after
    p = reopen(p, tmp_path)
    restore_full_sequence_command(p).redo()
    assert visible(p)[1] == expected[0]
    copies(p).redo()
    assert visible(p) == expected
    assert_whole(p)


def test_independent_changes_to_two_retained_fragments_are_applied_at_their_source_offsets():
    p = recording()
    copies(p).redo()
    ripple_ranges_command(p, [(1250, 1500)]).redo()
    assert [c.text for c in p.cues[:2]] == ['看', '边']
    for cue, word in zip(p.cues[:2], ('看到', '里')):
        SetCueFieldsCommand(p, cue.id, {'text': word}, '确认').redo()
    restore_full_sequence_command(p).redo()
    assert p.cues[1].text == '看到这里'
    assert p.studio_state['manual_caption_text']['pass1'] == '看到这里'
    copies(p).redo()
    assert [c.text for c in p.cues] == ['看到这里', '看这边', '看这边']


@pytest.mark.parametrize('edge', [5150, 5350, 5500])
def test_real_cut_goes_to_review_then_recovers_before_copying(edge):
    p = recording()
    generate_edit_command(p, [pick('A', 4000, edge)]).redo()
    assert set(review(p)) == {'pass1'} and p.studio_state['cue_statuses']['pass1'] == 'issue'
    copies(p).redo()
    assert_whole(p)
    assert [r[-1] for r in visible(p)] == ['line pass1'] * 3
    assert not any(p.studio_state.get('cue_statuses', {}).get(c.id) == 'issue' for c in p.cues)


def test_partial_and_whole_are_independent_but_a_continuous_seam_is_whole():
    p = recording()
    generate_edit_command(p, [pick('short',4000,5350),pick('B',4000,8000)]).redo()
    assert len(p.cues) == 2 and set(review(p)) == {p.cues[0].id}
    assert visible(p)[1][-1] == 'line pass1'
    generate_edit_command(p, [pick('left',4000,5350), pick('right',5350,8000)]).redo()
    assert [c.text for c in p.cues] == ['看这边'] and not review(p)


def test_continuous_razor_does_not_steal_the_second_clip_name():
    p = recording()
    copies(p).redo()
    personalize(p)
    a, b, c = visible(p)
    generate_edit_command(p, [pick('head', 0, 4000)] + [pick(k, 4000, 8000) for k in 'CAB']).redo()
    assert visible(p)[1:] == [c, a, b]


@pytest.mark.parametrize('following', [0, 12000])
def test_exact_word_end_belongs_to_the_previous_clip(following):
    p = recording()
    a, b = pick('A', 4000, 5750), pick('B', following, following + 4000)
    generate_edit_command(p, [a, b]).redo()
    generate_edit_command(p, [a, b, pick('C', 4000, 5750)]).redo()
    kept = [c for c in p.cues if c.text == '看这边']
    assert len(kept) == 2 and not review(p)
    for cue in kept:
        assert cue_words(p, cue)[0][-1].end_ms == cue.end_ms


def test_detached_display_time_never_reassigns_source_audio():
    p = recording()
    receipt = p.studio_state[KEY]['instances']['pass1']
    receipt.update(source_start_ms=5000, source_end_ms=5750)
    SetCueFieldsCommand(p, 'pass1', {'start_ms': 30000, 'end_ms': 30750}, '移动字幕').redo()
    span = source_span_for(p, next(c for c in p.cues if c.id == 'pass1'))
    assert (span.start_ms, span.end_ms) == (5000, 5750)
    copies(p).redo()
    assert_whole(p)
    assert [[w.start_ms-c.start_ms for w in cue_words(p,c)[0]] for c in p.cues] == [[0,250,500]] * 3


def test_locked_instance_refuses_an_ambiguous_recapture_without_mutation():
    p = recording()
    copies(p).redo()
    personalize(p)
    p.studio_state['locked_cue_ids'] = [p.cues[1].id]
    before = deepcopy(p.to_dict())
    with pytest.raises(ValueError, match='锁定'):
        copies(p, 'CBA')
    assert p.to_dict() == before


def test_clipboard_and_drag_copy_keep_the_source_and_the_captured_edit(tmp_path):
    p = recording()
    copies(p, 'A').redo()
    p.studio_state.update(review_confirmations={'pass1':'2027-01-01'},
                          glossary_proofread_decisions={'pass1': [{'name':'月影剑'}]})
    sel = ClipSelection(video_ids={p.video_tracks[0].clips[0].id})
    saved = capture(p, sel)
    assert not sel.cue_ids
    SetCueFieldsCommand(p, 'pass1', {'text':'修订版'}, '改稿').redo()
    SetCueTranslationCommand(p, 'pass1', 'Second').redo()
    copy_selection_command(p, sel, 4000).redo()
    other = paste_command(p, saved, 8000)
    other.redo()
    assert [row[1:] for row in visible(p)] == [('修订版','PASSER','Second'),('修订版','PASSER','Second'),
                                             ('看这边','PASSER','line pass1')]
    assert {c.id for c in p.cues} == set(p.studio_state['glossary_proofread_decisions'])
    assert_whole(p)
    expected = visible(p)
    cmd = clip_edit_command(p, 'V1', 'move', clip_id=next(iter(other.copied_selection.video_ids)), start=15000)
    cmd.redo()
    assert p.cues[-1].start_ms == 16000
    assert_whole(p)
    cmd.undo()
    p = reopen(p, tmp_path)
    copies(p, 'XYZ', right=7999).redo()
    assert visible(p) == expected


def test_trimming_through_an_authored_line_keeps_a_single_review_item(tmp_path):
    p = recording()
    before = visible(p)
    cmd = clip_edit_command(p,'V1','trim',clip_id=p.video_tracks[0].clips[0].id,start=5375,end=60000)
    cmd.redo()
    assert set(review(p)) == {'pass1'} and p.cues[0].start_ms == 5375
    cmd.undo()
    assert visible(p) == before and not review(p)
    cmd.redo()
    p = reopen(p, tmp_path)
    restore_full_sequence_command(p).redo()
    assert visible(p) == before and not review(p)


@pytest.mark.parametrize('speed', [1.7, 2.75, 'linear', 'smooth'])
def test_recut_after_speed_restores_word_and_authored_animation_clocks(tmp_path, speed):
    p = recording()
    motion = {'caption_keys': {'x': [[0,0,'linear'],[111,1,'linear'],[750,0,'smooth']]},
              'language_layers': {'en': {'keyframes': {'opacity': [[0,0,'linear'],[635,1,'smooth']]}}}}
    p.cues[1].transform = deepcopy(motion)
    if isinstance(speed, str):
        for at in (20000, 40000):
            clip = p.video_tracks[0].clips[-1]
            clip_edit_command(p, 'V1', 'split', clip_id=clip.id, time_ms=at).redo()
        clips = [('V1', clip.id) for clip in p.video_tracks[0].clips]
        clip_timing_command(p, clips, speed_curve=(.5, 2, speed)).redo()
    else:
        clip_speed_command(p, 'V1', p.video_tracks[0].clips[0].id, speed).redo()
    p = reopen(p, tmp_path)
    copies(p).redo()
    assert_whole(p)
    assert len(p.cues) == 3
    for c in p.cues:
        assert c.transform == motion
        assert [w.start_ms - c.start_ms for w in cue_words(p, c)[0]] == [0, 250, 500]
    restore_full_sequence_command(p).redo()
    assert p.cues[1].transform == motion


def test_real_timeline_recognition_cannot_replace_reviewed_text_with_the_previous_project(tmp_path):
    from twobyteasr.timeline.caption_source_receipts import initialize_recognition_receipts
    p = recording()
    p.generation_metadata['timeline_recognition'] = dict(
        sequence=sequence_of(p).to_dict(), fingerprint='task', cue_ids=[c.id for c in p.cues],
        original_cues=[asdict(c) for c in p.cues], original_speakers=[asdict(s) for s in p.speakers])
    initialize_recognition_receipts(p, p)
    SetCueFieldsCommand(p, 'pass1', {'text':'人工批准的名字'}, '改稿').redo()
    SetCueTranslationCommand(p,'pass1','the confirmed name').redo()
    copies(p).redo()
    assert [c.text for c in p.cues] == ['人工批准的名字']*3
    p = reopen(p, tmp_path)
    restore_full_sequence_command(p).redo()
    assert p.cues[1].text == '人工批准的名字'
    assert visible(p)[1][-1] == 'the confirmed name'
    assert p.studio_state['manual_caption_text']['pass1'] == p.cues[1].text


def test_random_order_on_real_document_has_stable_instances_and_no_extra_request(tmp_path):
    p = recording()
    copies(p).redo()
    personalize(p)
    expected = dict(zip('ABC', visible(p)))
    rng = Random(16341)
    stack = QUndoStack()
    for i in range(96):
        names = rng.sample('ABC', rng.randrange(1,4))
        cmd = copies(p, names, left=4000 + i)
        if cmd is not None:
            before = visible(p)
            stack.push(cmd)
            stack.undo()
            assert visible(p) == before
            stack.redo()
        assert visible(p) == [expected[k] for k in names]
        assert_whole(p)
        if i % 24 == 23:
            stack.clear()
            p = reopen(p, tmp_path, f'cut-{i}')


@pytest.mark.parametrize('edited', ['translation', 'clear', 'style'])
@pytest.mark.parametrize('disk', [True, False])
def test_return_after_only_translation_or_style_changed_keeps_the_current_manuscript(tmp_path, edited, disk):
    from tests.test_timeline_recognition_input import project as create_montage
    from twobyteasr.recognition.recognition_input import attach_timeline_result, capture_recognition_snapshot
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject

    montage = create_montage.__wrapped__(tmp_path)
    incoming = SubtitleProject(StudioMedia(''), cues=[StudioCue('original',2100,2900,'识别后的新稿')])
    if edited == 'clear':
        translations.set_manual(incoming, 'original', 'A prior translation')
    p = attach_timeline_result(incoming, capture_recognition_snapshot(montage))
    if edited == 'style':
        p.cues[0].appearance_override = {'font_size':48}
    else:
        SetCueTranslationCommand(p, 'original', '' if edited == 'clear' else 'An approved translation').redo()
    if disk:
        p = reopen(p, tmp_path)
    before = visible(p)
    cmd = restore_full_sequence_command(p)
    cmd.redo()
    assert p.cues[0].text == '识别后的新稿'
    assert (p.cues[0].start_ms, p.cues[0].end_ms) == (20100, 20900)
    if edited == 'style':
        assert p.cues[0].appearance_override['font_size'] == 48
    elif edited == 'clear':
        assert translations.read_records(p)['original']['cleared']
    else:
        assert visible(p)[0][-1] == 'An approved translation'
    cmd.undo()
    assert visible(p) == before


def test_cut_and_paste_moves_the_use_once_then_copies_it(tmp_path):
    from tests.w16_document_benchmark import document
    from twobyteasr.projects.document_read import read_cue_by_id

    p = document(96)
    snap = capture(p, ClipSelection(video_ids={p.video_tracks[0].clips[0].id}))
    delete_selection_command(p, snap.selection).redo()
    moved = paste_command(p, snap, 120000)
    moved.redo()
    assert moved.copied_selection.cue_ids == {'line0'}
    moved.undo()
    moved.redo()
    SetCueFieldsCommand(p, 'line0', {'text':'剪切粘贴后手改'}, '确认').redo()
    SetCueTranslationCommand(p, 'line0', 'Only surviving copy').redo()
    second = paste_command(p, snap, 123000)
    second.redo()
    key, = second.copied_selection.cue_ids
    assert key != 'line0' and read_cue_by_id(p, key).text == '月影剑 0'
    p = reopen(p, tmp_path)
    restore_full_sequence_command(p).redo()
    assert read_cue_by_id(p, 'line0').text == '剪切粘贴后手改'
    assert translations.read_records(p)['line0']['text'] == 'Only surviving copy'


@pytest.mark.parametrize('start_delta, end_delta', [(89,89),(-84,131),(72,-61)])
def test_display_handles_are_per_use_and_do_not_replace_audio_spans(tmp_path, start_delta, end_delta):
    p = recording()
    copies(p).redo()
    key = p.cues[1].id
    SetCueFieldsCommand(p, key, {'start_ms':5000+start_delta, 'end_ms':5750+end_delta}, '调整显示').redo()
    expected = [w['start_ms'] - 4000 for w in p.studio_state[KEY]['instances'][key]['words']]
    generate_edit_command(p, [pick('end', 25000, 45000)]).redo()
    p = reopen(p, tmp_path)
    copies(p, 'BAC').redo()
    assert [(c.start_ms,c.end_ms) for c in p.cues] == [
        (1000+start_delta,1750+end_delta),(5000,5750),(9000,9750)]
    assert_whole(p)
    assert [w['start_ms'] for w in p.studio_state[KEY]['instances'][key]['words']] == expected


def test_confirmed_machine_receipt_and_term_word_overrides_travel_with_each_use(tmp_path):
    p = recording()
    bank = translations.records_of(p)
    bank['pass1'].update(origin='ai', model='completed-provider', provider='fixture',
                         request_id='already-paid', context_sha='frozen-context', status='done')
    paid = deepcopy(bank['pass1'])
    p.studio_state['term_word_overrides'] = {'pass1': dict(
        text='看这边', alignment_provenance='case_only', words=[
            dict(text=char,start_ms=5000+n*250,end_ms=5250+n*250) for n,char in enumerate('看这边')])}
    copies(p).redo()
    copies(p,'CBA').redo()
    p = reopen(p,tmp_path)
    for c in p.cues:
        assert translations.read_records(p)[c.id] == paid
        assert translations.statuses(p)[c.id] == 'done'
        override = p.studio_state['term_word_overrides'][c.id]
        assert [w['start_ms']-c.start_ms for w in override['words']] == [0,250,500]
    restore_full_sequence_command(p).redo()
    assert translations.read_records(p)['pass1'] == paid
    assert p.studio_state['term_word_overrides']['pass1']['words'][0]['start_ms'] == 5000


@pytest.mark.parametrize('remove', [0,1,2])
def test_deleting_a_caption_only_does_not_reassign_a_siblings_edit(tmp_path, remove):
    from twobyteasr.timeline.studio_commands import delete_cues_command

    p = recording()
    copies(p).redo()
    personalize(p)
    saved = visible(p)
    delete_cues_command(p,{p.cues[remove].id}).redo()
    restore_full_sequence_command(p).redo()
    if remove == 0:
        assert all(not c.text.startswith('手改') for c in p.cues)
    else:
        assert visible(p)[1] == saved[0]
    p = reopen(p,tmp_path)
    copies(p, 'BCA').redo()
    assert visible(p) == [saved[i] for i in (1,2,0) if i != remove]
