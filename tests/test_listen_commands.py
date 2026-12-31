"""智能听校的决定：每种决定改对文字、写对记录；锁定和过期拒绝；移动不丢字；撤销连同学习样本一起退回。"""
import json

import pytest

from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, load_project, save_project
from twobyteasr.subtitle_rules import listen_candidates as lc
from twobyteasr.timeline import listen_commands as cmd
from twobyteasr.timeline.studio_commands import MutationOrigin, SetCueFieldsCommand

DECISIONS = cmd.DECISIONS_KEY


def words(start, text, step=.25):
    return [dict(text=char, start=round(start+i*step, 3), end=round(start+(i+1)*step, 3)) for i, char in enumerate(text)]


def evidence_row(start, text, *, raw=None, **more):
    raw = raw or text
    return dict(start_ms=round(start*1000), end_ms=round(start*1000)+3000, text=text, speaker_id='S00',
                primary_source='api-primary',
                caption_arbitration=dict(provider_source=dict(raw_sentence_text=raw, timestamp_source='qwen31_native_word',
                                                              valid_word_times=words(start, raw)), **more))


def project(lines, *, final_words=(), rows=None):
    cues, evidence = [], {}
    for index, text in enumerate(lines):
        ref = f'segment:{index+1}'
        cues.append(StudioCue(f'c{index}', index*4000, index*4000+3000, text, evidence_refs=[ref]))
        evidence[ref] = (rows or {}).get(index) or evidence_row(index*4., text)
    p = SubtitleProject(StudioMedia('', duration_ms=len(lines)*4000), cues=cues)
    p.validate()
    p.asr_evidence = evidence
    p.generation_metadata = dict(
        language={'code': 'zh'}, models=dict(primary_asr_backend='api', qwen_asr_api_model='qwen3-asr-flash-filetrans'),
        media_identity=dict(path='D:/rec/a.mp4', size=10, mtime_ns=5, sha256='ab'*32),
        speech_coverage=dict(final_words=list(final_words)))
    return p


def entry(start, word, line, *, action='review', where='final_word', **more):
    return dict(start=start, end=start+.25, text=line, suffix=word, action=action, policy='tail-evidence-v3', where=where,
                signs=[], main=more.pop('main', dict(state='other')), facts=dict(voiced=.1, room=.4, no_onset=True),
                sound=dict(gain=-8.5, other=.3, heard=.0, near=.0), **more)


class Learning:
    """Stands in for glossary.listen_learning: keeps what it was told."""

    def __init__(self, fail=False):
        self.records, self.revoked, self.fail = [], [], fail

    def record(self, record, *, item, context):
        if self.fail:
            raise RuntimeError('store is broken')
        json.dumps(record, ensure_ascii=False)             # only plain data crosses the line
        self.records.append((record, item, context))
        return dict(sample_id='s-'+record['decision_id'][:6], learned=True, reason='stored')

    def revoke(self, decision_id):
        self.revoked.append(decision_id)
        return True

    def stats(self, context=None):
        return dict(confirmed_errors=len(self.records), confirmed_real=0, samples=len(self.records), model_samples=0,
                    updated_at='', version=1, shadow=None)


def tail_case():
    lines = ['保密协议，我。', '看一下这个文件', '好的没问题啊']
    p = project(lines, final_words=[entry(1.25, '我', lines[0]), entry(9.25, '啊', lines[2])])
    items = lc.build(p)
    first = next(item for item in items.items if item['cue_id'] == 'c0')
    last = next(item for item in items.items if item['cue_id'] == 'c2')
    return p, items, first, last


def text_of(p, cue_id):
    return next(c for c in p.cues if c.id == cue_id).text


def test_confirm_extra_removes_the_word_saves_the_decision_and_undoes_as_one_step():
    p, items, first, _last = tail_case()
    assert first['text'][slice(*first['span'])] == '我'
    learning = Learning()
    record = cmd.make_record(p, first, 'confirm_extra')
    assert record['decision'] == 'confirm_extra' and record['edit_intent'] == 'ASR_INSERTION'
    assert record['original_text'] == '保密协议，我。' and record['replacement_text'] == '保密协议。'
    assert record['learning_eligibility']['eligible'] and record['learning_eligibility']['scope']['acoustic']
    assert record['expected_revision']['cue_text_sha1'] == cmd.text_sha1('保密协议，我。')
    assert record['source_time'] == [1.25, 1.5] and record['clock'] == 'source' and record['made_by'] == 'user'
    assert record['evidence_ref'] == dict(item_id=first['id'], policy='tail-evidence-v3',
                                          primary_model='qwen3-asr-flash-filetrans', primary_version=None)
    result = cmd.apply(p, record, item=first, learning=learning)
    assert result.ok and result.code == 'applied' and result.learned['learned']
    assert text_of(p, 'c0') == '保密协议。'
    saved = p.studio_state[DECISIONS][first['id']]
    assert saved == dict(status='resolved', input_version=lc.text_version('保密协议。'), decision='confirm_extra',
                         decision_id=record['decision_id'], edit_intent='ASR_INSERTION', learned=True, made_by='user',
                         made_at=record['made_at'], heard=None, text_before='保密协议，我。', text_after='保密协议。')
    assert 'evidence' not in json.dumps(saved)             # the saved decision never carries the evidence
    assert p.studio_state['manual_caption_text']['c0'] == '保密协议。'      # a person's text: later passes keep it
    assert len(learning.records) == 1 and learning.records[0][0]['command'] == 'apply_listen_decision'
    assert learning.records[0][1] is first and learning.records[0][2]['project_id'] == str(p.project_id)
    items.refresh(p, ['c0'])
    assert first['state'] == 'done' and first['decision'] == record['decision_id'] and first['learn'] == 'learned'
    # 撤销：文字、已存决定和学到的样本一起退回。
    result.command.undo()
    assert text_of(p, 'c0') == '保密协议，我。' and first['id'] not in p.studio_state.get(DECISIONS, {})
    assert learning.revoked == [record['decision_id']]
    items.refresh(p, ['c0'])
    assert first['state'] == 'open' and first['span'] == [5, 6]
    result.command.redo()
    assert text_of(p, 'c0') == '保密协议。' and p.studio_state[DECISIONS][first['id']]['learned'] is True
    assert len(learning.records) == 2 and learning.records[1][0]['decision_id'] == record['decision_id']


def test_keep_puts_back_a_word_the_program_removed_and_plain_keep_changes_nothing():
    removed = dict(text='啊', start=9.25, end=9.5, evidence=dict(policy='tail-evidence-v3', where='final_word', signs=[],
                   main=dict(state='silent'), facts=dict(voiced=0., room=.5, no_voice=True)))
    rows = {2: evidence_row(8., '好的没问题', raw='好的没问题啊', recording_edit=dict(
        kind='remove_verified_tail', before='好的没问题啊', after='好的没问题', start=9.25, end=9.5,
        verified_by='tail-evidence-v3', evidence=removed['evidence'], words=[removed]))}
    lines = ['保密协议我', '看一下', '好的没问题']
    p = project(lines, rows=rows, final_words=[entry(1., '我', lines[0])])
    items = lc.build(p)
    gone = next(item for item in items.items if item['cue_id'] == 'c2')
    kept = next(item for item in items.items if item['cue_id'] == 'c0')
    assert gone['span'] == [5, 5] and gone['state'] == 'done' and gone['decision'] is None
    with pytest.raises(cmd.DecisionRefused):
        cmd.make_record(p, gone, 'move_next')              # a word that is not in the text cannot be moved
    record = cmd.make_record(p, gone, 'keep_spoken')
    assert record['replacement_text'] == '好的没问题啊' and record['edit_intent'] == 'ASR_CORRECT_KEEP'
    assert record['learning_eligibility']['scope']['protect'] is True
    assert cmd.apply(p, record, item=gone, learning=None).ok and text_of(p, 'c2') == '好的没问题啊'
    # 程序去掉的字，用户确认确实多了：文字不动，只记决定。
    p2 = project(lines, rows=rows)
    gone2 = next(item for item in lc.build(p2).items if item['cue_id'] == 'c2')
    confirm = cmd.make_record(p2, gone2, 'confirm_extra')
    assert confirm['replacement_text'] is None and cmd.apply(p2, confirm, item=gone2, learning=None).ok
    assert text_of(p2, 'c2') == '好的没问题' and p2.studio_state[DECISIONS][gone2['id']]['decision'] == 'confirm_extra'
    # 普通的「确实有说」：文字不变。
    plain = cmd.make_record(p, kept, 'keep_spoken')
    assert plain['replacement_text'] is None
    assert cmd.apply(p, plain, item=kept, learning=None).ok and text_of(p, 'c0') == '保密协议我'
    assert p.studio_state[DECISIONS][kept['id']]['input_version'] == lc.text_version('保密协议我')


