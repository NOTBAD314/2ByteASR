"""2026-12-23, job 4bd6880c: one hour ended 部分完成 over 1.03 s.

VAD heard 367.410-369.930 without a line and FireRed heard six words at its
end (无条件服从准). The retry returned those words; the 1.03 s before them kept
the whole gap's evidence, and only a count was shown. The retry also cut the
last word off, because it listened to the gap alone.
"""
import copy
import json
import pickle

import pytest

from twobyteasr.recognition import speech_coverage as coverage
from twobyteasr.recognition.recognition_outcome import normalize_recognition_outcome


LINES = [dict(start=360., end=367.16, text='接下来是第三条', speaker='API_S01'),
         dict(start=370.18, end=374., text='违反者会被请出去', speaker='API_S01')]
SPEECH = [dict(start=360, end=374, detector='firered_vad', confidence=.95)]
HEARD = '无条件服从准'


def chars(start, text, step=.25):
    return [dict(text=c, start=round(start+i*step, 3), end=round(start+(i+1)*step, 3), confidence=.9)
            for i, c in enumerate(text)]


def supported(tokens):
    state = coverage.make_state(SPEECH, LINES, duration=400)
    assert len(state['gaps']) == 1 and coverage.corroborate(state, tokens)
    return state


def recovered_line(start=368.69, end=369.89, text=HEARD):
    return dict(start=start, end=end, text=text, speaker='API_S01')


def partly_recovered(tokens):
    state = supported(tokens)
    rows = coverage.recover(state, list(LINES), lambda a, b: [recovered_line()], source='api')
    return state, rows


def test_words_already_recovered_do_not_vouch_for_the_silence_before_them():
    tokens = chars(368.69, HEARD, .2)
    state, rows = partly_recovered(tokens)
    gap = state['gaps'][0]
    assert gap['classification'] == 'supported_speech_gap' and gap['remaining_ranges']
    assert coverage.reassess_remaining(state, rows, tokens) == [gap['id']]
    assert gap['classification'] == 'uncertain_speech' and gap['status'] == 'needs_confirmation'
    # Still listed, with its place, length and reason: nothing is hidden.
    facts = coverage.gap_facts(state, ('uncertain_speech',))
    assert facts['count'] == 1 and facts['seconds'] == 1.03 and facts['rows'][0]['ranges'] == [[367.41, 368.44]]
    assert '两个模型都没有识别出文字' in facts['rows'][0]['reason']
    assert coverage.counts(state) == dict(speech_gap_count=0, speech_failure_count=0, speech_confirmation_count=1)


def test_an_unrecovered_word_in_the_rest_keeps_the_task_partial():
    """No length threshold: a one-word remainder under a second stays 部分完成."""
    tokens = chars(367.6, '必须', .2)+chars(368.69, HEARD, .2)
    state, rows = partly_recovered(tokens)
    assert coverage.reassess_remaining(state, rows, tokens) == []
    gap = state['gaps'][0]
    assert gap['classification'] == 'supported_speech_gap'
    assert gap['remaining_evidence']['text'] == '必须'
    assert '「必须」' in coverage.gap_reason(gap)
    assert coverage.counts(state)['speech_gap_count'] == 1


@pytest.mark.parametrize('change', [
    lambda g: g['evidence'].update(speech_verified=True),              # a person or service confirmed speech
    lambda g: g.update(error_category='timeout'),
    lambda g: g['attempts'].append(dict(source='api', error='timeout')),
    lambda g: g.update(recovered_ranges=[]),                           # nothing came back at all
])
def test_other_evidence_or_a_failed_retry_keeps_the_gap(change):
    tokens = chars(368.69, HEARD, .2)
    state, rows = partly_recovered(tokens)
    change(state['gaps'][0])
    assert coverage.reassess_remaining(state, rows, tokens) == []
    assert state['gaps'][0]['classification'] == 'supported_speech_gap'


# ---- the retry listens around the gap --------------------------------------

def worded(start, text, step=.2):
    words = chars(start, text, step)
    return dict(start=words[0]['start'], end=words[-1]['end'], text=text, speaker='A', words=words)


