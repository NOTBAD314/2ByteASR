"""智能听校的待听清单：每种来源各出一条、合并、排序、状态和筛选、重开后 id 不变。"""
import json
import sys
import time

import pytest

from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, load_project, save_project
from twobyteasr.subtitle_rules import listen_candidates as lc
from twobyteasr.subtitle_rules.current_issues import DECISIONS
from twobyteasr.subtitle_rules.studio_qc import QCCategory, QCEvidence, QCIssue, QCResult, QCSeverity


def words(start, text, step=.25, **special):
    """Provider word times; ``special`` gives one character its own (start, end)."""
    rows = []
    for index, char in enumerate(text):
        low, high = special.get(char, (round(start+index*step, 3), round(start+(index+1)*step, 3)))
        rows.append(dict(text=char, start=low, end=high))
    return rows


def evidence_row(start, text, *, raw=None, word_rows=None, **more):
    raw = raw or text
    return dict(start_ms=round(start*1000), end_ms=round(start*1000)+3000, text=text, speaker_id='S00',
                primary_source='api-primary', firered_text=more.pop('firered', ''),
                caption_arbitration=dict(provider_source=dict(raw_sentence_text=raw, timestamp_source='qwen31_native_word',
                                                              valid_word_times=word_rows or words(start, raw)), **more))


def project(lines, *, final_words=(), rows=None, metadata=None):
    """Captions every 4 s, 3 s long, each with its own evidence row."""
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
        speech_coverage=dict(final_words=list(final_words)), **(metadata or {}))
    return p


def entry(start, word, line, *, action='review', where='final_word', end=None, **more):
    return dict(start=start, end=start+.2 if end is None else end, text=line, suffix=word, action=action,
                policy='tail-evidence-v3', where=where, signs=more.pop('signs', []),
                main=more.pop('main', dict(state='other')), facts=more.pop('facts', dict(voiced=.1, room=.4, no_onset=True)),
                **more)


def decide(p, item, name, *, text=None, learned=True):
    p.studio_state.setdefault(DECISIONS, {})[item['id']] = dict(
        status='ignored' if name == 'skip' else 'resolved', input_version=lc.text_version(item['text'] if text is None else text),
        decision=name, decision_id='d-'+name, edit_intent='ASR_INSERTION', learned=learned, made_by='user',
        made_at='2026-12-24T00:00:00Z')


def one(items, kind):
    found = [item for item in items.items if item['kind'] == kind]
    assert len(found) == 1, [item['id'] for item in items.items]
    return found[0]


def test_module_has_no_qt_and_the_empty_project_is_an_empty_list():
    assert lc.DECISIONS == DECISIONS and len(lc.KINDS) == 13 and len(lc.FILTERS) == 10
    empty = SubtitleProject(StudioMedia('', duration_ms=1000), cues=[])
    empty.validate()
    for value in (None, empty):
        found = lc.build(value)
        assert found.items == [] and found.by_id == {} and found.select('top') == []
        assert found.counts() == {key: 0 for key, _label in lc.FILTERS} and found.refresh(value) == []
    plain = SubtitleProject(StudioMedia('', duration_ms=9000), cues=[StudioCue('a', 0, 3000, '你好'), StudioCue('b', 4000, 7000, '再见')])
    plain.validate()
    assert lc.build(plain).items == []
    assert all('%' not in template and '％' not in template for template in lc._REASONS.values())
    import subprocess
    code = ("import sys;from twobyteasr.subtitle_rules import listen_candidates;"
            "sys.exit(any(name.startswith('PySide6') for name in sys.modules))")
    assert subprocess.run([sys.executable, '-X', 'utf8', '-c', code], timeout=120).returncode == 0