@pytest.mark.parametrize('before, after, options, expected', [
    ('今天气温三十五度', '今天气温35度', {}, 'NUMBER_FORMAT'),
    ('好的 没问题', '好的，没问题。', {}, 'PUNCTUATION'),
    ('我们去看老伦警长', '我们去看劳伦警长', dict(glossary_terms=['劳伦警长']), 'TERMINOLOGY'),
    ('我们去看老伦', '我们去看劳伦', dict(term=True), 'TERMINOLOGY'),
    ('保密协议我', '保密协议', {}, 'ASR_INSERTION'),
    ('看一下文件', '我看一下文件', {}, 'ASR_DELETION'),
    ('他还整这一处', '他还整这一出', {}, 'ASR_SUBSTITUTION'),
    ('他还整这一出', '这段剪掉换成旁白', {}, 'CREATIVE_EDIT'),
    ('然后我我就走了', '然后我就走了', {}, None),
    ('好的没问题啊', '好的没问题', {}, None),
])
def test_a_hand_correction_is_classified_and_shown_before_saving(before, after, options, expected):
    found = cmd.classify_intent(before, after, **options)
    assert found['intent'] == expected
    if expected is None:
        assert found['choices'] == ('ASR_INSERTION', 'CREATIVE_EDIT')   # the UI asks: 没说 / 说了但我不要


def test_correct_needs_the_users_word_when_a_filler_was_dropped_and_never_learns_a_creative_edit():
    p, _items, _first, last = tail_case()
    with pytest.raises(cmd.DecisionRefused) as refused:
        cmd.make_record(p, last, 'correct', typed='好的没问题')
    assert refused.value.code == 'intent'
    with pytest.raises(cmd.DecisionRefused):
        cmd.make_record(p, last, 'correct', typed='好的没问题啊')        # nothing changed
    learning = Learning()
    creative = cmd.make_record(p, last, 'correct', typed='好的没问题', edit_intent='CREATIVE_EDIT')
    assert not creative['learning_eligibility']['eligible']
    assert cmd.apply(p, creative, item=last, learning=learning).ok and text_of(p, 'c2') == '好的没问题'
    assert learning.records == [] and p.studio_state[DECISIONS][last['id']]['learned'] is False
    said = cmd.make_record(p, last, 'correct', typed='好的没有问题', edit_intent='ASR_DELETION')
    assert cmd.apply(p, said, item=last, learning=learning).ok and len(learning.records) == 1


def test_the_three_decisions_that_never_learn_keep_the_text_and_call_nothing():
    for decision, intent, status in (('editing_choice', 'CREATIVE_EDIT', 'resolved'), ('unsure', 'UNKNOWN', 'resolved'),
                                     ('skip', 'SKIPPED', 'ignored')):
        p, items, first, _last = tail_case()
        learning = Learning()
        # 即使调用方硬塞一个可学习的意图，也不会带进记录。
        record = cmd.make_record(p, first, decision, edit_intent='ASR_INSERTION')
        assert record['edit_intent'] == intent and record['learning_eligibility'] == dict(
            eligible=False, scope={}, reason=record['learning_eligibility']['reason'])
        assert cmd.apply(p, record, item=first, learning=learning).ok
        assert text_of(p, 'c0') == '保密协议，我。' and learning.records == []
        saved = p.studio_state[DECISIONS][first['id']]
        assert saved['status'] == status and saved['learned'] is False and saved['edit_intent'] == intent
        items.refresh(p, ['c0'])
        assert first['state'] == ('skipped' if decision == 'skip' else 'done') and first['learn'] == 'excluded'
    # 剪辑需要可以带一次改写：改了文字，仍然不学习，来源不是会被自动记忆读取的 user_edit。
    p, _items, first, _last = tail_case()
    learning = Learning()
    record = cmd.make_record(p, first, 'editing_choice', typed='保密协议（此处消音）')
    result = cmd.apply(p, record, item=first, learning=learning)
    assert result.ok and text_of(p, 'c0') == '保密协议（此处消音）' and learning.records == []
    text_step = result.command.steps[0]
    assert isinstance(text_step, SetCueFieldsCommand) and text_step.origin is MutationOrigin.LISTEN_CHECK
    from twobyteasr.studio.adaptive_capture import _describe
    config = dict(mode='observe', learn=True, epoch=1)
    assert _describe(p, text_step, config) == [] and _describe(p, result.command, config) == []
    assert _describe(p, result.command.steps[-1], config) == []


def test_move_to_the_next_caption_keeps_every_character_and_moves_the_boundary_time():
    lines = ['保密协议，我。', '看一下这个文件', '好的']
    p = project(lines, final_words=[entry(1.25, '我', lines[0], main=dict(state='later'))])
    items = lc.build(p)
    item = next(i for i in items.items if i['cue_id'] == 'c0')
    before = ''.join(sorted(''.join(c.text for c in p.cues)))
    with pytest.raises(cmd.DecisionRefused):
        cmd.make_record(p, item, 'move_prev')              # nothing before the first caption / not at its head
    record = cmd.make_record(p, item, 'move_next')
    assert record['edit_intent'] == 'WORD_BOUNDARY' and record['neighbour_cue_id'] == 'c1'
    assert (record['replacement_text'], record['neighbour_replacement_text']) == ('保密协议。', '我看一下这个文件')
    assert record['learning_eligibility']['scope'] == dict(acoustic=False, boundary=True)
    assert record['timing'] == {'c0': [0, 1250], 'c1': [1250, 7000]}
    learning = Learning()
    result = cmd.apply(p, record, item=item, learning=learning)
    assert result.ok and result.boundary_moved
    assert [c.text for c in p.cues] == ['保密协议。', '我看一下这个文件', '好的']
    assert [(c.start_ms, c.end_ms) for c in p.cues] == [(0, 1250), (1250, 7000), (8000, 11000)]
    after = ''.join(sorted(''.join(c.text for c in p.cues)))
    assert after == before.replace('，', '', 1)             # only the pause mark left hanging before the word went
    assert learning.records[0][0]['edit_intent'] == 'WORD_BOUNDARY'
    result.command.undo()
    assert [c.text for c in p.cues] == lines and [(c.start_ms, c.end_ms) for c in p.cues][:2] == [(0, 3000), (4000, 7000)]
    assert learning.revoked == [record['decision_id']]
    result.command.redo()
    assert [c.text for c in p.cues] == ['保密协议。', '我看一下这个文件', '好的']


