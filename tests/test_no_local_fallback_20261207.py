"""2026-12-07: AI 校对/断句开启时不再用本地结果替换 AI 结果。"""
import json

import subtitle_core  # noqa: F401  initialize the legacy facade before polishing
from tests.test_ai_failure_escalation import checked, cue, ids_of, install
from tests.test_stage9_cache_and_budget import context  # noqa: F401  (fixture)
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules import polishing


def edit(source, target, start, end):
    return {"from": source, "to": target, "start": start, "end": end, "type": "asr_correction"}


def validated(text, edits):
    value = {"checked_ids": [13], "cues": [{"id": 13, "edits": edits}]}
    errors = polishing.CueValidationFailures()
    result = polishing._validate_polish_response(value, [SpeechSegment(13, 0, 2, text, .9, [])], 1, errors)
    return result, errors


# --- 校对：重叠编辑 --------------------------------------------------------------------------------

def test_overlapping_edits_that_agree_become_one_edit_and_the_cue_is_kept():
    # The reported case: overlapping_edits [[13, 15], [14, 16]] on cue 13.
    text = "零一二三四五六七八九十一二甲乙丙丁戊"
    result, errors = validated(text, [edit("甲乙", "子乙", 13, 15), edit("乙丙", "乙寅", 14, 16)])
    assert not errors
    assert result["cues"][0]["edits"] == [edit("甲乙丙", "子乙寅", 13, 16)]


def test_overlapping_edits_that_disagree_keep_the_wider_one_only():
    result, errors = validated("古龙来了", [edit("古龙", "骨龙", 0, 2), edit("龙", "笼", 1, 2), edit("了", "啦", 3, 4)])
    assert not errors  # the cue is not sent back to its original text
    assert result["cues"][0]["edits"] == [edit("古龙", "骨龙", 0, 2), edit("了", "啦", 3, 4)]
    dropped = errors.rejected_patches[13]
    assert [row["edit"] for row in dropped] == [edit("龙", "笼", 1, 2)]
    assert dropped[0]["reason"] == "overlapping_edits"


def test_identical_duplicate_edits_count_once():
    result, errors = validated("古龙来了", [edit("古龙", "骨龙", 0, 2), edit("古龙", "骨龙", 0, 2)])
    assert not errors and result["cues"][0]["edits"] == [edit("古龙", "骨龙", 0, 2)]


# --- 校对：失败条带原因重问 ------------------------------------------------------------------------

def hint_of(messages):
    return messages[-1]["content"] if len(messages) > 2 else ""


def ambiguous(messages):
    """Cue 2 quotes 古龙, which occurs twice, at a position between the two."""
    return json.dumps({"checked_ids": ids_of(messages), "cues": [{"id": 2, "edits": [edit("古龙", "骨龙", 1, 3)]}]})


def rows():
    return [cue(1, "第1段普通解说"), cue(2, "古龙古龙"), cue(3, "第3段普通解说")]


def test_failed_cue_is_asked_again_with_the_reason_and_is_not_left_on_the_original(context, monkeypatch):
    _, ctx, _ = context
    seen = []

    def answer(messages, _thinking):
        if not hint_of(messages):
            return ambiguous(messages)
        seen.append((ids_of(messages), hint_of(messages)))
        return checked(messages)
    install(monkeypatch, answer)
    result = polishing.polish_subtitles(rows(), "带原因重问")
    assert [ids for ids, _ in seen] == [[2]]
    assert "previous_validation" in seen[0][1] and "出现了 2 次" in seen[0][1]
    assert ctx.polishing_summary["fallback_cues"] == 0 and ctx.polishing_summary["fallback_batches"] == 0
    row = next(row for row in result if row.segment_id == 2)
    assert row.caption_arbitration["terminology_polish"]["response_state"] != "fallback"
    assert "retry_mapping_hint" not in row.caption_arbitration
    assert not [item for item in ctx.review_items if item.get("category") == "校对回退"]


def test_a_cue_gets_more_than_one_repair_round(context, monkeypatch):
    _, ctx, _ = context
    attempts = []

    def answer(messages, _thinking):
        if hint_of(messages):
            attempts.append(ids_of(messages))
        return checked(messages) if len(attempts) >= 3 else ambiguous(messages)
    install(monkeypatch, answer)
    polishing.polish_subtitles(rows(), "多轮重问")
    assert attempts == [[2], [2], [2]]
    assert ctx.polishing_summary["fallback_cues"] == 0


def test_overlap_reason_is_spelled_out_for_the_model():
    row = cue(13, "任意")
    row.caption_arbitration["terminology_polish"] = {"failure_category": "semantic_validation",
        "validation_failure": {"reason": "overlapping_edits", "spans": [(13, 15), (14, 16)]}}
    message = polishing.polish_failure_hint(row)["message"]
    assert "[[13, 15], [14, 16]]" in message and "互不重叠" in message