def test_doubtful_words_of_the_list_become_items_where_they_stand():
    lines = ['今天去哪里啊', '我先看看这个', '然后把它拿，过来吧', '好的']
    rows = {2: evidence_row(8., lines[2], raw='然后把它拿过来吧', word_rows=words(8., '然后把它拿过来吧', 过=(9.9, 10.1)))}
    p = project(lines, rows=rows, final_words=[
        entry(1.25, '啊', lines[0], sound=dict(gain=-8.5, other=.3, heard=.0, near=.0), second=dict(model='sense', gain=-3., heard=.0),
              lead_extension=dict(anything=1)),
        entry(4.0, '我', lines[1], where='first_word'),
        entry(9.9, '过', lines[2], where='edge_word', end=10.1)])
    found = lc.build(p)
    tail, head, inside = one(found, 'extra_tail'), one(found, 'extra_head'), one(found, 'extra_inside')
    assert tail['id'] == 'listen:extra_tail:c0:1250:啊' == lc.item_id('extra_tail', 'c0', 1.25, '啊')
    assert (tail['cue_id'], tail['prev_cue_id'], tail['next_cue_id']) == ('c0', None, 'c1')
    assert tail['text'][slice(*tail['span'])] == '啊' and tail['span'] == [5, 6]
    assert tail['suggestion'] == dict(action='remove', text='啊') and tail['group'] == 'extra'
    assert tail['source_range'] == [1.25, 1.45] and tail['clock'] == 'source' and tail['state'] == 'open'
    assert tail['media'] == dict(identity=p.generation_metadata['media_identity'], lane=None)
    assert (tail['prev_text'], tail['next_text'], tail['time_ms']) == ('', lines[1], 0)
    evidence = tail['evidence']
    assert evidence['action'] == 'review' and evidence['policy'] == 'tail-evidence-v3'
    assert evidence['sound'] == dict(gain=-8.5, other=.3, heard=.0, near=.0, no_onset=True)
    assert evidence['vad'] == dict(voiced=.1, room=.4) and evidence['second']['model'] == 'sense'
    assert evidence['lead_extension'] == dict(anything=1) and evidence['where'] == 'final_word'
    assert evidence['primary'] == dict(text=lines[0], model='qwen3-asr-flash-filetrans', timing_source='qwen31_native_word')
    assert evidence['words'][-1] == dict(text='啊', start=1.25, end=1.5, timing_source='provider')
    assert 'firered' not in evidence and 'others' not in evidence and 'learned' not in evidence
    assert str(lc.reason_text(tail)) == '句尾的「啊」只有主识别写了，本地识别没有听到'
    assert lc.reason_text(tail).template == lc._REASONS['not_heard'] and lc.kind_label('extra_tail') == '句尾多字'
    assert head['span'] == [0, 1] and head['cue_id'] == 'c1'
    assert inside['cue_id'] == 'c2' and inside['text'][slice(*inside['span'])] == '过' and inside['span'] == [6, 7]
    assert json.loads(json.dumps(found.items, ensure_ascii=False)) == found.items
    # 筛选：有声音证据的待听项在「最值得确认」，也都在「疑似多字」和「尚未处理」。
    assert [found.items[i]['kind'] for i in found.select('top')] == ['extra_tail', 'extra_head', 'extra_inside']
    assert found.counts()['extra'] == 3 and found.counts()['open'] == 3 and found.counts()['done'] == 0