def test_move_to_the_previous_caption_and_a_word_inside_refuses():
    lines = ['保密协议', '吧，我看一下', '好的没问题']
    p = project(lines, final_words=[entry(4., '吧', lines[1], where='first_word'),
                                    entry(8.5, '没', lines[2], where='edge_word')])
    items = lc.build(p)
    head = next(i for i in items.items if i['cue_id'] == 'c1')
    inside = next(i for i in items.items if i['cue_id'] == 'c2')
    assert head['span'] == [0, 1]
    record = cmd.make_record(p, head, 'move_prev')
    assert (record['replacement_text'], record['neighbour_replacement_text']) == ('我看一下', '保密协议吧')
    assert record['timing'] == {'c0': [0, 4250], 'c1': [4250, 7000]}
    assert cmd.apply(p, record, item=head, learning=None).ok
    assert [c.text for c in p.cues] == ['保密协议吧', '我看一下', '好的没问题']
    for decision in ('move_prev', 'move_next'):
        with pytest.raises(cmd.DecisionRefused) as refused:
            cmd.make_record(p, inside, decision)
        assert '不能直接移' in str(refused.value)
    # 没有词级时间（范围是估的）：只移文字，时间不动。
    bare = SubtitleProject(StudioMedia('', duration_ms=9000), cues=[StudioCue('a', 0, 3000, '我们先走这'),
                                                                   StudioCue('b', 3200, 6000, '这边看一下')])
    bare.validate()
    repeated = next(i for i in lc.build(bare).items if i['kind'] == 'repeated')
    record = cmd.make_record(bare, repeated, 'move_next')
    assert 'timing' not in record
    result = cmd.apply(bare, record, item=repeated, learning=None)
    assert result.ok and not result.boundary_moved and [c.text for c in bare.cues] == ['我们先走', '这这边看一下']
    assert [(c.start_ms, c.end_ms) for c in bare.cues] == [(0, 3000), (3200, 6000)]


def test_a_word_the_program_moved_can_be_put_back_or_confirmed():
    rows = {0: evidence_row(0., '保密协议', raw='保密协议我')}
    lines = ['保密协议', '我看一下']
    moved_entry = entry(1., '我', '保密协议我', action='move')
    p = project(lines, rows=rows, final_words=[moved_entry])
    item = next(i for i in lc.build(p).items if i['evidence'].get('action') == 'move')
    assert item['cue_id'] == 'c0' and item['moved'] == dict(cue_id='c1', span=[0, 1])
    confirm = cmd.make_record(p, item, 'move_next')
    assert confirm['replacement_text'] is None and confirm['neighbour_cue_id'] is None
    back = cmd.make_record(p, item, 'move_prev')
    assert (back['replacement_text'], back['neighbour_replacement_text']) == ('保密协议我', '看一下')
    assert cmd.apply(p, back, item=item, learning=None).ok and [c.text for c in p.cues] == ['保密协议我', '看一下']
    p = project(lines, rows=rows, final_words=[moved_entry])
    item = next(i for i in lc.build(p).items if i['evidence'].get('action') == 'move')
    extra = cmd.make_record(p, item, 'confirm_extra')
    assert extra['replacement_text'] is None and extra['neighbour_replacement_text'] == '看一下'
    assert cmd.apply(p, extra, item=item, learning=None).ok and [c.text for c in p.cues] == ['保密协议', '看一下']


@pytest.mark.parametrize('lock', ['speaker', 'cue_ids', 'cue', 'neighbour'])
def test_a_locked_caption_or_track_refuses_and_changes_nothing(lock):
    lines = ['保密协议我', '看一下这个文件']
    p = project(lines, final_words=[entry(1., '我', lines[0])])
    if lock != 'neighbour':
        p.cues[1].speaker_id = 'S01'                       # a move never crosses speakers: that neighbour stays S00
    item = next(i for i in lc.build(p).items if i['cue_id'] == 'c0')
    decision = 'move_next' if lock == 'neighbour' else 'confirm_extra'
    record = cmd.make_record(p, item, decision)
    if lock == 'speaker':
        p.studio_state['locked_speakers'] = ['S00']
    elif lock == 'cue_ids':
        p.studio_state['locked_cue_ids'] = ['c0']
    elif lock == 'cue':
        p.cues[0].locked = True
    else:
        p.studio_state['locked_cue_ids'] = ['c1']
    learning = Learning()
    result = cmd.apply(p, record, item=item, learning=learning)
    assert not result.ok and result.code == 'locked' and '锁定' in result.message
    assert [c.text for c in p.cues] == lines and item['id'] not in p.studio_state.get(DECISIONS, {})
    assert learning.records == [] and result.command is None
    # 只记一个不改字的决定（确实有说 / 不确定 / 跳过）不动字幕，锁着也可以记。
    keep = cmd.make_record(p, item, 'keep_spoken')
    assert cmd.apply(p, keep, item=item, learning=None).ok and [c.text for c in p.cues] == lines


def test_a_record_made_before_the_caption_changed_is_refused_as_stale():
    p, _items, first, last = tail_case()
    record = cmd.make_record(p, first, 'confirm_extra')
    SetCueFieldsCommand(p, 'c0', {'text': '保密协议，我们。'}, '编辑原文').redo()
    learning = Learning()
    result = cmd.apply(p, record, item=first, learning=learning)
    assert not result.ok and result.code == 'stale' and text_of(p, 'c0') == '保密协议，我们。'
    assert learning.records == [] and first['id'] not in p.studio_state.get(DECISIONS, {})
    # 别处改过工程：带工程版本的记录也拒绝；不带版本的记录只看这一句的文字。
    strict = cmd.make_record(p, last, 'confirm_extra')
    loose = cmd.make_record(p, last, 'confirm_extra', check_revision=False)
    SetCueFieldsCommand(p, 'c1', {'text': '看一下这份文件'}, '编辑原文').redo()
    assert cmd.apply(p, strict, item=last, learning=None).code == 'stale'
    assert cmd.apply(p, loose, item=last, learning=None).ok and text_of(p, 'c2') == '好的没问题'
    # 移动：相邻那一句变了也算过期。
    lines = ['保密协议我', '看一下']
    q = project(lines, final_words=[entry(1., '我', lines[0])])
    item = next(i for i in lc.build(q).items if i['cue_id'] == 'c0')
    move = cmd.make_record(q, item, 'move_next', check_revision=False)
    q.cues[1].text = '看两下'
    assert cmd.apply(q, move, item=item, learning=None).code == 'stale' and q.cues[0].text == '保密协议我'
    gone = cmd.make_record(q, item, 'confirm_extra', check_revision=False)
    q.cues.pop(0)
    vars(q).pop('_studio_state_runtime', None)
    assert cmd.apply(q, gone, item=item, learning=None).code == 'missing'


def test_a_new_decision_replaces_the_old_sample_and_a_broken_store_never_stops_a_decision():
    p, _items, first, _last = tail_case()
    learning = Learning()
    keep = cmd.make_record(p, first, 'keep_spoken')
    assert cmd.apply(p, keep, item=first, learning=learning).ok
    again = cmd.make_record(p, first, 'unsure')
    second = cmd.apply(p, again, item=first, learning=learning)
    assert second.ok and learning.revoked == [keep['decision_id']] and len(learning.records) == 1
    assert p.studio_state[DECISIONS][first['id']]['decision'] == 'unsure'
    second.command.undo()                                   # the earlier decision and its sample come back
    assert p.studio_state[DECISIONS][first['id']]['decision_id'] == keep['decision_id']
    assert len(learning.records) == 2 and learning.records[1][0]['decision_id'] == keep['decision_id']
    broken = Learning(fail=True)
    p, _items, first, _last = tail_case()
    result = cmd.apply(p, cmd.make_record(p, first, 'confirm_extra'), item=first, learning=broken)
    assert result.ok and text_of(p, 'c0') == '保密协议。' and result.learned['learned'] is False
    assert result.learned['reason'].startswith('learning_failed')
    assert p.studio_state[DECISIONS][first['id']]['learned'] is False


