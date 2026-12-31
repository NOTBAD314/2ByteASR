"""Full-stage retries must address failed subranges, never their parent by accident."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest
import subtitle_core
from tests.test_stage9_cache_and_budget import context
from tests.test_stage9_provider_snapshot import config
from tests.test_ai_failure_escalation import cue, install, ids_of, checked
from twobyteasr.providers.ai_providers import AIProviderError
from twobyteasr.recognition.polish_input_windows import request_windows, merge_window_answers
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules import polishing


def source():
    tokens = [WordUnit(i, i+.80, '甲乙丙丁戊己庚辛壬癸'[i%10], .91) for i in range(154)]
    data = ''.join(w.text for w in tokens)
    return SpeechSegment(37, 0, 154, data, .94, tokens, speaker='S00', moss_text=data, firered_text=data)


def fixture(row, outcomes):
    windows = request_windows(row)
    assert len(windows) == len(outcomes) == 3
    answers = []
    for w, result in zip(windows, outcomes):
        answer = polishing.PolishBatchResult({37:w.text}, succeeded=() if result else (37,),
            failures={37:result} if result else {}, details={37:{'input_text':w.text}})
        answers.append((w, answer))
    receipt, errors, _, _ = merge_window_answers(row, answers)
    row.caption_arbitration['terminology_polish'] = receipt
    return receipt, errors, windows


def mocked(monkeypatch, failures=()):
    sent = []
    def complete(messages, **kwargs):
        line, = json.loads(messages[1]['content'])['cues']
        sent.append(line['primary_text'])
        if len(sent) <= len(failures) and failures[len(sent)-1]:
            raise AIProviderError('simulated', category=failures[len(sent)-1])
        return checked(messages)
    monkeypatch.setattr('twobyteasr.providers.ai_providers.provider_for_stage',
                         lambda *a, **k: SimpleNamespace(complete=complete))
    monkeypatch.setattr(polishing,'API_RETRIES',1)
    return sent


def test_end_to_end_never_escalates_successful_or_uncertain_windows(context, monkeypatch):
    _, ctx, cache = context
    ctx.job_id = 'mixed-delivery'
    calls = mocked(monkeypatch, (None,'read_idle_timeout','structured_output_truncated'))
    parts = [r.text for r in request_windows(source())]
    for resumed in (False, True):
        ctx.resume = resumed
        ctx.review_items.clear()
        rows = polishing.polish_subtitles([source()], 'long-dialogue', cache_context=cache)
        assert calls == parts
        assert rows[0].text == source().text
        assert ctx.polishing_summary['failure_records'][37] == 'submission_uncertain'
        assert any(v['category'] == '校对回退' for v in ctx.review_items)


def test_resume_recovers_a_definitely_unsent_window_beside_an_unknown(context, monkeypatch):
    _, ctx, cache = context
    ctx.job_id = 'mixed-unsent'
    calls = mocked(monkeypatch, (None,'read_idle_timeout','connect_timeout'))
    parts = [r.text for r in request_windows(source())]
    polishing.polish_subtitles([source()], 'episode', cache_context=cache)
    assert calls == parts
    ctx.resume = True
    for _ in range(2):
        ctx.review_items.clear()
        result = polishing.polish_subtitles([source()], 'episode', cache_context=cache)
        assert calls == parts + [parts[-1]]
        assert result[0].text == source().text
        assert ctx.polishing_summary['failure_records'][37] == 'submission_uncertain'
        assert any(v['category']=='校对回退' for v in ctx.review_items)


@pytest.mark.parametrize('problem', ['none','spans','body','speaker','retime'])
def test_scoped_retry_never_applies_stale_window_proposals(context, monkeypatch, problem):
    raw = source()
    detail, errors, windows = fixture(raw, (None, 'submission_uncertain', 'structured_output_truncated'))
    assert errors == {37:'submission_uncertain'}
    detail['windows'][0]['receipt']['validated_text'] = '不要把旧建议写回正文'
    calls = mocked(monkeypatch)
    if problem == 'spans':
        detail['windows'][-1]['span'][0] -= 1
    elif problem == 'body':
        raw.text = '手动' + raw.text[2:]
    elif problem == 'speaker':
        raw.speaker = 'S88'
    elif problem == 'retime':
        raw.end += .35
    before = deepcopy(raw)
    answer = polishing.retry_failed_polish([raw], 'failed', {'fallback_ids':[37]})
    assert calls == ([windows[2].text] if problem == 'none' else [])
    assert not answer.succeeded and answer[37] == before.text and raw == before
    assert answer.failures[37] == ('submission_uncertain' if problem == 'none' else 'stale_source')


def test_stage_retry_passes_the_saved_partition_from_the_selected_source(context, monkeypatch):
    from twobyteasr.app.stage_retry import execute_unit
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue
    from twobyteasr.recognition.processing_recovery import recover_units
    from twobyteasr.recognition.service import CancellationToken, RunOptions
    raw = source()
    detail, _, windows = fixture(raw,(None, 'structured_output_truncated', None))
    p = SubtitleProject(StudioMedia("synthetic.wav",duration_ms=154000),
        cues=[StudioCue('c',0,154000,raw.text,speaker_id='S00',evidence_refs=['segment:37'])],
        asr_evidence={'segment:37':dict(start_ms=0,end_ms=154000,text=raw.text,speaker_id='S00',
             caption_arbitration=dict(terminology_polish=detail,processing_identity={'polish_record_id':37}))},
        generation_metadata={'job_id':'recorded', 'language':{'code':'zh'}})
    p.validate()
    report={'job_id':'recorded','polishing_summary':{'fallback_ids':[37],'fallback_cues':1}}
    unit, = recover_units(p,report)
    before = deepcopy((p.asr_evidence,p.cues))
    calls = mocked(monkeypatch)
    result=execute_unit(p,report,RunOptions(settings_snapshot_json=json.dumps(config())),unit,CancellationToken())
    assert calls == [windows[1].text] and result['status']=='completed_no_change'
    assert before == (p.asr_evidence,p.cues)


def test_repaired_format_does_not_recharge_the_initial_failed_request_on_reopen(context, monkeypatch):
    _, ctx, cache = context
    ctx.job_id='repaired-json'
    monkeypatch.setattr(polishing,'API_RETRIES',1)
    calls = install(monkeypatch, lambda messages, elevated: checked(messages) if elevated else 'not json')
    for resumed in (False, True):
        ctx.resume=resumed
        result=polishing.polish_subtitles([cue(2, '这段话要保留')], 'broken-json',cache_context=cache)
        assert ctx.polishing_summary['fallback_cues'] == 0
        assert result[0].text == '这段话要保留'
        assert len(calls) == 2 and [ids for ids, _, _ in calls] == [[2],[2]]


@pytest.mark.parametrize('damage',['swap','swapped_equal','waiting','changed_analysis','status','wrong_source'])
def test_window_receipts_cannot_be_exchanged_relabelled_or_accepted_in_flight(context,monkeypatch,damage):
    raw = source()
    if damage == 'swapped_equal':
        # The first and second windows have the same length and same words.
        for w in raw.words:
            w.text = '来'
        raw.text = '来' * len(raw.words)
        raw.moss_text = raw.firered_text = raw.text
    record, _, parts = fixture(raw,(None,'structured_output_truncated',None))
    first, second, last = record['windows']
    if damage.startswith('swap'):
        if damage == 'swapped_equal':
            assert parts[0].text == parts[1].text
        first['receipt'], second['receipt'] = second['receipt'], first['receipt']
    elif damage == 'waiting':
        first['receipt']['response_state'] = 'awaiting_response'
    elif damage == 'changed_analysis':
        record['analysis_input_text'] = '不同分析稿'
    elif damage == 'status':
        first['receipt'].update(response_state='fallback',failure_category='structured_output_truncated')
    elif damage == 'wrong_source':
        second['receipt']['input_text'] = '另一个工程的原文'
    calls = mocked(monkeypatch)
    answer = polishing.retry_failed_polish([raw], 'mismatched', {'fallback_ids':[37]})
    assert not calls and answer.failures == {37:'stale_source'} and answer[37] == raw.text


def test_two_repairs_keep_the_first_paid_edit_as_a_proposal_only(context, monkeypatch):
    raw = source()
    detail, _, parts = fixture(raw,(None, None, 'structured_output_truncated'))
    saved = detail['windows'][1]['receipt']
    second = parts[1].text
    saved.update(accepted_edits=[{'from':second[:2], 'to':'修正', 'start':0, 'end':2}],
                 validated_text='修正'+second[2:])
    original = deepcopy(raw)
    calls = mocked(monkeypatch)
    result = polishing.retry_failed_polish([raw], 'last-only', {'fallback_ids':[37]})
    assert result.succeeded == {37} and calls == [parts[2].text]
    assert result[37] == parts[0].text + '修正' + second[2:] + parts[2].text
    assert raw == original
    assert result.details[37]['windows'][1]['receipt']['accepted_edits'] == saved['accepted_edits']


@pytest.mark.parametrize('reason', ['provider_total_timeout','provider_inactivity_timeout','first_response_timeout',
                                    'idle_timeout','connection_error','connection_reset'])
def test_legacy_in_flight_outcomes_are_not_retried_by_a_stage_request(context,monkeypatch,reason):
    raw = source()
    fixture(raw, (None, reason, None))
    calls = mocked(monkeypatch)
    result = polishing.retry_failed_polish([raw], 'do-not-recharge', {'fallback_ids':[37]})
    assert result.failures == {37:reason} and not calls