def test_the_retry_keeps_the_last_word_and_drops_its_context():
    # 1 s of context on both sides: 第三条 | 无条件服从准则 | 违反者
    row = worded(366.5, '第三条无条件服从准则违反者', .3)
    hole = (367.16, 369.60)
    kept, = coverage.clip_to_hole([row], hole, previous_text='接下来是第三条', next_text='违反者会被请出去')
    assert kept['text'] == '无条件服从准则'
    assert hole[0] <= kept['start'] < kept['end'] <= hole[1]
    assert kept['context_clipped']['before'] == row['text']


def test_a_real_repetition_inside_the_gap_is_not_an_echo():
    row = worded(10.6, '我我看它掉在地上', .3)
    kept, = coverage.clip_to_hole([row], (10., 14.), previous_text='那是我的私人信件给我', next_text='')
    assert kept['text'] == '我我看它掉在地上'


def test_a_row_without_word_times_is_left_whole():
    row = dict(start=10., end=12., text='没有字时间', speaker='A')
    assert coverage.clip_to_hole([row], (10.5, 11.5)) == [row]


# ---- one state on every page -----------------------------------------------

def report_with(state, status):
    counted = coverage.counts(state)
    return dict(schema_version=1, status=status, media=dict(name='a.mp4', path='a.mp4'),
                stages=[dict(index=11, label='保存识别结果与工程', status='completed')],
                events=[dict(event='studio_project_saved', project_path='a.2byteproj')], review_items=[],
                polishing_summary={}, terminology_summary={},
                result=dict(segment_count=2, cue_count=2, outputs=dict(project='a.2byteproj'),
                            speech_coverage=state, **counted))


def test_partial_names_place_seconds_and_reason():
    tokens = chars(367.6, '必须', .2)+chars(368.69, HEARD, .2)
    state, rows = partly_recovered(tokens)
    coverage.reassess_remaining(state, rows, tokens)
    report = report_with(state, 'partial_recovery')
    before = copy.deepcopy(report)
    outcome = normalize_recognition_outcome(report)
    assert outcome.core_status == 'partial' and outcome.status_label == '部分完成'
    assert '疑似漏识 1 处' in outcome.title and '处理失败' not in outcome.title and '共缺' in outcome.title
    assert outcome.gap_lines[0].startswith('疑似漏识 00:06:07') and '秒）' in outcome.gap_lines[0]
    assert '「必须」' in outcome.gap_lines[0] and report == before


def test_the_reported_job_becomes_completed_with_something_to_check():
    tokens = chars(368.69, HEARD, .2)
    state, rows = partly_recovered(tokens)
    coverage.reassess_remaining(state, rows, tokens)
    outcome = normalize_recognition_outcome(report_with(state, 'degraded_success'))
    assert outcome.core_status == 'completed' and outcome.status_label == '已完成 · 有待检查项'
    assert any('00:06:07' in line for line in outcome.gap_lines)


def test_plain_voice_activity_alone_is_not_turned_into_a_problem():
    state = coverage.make_state(SPEECH, LINES, duration=400)
    outcome = normalize_recognition_outcome(report_with(state, 'success'))
    assert outcome.status_label == '完成' and not outcome.gap_lines


def test_a_project_saved_by_the_old_version_reads_the_same_after_reopening(tmp_path):
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, save_project, load_project
    from twobyteasr.recognition.speech_recovery_project import current_state, project_ranges
    state, _ = partly_recovered(chars(368.69, HEARD, .2))
    project = SubtitleProject(media=StudioMedia(path='a.wav', duration_ms=400000))
    project.cues = [StudioCue('a', 360000, 367160, '接下来是第三条', 'S01'),
                    StudioCue('b', 368690, 369890, HEARD, 'S01'),
                    StudioCue('c', 370180, 374000, '违反者会被请出去', 'S01')]
    project.generation_metadata[coverage.KEY] = state
    save_project(project, tmp_path/'old.2byteproj')
    reopened = load_project(tmp_path/'old.2byteproj')
    stored = copy.deepcopy(reopened.generation_metadata[coverage.KEY])
    assert [g['classification'] for g in coverage.pending(current_state(reopened))] == ['uncertain_speech']
    assert [r['classification'] for r in project_ranges(reopened)] == ['uncertain_speech']   # still listed in Studio
    assert reopened.generation_metadata[coverage.KEY] == stored                              # nothing rewritten
    # The recovered line deleted again: the words are missing, so the gap is real.
    reopened.cues = [c for c in reopened.cues if c.id != 'b']
    assert [g['classification'] for g in coverage.pending(current_state(reopened))] == ['supported_speech_gap']