def test_the_feature_works_while_the_learning_module_is_absent(monkeypatch):
    import builtins
    real = builtins.__import__

    def without(name, globals=None, locals=None, fromlist=(), level=0):
        if 'listen_learning' in name or (fromlist and 'listen_learning' in fromlist):
            raise ImportError('no learning module in this build')
        return real(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, '__import__', without)
    assert cmd._learning() is None and cmd.learning_stats() is None
    p, items, first, last = tail_case()
    result = cmd.apply(p, cmd.make_record(p, first, 'confirm_extra'), item=first)
    assert result.ok and result.learned == dict(sample_id=None, learned=False, reason='learning_absent')
    assert text_of(p, 'c0') == '保密协议。' and p.studio_state[DECISIONS][first['id']]['learned'] is False
    result.command.undo()
    assert text_of(p, 'c0') == '保密协议，我。'
    assert cmd.apply(p, cmd.make_record(p, last, 'keep_spoken'), item=last).ok
    items.refresh(p)
    assert last['state'] == 'done' and last['learn'] == 'excluded' and first['state'] == 'open'


def test_a_hundred_quick_decisions_leave_a_hundred_saved_decisions_and_one_learning_call_each():
    lines = [f'第{index}句话说完了啊' for index in range(100)]
    p = project(lines, final_words=[entry(index*4.+1.75, '啊', lines[index]) for index in range(100)])
    items = lc.build(p)
    assert len(items.items) == 100
    learning = Learning()
    names = ('confirm_extra', 'keep_spoken')
    for index, item in enumerate(list(items.items)):
        result = cmd.apply(p, cmd.make_record(p, item, names[index % 2]), item=item, learning=learning)
        assert result.ok
        items.refresh(p, [item['cue_id']])
    saved = p.studio_state[DECISIONS]
    assert len(saved) == 100 and len({value['decision_id'] for value in saved.values()}) == 100
    assert len(learning.records) == 100 and len({record['decision_id'] for record, _i, _c in learning.records}) == 100
    assert sum(1 for c in p.cues if c.text.endswith('啊')) == 50
    assert items.counts()['done'] == 100 and items.counts()['open'] == 0 and items.counts()['learned'] == 100


def test_decisions_survive_saving_and_reopening_with_the_same_item_ids(tmp_path):
    p, items, first, last = tail_case()
    assert cmd.apply(p, cmd.make_record(p, first, 'confirm_extra'), item=first, learning=Learning()).ok
    assert cmd.apply(p, cmd.make_record(p, last, 'skip'), item=last, learning=None).ok
    ids = sorted(item['id'] for item in items.items)
    path = tmp_path/'listen.2byteproj'
    save_project(p, path)
    again = load_project(path)
    rebuilt = lc.build(again)
    assert sorted(item['id'] for item in rebuilt.items) == ids
    assert rebuilt.by_id[first['id']]['state'] == 'done' and rebuilt.by_id[first['id']]['learn'] == 'learned'
    assert rebuilt.by_id[first['id']]['decision_name'] == 'confirm_extra' and rebuilt.by_id[first['id']]['span'] is None
    assert rebuilt.by_id[last['id']]['state'] == 'skipped'
    assert next(c for c in again.cues if c.id == 'c0').text == '保密协议。'
    saved = json.dumps(again.studio_state[DECISIONS], ensure_ascii=False)
    assert 'sound' not in saved and 'facts' not in saved   # decisions, not evidence, are what the project keeps


def test_the_document_command_is_plain_data_with_the_contract_fields():
    lines = ['保密协议，我。', '看一下这个文件']
    p = project(lines, final_words=[entry(1.25, '我', lines[0])])
    item = lc.build(p).items[0]
    record = cmd.make_record(p, item, 'move_next')
    command = cmd.to_document_command(record)
    assert json.loads(json.dumps(command, ensure_ascii=False)) == command
    assert command['command'] == 'apply_listen_decision' and command['schema_version'] == 1
    for key in ('decision_id', 'item_id', 'cue_id', 'neighbour_cue_id', 'expected_revision', 'original_text',
                'replacement_text', 'neighbour_original_text', 'neighbour_replacement_text', 'source_time', 'clock',
                'decision', 'edit_intent', 'learning_eligibility', 'evidence_ref', 'made_by', 'made_at', 'timing'):
        assert key in command
    assert command['edit_intent'] in cmd.EDIT_INTENTS and command['decision'] in cmd.DECISIONS
    command['timing']['c0'][1] = 0
    assert record['timing']['c0'][1] == 1250               # a copy: the caller cannot change the record through it
    with pytest.raises(ValueError):
        cmd.make_record(p, item, 'delete_everything')
    assert not cmd.apply(p, dict(record, decision='delete_everything')).ok


def test_a_stretch_without_a_caption_takes_what_was_said_as_a_new_caption():
    p = project(['你好', '再见'])
    gap = dict(id='listen:speech_gap::3200:g1/0', kind='speech_gap', group='missing', cue_id=None, prev_cue_id='c0',
               next_cue_id='c1', text='', span=None, suggestion=dict(action='insert', text='等一下'),
               reason=dict(code='gap_heard', params=dict(heard='等一下')), source_range=[3.2, 3.9], clock='timeline',
               media=dict(identity=None, lane=None), priority=200., evidence={}, state='open', decision=None)
    for decision in ('confirm_extra', 'keep_spoken', 'move_prev'):
        with pytest.raises(cmd.DecisionRefused):
            cmd.make_record(p, gap, decision)
    record = cmd.make_record(p, gap, 'correct', typed='等一下')
    assert record['edit_intent'] == 'ASR_DELETION' and record['cue_id'] is None and record['insert']['text'] == '等一下'
    learning = Learning()
    result = cmd.apply(p, record, item=gap, learning=learning)
    assert result.ok and [(c.start_ms, c.end_ms, c.text) for c in p.cues] == [
        (0, 3000, '你好'), (3200, 3900, '等一下'), (4000, 7000, '再见')]
    assert len(learning.records) == 1 and p.studio_state[DECISIONS][gap['id']]['decision'] == 'correct'
    result.command.undo()
    assert [c.text for c in p.cues] == ['你好', '再见'] and learning.revoked == [record['decision_id']]
    skipped = cmd.make_record(p, gap, 'skip')
    assert cmd.apply(p, skipped, item=gap, learning=None).ok and [c.text for c in p.cues] == ['你好', '再见']


def test_marking_a_normal_edit_as_a_recognition_fix_makes_one_sample_and_one_undo_step():
    p = project(['他还整这一处', '好的没问题啊'])
    # 普通编辑本身不产生样本。
    SetCueFieldsCommand(p, 'c0', {'text': '他还整这一出'}, '编辑原文').redo()
    learning = Learning()
    result = cmd.mark_recognition_fix(p, 'c0', '他还整这一处', learning=learning)
    assert result.ok and result.record['edit_intent'] == 'ASR_SUBSTITUTION' and result.record['marked'] is True
    assert (result.record['original_text'], result.record['replacement_text']) == ('他还整这一处', '他还整这一出')
    assert len(learning.records) == 1 and text_of(p, 'c0') == '他还整这一出'
    key = result.record['item_id']
    assert key.startswith('listen:suspect_word:c0:') and p.studio_state[DECISIONS][key]['learned'] is True
    result.command.undo()
    assert key not in p.studio_state.get(DECISIONS, {}) and learning.revoked == [result.record['decision_id']]
    assert text_of(p, 'c0') == '他还整这一出'                 # the mark is undone, the edit itself is another step
    SetCueFieldsCommand(p, 'c1', {'text': '好的没问题'}, '编辑原文').redo()
    with pytest.raises(cmd.DecisionRefused) as refused:
        cmd.mark_recognition_fix(p, 'c1', '好的没问题啊', learning=learning)
    assert refused.value.code == 'intent'
    creative = cmd.mark_recognition_fix(p, 'c1', '好的没问题啊', edit_intent='CREATIVE_EDIT', learning=learning)
    assert creative.ok and len(learning.records) == 1      # 说了但我不要: marked, never a sample
    with pytest.raises(cmd.DecisionRefused):
        cmd.mark_recognition_fix(p, 'c1', '好的没问题', learning=learning)


# ---------------------------------------------------------------- 复查（G2）证明过的错处，各留一条


