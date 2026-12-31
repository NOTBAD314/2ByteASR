"""给文档核心（Rust）的相容测试：`apply_listen_decision` 的输入、结果、撤销和拒绝，写成固定的 JSON。

`tests/fixtures/listen_contract/apply_listen_decision.json` 里每个案例有：改之前的字幕、命令字典、
执行后的字幕和存下的决定、撤销后的字幕；拒绝的案例有拒绝的代号。这里用现在的 Python 实现逐个重做，
结果必须和文件一字不差。实现了同一个命令的文档核心读同一份文件就能对照。

重新生成（改了契约、确认是有意的以后）：设 LISTEN_CONTRACT_WRITE=1 再跑这个文件。
"""
import copy
import json
import os
from pathlib import Path

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import adaptive_capture
from twobyteasr.subtitle_rules import listen_candidates as lc
from twobyteasr.timeline import listen_commands as cmd
from twobyteasr.timeline import studio_commands
from twobyteasr.timeline.studio_commands import MutationOrigin, SetCueFieldsCommand

FIXTURES = Path(__file__).parent / 'fixtures' / 'listen_contract'
GOLDEN = FIXTURES / 'apply_listen_decision.json'
MADE_AT = '2026-12-24T00:00:00.000+00:00'
COMMAND_KEYS = ['command', 'schema_version', 'decision_id', 'item_id', 'cue_id', 'neighbour_cue_id', 'expected_revision',
                'original_text', 'replacement_text', 'neighbour_original_text', 'neighbour_replacement_text',
                'source_time', 'clock', 'decision', 'edit_intent', 'learning_eligibility', 'evidence_ref', 'made_by',
                'made_at', 'sound_checked']
OPTIONAL_KEYS = ['timing', 'insert', 'reloaded']
# Which cases were answered before the sound had played to its end, and which came from a label file.
NOT_HEARD = {'unsure_keeps_the_text', 'skip_keeps_the_text'}
RELOADED = {'keep_spoken_changes_no_text': dict(tool='2ByteASR', file_made_at='2026-12-24T01:00:00.000Z',
                                                 loaded_at='2026-12-24T02:00:00.000Z')}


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


def item_of(p, cue_id):
    return next(item for item in lc.build(p).items if item['cue_id'] == cue_id)


# ---- the cases: name, what it shows, and a builder returning (project, item, decision, options, change_before_apply)

def tail_extra():
    lines = ['保密协议，我。', '看一下这个文件', '好的没问题啊']
    p = project(lines, final_words=[entry(1.25, '我', lines[0]), entry(9.25, '啊', lines[2])])
    return p, item_of(p, 'c0'), 'confirm_extra', {}, None


def head_extra():
    lines = ['保密协议', '吧，我看一下', '好的没问题']
    p = project(lines, final_words=[entry(4., '吧', lines[1], where='first_word')])
    return p, item_of(p, 'c1'), 'confirm_extra', {}, None


def keep_plain():
    p, item, _decision, _options, _change = tail_extra()
    return p, item, 'keep_spoken', {}, None


def keep_restores():
    removed = dict(text='啊', start=9.25, end=9.5, evidence=dict(policy='tail-evidence-v3', where='final_word', signs=[],
                   main=dict(state='silent'), facts=dict(voiced=0., room=.5, no_voice=True)))
    rows = {2: evidence_row(8., '好的没问题', raw='好的没问题啊', recording_edit=dict(
        kind='remove_verified_tail', before='好的没问题啊', after='好的没问题', start=9.25, end=9.5,
        verified_by='tail-evidence-v3', evidence=removed['evidence'], words=[removed]))}
    p = project(['保密协议我', '看一下', '好的没问题'], rows=rows)
    return p, item_of(p, 'c2'), 'keep_spoken', {}, None


def correct_word():
    p, item, _decision, _options, _change = tail_extra()
    return p, item, 'correct', dict(typed='保密协议，哦。', edit_intent='ASR_SUBSTITUTION'), None


def move_next():
    lines = ['保密协议，我。', '看一下这个文件', '好的']
    p = project(lines, final_words=[entry(1.25, '我', lines[0], main=dict(state='later'))])
    return p, item_of(p, 'c0'), 'move_next', {}, None