def test_words_the_program_removed_or_moved_are_listed_so_they_can_be_put_back():
    lines = ['保密协议', '我看一下', '好的没问题', '然后继续走']
    removed = dict(text='啊', start=9.25, end=9.5, evidence=dict(policy='tail-evidence-v3', where='final_word', signs=['own_row'],
                   main=dict(state='silent'), facts=dict(voiced=0., room=.5, no_voice=True), sound=dict(gain=-9., heard=0.)))
    rows = {
        0: evidence_row(0., '保密协议', raw='保密协议我', word_rows=words(0., '保密协议我'), recording_edit=dict(
            kind='remove_verified_tail', before='保密协议我', after='保密协议', start=1., end=1.25, verified_by='tail-evidence-v3',
            words=[dict(text='我', start=1., end=1.25, evidence={})])),
        2: evidence_row(8., '好的没问题', raw='好的没问题啊', word_rows=words(8., '好的没问题啊'), recording_edit=dict(
            kind='remove_verified_tail', before='好的没问题啊', after='好的没问题', start=9.25, end=9.5,
            verified_by='tail-evidence-v3', evidence=removed['evidence'], words=[removed])),
        3: evidence_row(12., '然后继续走', raw='然后嗯继续走', word_rows=words(12., '然后嗯继续走'), recording_edit=dict(
            kind='remove_verified_words', before='然后嗯继续走', after='然后继续走', start=12.5, end=12.75,
            verified_by='tail-evidence-v3', words=[dict(text='嗯', start=12.5, end=12.75, evidence={})])),
    }
    p = project(lines, rows=rows, final_words=[entry(1., '我', '保密协议我', action='move', main=dict(state='later'),
                                                     sound=dict(gain=2., heard=.4, start=3.9, end=4.))])
    found = lc.build(p)
    moved, gone, inside = one(found, 'wrong_owner'), one(found, 'extra_tail'), one(found, 'extra_inside')
    # 移走的字：记在原来那一句上，现在在下一句开头。
    assert moved['id'] == 'listen:wrong_owner:c0:1000:我' and moved['state'] == 'done' and moved['decision'] is None
    assert moved['span'] == [4, 4] and moved['suggestion'] == dict(action='move_next', text='我')
    assert moved['moved'] == dict(cue_id='c1', span=[0, 1]) and moved['evidence']['action'] == 'move'
    assert moved['evidence']['program'] == dict(before='保密协议我', after='保密协议', verified_by='tail-evidence-v3')
    assert moved['evidence']['sources'] == ['final_words', 'recording_edit'] and moved['group'] == 'break'
    assert str(lc.reason_text(moved)) == '程序已把「我」移到下一句开头：声音在下一句'
    # 去掉的字只有证据行记着：空范围标出它原来的位置。
    assert gone['id'] == 'listen:extra_tail:c2:9250:啊' and gone['state'] == 'done' and gone['span'] == [5, 5]
    assert gone['evidence']['action'] == 'remove' and gone['evidence']['vad'] == dict(voiced=0., room=.5, no_voice=True)
    assert gone['evidence']['sound'] == dict(gain=-9., heard=0.) and gone['evidence']['primary']['text'] == '好的没问题啊'
    assert inside['span'] == [2, 2] and inside['cue_id'] == 'c3' and inside['state'] == 'done'
    assert [item['tier'] for item in (moved, gone, inside)] == [1, 1, 1]
    assert set(found.select('top')) == set(found.select('open')) == {0, 1, 2} and found.select('done') == []
    # 用户按「确实有说」放回去之后：字在原位，状态是用户的决定。
    cue = p.cues[2]
    cue.text = '好的没问题啊'
    decide(p, gone, 'keep_spoken', text=cue.text)
    assert set(found.refresh(p, ['c2'])) == {gone['id'], inside['id']}       # the next line shows it as its previous line
    assert gone['span'] == [5, 6] and gone['state'] == 'done' and gone['decision'] == 'd-keep_spoken'
    assert inside['prev_text'] == '好的没问题啊' and inside['state'] == 'done'
    assert gone['decision_name'] == 'keep_spoken' and gone['learn'] == 'learned'
    assert found.items.index(gone) in found.select('done') and found.items.index(gone) not in found.select('top')
    # 之后又手改了这一句，字还在：决定作废，重新待听；字不在了：决定留着。
    cue.text = '好的，没问题啊'
    found.refresh(p, ['c2'])
    assert gone['state'] == 'open' and gone['decision'] is None and gone['span'] == [6, 7]
    cue.text = '好的，没问题'
    found.refresh(p, ['c2'])
    assert gone['state'] == 'done' and gone['decision_name'] == 'keep_spoken' and gone['span'] == [6, 6]
    # 移走的字被移回来：下一句不再以它开头。
    p.cues[0].text, p.cues[1].text = '保密协议我', '看一下'
    assert set(found.refresh(p, ['c0', 'c1'])) >= {moved['id']}
    assert moved['span'] == [4, 5] and 'moved' not in moved and moved['state'] == 'open' and moved['next_text'] == '看一下'


def test_word_times_that_cannot_be_right_and_a_copied_last_character():
    lines = ['这个东西很好', '吧', '我们先走这', '这边看一下']
    rows = {
        0: evidence_row(0., lines[0], word_rows=words(0., lines[0], 这=(.1, .14), 东=(.5, 2.), 很=(2.25, 2.29))),
        1: dict(evidence_row(3.02, '吧', word_rows=[dict(text='吧', start=3.02, end=3.3)]), end_ms=3300),
        2: evidence_row(8., lines[2], word_rows=words(8., lines[2], 这=(9., 9.2))),
    }
    p = project(lines, rows=rows)
    p.asr_evidence['segment:1']['end_ms'] = 3000
    found = lc.build(p)
    timing = {item['reason']['code']: item for item in found.items if item['kind'] == 'word_timing'}
    assert set(timing) == {'word_overlong', 'word_too_short', 'one_char_row'}
    assert timing['word_overlong']['text'][slice(*timing['word_overlong']['span'])] == '东'
    assert str(lc.reason_text(timing['word_overlong'])) == '「东」一个字占了 1.50 秒'
    # 句中的 40 毫秒短字到处都是，不算；只有句首、句尾的才提示。
    assert timing['word_too_short']['source_range'] == [.1, .14] and timing['word_too_short']['span'] == [0, 1]
    assert timing['one_char_row']['cue_id'] == 'c1' and timing['one_char_row']['span'] == [0, 1]
    assert all(item['group'] == 'other' and item['tier'] == 5 and item['suggestion']['action'] == 'none'
               for item in timing.values())
    repeated = one(found, 'repeated')
    assert repeated['cue_id'] == 'c2' and repeated['span'] == [4, 5] and repeated['source_range'] == [9., 9.2]
    assert repeated['suggestion'] == dict(action='remove', text='这') and 'range_basis' not in repeated['evidence']
    assert repeated['reason'] == dict(code='repeated_boundary', params=dict(word='这'))
    assert found.select('top') == []                      # none of these is in the first four tiers
    # 没有词级时间时，范围是估的，如实写出来。
    bare = SubtitleProject(StudioMedia('', duration_ms=9000), cues=[StudioCue('a', 0, 3000, '我们先走这'),
                                                                   StudioCue('b', 3100, 6000, '这边看一下')])
    bare.validate()
    guess = one(lc.build(bare), 'repeated')
    assert guess['evidence']['range_basis'] == 'estimated' and guess['source_range'] == [2.6, 3.]
    # 一句话整句重复不算（「对」「对」）；不同说话人、隔得远也不算。
    for first, second, speaker, start in (('对', '对的', 'S00', 3100), ('好了', '了解', 'S01', 3100), ('好了', '了解', 'S00', 5000)):
        other = SubtitleProject(StudioMedia('', duration_ms=9000), cues=[StudioCue('a', 0, 3000, first),
                                StudioCue('b', start, start+2000, second, speaker_id=speaker)])
        other.validate()
        assert lc.build(other).items == []


