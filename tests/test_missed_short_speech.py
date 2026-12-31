"""2026-12-23, second review of job 4bd6880c: speech that disappeared without a note.

A phrase in a hole under 1.5 s was no gap for the voice detector and "owned by
the gap fill" for the overlap check, so nobody listed it (还请两位指教 at
1268.06). One and two character answers left no trace. 只高跟鞋 lost its 鞋
because the piece the retry left over held one character. No audio here: the
times come from the report, the online answers are played by the test.
"""
import copy
import json
from types import SimpleNamespace as NS

import pytest

import subtitle_core  # noqa: F401 - import order of the recognition package
from twobyteasr.recognition import overlap_fill, speech_coverage as coverage
from twobyteasr.recognition.recognition_outcome import normalize_recognition_outcome
from twobyteasr.recognition.run_context import RuntimeContext


def timed(text, low, high):
    step = (high-low)/len(text)
    return [dict(text=c, start=round(low+i*step, 3), end=round(low+(i+1)*step, 3), confidence=.9)
            for i, c in enumerate(text)]


def line(text, low, high, **extra):
    words = timed(text, low, high)
    return dict(start=low, end=high, text=text, speaker='S00', source='api-primary', words=words,
                provider_source=dict(raw_sentence_text=text+'。', valid_word_times=words), **extra)


class Legacy:
    def __init__(self):
        self.events, self.reviews = [], []

    def record_run_event(self, name, **kw):
        self.events.append((name, copy.deepcopy(kw)))

    def add_review_item(self, timestamp, category, detail, text='', priority=1, severity=None, **kw):
        self.reviews.append(dict(timestamp=timestamp, category=category, detail=detail, severity=severity, **kw))


def run(rows, heard, voice, answers=(), *, duration=None, runner=None):
    """The pipeline's order with speakers off; ``answers`` are what the online model says on a retry."""
    legacy, context = Legacy(), RuntimeContext(job_id='missed', requested_language='zh')
    asked = []

    def online(a, b):
        asked.append((round(a, 2), round(b, 2)))
        if runner:
            return runner(a, b)
        found = []
        for text, low, high in answers:
            words = [w for w in timed(text, low, high) if a <= (w['start']+w['end'])/2 <= b]
            if words:
                found.append(dict(start=words[0]['start'], end=words[-1]['end'], text=''.join(w['text'] for w in words),
                                  speaker='RECOVERY_1_S00', words=words,
                                  provider_source=dict(raw_sentence_text='', valid_word_times=words)))
        return found

    payload = dict(segments=copy.deepcopy(rows), references=copy.deepcopy(rows), execution={})
    tokens = [w for part in heard for w in timed(*part)]
    state = coverage.audit_primary(payload, [dict(start=a, end=b, detector='firered_vad', confidence=.8) for a, b in voice],
                                   context, duration=duration or voice[-1][1]+5, legacy=legacy, runner=online, source='api',
                                   independent=tokens, fill_independent=True)
    overlap_fill.add_overlap_rows(state, payload, tokens, legacy, insert=False)
    coverage.finalize(context, payload['segments'], legacy)
    return NS(state=state, texts=[r['text'] for r in payload['segments']], rows=payload['segments'], asked=asked,
              reviews=legacy.reviews, legacy=legacy)


def outcome(done):
    report = dict(schema_version=1, status='success', media=dict(name='a.mp4', path='a.mp4'),
                  stages=[dict(index=11, label='保存识别结果与工程', status='completed')],
                  events=[dict(event='studio_project_saved', project_path='a.2byteproj')], review_items=[],
                  polishing_summary={}, terminology_summary={},
                  result=dict(segment_count=2, cue_count=2, outputs=dict(project='a.2byteproj'),
                              speech_coverage=done.state, **coverage.counts(done.state)))
    return normalize_recognition_outcome(report)


ASKED = line('你真的要去吗', 10., 11.2)
ANSWERED = line('那我们走吧', 12.65, 13.65)
BOTH = [('你真的要去吗', 10., 11.2), ('那我们走吧', 12.65, 13.65)]
VOICE = [(9.9, 14.)]


def with_heard(text, low, high):
    return [BOTH[0], (text, low, high), BOTH[1]]


# ---- a phrase in a hole under 1.5 s ----------------------------------------