def move_prev():
    lines = ['保密协议', '吧，我看一下', '好的没问题']
    p = project(lines, final_words=[entry(4., '吧', lines[1], where='first_word')])
    return p, item_of(p, 'c1'), 'move_prev', {}, None


def never_learned(decision):
    def build():
        p, item, _decision, _options, _change = tail_extra()
        return p, item, decision, {}, None
    return build


def insert_caption():
    p = project(['你好', '再见'])
    gap = dict(id='listen:speech_gap::3200:g1/0', kind='speech_gap', group='missing', cue_id=None, prev_cue_id='c0',
               next_cue_id='c1', text='', span=None, suggestion=dict(action='insert', text='等一下'),
               reason=dict(code='gap_heard', params=dict(heard='等一下')), source_range=[3.2, 3.9], clock='timeline',
               media=dict(identity=None, lane=None), priority=200., evidence={}, state='open', decision=None)
    return p, gap, 'correct', dict(typed='等一下'), None


def stale_text():
    p, item, decision, options, _change = tail_extra()
    return p, item, decision, options, lambda project: SetCueFieldsCommand(
        project, 'c0', {'text': '保密协议，我们。'}, '编辑原文').redo()


def stale_neighbour():
    p, item, decision, options, _change = move_next()

    def change(project):
        project.cues[1].text = '看两下这个文件'
    return p, item, decision, options, change


def missing_caption():
    p, item, decision, options, _change = tail_extra()

    def change(project):
        project.cues.pop(0)
        vars(project).pop('_studio_state_runtime', None)
    return p, item, decision, options, change


def locked(kind):
    def build():
        p, item, decision, options, _change = tail_extra()

        def change(project):
            if kind == 'cue':
                project.cues[0].locked = True
            elif kind == 'cue_ids':
                project.studio_state['locked_cue_ids'] = ['c0']
            else:
                project.studio_state['locked_speakers'] = ['S00']
        return p, item, decision, options, change
    return build


def locked_but_no_text_change():
    p, item, _decision, _options, _change = tail_extra()

    def change(project):
        project.cues[0].locked = True
    return p, item, 'keep_spoken', {}, change


CASES = [
    ('confirm_extra_at_the_end', '句尾多字：去掉这个字，连同挂在它前面的停顿符号', tail_extra),
    ('confirm_extra_at_the_start', '句首多字：去掉这个字，连同跟在它后面的停顿符号', head_extra),
    ('keep_spoken_changes_no_text', '确实有说：字幕不变，只存决定', keep_plain),
    ('keep_spoken_puts_back_a_removed_word', '确实有说，而这个字是程序去掉的：写回原处', keep_restores),
    ('correct_replaces_the_text', '识别错误，修改：整句换成写好的文字', correct_word),
    ('move_to_the_next_caption', '移到后一句：两句文字一起改，句界时间跟着移', move_next),
    ('move_to_the_previous_caption', '移到前一句：两句文字一起改，句界时间跟着移', move_prev),
    ('editing_choice_keeps_the_text', '剪辑需要：字幕不变，只存决定，永不学习', never_learned('editing_choice')),
    ('unsure_keeps_the_text', '不确定：字幕不变，只存决定，永不学习', never_learned('unsure')),
    ('skip_keeps_the_text', '跳过：字幕不变，存成「忽略」，永不学习', never_learned('skip')),
    ('correct_inserts_a_caption', '没有字幕的一段补上一句：新字幕按 insert 写入', insert_caption),
    ('refused_stale_text', '这句在决定之后改过：拒绝，什么都不动', stale_text),
    ('refused_stale_neighbour', '挪字的另一句在决定之后改过：拒绝，什么都不动', stale_neighbour),
    ('refused_missing_caption', '这句已经不在了：拒绝', missing_caption),
    ('refused_locked_caption', '字幕锁定（字幕自己的 locked）：要改字的决定被拒绝', locked('cue')),
    ('refused_locked_caption_id', '字幕锁定（locked_cue_ids）：要改字的决定被拒绝', locked('cue_ids')),
    ('refused_locked_track', '字幕轨道锁定（locked_speakers）：要改字的决定被拒绝', locked('speaker')),
    ('locked_caption_takes_a_decision_without_text_change', '锁着的字幕仍可以存一个不改字的决定', locked_but_no_text_change),
]


