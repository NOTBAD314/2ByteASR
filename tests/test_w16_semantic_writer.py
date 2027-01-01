"""Full-document and indexed commands must agree with both Studio history writers."""
import pytest

from tests.test_w16_semantic_provenance import copies, recording
from tests.writer_desk import Desk, needs_writer
from twobyteasr.projects.document_read import read_cues, read_value
from twobyteasr.timeline.media_clipboard import capture, paste_command
from twobyteasr.timeline.semantic_provenance import SourceIndex
from twobyteasr.timeline.studio_caption_timeline import KEY
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, SetCueTranslationCommand
from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, delete_selection_command


def desk_for(tmp_path, monkeypatch, rust, project):
    if rust:
        needs_writer()
        monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    return Desk(project.to_dict(), tmp_path / 'reviewed.2byteproj', rust=rust)


def snapshot(desk):
    p = desk.project
    idx = SourceIndex(p)
    translations = read_value(p, 'generation_metadata', 'translations', {})
    records = (read_value(p, 'generation_metadata', 'translation_records') or {}).get('records', {})
    manual = read_value(p, 'studio_state', 'manual_caption_text', {})
    rows = []
    for c in read_cues(p):
        span = idx.span_for(c)
        rows.append((c.id, c.text, c.start_ms, c.end_ms, c.speaker_id, translations.get(c.id),
                     bool((records.get(c.id) or {}).get('cleared')), manual.get(c.id),
                     span and (span.media_id, span.start_ms, span.end_ms)))
        if desk.rust:
            row = desk.session.client.request('get', id='cue:' + c.id)
            assert (row['text'], row['start'], row['end'], row['track']) == (c.text, c.start_ms, c.end_ms, c.speaker_id)
    return rows


@pytest.mark.parametrize('rust', [False, True], ids=['classic', 'rust'])
def test_duplicate_after_approval_one_history_step_across_disk(tmp_path, monkeypatch, rust):
    desk = desk_for(tmp_path, monkeypatch, rust, recording())
    try:
        desk.push(copies)
        key = snapshot(desk)[-1][0]
        desk.push(lambda p: SetCueFieldsCommand(p, key, {'text': '仅改第三份'}, '改稿'))
        desk.push(lambda p: SetCueTranslationCommand(p, key, ''))
        changed = snapshot(desk)
        assert changed[-1][6:8] == (True, '仅改第三份')
        first = desk.head
        desk.push(lambda p: copies(p, 'CAB'))
        moved, second = snapshot(desk), desk.head
        assert moved[0][0] == key and moved[0][5:8] == (None, True, '仅改第三份')
        desk.stack.undo()
        assert snapshot(desk) == changed
        desk.stack.redo()
        assert snapshot(desk) == moved
        desk.push(lambda p: ripple_ranges_command(p, [(0,4000)]))
        shorter, cut = snapshot(desk), desk.head
        assert len(shorter) == 2
        desk.save()
        desk.reopen()
        assert snapshot(desk) == shorter
        for head, rows in ((first, changed), (second, moved), (cut, shorter)):
            assert desk.stack.checkout(head)
            assert snapshot(desk) == rows
        desk.push(restore_full_sequence_command)
        assert len(snapshot(desk)) == 6
        desk.push(copies)
        assert snapshot(desk) == changed
    finally:
        desk.close()


@pytest.mark.parametrize('rust', [False, True], ids=['classic', 'rust'])
@pytest.mark.parametrize('method', ['clipboard', 'drag'])
def test_local_clip_copy_persists_one_cue_and_all_its_receipts(tmp_path, monkeypatch, rust, method):
    p = recording()
    original = p.video_tracks[0].clips[0]
    clip_edit_command(p, 'V1', 'split', clip_id=original.id, time_ms=4000).redo()
    p.studio_state['manual_caption_text'] = {'host1': p.cues[0].text}
    p.studio_state['review_confirmations'] = {'host1': '2027-01-01'}
    p.studio_state['cue_statuses'] = {'host1': 'done'}
    p.studio_state['glossary_proofread_decisions'] = {'host1': [{'decision': 'approved'}]}
    desk = desk_for(tmp_path, monkeypatch, rust, p)
    try:
        saved = snapshot(desk)
        initial = desk.head
        selection = ClipSelection(video_ids={original.id})
        if method == 'clipboard':
            data = capture(desk.project, selection)
            desk.push(lambda p: paste_command(p, data, 60_000))
        else:
            desk.push(lambda p: copy_selection_command(p, selection, 60_000))
        copied = snapshot(desk)
        assert copied[:-1] == saved
        assert len(copied) == 7 and copied[-1][2] == 61_000
        assert copied[-1][5:] == saved[0][5:]
        key = copied[-1][0]
        assert key != 'host1'
        for name in ('manual_caption_text','review_confirmations','cue_statuses','glossary_proofread_decisions'):
            table = read_value(desk.project, 'studio_state', name)
            assert table['host1'] == table[key], name
        proof = read_value(desk.project, 'studio_state', KEY)['instances'][key]
        assert proof['words'][0]['start_ms'] == 61_000
        new = desk.head
        desk.stack.undo()
        assert snapshot(desk) == saved
        desk.stack.redo()
        assert snapshot(desk) == copied
        clip_id = desk.project.video_tracks[0].clips[-1].id
        desk.push(lambda p: clip_edit_command(p, 'V1', 'move', clip_id=clip_id, start=62_000))
        relocated = snapshot(desk)
        assert relocated[-1][2] == 63_000 and relocated[-1][5:] == saved[0][5:]
        shifted = desk.head
        desk.push(lambda p: delete_selection_command(p, ClipSelection(video_ids={clip_id})))
        assert snapshot(desk) == saved
        desk.stack.undo()
        assert snapshot(desk) == relocated
        desk.save()
        desk.reopen()
        assert snapshot(desk) == relocated
        for head, rows in ((initial, saved), (new, copied), (shifted, relocated)):
            assert desk.stack.checkout(head)
            assert snapshot(desk) == rows
    finally:
        desk.close()