def test_a_line_the_user_typed_into_the_gap_closes_it_but_a_refused_range_stays_offline():
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
    from twobyteasr.recognition.speech_recovery_project import project_ranges
    project = SubtitleProject(media=StudioMedia(path='a.wav', duration_ms=60000))
    project.generation_metadata[coverage.KEY] = coverage.make_state(
        [dict(start=10, end=14, speech_verified=True)], [], duration=60)
    assert len(project_ranges(project)) == 1
    project.cues = [StudioCue('n', 9000, 10600, '前一句的显示时间', 'S01')]
    assert len(project_ranges(project)) == 1                      # a neighbour reaching in is not text for it
    project.cues.append(StudioCue('u', 10200, 13900, '用户自己打的字', 'S01'))
    assert project_ranges(project) == []
    assert len(project_ranges(project, include_written=True)) == 1


def test_a_neighbour_that_only_stays_longer_on_screen_does_not_hide_the_gap():
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
    from twobyteasr.recognition.speech_recovery_project import project_ranges
    heard = '快点跑过来'
    near = [dict(start=366.6, end=367.16, text='好', speaker='A'), LINES[1]]
    state = coverage.make_state([dict(SPEECH[0], start=366.6)], near, duration=400)
    assert coverage.corroborate(state, chars(368., heard))
    project = SubtitleProject(media=StudioMedia(path='a.wav', duration_ms=400000))
    project.generation_metadata[coverage.KEY] = state
    project.cues = [StudioCue('a', 366600, 370100, '好', 'S01'), StudioCue('b', 370180, 374000, '违反者会被请出去', 'S01')]
    assert [r['classification'] for r in project_ranges(project)] == ['supported_speech_gap']
    project.cues[0].text = '好，' + heard                          # the user added the words to that line
    assert project_ranges(project) == []


def test_tracks_with_an_open_gap_are_delivered_as_partial():
    from twobyteasr.recognition.service import _DELIVERED, _combined_status
    assert 'partial_recovery' in _DELIVERED
    assert _combined_status([], ['success', 'partial_recovery']) == 'partial_recovery'
    assert _combined_status([], ['success', 'success']) == 'success'
    assert _combined_status(['x'], ['success']) == 'degraded_success'


def test_partial_has_its_own_words_from_the_assistant():
    from twobyteasr.app.bunny_events import outcome_event
    assert outcome_event('partial_recovery')[0] == 'recognition_partial' == outcome_event('partial')[0]
    assert outcome_event('partial', missing=False)[0] == 'recognition_unfinished'   # AI proofreading, not lost words
    assert outcome_event('completed')[0] == 'recognition_done' and outcome_event('failed')[0] == 'recognition_failed'


def test_one_long_line_does_not_close_the_rest_of_a_gap():
    """A caption over 60 % of thirty seconds used to hide the other eleven."""
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
    from twobyteasr.recognition.speech_recovery_project import project_ranges
    project = SubtitleProject(media=StudioMedia(path='a.wav', duration_ms=200000))
    project.generation_metadata[coverage.KEY] = coverage.make_state(
        [dict(start=100, end=130, speech_verified=True)], [], duration=200)
    project.cues = [StudioCue('u', 104000, 122500, '用户补写的一句', 'S01')]
    left = [(r['timeline_start_ms'], r['timeline_end_ms']) for r in project_ranges(project)]
    assert left == [(100000, 104000), (122500, 130000)]


def test_a_recovered_word_shorter_than_a_second_is_not_dropped_silently():
    tokens = chars(367.5, '你必须', .3)+chars(368.69, HEARD, .2)
    state = supported(tokens)
    rows = coverage.recover(state, list(LINES), lambda a, b: [recovered_line(start=368.35)], source='api')
    coverage.recall_short(state, rows, tokens)
    gap = state['gaps'][0]
    assert gap['status'] != 'recovered' and gap['classification'] == 'supported_speech_gap'
    assert '「你必' in coverage.gap_reason(gap)