def _live_samples():
    """The store's samples that still count, read straight from its file."""
    import sqlite3
    from twobyteasr.glossary.listen_samples import path_for_samples
    path = path_for_samples()
    if not path.exists():
        return []
    db = sqlite3.connect(f'file:{path.as_posix()}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in db.execute(
            'SELECT suspect,polarity,intent,decision,valid,decision_id FROM samples WHERE died IS NULL')]
    finally:
        db.close()


def test_a_one_character_row_points_at_its_own_place_not_at_the_first_copy():
    cues = [StudioCue('c0', 0, 3000, '啊你来了啊', evidence_refs=['segment:1', 'segment:2']),
            StudioCue('c1', 4000, 7000, '第二句话', evidence_refs=['segment:3'])]
    p = project(['x', 'y'])
    p.cues[:] = cues
    p.asr_evidence = {'segment:1': dict(evidence_row(0., '啊你来了'), end_ms=1000),
                      'segment:2': dict(evidence_row(1.02, '啊'), start_ms=1020, end_ms=1270),
                      'segment:3': evidence_row(4., '第二句话')}
    p.validate()
    items = lc.build(p)
    item = next(i for i in items.items if i['reason'].get('code') == 'one_char_row')
    assert item['source_range'] == [1.02, 1.27] and item['span'] == [4, 5]      # the 啊 that is heard, the last one
    assert cmd.make_record(p, item, 'confirm_extra')['replacement_text'] == '啊你来了'
    # 这一行被改过、那个位置上不再是这个字，而句子里有两个一样的字：不猜，不标，A 说明原因。
    p.cues[0].text = '啊啊你来了'
    items.refresh(p, ['c0'])
    assert item['span'] is None
    with pytest.raises(cmd.DecisionRefused) as refused:
        cmd.make_record(p, item, 'confirm_extra')
    assert '没有指明是哪个字' in str(refused.value)
    with pytest.raises(cmd.DecisionRefused):
        cmd.make_record(p, item, 'move_next')


def test_a_place_that_cannot_be_told_is_not_guessed():
    # 只知道大概时间：句子里只有一个这个字才算找到；有两个就不标。
    assert lc._locate('你来了啊', ('near', '啊', 0.0), False) == [3, 4]
    assert lc._locate('啊你来了啊', ('near', '啊', 0.0), False) is None
    assert lc._locate('啊你来了啊', ('near', '啊', 1.0), False) is None
    # 程序去掉的句尾字：这一行还是程序留下的样子（字放回这里），或者字已经放回原位；别的样子都不认。
    tail = ('tail', '啊', None, None, '好的没问题')
    assert lc._locate('好的没问题。', tail, True) == [5, 5]
    assert lc._locate('好的没问题啊。', tail, True) == [5, 6]
    assert lc._locate('好的没问啊。', tail, True) is None                 # 这个「啊」是用户后来写的另一个字
    head = ('head', '我', None, None, '看一下')
    assert lc._locate('看一下', head, True) == [0, 0]
    assert lc._locate('我看一下', head, True) == [0, 1]
    assert lc._locate('我想看一下', head, True) is None


def test_keep_after_the_users_own_delete_is_refused_and_points_to_undo():
    p, items, first, _last = tail_case()
    learning = Learning()
    assert cmd.apply(p, cmd.make_record(p, first, 'confirm_extra'), item=first, learning=learning).ok
    items.refresh(p, ['c0'])
    assert text_of(p, 'c0') == '保密协议。' and first['span'] is None
    with pytest.raises(cmd.DecisionRefused) as refused:
        cmd.make_record(p, first, 'keep_spoken')
    assert 'Ctrl+Z' in str(refused.value)
    # 字幕、保存的决定、样本三样说的是同一件事：这个字是多的。
    assert p.studio_state[DECISIONS][first['id']]['decision'] == 'confirm_extra'
    assert [r[0]['decision'] for r in learning.records] == ['confirm_extra'] and learning.revoked == []
    # 程序去掉、用户确认过的字不一样：「确实有说」真的把字放回去。
    removed = dict(text='啊', start=13.25, end=13.5)
    rows = {3: evidence_row(12., '好的没问题', raw='好的没问题啊', recording_edit=dict(
        kind='remove_verified_tail', before='好的没问题啊', after='好的没问题', start=13.25, end=13.5,
        verified_by='tail-evidence-v3', words=[removed]))}
    q = project(['今天去哪里', '我先看看这个', '然后把它拿过来', '好的没问题'], rows=rows)
    found = lc.build(q)
    item = next(i for i in found.items if i['cue_id'] == 'c3')
    assert cmd.apply(q, cmd.make_record(q, item, 'confirm_extra'), item=item, learning=None).ok
    found.refresh(q, ['c3'])
    assert cmd.apply(q, cmd.make_record(q, item, 'keep_spoken'), item=item, learning=None).ok
    assert text_of(q, 'c3') == '好的没问题啊'


def test_a_word_is_never_moved_into_another_speakers_caption():
    lines = ['保密协议，我。', '嗯嗯', '看一下这个文件']
    p = project(lines, final_words=[entry(1.25, '我', lines[0])])
    p.cues[1].speaker_id = 'S01'
    item = next(i for i in lc.build(p).items if i['cue_id'] == 'c0')
    with pytest.raises(cmd.DecisionRefused) as refused:
        cmd.make_record(p, item, 'move_next')
    assert '另一位说话人' in str(refused.value) and [c.text for c in p.cues] == lines
    lines = ['嗯嗯', '我保密协议', '看一下这个文件']
    p = project(lines, final_words=[entry(4.0, '我', lines[1], where='first_word')])
    p.cues[0].speaker_id = 'S01'
    item = next(i for i in lc.build(p).items if i['cue_id'] == 'c1')
    with pytest.raises(cmd.DecisionRefused) as refused:
        cmd.make_record(p, item, 'move_prev')
    assert '另一位说话人' in str(refused.value) and [c.text for c in p.cues] == lines


def test_a_program_moved_word_is_checked_in_the_next_caption_before_anything_is_cut():
    lines = ['保密协议。', '我看一下这个文件', '好的没问题啊']
    p = project(lines, final_words=[entry(1.25, '我', '保密协议，我。', action='move')])
    items = lc.build(p)
    item = next(i for i in items.items if i.get('moved'))
    p.cues[1].text = '嗯我看一下这个文件'                    # changed behind the list; the list was not refreshed
    for decision in ('confirm_extra', 'move_prev'):
        with pytest.raises(cmd.DecisionRefused) as refused:
            cmd.make_record(p, item, decision)
        assert refused.value.code == 'stale'
    assert [c.text for c in p.cues] == ['保密协议。', '嗯我看一下这个文件', '好的没问题啊']
    # 后一句只有这一个字：删掉或移回去都会留下一条空字幕，拒绝并说明。
    p.cues[1].text = '我。'
    items.refresh(p, None)
    for decision, said in (('confirm_extra', '空了'), ('move_prev', '空了')):
        with pytest.raises(cmd.DecisionRefused) as refused:
            cmd.make_record(p, item, decision)
        assert said in str(refused.value)
    assert text_of(p, 'c1') == '我。'


def test_a_correction_elsewhere_in_the_line_is_about_what_was_removed_not_about_the_items_word():
    from twobyteasr.glossary import listen_intent
    p, _items, _first, last = tail_case()
    assert last['text'][slice(*last['span'])] == '啊'
    typed = '没问题啊'                                       # 用户删掉的是「好的」，「啊」还在
    record = cmd.make_record(p, last, 'correct', typed=typed)
    learning = Learning()
    assert cmd.apply(p, record, item=last, learning=learning).ok
    sent_record, sent_item, _context = learning.records[-1]
    assert listen_intent.suspect_of(sent_record, sent_item)[0] == '好的'
    # 「啊」的位置和声音数值不进这条样本。
    assert sent_item['span'] is None and not ({'sound', 'vad', 'signs', 'main'} & set(sent_item['evidence']))
    assert listen_intent.features_of(sent_item) == listen_intent.features_of(dict(sent_item, evidence={}))
    # 改的正是这个字：位置和数值照常带上。
    q, _items, _first, last = tail_case()
    record = cmd.make_record(q, last, 'correct', typed='好的没问题', edit_intent='ASR_INSERTION')
    assert cmd.apply(q, record, item=last, learning=learning).ok
    sent_record, sent_item, _context = learning.records[-1]
    assert sent_item is last and listen_intent.suspect_of(sent_record, sent_item)[0] == '啊'