def test_explicit_kinds_from_the_list_pass_through():
    lines = ['音乐响起来了哦', '后面这句是日语', '这里有点杂音嗯']
    p = project(lines, final_words=[
        entry(1.5, '哦', lines[0], kind='non_speech', facts={}, main=dict(state='heard')),
        entry(5.5, '语', lines[1], kind='language_mismatch', facts={}, main=dict(state='heard')),
        entry(9.5, '嗯', lines[2], kind='low_support', facts={}, main=dict(state='heard')),
        entry(9.0, '音', lines[2], action='keep')])
    found = lc.build(p)
    assert {item['kind'] for item in found.items} == {'non_speech', 'language_mismatch', 'low_support'}
    assert {item['reason']['code'] for item in found.items} == {'non_speech', 'language_mismatch', 'low_support'}
    assert all(item['group'] == 'other' and item['tier'] == 5 and 'kind' not in item['evidence'] for item in found.items)


def issue_project():
    lines = ['名称错了', '第二句话', '这句断得不', '对劲的地方', '术语写成了甲骨文']
    p = project(lines)
    p.asr_evidence['segment:1'].update(moss_text='名称错了', firered_text='名称对了')
    p._qc_result = QCResult({
        'c0': (QCIssue('model_disagreement', QCSeverity.CRITICAL, QCCategory.ASR, 'c0', '候选', '写法不同',
                       (QCEvidence('FireRed', '名称对了', 'firered'),)),),
        'c2': (QCIssue('merge_fragment', QCSeverity.WARNING, QCCategory.TEXT, 'c2', '断句', '断点拆开了词组'),
               QCIssue('high_cps', QCSeverity.CRITICAL, QCCategory.READABILITY, 'c2', '语速', '太快')),
        'c4': (QCIssue('terminology_mismatch', QCSeverity.WARNING, QCCategory.TERMINOLOGY, 'c4', '术语', '写法',
                       fix_metadata=dict(surface='甲骨文', canonical='Oracle')),),
    })
    return p


def test_disputes_and_line_breaks_come_from_the_published_issue_view():
    p = issue_project()
    found = lc.build(p)
    dispute, broken, term = one(found, 'model_dispute'), one(found, 'line_break'), one(found, 'suspect_word')
    assert dispute['cue_id'] == 'c0' and dispute['group'] == 'dispute' and dispute['tier'] == 3
    assert dispute['evidence']['others'] == [dict(model='firered', text='名称对了')]
    assert dispute['evidence']['firered'] == dict(text='名称对了') and dispute['evidence']['issue']['kind'] == 'model_disagreement'
    assert dispute['source_range'] == [0., 3.] and dispute['suggestion']['action'] in ('replace', 'none')
    if dispute['span']:
        assert dispute['suggestion'] == dict(action='replace', text='对') and dispute['text'][slice(*dispute['span'])] == '错'
    assert broken['cue_id'] == 'c2' and broken['span'] is None and broken['group'] == 'break' and broken['tier'] == 5
    assert broken['id'] == 'listen:line_break:c2:8000:' and str(lc.reason_text(broken)) == '这一句的断句可能不对'
    assert term['span'] == [5, 8] and term['suggestion'] == dict(action='replace', text='Oracle')
    assert str(lc.reason_text(term)) == '「甲骨文」和词库的写法不同'
    assert len(found.items) == 3                           # 语速不是听得出来的事，不进清单
    assert [found.items[i]['kind'] for i in found.select('dispute')] == ['model_dispute', 'suspect_word']
    assert [found.items[i]['kind'] for i in found.select('break')] == ['line_break']
    # 没有算好的问题清单时，不自己去跑检查。
    del p._qc_result
    p._current_issue_view = None
    assert lc.build(p).items == []