def test_permutation_of_equal_text_is_one_guarded_row_splice():
    from twobyteasr.projects.edit_journal import changes
    from twobyteasr.projects.edit_journal_replay import replay_step

    a, b, c = [dict(id=k, text='一样的回答', start_ms=i*1000, end_ms=i*1000+900) for i,k in enumerate('abc')]
    before, after, delta = [a,b,c], [c,a,b], []
    changes(before, after, ['cues'], delta)
    assert delta == [[['cues'], before, after, 0]]
    for reverse, rows in ((True, after), (False, before)):
        shifted = {'cues': [dict(id='other', text='外部编辑'), *rows]}
        with pytest.raises(ValueError, match='已在历史之外改变'):
            replay_step(shifted, delta, reverse)
        assert shifted['cues'][1:] == rows
        changed = {'cues': [*rows[:1], dict(rows[1], text='另一处手改'), *rows[2:]]}
        with pytest.raises(ValueError):
            replay_step(changed, delta, reverse)
        assert changed['cues'][1]['text'] == '另一处手改'


@pytest.mark.parametrize('rust', [False, True], ids=['classic', 'rust'])
def test_real_ocr_ownership_and_human_adoption_across_reordered_instances(tmp_path, monkeypatch, rust):
    from dataclasses import asdict
    from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
    from twobyteasr.projects.project_snapshot import pin_edit
    from twobyteasr.recognition.evidence_graph import build_graph
    from twobyteasr.recognition.visual_glossary_bridge import VisualTerm
    from twobyteasr.studio import evidence_proofread_actions as review

    p = recording()
    cue = p.cues[1]
    cue.text = cue.original_text = '月影箭'
    row = p.studio_state[KEY]['instances'][cue.id]
    row['text'] = cue.text
    for word, char in zip(row['words'], cue.text):
        word['text'] = char
    p.generation_metadata['asr_nextgen'] = dict(picture=dict(
        terms=[asdict(VisualTerm('月影剑', 5000, 5750, .96, '装备'))]))
    entry = TermEntry('月影剑', ('月影箭',), category='装备', concept_id='sword')
    p.generation_metadata['terminology_snapshot'] = GlossarySnapshot(
        (GlossaryLibrary('gear', '装备库', '1', (entry,)),)).to_dict()
    desk = desk_for(tmp_path, monkeypatch, rust, p)
    try:
        desk.page._changed = lambda *args, **kwargs: None
        desk.push(copies)
        third = snapshot(desk)[-1][0]
        desk.push(lambda p: SetCueFieldsCommand(p, third, {'text':'我说的是月影箭'}, '指定读法'))
        before = snapshot(desk)
        graph = build_graph(pin_edit(desk.project)(), memory=False)
        writable = tuple(c for c in graph.cards if c.batchable)
        assert len(writable) == 2 and graph.for_cue(third)[0].protected
        for c in graph.cards:
            assert (c.original.start_ms,c.original.end_ms) == (5000,5750)
            assert c.frames[0].at_ms == 5000
        plan = review.planned_changes(desk.page,writable)
        assert len(plan) == 2 and review.adopt(desk.page,plan,review.revision(desk.page))
        approved = snapshot(desk)
        assert [r[1] for r in approved] == ['月影剑','月影剑','我说的是月影箭']
        assert [r[5] for r in approved] == [r[5] for r in before]
        desk.stack.undo()
        assert snapshot(desk) == before
        desk.stack.redo()
        assert snapshot(desk) == approved
        desk.push(lambda p: copies(p,'CAB'))
        desk.save()
        desk.reopen()
        after = snapshot(desk)
        assert [row[0] for row in after] == [third,approved[0][0],approved[1][0]]
        assert [row[1] for row in after] == ['我说的是月影箭','月影剑','月影剑']
        assert [row[7] for row in after] == [row[1] for row in after]
        assert not any(c.batchable for c in build_graph(pin_edit(desk.project)(),memory=False).cards)
    finally:
        desk.close()