def test_a_late_failure_reason_survives_a_partial_success():
    state = coverage.make_state([dict(start=0, end=120, speech_verified=True)], [], duration=120,
                                windows=[dict(index=1, start=0, end=120, complete=False, truncation_reasons=['token_limit'])])
    coverage.recover(state, [], lambda a, b: [dict(start=a, end=b, text='原文', speaker='A')], source='local',
                     window_seconds=30, context_seconds=0, max_requests=1)
    gap, = coverage.pending(coverage.classify_state(state))
    assert gap['classification'] == 'processing_failure' and coverage.gap_reason(gap) == '输出达到预算'


# ---- the saved report, the history list and the notification ---------------

def test_the_saved_report_alone_says_the_same_as_the_completion_page():
    from twobyteasr.recognition.reporting import completion_events
    tokens = chars(367.6, '必须', .2)+chars(368.69, HEARD, .2)
    state, rows = partly_recovered(tokens)
    coverage.reassess_remaining(state, rows, tokens)
    live = normalize_recognition_outcome(report_with(state, 'partial_recovery'))
    saved = report_with(state, 'partial_recovery')
    saved['result'].pop('speech_coverage')
    saved['result']['transcript_counts'] = coverage.counts(state)
    saved['events'] += list(completion_events([dict(state, event='speech_coverage_final')]))
    outcome = normalize_recognition_outcome(json.loads(json.dumps(saved, ensure_ascii=False)))
    assert (outcome.core_status, outcome.title, outcome.gap_lines) == (live.core_status, live.title, live.gap_lines)
    assert not any('checkpoints' in event for event in saved['events'])


def test_a_report_without_places_keeps_its_own_notes():
    note = dict(timestamp=367.41, category='语音缺口待恢复', detail='00:06:07.410–00:06:08.440', severity='warning')
    report = dict(status='partial_recovery', review_items=[note], events=[],
                  result=dict(cue_count=2, transcript_counts=dict(speech_gap_count=1)))
    outcome = normalize_recognition_outcome(report)
    assert outcome.core_status == 'partial' and any('00:06:07.410' in text for text in outcome.problems)


def test_the_task_record_keeps_the_words_of_its_report(tmp_path):
    from twobyteasr.recognition.recognition_history import _recognition_record
    from twobyteasr.recognition.service import MediaResult, RunOptions
    from twobyteasr.recognition.task_journal import TaskJournal
    tokens = chars(368.69, HEARD, .2)
    state, rows = partly_recovered(tokens)
    coverage.reassess_remaining(state, rows, tokens)
    report = report_with(state, 'success')
    path = tmp_path/'a_字幕任务报告.json'
    path.write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
    journal = TaskJournal('a'*32, tmp_path/'tasks').create(['a.mp4'], RunOptions(job_id='a'*32))
    journal.finish([MediaResult('a.mp4', 'success', report_json_path=str(path), project_path='a.2byteproj')])
    row = journal.record
    assert row['status'] == 'completed' and row['task']['outcome']['label'] == '已完成 · 有待检查项'
    listed = _recognition_record(journal.path, dict(row, events=[]))
    assert listed.status == 'completed' and listed.status_label == '已完成 · 有待检查项'


def test_the_wording_follows_the_language_and_survives_the_reader_process():
    from twobyteasr.recognition.worded import localized
    state = supported(chars(368.69, HEARD, .2))
    outcome = pickle.loads(pickle.dumps(normalize_recognition_outcome(report_with(state, 'partial_recovery'))))
    assert outcome.title.startswith('部分完成 · 疑似漏识 1 处')
    assert localized(outcome.title, 'en').startswith('Partially complete · 1 possibly missed')
    english = outcome.localized_detail_lines('en')[0]
    assert HEARD in english and '疑似' not in english and '主力' not in english


# ---- several audio tracks --------------------------------------------------

def lane(number):
    return dict(lane_id=f'A{number}', source_key=f'key{number}')