def test_overlapping_warnings_of_one_caption_merge_and_keep_their_kinds():
    lines = ['名称错了这', '这边看一下', '第三句话']
    p = project(lines, final_words=[entry(1., '这', lines[0], signs=['next_starts_with_it'], sound=dict(gain=-7.))])
    p.asr_evidence['segment:1'].update(moss_text=lines[0], firered_text='名称对了')
    p._qc_result = QCResult({'c0': (QCIssue('model_disagreement', QCSeverity.CRITICAL, QCCategory.ASR, 'c0', '候选', '写法不同',
                                            (QCEvidence('FireRed', '名称对了', 'firered'),)),)})
    found = lc.build(p)
    assert len(found.items) == 1
    item = found.items[0]
    # 清单里的字、首尾重复、多模型争议说的是同一处：只留一条，种类记在证据里。
    assert item['kind'] == 'repeated' and item['id'] == 'listen:repeated:c0:1000:这' and item['tier'] == 2
    assert item['evidence']['merged'] == ['repeated', 'model_dispute']
    assert item['evidence']['sources'] == ['final_words', 'boundary', 'issue_view']
    assert item['evidence']['others'] == [dict(model='firered', text='名称对了')] and item['span'] == [4, 5]
    assert str(lc.reason_text(item)) == '句尾的「这」和下一句开头重复'
    # 同一句里两处不重叠的字各是一条。
    two = project(['啊今天去哪里啊'], final_words=[entry(0., '啊', '啊今天去哪里啊', where='first_word'),
                                                 entry(1.5, '啊', '啊今天去哪里啊')])
    assert sorted(item['span'] for item in lc.build(two).items) == [[0, 1], [6, 7]]


def test_gaps_with_heard_words_are_listed_between_their_neighbours():
    from twobyteasr.recognition import speech_coverage as coverage
    rows = [dict(start=0., end=3., text='接下来是第三条', speaker='S00'), dict(start=10., end=13., text='违反者会被请出去', speaker='S00')]
    state = coverage.make_state([dict(start=0, end=13, detector='firered_vad', confidence=.95)], rows, duration=16)
    assert len(state['gaps']) == 1
    tokens = [dict(text=c, start=5.+i*.2, end=5.2+i*.2, confidence=.9) for i, c in enumerate('无条件服从准')]
    coverage.corroborate(state, tokens)
    p = SubtitleProject(StudioMedia('', duration_ms=16000), cues=[StudioCue('a', 0, 3000, rows[0]['text']),
                                                                  StudioCue('b', 10000, 13000, rows[1]['text'])])
    p.validate()
    p.generation_metadata = {'speech_coverage': state}
    found = lc.build(p)
    gap = one(found, 'speech_gap')
    assert gap['cue_id'] is None and (gap['prev_cue_id'], gap['next_cue_id']) == ('a', 'b')
    assert gap['group'] == 'missing' and gap['clock'] == 'timeline' and gap['text'] == '' and gap['span'] is None
    assert 3. <= gap['source_range'][0] < gap['source_range'][1] <= 10. and gap['time_ms'] == round(gap['source_range'][0]*1000)
    assert (gap['prev_text'], gap['next_text']) == (rows[0]['text'], rows[1]['text'])
    heard = gap['suggestion']['text']
    assert gap['suggestion']['action'] == 'insert' and gap['evidence']['coverage']['id'] == state['gaps'][0]['id']
    if heard:
        assert gap['tier'] == 4 and gap['evidence']['firered'] == dict(text=heard) and found.select('top') == [0]
        assert str(lc.reason_text(gap)) == f'这段没有字幕，本地识别听到「{heard}」'
    else:
        assert gap['tier'] == 5 and str(lc.reason_text(gap)) == '这段有人声，没有字幕'
    assert found.select('missing') == [0] and gap['id'].startswith('listen:speech_gap::')
    assert lc.build(p).items[0]['id'] == gap['id']
    decide(p, gap, 'unsure', learned=False)
    assert found.refresh(p) == [gap['id']] and gap['state'] == 'done' and found.select('unlearned') == [0]


def ranked_project():
    lines = ['一号句子啊', '二号句子名称错了', '三号句子呢', '四号句子嘛', '五号句子很长']
    rows = {4: evidence_row(16., lines[4], word_rows=words(16., lines[4], 很=(17., 18.5))),
            3: evidence_row(12., lines[3], raw='四号句子嘛哈', word_rows=words(12., '四号句子嘛哈'), recording_edit=dict(
                kind='remove_verified_tail', before='四号句子嘛哈', after='四号句子嘛', start=13.25, end=13.5,
                verified_by='tail-evidence-v3', words=[dict(text='哈', start=13.25, end=13.5, evidence={})]))}
    p = project(lines, rows=rows, final_words=[
        entry(1., '啊', lines[0], sound=dict(gain=-8.)),                                  # tier 2
        entry(9., '呢', lines[2], facts={}, main=dict(state='unknown'))])                  # tier 5: no evidence against
    p.asr_evidence['segment:2'].update(moss_text=lines[1], firered_text='二号句子名称对了')
    p._qc_result = QCResult({'c1': (QCIssue('model_disagreement', QCSeverity.CRITICAL, QCCategory.ASR, 'c1', '候选', '写法不同',
                                            (QCEvidence('FireRed', '二号句子名称对了', 'firered'),)),)})
    return p