def test_a_phrase_in_a_short_hole_is_a_gap_of_its_own_and_gets_the_normal_retry():
    done = run([ASKED, ANSWERED], with_heard('救命啊快跑', 11.4, 12.4), VOICE, [('救命啊快跑', 11.42, 12.38)])
    assert len(done.asked) == 1 and done.texts == ['你真的要去吗', '救命啊快跑', '那我们走吧']
    gap, = done.state['gaps']
    assert gap['status'] == 'recovered' and gap['recovery_source'] == 'api'
    assert gap['nominated_by'] == 'independent_words' and 11.2 <= gap['start'] < gap['end'] <= 12.65


def test_without_an_online_answer_the_independent_words_fill_it_and_are_listed():
    done = run([ASKED, ANSWERED], with_heard('救命啊快跑', 11.4, 12.4), VOICE)
    assert done.texts == ['你真的要去吗', '救命啊快跑', '那我们走吧']
    assert [r['category'] for r in done.reviews] == ['FireRed 补字待试听']


def test_the_reported_hole_between_two_lines_is_not_lost():
    rows = [line('完成了八千多条这个考验吗', 1265.31, 1268.35), line('原来是你', 1269.71, 1271.03)]
    heard = [('完成了八千多条这个考验吗', 1265.3, 1268.), ('还请两位指教', 1268.06, 1269.62), ('原来是你', 1269.7, 1271.)]
    done = run(rows, heard, [(1258.44, 1269.45), (1269.48, 1270.83)])
    assert '还请两位指教' in done.texts


def test_two_characters_in_a_short_hole_are_listed_not_written():
    done = run([ASKED, ANSWERED], with_heard('救命', 11.7, 12.1), VOICE)
    assert done.texts == ['你真的要去吗', '那我们走吧']
    gap, = coverage.pending(done.state)
    assert gap['classification'] == 'uncertain_speech' and gap['evidence']['independent_hint'] == '救命'
    assert '「救命」' in done.reviews[0]['detail'] and done.reviews[0]['severity'] == 'info'
    assert outcome(done).status_label == '已完成 · 有待检查项'


@pytest.mark.parametrize('heard,voice', [
    ([('你真的要去吗吗', 10., 11.5), BOTH[1]], VOICE),                              # a doubled last syllable
    ([BOTH[0], ('那那我们走吧', 12.3, 13.65)], VOICE),                              # a doubled first syllable
    ([('你真的要去嘛', 10., 11.7), BOTH[1]], VOICE),                                # the line's own end, heard a bit later
    (with_heard('啊', 11.8, 12.2), VOICE),                                         # a breath
    (with_heard('嗯哈哈', 11.6, 12.2), VOICE),                                     # laughter
    (with_heard('救命啊快跑', 11.4, 12.4), [(9.9, 11.25), (12.6, 14.)]),            # words where no voice was detected (music)
    ([BOTH[0], ('那我们走吧', 12.45, 13.5)], VOICE),
])
def test_neighbours_breaths_and_music_do_not_become_gaps(heard, voice):
    done = run([ASKED, ANSWERED], heard, voice)
    assert not done.state['gaps'] and not done.asked and not done.reviews
    assert done.texts == ['你真的要去吗', '那我们走吧']


# ---- one and two characters in a gap the voice detector found ---------------

LATER = line('那我们走吧', 13.4, 14.4)


def reply(text, answers=(), **options):
    return run([ASKED, LATER], [BOTH[0], (text, 11.9, 11.9+.2*len(text)), ('那我们走吧', 13.4, 14.4)], [(9.9, 14.5)],
               answers, **options)


def test_a_one_character_reply_is_recorded_and_offered():
    done = reply('好')
    gap, = coverage.pending(done.state)
    assert gap['evidence']['independent_hint'] == '好' and len(done.asked) == 1
    assert done.texts == ['你真的要去吗', '那我们走吧']                   # never written from FireRed alone
    assert '「好」' in done.reviews[0]['detail'] and '「好」' in outcome(done).review_notes[0]
    assert coverage.report_state(done.state)['gaps'][0]['evidence']['independent_hint'] == '好'


def test_the_retry_writes_a_reply_both_models_hear():
    assert reply('好', [('好的', 11.88, 12.3)]).texts == ['你真的要去吗', '好的', '那我们走吧']


def test_a_reply_that_is_written_says_nothing_about_the_rest_of_its_gap():
    later = line('那我们走吧', 16., 17.)
    done = run([ASKED, later], [BOTH[0], ('好', 11.9, 12.1), ('那我们走吧', 16., 17.)], [(9.9, 17.)], [('好的', 11.88, 12.3)])
    assert done.texts == ['你真的要去吗', '好的', '那我们走吧']
    rest, = coverage.pending(done.state)
    assert rest['remaining_ranges'] == [[12.55, 15.75]] and not rest['evidence'].get('independent_hint')
    assert '两个模型都没有识别出文字' in coverage.gap_reason(rest)