# --- 断句：不再有本地切分 --------------------------------------------------------------------------

def test_local_split_code_is_gone():
    from pathlib import Path
    from twobyteasr.subtitle_rules import ai_boundary_policy, sentence_refine_ranges
    assert not hasattr(ai_boundary_policy, 'minimal_fallback')
    assert not hasattr(ai_boundary_policy, 'resolve_residual_overlimit_spans')
    assert not hasattr(sentence_refine_ranges, 'chinese_repair_plans')
    root = Path(ai_boundary_policy.__file__).parent
    for path in root.glob('*.py'):
        assert "origin='local_minimal_fallback'" not in path.read_text(encoding='utf-8'), path.name


def _retry(monkeypatch, text, answers, regression=None):
    import subtitle_core as core
    from types import SimpleNamespace
    from tests.test_grouping_ai_until_done import quality_of, snapshot
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules import grouping_quality_request as request
    from twobyteasr.subtitle_rules.grouping import GROUPING_SCHEMA
    from twobyteasr.subtitle_rules.language_rules import language_scope
    events, calls = [], []
    with language_scope('zh'), activate_runtime_context(
            RuntimeContext(task_language='zh', enable_domain_terms=False), legacy=core):
        quality = quality_of(text)
        if regression:
            monkeypatch.setattr(request, 'correction_regression', lambda *a, **k: regression)

        def complete(messages, **kwargs):
            body = json.loads(messages[-1]['content'])
            calls.append(body)
            cuts = answers[min(len(calls), len(answers)) - 1]
            return json.dumps({'windows': [{'id': w['id'], 'boundaries': cuts or [w['total_length']]}
                                           for w in body['windows']]})
        statuses, receipts = {}, []
        result = request.retry_quality_windows(quality, [quality.total], [quality.total],
            provider=SimpleNamespace(complete=complete), snapshot=snapshot(), schema=GROUPING_SCHEMA,
            budget=request.QualityRetryBudget(), record=lambda name, **data: events.append((name, data)),
            statuses=statuses, receipts=receipts)
        from twobyteasr.subtitle_rules.ai_boundary_policy import retain_residual_overlimit_spans
        retained = retain_residual_overlimit_spans(quality, result, statuses=statuses)
    return quality, result, calls, events, receipts, retained


LONG = '不同的是你们的钓饵是一颗微不足道的头颅而他的钓饵则是你们每个人的欲望'
GOOD = [len('不同的是你们的钓饵'), len('不同的是你们的钓饵是一颗微不足道的头颅'),
        len('不同的是你们的钓饵是一颗微不足道的头颅而他的钓饵'), len(LONG)]


def test_ai_answer_that_ends_the_overlimit_is_taken_even_when_the_score_gate_refuses(monkeypatch):
    # What the report showed: the retry was rejected_by_gate and a local split
    # replaced it. The same answer is now the result.
    quality, result, calls, events, receipts, retained = _retry(
        monkeypatch, LONG, [GOOD], regression='new_short_display_fragment')
    assert result == GOOD and not retained
    assert [body['round'] for body in calls] == [1, 2]     # asked once more, with the refusal
    assert calls[1]['windows'][0]['previous_rejections'][0]['reason'] == 'new_short_display_fragment'
    assert [data['gate_reason'] for name, data in events if name == 'grouping_gate_overruled'] == [
        'new_short_display_fragment']
    assert receipts and all(r['origin'] == 'ai_targeted_correction' for r in receipts)
    assert not [name for name, _ in events if name == 'grouping_minimal_fallback']


def test_line_the_ai_never_splits_keeps_the_ai_answer_and_is_marked_for_review(monkeypatch):
    import subtitle_core as core
    from twobyteasr.subtitle_rules.ai_boundary_policy import annotate
    from twobyteasr.subtitle_rules.grouping import grouping_origin_summary
    quality, result, calls, events, receipts, retained = _retry(monkeypatch, LONG, [None])
    assert result == [quality.total]                      # nothing was cut locally
    assert [body['round'] for body in calls] == [1, 2]     # asked again, with the refusal
    assert calls[1]['windows'][0]['previous_rejections']
    assert retained[0]['origin'] == 'ai_overlimit_retained' and retained[0]['requires_review'] is True
    cue = core.SubtitleCue(1, 0.0, 6.0, LONG, 'S00')
    annotate([cue], [quality.total], result, receipts + retained)
    summary = grouping_origin_summary([cue])
    assert summary['local_fallback'] == 0 and summary['ai_needs_review'] == 1 and summary['pending'] == 0