def test_a_long_cut_is_an_editing_change_by_default_on_the_screen_and_in_the_record():
    from twobyteasr.glossary import listen_learning
    found = cmd.classify_intent('看一下这个文件', '看')
    assert found['intent'] == 'CREATIVE_EDIT' == listen_learning.classify_correction('看一下这个文件', '看')['intent']
    assert 'ASR_INSERTION' in found['choices']               # 用户仍然可以自己选「没说」
    p, _items, _first, _last = tail_case()
    item = dict(id='listen:suspect_word:c1:4000:x', kind='suspect_word', cue_id='c1', prev_cue_id='c0', next_cue_id='c2',
                text='看一下这个文件', span=None, suggestion=dict(action='none', text=''), source_range=[4.0, 7.0],
                evidence={}, clock='source')
    record = cmd.make_record(p, item, 'correct', typed='看')
    assert record['edit_intent'] == 'CREATIVE_EDIT' and record['learning_eligibility']['eligible'] is False


def test_a_decision_whose_sound_was_not_checked_is_saved_and_not_learned():
    p, items, first, _last = tail_case()
    first['media']['verified'] = False                      # not played, another file, or no identity on record
    learning = Learning()
    result = cmd.apply(p, cmd.make_record(p, first, 'confirm_extra'), item=first, learning=learning)
    assert result.ok and text_of(p, 'c0') == '保密协议。'
    assert result.learned == dict(sample_id=None, learned=False, reason='unverified')
    saved = p.studio_state[DECISIONS][first['id']]
    assert saved['decision'] == 'confirm_extra' and saved['learned'] is False and saved['unverified'] is True
    assert learning.revoked == [result.record['decision_id']]            # a module that answered "learned" is taken back
    items.refresh(p, ['c0'])
    assert first['learn'] == 'unheard' and items.counts()['unlearned'] == 1 and items.counts()['learned'] == 0
    assert items.items.index(first) in items.select('unlearned')
    # 真的学习模块自己就不收：没有留下样本。
    from twobyteasr.glossary import listen_learning
    try:
        listen_learning.clear()
        q, _items, first, _last = tail_case()
        first['media']['verified'] = False
        result = cmd.apply(q, cmd.make_record(q, first, 'confirm_extra'), item=first, learning=listen_learning)
        assert result.ok and result.learned['learned'] is False and _live_samples() == []
        q, _items, first, _last = tail_case()
        result = cmd.apply(q, cmd.make_record(q, first, 'confirm_extra'), item=first, learning=listen_learning)
        assert result.learned['learned'] is True and [s['suspect'] for s in _live_samples()] == ['我']
    finally:
        listen_learning.clear()
        listen_learning.shutdown()


def test_undo_after_reopening_brings_the_earlier_sample_back():
    from twobyteasr.glossary import listen_learning
    try:
        listen_learning.clear()
        p, items, first, _last = tail_case()
        cmd.apply(p, cmd.make_record(p, first, 'confirm_extra'), item=first, learning=listen_learning)
        items.refresh(p, ['c0'])
        assert [(s['decision'], s['valid']) for s in _live_samples()] == [('confirm_extra', 1)]
        vars(p).pop('_listen_records', None)                # a new session: the records in memory are gone
        later = cmd.apply(p, cmd.make_record(p, first, 'skip'), item=first, learning=listen_learning)
        assert [s for s in _live_samples() if s['valid']] == []
        later.command.undo()
        saved = p.studio_state[DECISIONS][first['id']]
        assert saved['decision'] == 'confirm_extra' and saved['learned'] is True
        assert [(s['decision'], s['valid']) for s in _live_samples()] == [('confirm_extra', 1)]
    finally:
        listen_learning.clear()
        listen_learning.shutdown()


def test_two_neighbouring_words_the_program_removed_both_come_back():
    removed = [dict(text='呢', start=13.25, end=13.5), dict(text='啊', start=13.5, end=13.75)]
    lines = ['今天去哪里', '我先看看这个', '然后把它拿过来', '好的没问题']
    rows = {3: evidence_row(12., '好的没问题', raw='好的没问题呢啊', word_rows=words(12., '好的没问题呢啊'), recording_edit=dict(
        kind='remove_verified_tail', before='好的没问题呢啊', after='好的没问题', start=13.25, end=13.75,
        verified_by='tail-evidence-v3', words=removed))}
    p = project(lines, rows=rows)
    items = lc.build(p)
    mine = [i for i in items.items if i['cue_id'] == 'c3']
    assert [(i['suggestion']['text'], i['span'], i['source_range']) for i in mine] == [('呢啊', [5, 5], [13.25, 13.75])]
    assert cmd.apply(p, cmd.make_record(p, mine[0], 'keep_spoken'), item=mine[0], learning=None).ok
    assert text_of(p, 'c3') == '好的没问题呢啊'              # every character the recognition wrote is back
    items.refresh(p, ['c3'])
    assert mine[0]['span'] == [5, 7]


def test_latin_words_keep_their_spaces_when_a_word_moves_or_goes():
    lines = ['I know the', 'cat sat down', 'ok fine']
    p = project(lines, final_words=[entry(1.25, 'the', lines[0])])
    item = next(i for i in lc.build(p).items if i['cue_id'] == 'c0')
    record = cmd.make_record(p, item, 'move_next')
    assert (record['replacement_text'], record['neighbour_replacement_text']) == ('I know', 'the cat sat down')
    lines = ['ok fine', 'the cat sat', 'down now']
    p = project(lines, final_words=[entry(4.0, 'the', lines[1], where='first_word')])
    item = next(i for i in lc.build(p).items if i['cue_id'] == 'c1')
    record = cmd.make_record(p, item, 'move_prev')
    assert (record['replacement_text'], record['neighbour_replacement_text']) == ('cat sat', 'ok fine the')
    lines = ['这个 the 东西很好', '第二句']
    p = project(lines)
    inside = dict(id='listen:extra_inside:c0:500:the', kind='extra_inside', cue_id='c0', prev_cue_id=None, next_cue_id='c1',
                  text=lines[0], span=[3, 6], suggestion=dict(action='remove', text='the'), source_range=[0.5, 0.7],
                  evidence={}, clock='source')
    assert cmd.make_record(p, inside, 'confirm_extra')['replacement_text'] == '这个 东西很好'
    # 中文照旧，不加空格。
    p, _items, first, _last = tail_case()
    record = cmd.make_record(p, first, 'move_next')
    assert (record['replacement_text'], record['neighbour_replacement_text']) == ('保密协议。', '我看一下这个文件')


# ---------------------------------------------------------------- 第二次复查（G3）证明过的错处，各留一条


def _removed_rows(index=2, start=8.):
    removed = dict(text='啊', start=start+1.25, end=start+1.5, evidence=dict(
        policy='tail-evidence-v3', where='final_word', signs=[], main=dict(state='silent'),
        facts=dict(voiced=0., room=.5, no_voice=True)))
    return {index: evidence_row(start, '好的没问题', raw='好的没问题啊', recording_edit=dict(
        kind='remove_verified_tail', before='好的没问题啊', after='好的没问题', start=start+1.25, end=start+1.5,
        verified_by='tail-evidence-v3', evidence=removed['evidence'], words=[removed]))}


def _refused(p, item, name):
    with pytest.raises(cmd.DecisionRefused) as caught:
        cmd.make_record(p, item, name)
    return str(caught.value)