def snapshot(p):
    state = p.studio_state or {}
    return dict(
        captions=[dict(id=str(cue.id), start_ms=int(cue.start_ms), end_ms=int(cue.end_ms), text=cue.text,
                       speaker_id=str(cue.speaker_id), locked=bool(getattr(cue, 'locked', False))) for cue in p.cues],
        locked_cue_ids=sorted(str(key) for key in state.get('locked_cue_ids') or ()),
        locked_speakers=sorted(str(key) for key in state.get('locked_speakers') or ()))


def decisions(p):
    return copy.deepcopy((p.studio_state or {}).get(cmd.DECISIONS_KEY) or {})


def origins(command):
    found = set()
    for step in getattr(command, 'steps', None) or [command]:
        origin = getattr(step, 'origin', None)
        if origin is not None:
            found.add(str(getattr(origin, 'value', origin)))
    return sorted(found)


def run(name, build, *, through_command):
    """One case, done by the Python implementation. ``through_command`` applies the plain command
    dictionary instead of the record: a document core gets nothing else."""
    p, item, decision, options, change = build()
    record = cmd.make_record(p, item, decision, check_revision=False, **options)
    record['decision_id'], record['made_at'] = 'decision-'+name, MADE_AT
    record['sound_checked'] = name not in NOT_HEARD
    if name in RELOADED:
        record['reloaded'] = dict(RELOADED[name])
    if record.get('insert'):
        record['insert']['cue_id'] = 'new-'+name
    command = cmd.to_document_command(record)
    json.dumps(command, ensure_ascii=False)
    if change:
        change(p)
    before = snapshot(p)
    result = cmd.apply(p, copy.deepcopy(command) if through_command else record, item=item, learning=None)
    out = dict(before=before, command=command, result=dict(ok=bool(result.ok), code=result.code, message=result.message,
                                                           boundary_moved=bool(result.boundary_moved)))
    if not result.ok:
        assert snapshot(p) == before and decisions(p) == {}, name     # a refusal changes nothing
        return out
    out['after'] = snapshot(p)
    out['saved_decision'] = {str(record['item_id']): decisions(p)[str(record['item_id'])]}
    out['text_origin'] = origins(result.command)
    out['human_text'] = copy.deepcopy((p.studio_state or {}).get('manual_caption_text') or {})
    result.command.undo()
    assert snapshot(p) == before and decisions(p) == {}, name         # one step back restores everything
    result.command.redo()
    assert snapshot(p) == out['after'], name
    return out


def build_all(*, through_command=True):
    return dict(
        contract='apply_listen_decision', schema_version=cmd.SCHEMA_VERSION,
        note='Generated by tests/test_listen_contract.py from the Python implementation. before / command are the '
             'input; result, after, saved_decision are what must come out; undo must give before again.',
        cases=[dict(name=name, about=about, **run(name, build, through_command=through_command))
               for name, about, build in CASES])