def test_a_gap_on_the_second_track_reaches_the_combined_project():
    from twobyteasr.recognition.audio_lane_coverage import combined_state
    whole = coverage.make_state([dict(start=1, end=3)], [dict(start=1, end=3, text='一')], duration=60)
    missing = coverage.make_state([dict(start=20, end=30, speech_verified=True)], [], duration=60)
    for order in ((whole, missing), (missing, whole)):
        state = combined_state([(lane(1), '中文', order[0]), (lane(2), '英文', order[1])])
        gap, = state['gaps']
        assert coverage.counts(state)['speech_gap_count'] == 1
        assert gap['audio_lane'] == f'key{order.index(missing)+1}'
        assert coverage.gap_line(coverage.gap_facts(state)['rows'][0]).startswith(gap['audio_lane_label'] + ' · 疑似漏识')
    assert missing['gaps'][0].get('audio_lane') is None                 # the track's own project is untouched


def test_another_tracks_captions_do_not_fill_a_gap():
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
    from twobyteasr.recognition.audio_lane_coverage import combined_state
    from twobyteasr.recognition.speech_recovery_project import project_ranges
    missing = coverage.make_state([dict(start=20, end=30, speech_verified=True)], [], duration=60)
    project = SubtitleProject(media=StudioMedia(path='a.wav', duration_ms=60000))
    project.generation_metadata[coverage.KEY] = combined_state([(lane(1), '中文', missing)])
    project.studio_state['speaker_audio_sources'] = {'one': lane(1), 'two': lane(2)}
    project.cues = [StudioCue('x', 20000, 29900, '另一条音轨的话', 'two')]
    assert len(project_ranges(project)) == 1
    project.cues = [StudioCue('x', 20000, 29900, '这条音轨补上的话', 'one')]
    assert project_ranges(project) == []


def test_gaps_of_a_track_not_recognized_now_stay_until_it_is():
    from twobyteasr.recognition.audio_lane_coverage import combined_state
    missing = coverage.make_state([dict(start=20, end=30, speech_verified=True)], [], duration=60)
    whole = coverage.make_state([dict(start=1, end=3)], [dict(start=1, end=3, text='一')], duration=60)
    earlier = combined_state([(lane(1), '中文', whole), (lane(2), '英文', missing)])
    again = combined_state([(lane(1), '中文', whole)], kept=earlier, kept_sources={'key2'}, primary='key1')
    assert [g['audio_lane'] for g in again['gaps']] == ['key2'] and again['gaps'][0]['id'] == earlier['gaps'][0]['id']
    assert combined_state([(lane(2), '英文', whole)], kept=earlier, kept_sources={'key1'}, primary='key1')['gaps'] == []


def test_the_combined_report_counts_every_track(tmp_path):
    from twobyteasr.recognition.audio_lane_coverage import combined_state, write_combined_report
    missing = coverage.make_state([dict(start=20, end=30, speech_verified=True)], [], duration=60)
    whole = coverage.make_state([dict(start=1, end=3)], [dict(start=1, end=3, text='一')], duration=60)
    paths = []
    for name, state, status in (('one', whole, 'success'), ('two', missing, 'partial_recovery')):
        report = report_with(state, status)
        report['result'].pop('speech_coverage')
        report.update(polishing_summary=dict(status='completed', success_cues=2, success_ids=[1, 2]))
        paths.append((name, tmp_path/f'{name}.json'))
        paths[-1][1].write_text(json.dumps(report), encoding='utf-8')
    state = combined_state([(lane(1), 'one', whole), (lane(2), 'two', missing)])
    path, _text = write_combined_report(tmp_path/'result'/'r.2byteproj', paths, job_id='j', status='partial_recovery',
                                        state=state, cue_count=4)
    saved = json.loads(open(path, encoding='utf-8').read())
    outcome = normalize_recognition_outcome(saved)
    assert outcome.core_status == 'partial' and outcome.gap_lines[0].startswith('two · 疑似漏识 00:00:20')
    assert saved['result']['cue_count'] == 4 and saved['polishing_summary']['success_cues'] == 4
    assert write_combined_report(tmp_path/'r', [('x', tmp_path/'missing.json')], job_id='j', status='success',
                                 state=None, cue_count=1) == ('', '')