# --- 提速：诊断用二次意见不再阻塞校对 ----------------------------------------------------------------

def test_second_opinion_requests_are_not_sent_unless_switched_on(context, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.subtitle_rules import correction_verification as cv
    _, ctx, _ = context
    sent = []
    monkeypatch.setattr(cv, 'verify_rejected_edits', lambda *a, **k: sent.append(1) or 0)
    install(monkeypatch, lambda messages, _thinking: checked(messages))
    polishing.polish_subtitles(rows(), "默认不发")
    assert not sent
    assert not cv.enabled(SimpleNamespace(asr_settings_snapshot={'switches': {}}))
    assert cv.enabled(SimpleNamespace(asr_settings_snapshot={'switches': {'correction_second_opinion': True}}))


# --- 提速：不为零星改字冷启动对齐模型 ----------------------------------------------------------------

class _Recorder:
    def __init__(self):
        self.events, self.reviews = [], []

    def record_run_event(self, name, **data):
        self.events.append((name, data))

    def add_review_item(self, *args, **kwargs):
        self.reviews.append((args, kwargs))


def _edited_cue():
    from twobyteasr.recognition.transcript_data import WordUnit
    row = SpeechSegment(7, 10.0, 10.32, "4%", .9, [WordUnit(10.0, 10.32, "4%", .9)])
    row.caption_arbitration["numeric_formatting"] = [{"requires_acoustic_alignment": True}]
    return row


def test_edited_line_does_not_start_the_aligner_when_none_is_loaded(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.recognition import asr, edited_text_alignment as eta
    monkeypatch.setattr(asr, 'run_qwen_aligner_worker',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('cold aligner start')))
    context = SimpleNamespace(aligner_sessions={})
    assert not eta.aligner_available('local', context)       # the reported run: FireRed timeline
    assert eta.aligner_available('qwen_ultra_aligner', context)
    live = SimpleNamespace(process=SimpleNamespace(poll=lambda: None))
    assert eta.aligner_available('local', SimpleNamespace(aligner_sessions={('qwen3',): live}))
    dead = SimpleNamespace(process=SimpleNamespace(poll=lambda: 0))
    assert not eta.aligner_available('local', SimpleNamespace(aligner_sessions={('qwen3',): dead}))
    row, legacy = _edited_cue(), _Recorder()
    eta.realign_edited_segments([row], None, legacy, enabled=True, language="Chinese", evidence_dir=None,
                                previous_text={"7": "百分之四"}, aligner_loaded=False)
    assert [(word.start, word.end, word.text) for word in row.words] == [(10.0, 10.32, "4%")]
    receipt = row.caption_arbitration["edited_text_alignment"]
    assert receipt["status"] == "mapped" and not legacy.reviews
    name, data = legacy.events[-1]
    assert name == "edited_text_alignment" and data["aligner_started"] is False and data["mapped"] == [7]
    assert "elapsed_seconds" in data


# --- 提速：FireRed 与没有字级时间的云端主稿并行；缺口并发补录 ----------------------------------------

def test_sentence_clock_provider_is_known_before_the_request():
    from twobyteasr.providers.mosi_asr import MODEL
    from twobyteasr.recognition.firered_api_review import provider_word_clock_expected
    assert not provider_word_clock_expected({'model': MODEL})          # MOSS Pro: sentence times only
    assert provider_word_clock_expected({'model': 'some-word-level-model'})
    assert provider_word_clock_expected({})


def test_three_cloud_gaps_are_recovered_together_not_one_after_another():
    import threading
    from tests.test_speech_coverage import row
    from twobyteasr.recognition.speech_coverage import make_state, recover
    gate = threading.Barrier(3)   # passes only if the three windows are in flight at once

    def runner(start, end):
        gate.wait(5)
        return [row(start, end, '补')]
    runner.parallel_gaps = True
    runner.parallel_gap_workers = 3
    original = [row(0, 1, '一'), row(10, 11, '二'), row(20, 21, '三'), row(30, 31, '四')]
    state = make_state([dict(start=0, end=31, detector='firered_vad', confidence=.98)], original, duration=31)
    for gap in state['gaps']:
        gap.update(status='pending', first_missing_stage='parsed_response')
    out = recover(state, original, runner, source='api', context_seconds=0)
    assert [r['text'] for r in out] == ['一', '补', '二', '补', '三', '补', '四']
    assert state['recovery_cost']['request_count'] == 3


def test_pipeline_turns_on_parallel_gaps_for_every_online_primary():
    import inspect
    import moss_firered_pipeline as pipeline
    source = inspect.getsource(pipeline)
    assert 'recover_coverage_range.parallel_gaps = primary_backend == "api"\n' in source
    assert 'provider_word_clock_expected(asr_endpoint)' in source