def test_another_answer_than_the_heard_one_is_not_written():
    done = reply('好', [('谢谢观看', 11.8, 12.6)])
    assert done.texts == ['你真的要去吗', '那我们走吧']
    gap, = coverage.pending(done.state)
    assert gap['evidence']['independent_hint'] == '好' and gap['attempts'][-1]['unconfirmed_text'] == '谢谢观看'


def test_a_failed_retry_of_a_short_reply_does_not_make_the_task_incomplete():
    def broken(a, b):
        raise RuntimeError('Read timed out')
    done = reply('不要', runner=broken)
    assert coverage.counts(done.state) == dict(speech_gap_count=0, speech_failure_count=0, speech_confirmation_count=1)
    assert 'timed out' in done.state['gaps'][0]['attempts'][-1]['optional_error']


def test_a_breath_in_a_gap_is_recorded_without_a_retry_or_a_warning():
    done = reply('嗯')
    gap, = coverage.pending(done.state)
    assert not done.asked and gap['evidence']['independent_sound'] == '嗯' and '「嗯」' in coverage.gap_reason(gap)
    assert outcome(done).status_label == '完成'


def test_the_neighbours_edge_is_no_reply():
    done = run([ASKED, LATER], [('你真的要去吗', 10., 11.2), ('吗', 11.6, 11.8), ('那我们走吧', 13.4, 14.4)], [(9.9, 14.5)])
    gap, = coverage.pending(done.state)
    assert not done.asked and not gap['evidence'].get('independent_hint')


@pytest.mark.parametrize('workers', [False, True])
def test_short_replies_only_use_what_real_gaps_left_of_the_budget(workers):
    rows, tokens, speech = [], [], []
    for index in range(30):
        at = index*10.
        rows.append(line('你真的要去吗', at, at+1.2))
        tokens += timed('你真的要去吗', at, at+1.2)+timed('好' if index < 20 else '我们马上就到', at+3., at+3.2 if index < 20 else at+4.4)
        speech.append(dict(start=at, end=at+5., detector='firered_vad', confidence=.8))
    asked = []

    def online(a, b):
        asked.append(a)
        return []
    online.parallel_gaps = workers
    state = coverage.make_state(speech, rows, duration=310.)
    coverage.corroborate(state, tokens, rows=rows)
    coverage.recover(state, rows, online, source='api', max_requests=12, context_seconds=1)
    assert len(asked) == 12 and sum(a > 199 for a in asked) == 10
    assert not state.get('budget_exhausted')                           # every supported gap was asked for


# ---- 1553.96 鞋 ------------------------------------------------------------

SHOE = [line('可能有蹊跷我正在派人去找', 1546., 1550.46), line('那', 1553.11, 1553.71), line('这样就好找人了呀', 1558.75, 1560.71)]
SHOE_HEARD = [('可能有蹊跷我正在派人去找', 1546., 1550.4), ('哦还有个好消息', 1551.2, 1552.75), ('那', 1553.05, 1553.22),
              ('只高跟', 1553.22, 1553.9), ('鞋', 1553.9, 1554.34), ('是几年前流行的旧款手工定制独家现饭', 1554.4, 1558.15),
              ('这样就好找人了呀', 1558.7, 1560.7)]
SHOE_VOICE = [(1546.9, 1548.43), (1551.02, 1552.79), (1552.9, 1558.22), (1558.38, 1560.17)]
SHOE_ANSWERS = [('哦还有个好消息', 1551.26, 1552.77), ('是几年前流行的旧款手工定制独家限份', 1554.44, 1558.2)]


def test_the_shoe_comes_back_as_missed_speech_not_as_a_second_voice():
    done = run(SHOE, SHOE_HEARD, SHOE_VOICE, SHOE_ANSWERS)
    assert ''.join(done.texts) == '可能有蹊跷我正在派人去找哦还有个好消息那只高跟鞋是几年前流行的旧款手工定制独家限份这样就好找人了呀'
    shoe, = [r for r in done.rows if r['text'] == '只高跟鞋']
    assert shoe['start'] >= 1553.71 and shoe['end'] <= 1554.44          # one lane: beside its neighbours, not over them
    assert not done.state['overlap_fill']['rows']
    assert [r['category'] for r in done.reviews] == ['FireRed 补字待试听']