def test_keep_is_refused_for_a_program_removed_word_whose_place_is_no_longer_known():
    # 程序去掉了句尾的「啊」，之后用户改了这一句的另一个字：原来的位置说不准了。
    p = project(['保密协议我', '看一下', '好的没问题'], rows=_removed_rows())
    items = lc.build(p)
    gone = next(item for item in items.items if item['cue_id'] == 'c2')
    assert gone['span'] == [5, 5]
    p.cues[2].text = '行的没问题'
    items.refresh(p, ['c2'])
    assert gone['span'] is None
    learning = Learning()
    assert '没有指明是哪个字' in _refused(p, gone, 'confirm_extra')
    assert '说不准它原来在这一句的哪里' in _refused(p, gone, 'keep_spoken')
    assert text_of(p, 'c2') == '行的没问题' and learning.records == [] and DECISIONS not in p.studio_state
    # 一条字幕由两行识别结果拼成：从一开始就说不准，同样两个都不收。
    q = project(['x', 'y'])
    q.cues[:] = [StudioCue('c0', 0, 6000, '今天去哪里好的没问题', evidence_refs=['segment:1', 'segment:2']),
                 StudioCue('c1', 8000, 11000, '第二句话', evidence_refs=['segment:3'])]
    q.asr_evidence = {'segment:1': dict(evidence_row(0., '今天去哪里'), end_ms=1250),
                      'segment:2': _removed_rows(0, 3.)[0], 'segment:3': evidence_row(8., '第二句话')}
    q.validate()
    mine = [item for item in lc.build(q).items if item['cue_id'] == 'c0' and item['suggestion'].get('text') == '啊']
    assert len(mine) == 1 and mine[0]['span'] is None
    assert '说不准它原来在这一句的哪里' in _refused(q, mine[0], 'keep_spoken')
    assert text_of(q, 'c0') == '今天去哪里好的没问题'


def test_a_real_last_character_is_never_taken_for_the_word_the_program_removed():
    # 识别写的是「好的没问题啊啊」，程序去掉了第二个「啊」；这一行显示成两条字幕。
    raw = '好的没问题啊啊'
    row = evidence_row(0., '好的没问题啊', raw=raw, recording_edit=dict(
        kind='remove_verified_tail', before=raw, after='好的没问题啊', start=1.5, end=1.75,
        verified_by='tail-evidence-v3', words=[dict(text='啊', start=1.5, end=1.75)]))
    p = project(['x', 'y'])
    p.cues[:] = [StudioCue('c0', 0, 500, '好的', evidence_refs=['segment:1']),
                 StudioCue('c1', 500, 1750, '没问题啊', evidence_refs=['segment:1']),
                 StudioCue('c2', 4000, 7000, '第二句话', evidence_refs=['segment:2'])]
    p.asr_evidence = {'segment:1': row, 'segment:2': evidence_row(4., '第二句话')}
    p.validate()
    mine = [item for item in lc.build(p).items if item['suggestion'].get('text') == '啊']
    assert [(item['cue_id'], item['span']) for item in mine] == [('c1', None)]
    assert '没有指明是哪个字' in _refused(p, mine[0], 'confirm_extra')
    assert text_of(p, 'c1') == '没问题啊'
    # 只有句尾字清单、识别行上没有改动记录：清单里那一行的原文说明程序留下的是什么。
    q = project(['好的没问题啊', '第二句话'], final_words=[entry(1.5, '啊', '好的没问题啊啊', action='remove')])
    mine = [item for item in lc.build(q).items if item['cue_id'] == 'c0']
    assert [(item['span'], item['state']) for item in mine] == [([6, 6], 'done')]      # already out: nothing is marked
    result = cmd.apply(q, cmd.make_record(q, mine[0], 'confirm_extra'), item=mine[0], learning=None)
    assert result.ok and text_of(q, 'c0') == '好的没问题啊'
    # 清单里的原文对不上这一句：没有位置。
    r = project(['好的没问题啊', '第二句话'], final_words=[entry(1.5, '啊', '别的一句话啊', action='remove')])
    assert [item['span'] for item in lc.build(r).items if item['cue_id'] == 'c0'] == [None]
    # 字还在句子里的普通「待确认」不受影响。
    s = project(['好的没问题啊', '第二句话'], final_words=[entry(1.25, '啊', '好的没问题啊')])
    assert [item['span'] for item in lc.build(s).items if item['cue_id'] == 'c0'] == [[5, 6]]


def test_a_one_character_row_counts_only_the_part_of_an_earlier_row_that_is_in_this_caption():
    # 第一行「你好啊我来了」显示成两条；第二条接着是单字行「啊」，后面还有一个「啊」。
    p = project(['x', 'y'])
    p.cues[:] = [StudioCue('cA', 0, 750, '你好啊', evidence_refs=['segment:1']),
                 StudioCue('cB', 750, 3000, '我来了啊你看啊对', evidence_refs=['segment:1', 'segment:2', 'segment:3']),
                 StudioCue('cC', 4000, 7000, '第二句话', evidence_refs=['segment:4'])]
    p.asr_evidence = {'segment:1': dict(evidence_row(0., '你好啊我来了'), end_ms=1500),
                      'segment:2': dict(evidence_row(1.52, '啊'), start_ms=1520, end_ms=1770),
                      'segment:3': dict(evidence_row(1.9, '你看啊对'), start_ms=1900, end_ms=2900),
                      'segment:4': evidence_row(4., '第二句话')}
    p.validate()
    item = next(item for item in lc.build(p).items if item['reason'].get('code') == 'one_char_row')
    assert item['cue_id'] == 'cB' and item['span'] == [3, 4]
    result = cmd.apply(p, cmd.make_record(p, item, 'confirm_extra'), item=item, learning=None)
    assert result.ok and text_of(p, 'cB') == '我来了你看啊对'
    # 两种读法都说得通（前一行在这一条里占多少看不出来）：不标。
    q = project(['x', 'y'])
    q.cues[:] = [StudioCue('cA', 0, 750, '你好', evidence_refs=['segment:1']),
                 StudioCue('cB', 750, 3000, '啊啊你看对', evidence_refs=['segment:1', 'segment:2', 'segment:3']),
                 StudioCue('cC', 4000, 7000, '第二句话', evidence_refs=['segment:4'])]
    q.asr_evidence = {'segment:1': dict(evidence_row(0., '你好啊'), end_ms=1500),
                      'segment:2': dict(evidence_row(1.52, '啊'), start_ms=1520, end_ms=1770),
                      'segment:3': dict(evidence_row(1.9, '你看对'), start_ms=1900, end_ms=2900),
                      'segment:4': evidence_row(4., '第二句话')}
    q.validate()
    # 「啊啊你看对」: the first 「啊」 may be the end of row 1 or the glued row itself.
    item = next(item for item in lc.build(q).items if item['reason'].get('code') == 'one_char_row')
    assert item['cue_id'] == 'cB' and item['span'] is None
    assert '没有指明是哪个字' in _refused(q, item, 'confirm_extra') and text_of(q, 'cB') == '啊啊你看对'


def test_words_of_any_spaced_script_stay_two_words_and_chinese_gets_no_space():
    for lines, word, where, name, expected in (
            (['Я знаю это', 'кот сидел', 'ok'], 'это', 'final_word', 'move_next', ('Я знаю', 'это кот сидел')),
            (['나는 그것을', '알고 있다', 'ok'], '그것을', 'final_word', 'move_next', ('나는', '그것을 알고 있다')),
            (['il aime le café', 'noir ce soir', 'ok'], 'café', 'final_word', 'move_next', ('il aime le', 'café noir ce soir')),
            (['ok fine', 'Über alles gut', 'ok'], 'Über', 'first_word', 'move_prev', ('alles gut', 'ok fine Über')),
            (['room 3', '5 people came', 'ok'], '5', 'first_word', 'move_prev', ('people came', 'room 3 5')),
            (['第3', '5个人来了', '好'], '5', 'first_word', 'move_prev', ('个人来了', '第35')),
            (['我们去', '吧那走了', '好'], '吧', 'first_word', 'move_prev', ('那走了', '我们去吧'))):
        index = 0 if where == 'final_word' else 1
        p = project(lines, final_words=[entry(1.25 if index == 0 else 4.0, word, lines[index], where=where)])
        item = next(i for i in lc.build(p).items if i['cue_id'] == f'c{index}')
        record = cmd.make_record(p, item, name)
        assert (record['replacement_text'], record['neighbour_replacement_text']) == expected, lines