def test_ranking_follows_the_tiers_then_advice_then_time():
    p = ranked_project()
    found = lc.build(p)
    assert [(item['tier'], item['cue_id']) for item in found.items] == [(1, 'c3'), (2, 'c0'), (3, 'c1'), (5, 'c2'), (5, 'c4')]
    assert [item['priority'] for item in found.items] == [500., 400., 300., 100., 100.]
    assert found.select('top') == [0, 1, 2]
    # 个人化学习只在同一档里调先后；保护和依据原样放进证据。
    seen = {}

    def advise(items, context):
        seen.update(context=context, ids=[item['id'] for item in items], states={item['state'] for item in items})
        late = next(item['id'] for item in items if item['cue_id'] == 'c4')
        return {late: dict(rank_delta=3.5, protect=True, basis=['同一位主播确认过 2 次'], shadow=dict(score=.2), noise=1),
                'listen:unknown': dict(rank_delta=99)}
    advised = lc.build(p, advise=advise)
    assert [(item['tier'], item['cue_id']) for item in advised.items] == [(1, 'c3'), (2, 'c0'), (3, 'c1'), (5, 'c4'), (5, 'c2')]
    learned = advised.items[3]['evidence']['learned']
    assert learned == dict(rank_delta=3.5, protect=True, basis=['同一位主播确认过 2 次'], shadow=dict(score=.2))
    assert advised.items[3]['priority'] == 103.5 and all('learned' not in item['evidence'] for item in advised.items[:3])
    assert seen['context']['project_id'] == p.project_id and seen['context']['primary_model'] == 'qwen3-asr-flash-filetrans'
    assert seen['context']['language'] == 'zh' and seen['context']['media_identity']['sha256'] == 'ab'*32
    assert sorted(seen['ids']) == sorted(found.by_id) and seen['states'] == {'open', 'done'}
    assert lc.build(p, advise=lambda items, context: 1/0).items == found.items       # a broken adviser changes nothing
    # 用户处理过的沉到后面：程序去掉的那个字确认之后，不再排第一。
    decide(p, found.items[0], 'confirm_extra')
    again = lc.build(p)
    assert [item['cue_id'] for item in again.items] == ['c0', 'c1', 'c2', 'c4', 'c3'] and again.items[-1]['priority'] == -500.
    assert again.select('top') == [0, 1] and again.select('done') == [4] and again.select('learned') == [4]


def test_states_filters_and_the_stale_decision_rule():
    lines = ['今天去哪里啊', '我先看看这个', '后面一句话嘛']
    p = project(lines, final_words=[entry(1.25, '啊', lines[0]), entry(4.0, '我', lines[1], where='first_word'),
                                    entry(9.25, '嘛', lines[2])])
    found = lc.build(p)
    first, second, third = (found.by_id[key] for key in ('listen:extra_tail:c0:1250:啊', 'listen:extra_head:c1:4000:我',
                                                         'listen:extra_tail:c2:9250:嘛'))
    counts = found.counts()
    assert counts == dict(top=3, extra=3, missing=0, dispute=0, done=0, open=3, skipped=0, learned=0, unlearned=0, **{'break': 0})
    assert found.counts() is counts and found.select('top') is found.select('top')            # cached
    assert counts == {key: len(found.select(key)) for key, _label in lc.FILTERS}              # one pass, the same rules
    # 确认多字：字删掉了，决定记的是删后的文字。
    p.cues[0].text = '今天去哪里'
    decide(p, first, 'confirm_extra', text='今天去哪里')
    decide(p, second, 'skip', learned=False)
    decide(p, third, 'editing_choice', learned=False)
    assert set(found.refresh(p, ['c0', 'c1', 'c2'])) == {first['id'], second['id'], third['id']}
    assert (first['state'], first['span'], first['text'], first['learn']) == ('done', None, '今天去哪里', 'learned')
    assert (second['state'], second['decision_name'], second['learn']) == ('skipped', 'skip', 'excluded')
    assert (third['state'], third['decision'], third['learn']) == ('done', 'd-editing_choice', 'excluded')
    assert found.counts() == dict(top=0, extra=3, missing=0, dispute=0, done=2, open=0, skipped=1, learned=1, unlearned=2,
                                  **{'break': 0})
    assert [found.items[i]['id'] for i in found.select('skipped')] == [second['id']]
    assert found.refresh(p, ['c0', 'c1', 'c2']) == [] and found.refresh(p, ['nobody']) == []
    # 上一句的文字也跟着更新。
    assert second['prev_text'] == '今天去哪里'
    # 决定之后这一句又改了：可疑的字还在 → 决定作废；字不在了 → 决定留着。
    p.cues[1].text = '我先看一看这个'
    p.cues[2].text = '后面一句'
    found.refresh(p, ['c1', 'c2'])
    assert (second['state'], second['decision'], second['decision_name'], second['learn']) == ('open', None, None, '')
    assert (third['state'], third['span']) == ('done', None)
    # 删掉之后句尾碰巧又是同一个字，也不把它当成那个可疑的字。
    twice = project(['好啊啊'], final_words=[entry(.5, '啊', '好啊啊')])
    again = lc.build(twice)
    twice.cues[0].text = '好啊'
    decide(twice, again.items[0], 'confirm_extra', text='好啊')
    again.refresh(twice)
    assert again.items[0]['span'] is None and again.items[0]['state'] == 'done'
    # 字幕被删掉：这一条还在清单里，文字是空的。
    del p.cues[0]
    found.refresh(p, ['c0'])
    assert first['text'] == '' and first['gone'] is True and first['state'] == 'done'