def test_a_run_mostly_under_the_primary_is_still_a_second_voice():
    primary = [line('那我们先去楼下看一看吧', 0., 5.), line('好的没问题', 7., 8.)]
    heard = [('那我们先去楼下看一看吧', 0., 2.4), ('快点把东西拿过来', 2.5, 5.6), ('好的没问题', 7., 8.)]
    done = run(primary, heard, [(0., 5.8), (6.9, 8.)])
    assert [r['text'] for r in done.state['overlap_fill']['rows']] == ['快点把东西拿过来']


def test_words_the_voice_detector_did_not_hear_keep_their_note():
    """2562.98: ten characters, 32 % under the primary, no voice detected in the hole."""
    rows = [line('哎呀我的天呐', 2562.38, 2563.94), line('需要帮助吗', 2566.1, 2566.94)]
    heard = [('哎呀我的天', 2562.3, 2562.9), ('哪这件衣服跟你真是太', 2562.98, 2566.02), ('需要帮助吗', 2566.1, 2566.9)]
    done = run(rows, heard, [(2562.3, 2563.42), (2565.79, 2567.)])
    assert done.texts == ['哎呀我的天呐', '需要帮助吗'] and not done.state['gaps']
    assert [r['category'] for r in done.reviews] == ['叠话待试听']


# ---- 367.41 and 则 ----------------------------------------------------------

RULES = [line('感谢您选择并信赖您协会啊', 364.93, 367.16), line('武装女仆', 370.18, 371.66)]
RULES_HEARD = [('感谢您选择并信赖您协会啊', 364.9, 367.1), ('无条件服从准', 368.69, 369.89), ('则', 369.93, 370.16),
               ('武装女仆', 370.18, 371.6)]
RULES_VOICE = [(364.9, 372.11)]


def test_a_lost_last_character_and_a_silent_second_are_two_places_with_their_own_evidence():
    done = run(RULES, RULES_HEARD, RULES_VOICE, [('无条件服从准', 368.69, 369.91)])
    assert done.texts == ['感谢您选择并信赖您协会啊', '无条件服从准', '武装女仆']
    silent, last = sorted(coverage.pending(done.state), key=lambda g: g['start'])
    assert silent['remaining_ranges'] == [[367.41, 368.44]] and last['remaining_ranges'] == [[369.93, 370.16]]
    assert '两个模型都没有识别出文字' in coverage.gap_reason(silent) and '「则」' in coverage.gap_reason(last)
    assert silent['id'] != last['id'] and len(done.asked) == 1
    shown = outcome(done)
    assert shown.core_status == 'completed' and shown.status_label == '已完成 · 有待检查项'
    assert [r['timestamp'] for r in done.reviews] == [367.41, 369.93]
    saved = json.loads(json.dumps(coverage.report_state(done.state), ensure_ascii=False))
    assert coverage.gap_facts(saved, ('uncertain_speech',)) == coverage.gap_facts(done.state, ('uncertain_speech',))


def test_the_retry_with_context_brings_the_last_character_back():
    done = run(RULES, RULES_HEARD, RULES_VOICE, [('无条件服从准则', 368.69, 370.16)])
    assert done.texts[1] == '无条件服从准则'
    gap, = coverage.pending(done.state)
    assert gap['remaining_ranges'] == [[367.41, 368.44]]


@pytest.mark.parametrize('rows,error', [([], 'no_usable_captions'), ([], 'timeout')])
def test_a_short_place_stays_open_until_something_is_written_there(rows, error):
    """A place under a second used to turn 已补回 when a retry brought nothing."""
    gap = dict(id='g', start=10., end=12., status='partial', classification='supported_speech_gap', attempts=[],
               recovered_ranges=[[10., 11.4]], remaining_ranges=[[11.4, 12.]], evidence=dict(speech_corroborated=True))
    coverage.update_gap(gap, rows, source='studio_range_recognition', error='' if error == 'no_usable_captions' else error)
    assert gap['status'] != 'recovered' and gap['remaining_ranges'] == [[11.4, 12.]]
    coverage.update_gap(gap, [dict(start=11.4, end=12., text='快跑')], source='studio_range_recognition')
    assert gap['status'] == 'recovered'