class Keeping(Learning):
    """A store that does what the real one is to do: a decision whose sound was not checked is no
    sample, and when it repeats the answer of an older, heard one at that place, the older one stands
    and the answer says so (``kept_sample``). It ends or replaces older samples by itself."""

    def record(self, record, *, item, context):
        if ((item or {}).get('media') or {}).get('verified') is not False:
            return super().record(record, item=item, context=context)
        self.records.append((record, item, context))
        same = [told for told, _item, _context in self.records[:-1]
                if told['item_id'] == record['item_id'] and told['decision'] == record['decision']
                and told['edit_intent'] == record['edit_intent'] and told['decision_id'] not in self.revoked]
        kept = dict(kept_sample='s-'+same[-1]['decision_id'][:6]) if same else {}
        return dict(sample_id=None, learned=False, reason='nothing_to_learn', **kept)


def test_the_same_answer_given_again_without_sound_leaves_the_earlier_sample_alone():
    p, items, first, _last = tail_case()
    learning = Keeping()
    one = cmd.apply(p, cmd.make_record(p, first, 'keep_spoken'), item=first, learning=learning)
    items.refresh(p, ['c0'])
    assert one.learned['learned'] is True and first['learn'] == 'learned'
    # 之后同一条、同一个答案，但这次没听（比如工程重新打开后直接按）：先告诉学习库，不先撤回。
    again = cmd.apply(p, cmd.make_record(p, first, 'keep_spoken', sound_checked=False), item=first, learning=learning)
    items.refresh(p, ['c0'])
    saved = p.studio_state[DECISIONS][first['id']]
    assert again.ok and again.learned == dict(sample_id=one.learned['sample_id'], learned=True, reason='kept_earlier')
    assert learning.revoked == [] and len(learning.records) == 2
    assert learning.records[1][1]['media']['verified'] is False
    assert saved['learned'] is True and 'unverified' not in saved and saved['decision_id'] == one.record['decision_id']
    assert first['learn'] == 'learned'
    again.command.undo()                                    # this decision left no sample: nothing is taken back
    assert learning.revoked == [] and len(learning.records) == 2
    assert p.studio_state[DECISIONS][first['id']]['decision_id'] == one.record['decision_id']
    again.command.redo()
    assert learning.revoked == [] and p.studio_state[DECISIONS][first['id']]['learned'] is True
    # K 这种不学的决定照旧让先前的样本作废——作废的是一直有效的那一条。
    skipped = cmd.apply(p, cmd.make_record(p, first, 'skip'), item=first, learning=learning)
    assert skipped.ok and learning.revoked == [one.record['decision_id']]
    assert p.studio_state[DECISIONS][first['id']]['learned'] is False
    # 换了一个答案（没听）：命令不自己撤回先前那条，交给学习库；这一条照样存、不学。
    q, qitems, qfirst, _ = tail_case()
    learning = Keeping()
    kept = cmd.apply(q, cmd.make_record(q, qfirst, 'keep_spoken'), item=qfirst, learning=learning)
    other = cmd.apply(q, cmd.make_record(q, qfirst, 'confirm_extra', sound_checked=False), item=qfirst, learning=learning)
    saved = q.studio_state[DECISIONS][qfirst['id']]
    assert other.ok and learning.revoked == [] and len(learning.records) == 2 and kept.learned['learned'] is True
    assert saved['decision'] == 'confirm_extra' and saved['learned'] is False and saved['unverified'] is True
    # 学习库不带 kept_sample 这个回答时（旧的学习库）：和以前一样，这一条存下、不学、标「没核对原声」。
    r, ritems, rfirst, _ = tail_case()
    plain = Learning()
    cmd.apply(r, cmd.make_record(r, rfirst, 'keep_spoken'), item=rfirst, learning=plain)
    again = cmd.apply(r, cmd.make_record(r, rfirst, 'keep_spoken', sound_checked=False), item=rfirst, learning=plain)
    ritems.refresh(r, ['c0'])
    saved = r.studio_state[DECISIONS][rfirst['id']]
    assert again.ok and again.learned == dict(sample_id=None, learned=False, reason='unverified')
    assert saved['learned'] is False and saved['unverified'] is True and rfirst['learn'] == 'unheard'
    assert plain.revoked == [again.record['decision_id']]
    # 真的学习库：它说留着就留着，行尾跟着它走（这棵树里的学习库还不会留；会留的那一版两边都成立）。
    from twobyteasr.glossary import listen_learning
    try:
        listen_learning.clear()
        q, qitems, qfirst, _ = tail_case()
        cmd.apply(q, cmd.make_record(q, qfirst, 'keep_spoken'), item=qfirst, learning=listen_learning)
        qitems.refresh(q, ['c0'])
        assert [(s['decision'], s['valid']) for s in _live_samples()] == [('keep_spoken', 1)]
        vars(q).pop('_listen_records', None)
        result = cmd.apply(q, cmd.make_record(q, qfirst, 'keep_spoken', sound_checked=False), item=qfirst,
                           learning=listen_learning)
        qitems.refresh(q, ['c0'])
        stands = result.learned['reason'] == 'kept_earlier'
        assert result.ok and [s['decision'] for s in _live_samples() if s['valid']] == (['keep_spoken'] if stands else [])
        assert qfirst['learn'] == ('learned' if stands else 'unheard')
    finally:
        listen_learning.clear()
        listen_learning.shutdown()


def test_whether_the_sound_was_checked_is_fixed_in_the_record_and_redo_reads_it_there():
    from twobyteasr.glossary import listen_learning
    try:
        listen_learning.clear()
        p, _items, first, _last = tail_case()
        record = cmd.make_record(p, first, 'keep_spoken', sound_checked=False)      # S before any sound
        assert record['sound_checked'] is False
        one = cmd.apply(p, record, item=first, learning=listen_learning)
        assert one.learned['learned'] is False and [s for s in _live_samples() if s['valid']] == []
        one.command.undo()
        first['media']['verified'] = True                    # whatever the shared item says later
        one.command.redo()
        saved = p.studio_state[DECISIONS][first['id']]
        assert saved['learned'] is False and saved['unverified'] is True
        assert [s for s in _live_samples() if s['valid']] == []
        # 反过来：听过的决定，重做时也不因为那个字典变了而丢掉样本。
        q, _items, qfirst, _last = tail_case()
        heard = cmd.apply(q, cmd.make_record(q, qfirst, 'keep_spoken', sound_checked=True), item=qfirst,
                          learning=listen_learning)
        assert heard.record['sound_checked'] is True and heard.learned['learned'] is True
        heard.command.undo()
        assert [s for s in _live_samples() if s['valid']] == []
        qfirst['media']['verified'] = False
        heard.command.redo()
        assert q.studio_state[DECISIONS][qfirst['id']]['learned'] is True
        assert [(s['decision'], s['valid']) for s in _live_samples() if s['valid']] == [('keep_spoken', 1)]
    finally:
        listen_learning.clear()
        listen_learning.shutdown()
    # 没人说过听没听（旧记录）：照旧当作听过。
    r, _items, rfirst, _last = tail_case()
    assert cmd.make_record(r, rfirst, 'keep_spoken')['sound_checked'] is None
    rfirst['media']['verified'] = False
    assert cmd.make_record(r, rfirst, 'keep_spoken')['sound_checked'] is False