def test_ids_are_the_same_after_two_builds_and_after_reopening(tmp_path):
    p = ranked_project()
    first = lc.build(p)
    assert [item['id'] for item in lc.build(p).items] == [item['id'] for item in first.items]
    target = first.by_id['listen:extra_tail:c0:1000:啊']
    p.cues[0].text = '一号句子'
    decide(p, target, 'confirm_extra', text='一号句子')
    dispute = next(item for item in first.items if item['kind'] == 'model_dispute')
    path = save_project(p, tmp_path/'listen.2byteproj')
    reopened = load_project(path)
    again = lc.build(reopened)
    assert sorted(again.by_id) == sorted(set(first.by_id)-{dispute['id']})        # the issue view is not saved with the project
    kept = again.by_id[target['id']]
    assert (kept['state'], kept['decision'], kept['span'], kept['text']) == ('done', 'd-confirm_extra', None, '一号句子')
    assert again.by_id['listen:extra_tail:c3:13250:哈']['state'] == 'done'
    # 改对了之后原来的提示没了：处理过的那一条凭存下的决定留在「已处理」里。
    reopened.studio_state.setdefault(DECISIONS, {})[dispute['id']] = dict(
        status='resolved', input_version=lc.text_version('二号句子名称对了'), decision='correct', decision_id='d9',
        edit_intent='ASR_SUBSTITUTION', learned=True, made_by='user', made_at='2026-12-24T00:00:00Z')
    reopened.studio_state[DECISIONS]['listen:not_a_kind:c1:0:'] = dict(decision='skip')
    reopened.studio_state[DECISIONS]['listen:extra_tail:missing-cue:0:啊'] = dict(decision='skip')
    reopened.studio_state[DECISIONS]['reviewed:c1'] = dict(status='resolved')
    restored = lc.build(reopened)
    assert sorted(restored.by_id) == sorted(first.by_id)
    back = restored.by_id[dispute['id']]
    assert (back['kind'], back['cue_id'], back['state'], back['decision'], back['learn']) == ('model_dispute', 'c1', 'done', 'd9', 'learned')
    assert back['reason']['code'] == 'decided_earlier' and back['evidence']['restored_from_decision'] is True
    assert restored.items.index(back) in restored.select('done') and restored.items.index(back) in restored.select('dispute')


def test_a_timeline_caption_is_matched_and_ranged_by_its_source_receipt():
    lines = ['剪过的工程里这一句啊', '这一句是后来手写的']
    p = SubtitleProject(StudioMedia('', duration_ms=90000), cues=[StudioCue('a', 20000, 23000, lines[0]),
                                                                  StudioCue('b', 24000, 27000, lines[1])])
    p.validate()
    p.render_settings['_cue_domain'] = 'timeline'
    p.studio_state['caption_timeline'] = dict(version=1, instances={'a': dict(
        source_cue_id='a', source_start_ms=60000, source_end_ms=63000, source_path='', evidence_refs=[], text=lines[0])})
    p.studio_state['speaker_audio_sources'] = {'S00': dict(lane_id='A2', source_key='k', stream_index=1)}
    p.generation_metadata = dict(speech_coverage=dict(final_words=[entry(62.25, '啊', lines[0]), entry(25.5, '的', lines[1])]),
                                 media_identity=dict(path='D:/rec/a.mp4', sha256='cd'*32))
    found = lc.build(p)
    assert len(found.items) == 1                           # the hand-written line has no evidence clock to match on
    item = found.items[0]
    assert item['cue_id'] == 'a' and item['source_range'] == [62.25, 62.45] and item['clock'] == 'source'
    assert item['time_ms'] == 20000 and item['media'] == dict(identity=p.generation_metadata['media_identity'], lane='A2')
    # 在已经剪过的时间轴上识别的：那个「源」时钟是当时的时间轴，如实标出。
    p.generation_metadata['timeline_recognition'] = dict(sequence={})
    assert lc.build(p).items[0]['media']['basis'] == 'captured_timeline'
    # 这一句被挪动之后，显示位置跟着走，声音范围不变。
    p.cues[0].start_ms, p.cues[0].end_ms = 30000, 33000
    found.refresh(p, ['a'])
    assert item['time_ms'] == 30000 and item['source_range'] == [62.25, 62.45]
    # 没有回执的时间轴字幕只有工程时间：整句的提示如实写成时间轴时钟。
    p._qc_result = QCResult({'b': (QCIssue('merge_fragment', QCSeverity.WARNING, QCCategory.TEXT, 'b', '断句', '断点'),)})
    broken = one(lc.build(p), 'line_break')
    assert broken['clock'] == 'timeline' and broken['source_range'] == [24., 27.] and 'basis' not in broken['media']