def test_places_named_by_the_independent_words_go_with_a_language_discard():
    done = run([ASKED, ANSWERED], with_heard('救命啊快跑', 11.4, 12.4), VOICE)
    payload = dict(segments=done.rows)
    coverage.discard_independent_fill(done.state, payload)
    assert [r['text'] for r in payload['segments']] == ['你真的要去吗', '那我们走吧'] and not done.state['gaps']


def test_a_short_reply_waits_for_a_supported_gap_of_several_pieces():
    rows = [line('你真的要去吗', 0., 1.2), line('那我们走吧', 8., 9.), line('前面有人', 20., 21.), line('你别过去', 23., 24.),
            line('他手上有东西', 28., 29.)]
    tokens = [*timed('你真的要去吗', 0., 1.2), *timed('好', 4., 4.2), *timed('那我们走吧', 8., 9.), *timed('前面有人', 20., 21.),
              *timed('我知道你先等一下', 21.2, 22.8), *timed('你别过去', 23., 24.), *timed('让我来看看吧', 25., 27.)]
    asked = []

    def online(a, b):
        asked.append(a)
        return []
    online.parallel_gaps = True
    state = coverage.make_state([dict(start=0., end=30., detector='firered_vad', confidence=.8)], rows, duration=30.)
    coverage.corroborate(state, tokens, rows=rows)
    supported = [g for g in coverage.pending(state) if g['classification'] == 'supported_speech_gap']
    supported[-1]['remaining_ranges'] = [[24.25, 25.5], [26.2, 27.75]]
    coverage.recover(state, rows, online, source='api', max_requests=len(supported), context_seconds=1)
    assert len(supported) == 2 and all(a > 19 for a in asked) and len(asked) == 2


def test_one_shared_syllable_does_not_cut_a_second_voice_in_two():
    """2585.70: 这件衣服跟 over 稍等一下, the yi of both; 服跟 alone was written as a missed line."""
    rows = [line('我马上就穿好了请稍等一下', 2583., 2586.16), line('好我们去首饰店', 2587.7, 2589.)]
    done = run(rows, [('我马上就穿好了请稍等', 2583., 2585.65), ('这件衣服跟', 2585.7, 2586.38), ('你真是太搭了', 2586.49, 2587.44),
                      ('好我们去首饰店', 2587.7, 2589.)], [(2582.72, 2587.46)], [('你真是太搭了', 2586.49, 2587.44)])
    assert done.texts == ['我马上就穿好了请稍等一下', '你真是太搭了', '好我们去首饰店']
    assert [r['detail'] for r in done.reviews if '这件衣服跟' in r['detail']] and not coverage.pending(done.state)


def test_a_reply_typed_by_the_user_no_longer_stands_for_the_silent_rest():
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
    from twobyteasr.recognition.speech_recovery_project import project_ranges
    done = run([ASKED, line('那我们走吧', 16., 17.)], [BOTH[0], ('好', 11.9, 12.1), ('那我们走吧', 16., 17.)], [(9.9, 17.)])
    project = SubtitleProject(media=StudioMedia(path='a.wav', duration_ms=20000))
    project.generation_metadata[coverage.KEY] = state = copy.deepcopy(done.state)
    gap, = coverage.pending(state)
    gap.update(recovered_ranges=[[11.6, 12.5]], remaining_ranges=[[12.5, 15.75]])
    saved = json.dumps(state, ensure_ascii=False)
    assert '「好」' in coverage.gap_reason(project_ranges(project)[0])
    project.cues = [StudioCue('u', 11600, 12500, '好', 'S01')]
    assert '两个模型都没有识别出文字' in coverage.gap_reason(project_ranges(project)[0])
    assert json.dumps(project.generation_metadata[coverage.KEY], ensure_ascii=False) == saved


def test_a_refused_window_with_only_uncertain_voice_does_not_stop_the_task():
    legacy, context = Legacy(), RuntimeContext(job_id='refused', requested_language='zh')
    refused = dict(id='x', start=5., end=9., reason='content_blocked', first_missing_stage='raw_response', attempts=[],
                   status='needs_confirmation', evidence='speech_unconfirmed', recovered_ranges=[], remaining_ranges=[[5., 9.]])
    payload = dict(segments=[line('你好你好', 0., 2.)], references=[], execution={}, speech_gap_results=[refused])
    coverage.audit_primary(payload, [], context, duration=10., legacy=legacy, source='api')
    coverage.finalize(context, payload['segments'], legacy)
    gap, = coverage.pending(context.speech_coverage)
    assert gap['remaining_ranges'] == [[5., 9.]] and coverage.gap_reason(gap) == '服务内容安全审查拒绝'