def test_the_python_implementation_gives_exactly_the_recorded_results():
    fresh = build_all()
    text = json.dumps(fresh, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    if os.environ.get('LISTEN_CONTRACT_WRITE') == '1':
        FIXTURES.mkdir(parents=True, exist_ok=True)
        GOLDEN.write_text(text, encoding='utf-8', newline='\n')
    recorded = json.loads(GOLDEN.read_text(encoding='utf-8'))
    assert [case['name'] for case in recorded['cases']] == [name for name, _about, _build in CASES]
    for want, got in zip(recorded['cases'], fresh['cases']):
        assert got == want, want['name']
    assert recorded['schema_version'] == cmd.SCHEMA_VERSION == 1


def test_the_record_and_the_plain_command_give_the_same_result():
    assert build_all(through_command=True) == build_all(through_command=False)


def test_every_command_has_the_contract_fields_and_nothing_else():
    recorded = json.loads(GOLDEN.read_text(encoding='utf-8'))
    for case in recorded['cases']:
        command = case['command']
        assert command['command'] == 'apply_listen_decision' and command['schema_version'] == 1
        assert [key for key in command if key not in OPTIONAL_KEYS] == sorted(COMMAND_KEYS), case['name']
        assert command['sound_checked'] is (case['name'] not in NOT_HEARD)
        assert ('reloaded' in command) == (case['name'] in RELOADED)
        assert command['decision'] in cmd.DECISIONS and command['edit_intent'] in cmd.EDIT_INTENTS
        assert set(command['expected_revision']) <= {'cue_text_sha1', 'project_revision', 'input_version'}
        if command['original_text'] is not None:
            assert command['expected_revision']['cue_text_sha1'] == cmd.text_sha1(command['original_text'])
        assert set(command['learning_eligibility']) == {'eligible', 'scope', 'reason'}
        if case['result']['ok']:
            assert case['text_origin'] == ['listen_check'], case['name']
            saved = next(iter(case['saved_decision'].values()))
            assert set(saved) - {'neighbour', 'reloaded'} == {
                'status', 'input_version', 'decision', 'decision_id', 'edit_intent', 'learned', 'made_by', 'made_at',
                'heard', 'text_before', 'text_after'}
            # The dictionary alone carries what the saved decision keeps for a label file.
            assert saved['heard'] is command['sound_checked'] and saved.get('reloaded') == command.get('reloaded')
            assert saved['text_before'] == command['original_text']
            assert ('neighbour' in saved) == bool(command['neighbour_cue_id'])
            assert saved['status'] == ('ignored' if command['decision'] == 'skip' else 'resolved')


def test_the_recorded_cases_cover_every_decision_and_every_refusal():
    recorded = json.loads(GOLDEN.read_text(encoding='utf-8'))
    assert {case['command']['decision'] for case in recorded['cases']} == set(cmd.DECISIONS)
    assert {case['result']['code'] for case in recorded['cases']} >= {'applied', 'stale', 'missing', 'locked'}
    assert any(case['command'].get('timing') for case in recorded['cases'])
    assert any(case['command'].get('insert') for case in recorded['cases'])


def test_a_stale_project_revision_and_an_incomplete_command_are_refused():
    p, item, decision, options, _change = tail_extra()
    record = cmd.make_record(p, item, decision, **options)
    command = cmd.to_document_command(record)
    command['expected_revision']['project_revision'] = (command['expected_revision']['project_revision'] or 0) + 1
    assert cmd.apply(p, command, item=item, learning=None).code == 'stale'
    for key, value in (('decision', 'remove_everything'), ('edit_intent', 'NOT_AN_INTENT'), ('item_id', '')):
        broken = dict(cmd.to_document_command(record), **{key: value})
        result = cmd.apply(p, broken, item=item, learning=None)
        assert not result.ok and result.code == 'invalid'
    assert p.cues[0].text == '保密协议，我。'


def test_the_listen_origin_means_a_persons_text_that_only_the_listen_check_learns_from():
    assert MutationOrigin.LISTEN_CHECK.value == 'listen_check'
    assert MutationOrigin.LISTEN_CHECK in studio_commands.HUMAN_TEXT_ORIGINS        # later passes must not write over it
    assert MutationOrigin.LISTEN_CHECK not in studio_commands.LEARNABLE_TEXT_ORIGINS  # the glossary does not learn it
    assert cmd.ListenDecisionStateCommand.origin is MutationOrigin.LISTEN_CHECK
    assert cmd.ListenDecisionStateCommand.listen_decision is True


@pytest.mark.parametrize('name', ['confirm_extra_at_the_end', 'correct_replaces_the_text', 'move_to_the_next_caption'])
def test_the_memory_observer_takes_nothing_from_a_listen_decision(name):
    build = next(b for n, _about, b in CASES if n == name)
    p, item, decision, options, _change = build()
    record = cmd.make_record(p, item, decision, check_revision=False, **options)
    result = cmd.apply(p, record, item=item, learning=None)
    assert result.ok
    steps = getattr(result.command, 'steps', [result.command])
    assert len(steps) >= 1
    for step in [result.command, *steps]:
        assert adaptive_capture._describe(p, step, {}) == [], type(step).__name__