def synthetic(count):
    lines = [f'第{index}句话的内容大概这么长啊' for index in range(count)]
    cues, evidence, listed = [], {}, []
    for index, text in enumerate(lines):
        start = index*4.
        row = evidence_row(start, text)
        if index % 50 == 7:                                # 2 %: a doubtful last word
            listed.append(entry(row['caption_arbitration']['provider_source']['valid_word_times'][-1]['start'], '啊', text,
                                sound=dict(gain=-7.)))
        elif index % 33 == 5:                              # 3 %: a word the program removed
            raw = text+'嗯'
            row = evidence_row(start, text, raw=raw, word_rows=words(start, raw), recording_edit=dict(
                kind='remove_verified_tail', before=raw, after=text, start=start+len(text)*.25, end=start+len(raw)*.25,
                verified_by='tail-evidence-v3', words=[dict(text='嗯', start=start+len(text)*.25, end=start+len(raw)*.25, evidence={})]))
        elif index % 40 == 3:                              # an overlong word
            row['caption_arbitration']['provider_source']['valid_word_times'][2]['end'] += 1.4
        ref = f'segment:{index+1}'
        cues.append(StudioCue(f'c{index}', index*4000, index*4000+3000, text, evidence_refs=[ref]))
        evidence[ref] = row
    p = SubtitleProject(StudioMedia('', duration_ms=count*4000), cues=cues)
    p.validate(owned=True)
    p.asr_evidence = evidence
    p.generation_metadata = dict(language={'code': 'zh'}, models=dict(primary_asr_backend='api', qwen_asr_api_model='q'),
                                 speech_coverage=dict(final_words=listed))
    p._qc_result = QCResult({f'c{index}': (QCIssue('merge_fragment', QCSeverity.WARNING, QCCategory.TEXT, f'c{index}', '断句', '断点'),)
                             for index in range(0, count, 25)})
    return p


@pytest.mark.parametrize('count', [300, 3000, 10000])
def test_a_long_project_builds_fast_and_one_caption_refreshes_in_place(count):
    p = synthetic(count)
    from twobyteasr.subtitle_rules.current_issues import current_issue_view
    current_issue_view(p)                                  # the workbench has published it before the mode opens
    best = None
    for _ in range(3):
        started = time.perf_counter()
        found = lc.build(p)
        elapsed = (time.perf_counter()-started)*1000
        best = elapsed if best is None else min(best, elapsed)
    assert len(found.items) >= count*.08 and found.build_ms <= elapsed+1
    target = next(item for item in found.items if item['kind'] == 'extra_tail' and item['state'] == 'open')
    cue = next(c for c in p.cues if c.id == target['cue_id'])
    cue.text = cue.text[:-1]
    decide(p, target, 'confirm_extra', text=cue.text)
    started = time.perf_counter()
    changed = found.refresh(p, [cue.id])
    one_ms = (time.perf_counter()-started)*1000
    assert target['id'] in changed and target['state'] == 'done'
    started = time.perf_counter()
    counts = found.counts()
    counts_ms = (time.perf_counter()-started)*1000
    started = time.perf_counter()
    found.refresh(p)
    all_ms = (time.perf_counter()-started)*1000
    print(f'LISTEN_PERF cues={count} items={len(found.items)} build_ms={best:.1f} refresh_one_ms={one_ms:.2f} '
          f'counts_ms={counts_ms:.2f} refresh_all_ms={all_ms:.1f}')
    assert counts['done'] == 1 and counts['open'] == len(found.items)-1
    assert best < 1500 and one_ms < 30                     # generous: the machine is shared with other sessions
