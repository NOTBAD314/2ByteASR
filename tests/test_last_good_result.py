"""2026-12-12: a step that fails after the transcript exists costs its own lines, not the whole task.

Every check between the transcript and the saved project is broken once, on the
production path, and the subtitles must still be there with the failure visible.
"""
import copy
import wave
from uuid import uuid4

import pytest

import subtitle_core as core
from tests.test_moss_recovery_pipeline import run_fixture
from twobyteasr.recognition import last_good_result as kept
from twobyteasr.recognition.service import CancelledError
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue

LINES = ['今天我们讲五个专题', '第一个专题是录音', '第二个专题是断句', '一共要讲九十分钟', '最后留十分钟提问']


def _run(tmp_path, monkeypatch, language='zh'):
    """Twenty recognized sentences with silence between them, through to the saved project."""
    texts = LINES * 4 if language == 'zh' else [f'this is recorded line number {n}' for n in range(20)]
    monkeypatch.setattr('tests.test_moss_recovery_pipeline.raw_rows', lambda **_kw: [
        dict(start=5. * n, end=5. * n + 2.4, text=text, speaker='S01') for n, text in enumerate(texts)])
    # Its own media content: stage results of another test must not be reused.
    source = tmp_path / 'spoken.wav'
    with wave.open(str(source), 'wb') as stream:
        stream.setparams((1, 2, 16000, 0, 'NONE', ''))
        stream.writeframes(uuid4().bytes * 2 + bytes(round(370.361 * 16000) * 2 - 32))
    project, report, context = run_fixture(tmp_path, monkeypatch, '', language=language, source_path=source)
    return project, report, context, ''.join(texts)


def _same_words(project, spoken):
    words = lambda text: ''.join(c for c in text if c.isalnum())
    from twobyteasr.subtitle_rules.number_fidelity import format_numbers
    delivered = words(''.join(c.text for c in project.cues))
    # Every spoken word is there; Chinese amounts are delivered as digits (2026-12-23).
    assert delivered in (words(spoken), words(format_numbers(spoken)[0]))
    assert all(0 <= c.start_ms < c.end_ms for c in project.cues)


def _events(report, step):
    return [e for e in report['events'] if e['event'] == 'last_good_result_kept' and e['step'] == step]


def _broken(message='这一步坏了'):
    def fail(*_args, **_kwargs):
        raise ValueError(message)
    return fail


def test_nothing_is_reported_when_every_step_works(tmp_path, monkeypatch):
    project, report, _context, spoken = _run(tmp_path, monkeypatch)
    _same_words(project, spoken)
    assert not [e for e in report['events'] if e['event'] == 'last_good_result_kept']
    assert not [r for r in report['review_items'] if r.get('kept_result')]


@pytest.mark.parametrize('language,where', [
    ('zh', 'subtitle_core.group_subtitles'),
    ('en', 'twobyteasr.subtitle_rules.english_segmentation.group_english'),
])
def test_line_breaking_fails(tmp_path, monkeypatch, language, where):
    monkeypatch.setattr(where, _broken())
    project, report, _context, spoken = _run(tmp_path, monkeypatch, language)
    _same_words(project, spoken)
    assert _events(report, 'grouping')
    assert any(r['category'] == '断句待重试' for r in report['review_items'])
    assert report['status'] == 'degraded_success'


@pytest.mark.parametrize('language,where', [
    ('zh', 'subtitle_core.extend_cue_tails_by_speaker'),
    ('zh', 'subtitle_core.normalize_cue_times'),
    ('en', 'subtitle_core.relock_display_timing'),
])
def test_final_timing_fails(tmp_path, monkeypatch, language, where):
    monkeypatch.setattr(where, _broken())
    project, report, _context, spoken = _run(tmp_path, monkeypatch, language)
    _same_words(project, spoken)
    assert _events(report, 'final_timing')
    assert any(r['category'] == '字幕待确认' for r in report['review_items'])


@pytest.mark.parametrize('step,where', [
    ('display_handoffs', 'twobyteasr.subtitle_rules.timing.finish_display_handoffs'),
    ('final_reviews', 'twobyteasr.subtitle_rules.timing.refresh_final_cue_reviews'),
    ('speech_coverage', 'twobyteasr.recognition.speech_coverage.finalize'),
    ('speaker_audit', 'twobyteasr.recognition.language_guard.audit_cues'),
])
def test_an_auxiliary_step_fails(tmp_path, monkeypatch, step, where):
    monkeypatch.setattr(where, _broken())
    project, report, _context, spoken = _run(tmp_path, monkeypatch)
    _same_words(project, spoken)
    assert _events(report, step)


def test_final_word_timing_fails(tmp_path, monkeypatch):
    monkeypatch.setattr('twobyteasr.recognition.cue_forced_alignment.align_final_cues', _broken())
    original = core.FIRERED_ASR_BACKEND
    project, report, _context, spoken = _run(tmp_path, monkeypatch, 'en')
    _same_words(project, spoken)
    if original not in {'off', 'haas_native'} and _events(report, 'final_word_timing'):
        assert any(r['category'] == '字级对齐失败' for r in report['review_items'])


def segment(index, start, end, text):
    return SpeechSegment(index, start, end, text, 1.0, [], speaker='S01')


def test_one_bad_sentence_keeps_the_others_of_its_turn(monkeypatch):
    """The turn cannot be rebuilt as a whole: only the sentence at fault stays uncut."""
    from twobyteasr.subtitle_rules.subtitle_fidelity import recover_final_content
    source = [segment(1, 0, 2, '第一句没有问题'), segment(2, 2.2, 4, '一共二十个人'), segment(3, 4.2, 6, '第三句也没有问题')]
    build = core.build_local_source_cues

    def damaged(segments, tokens=()):
        cues = build(segments, tokens)
        for cue in cues:
            cue.text = cue.text.replace('二十', '二|十'.replace('|', '')[:1])     # 二十 loses its 十
        return cues
    monkeypatch.setattr(core, 'build_local_source_cues', damaged)
    out = recover_final_content([], [], source, [], core)
    assert ''.join(c.text for c in out) == '第一句没有问题一共二十个人第三句也没有问题'
    flagged = [c for c in out if getattr(c, 'kept_unchecked', '')]
    assert [c.text for c in flagged] == ['一共二十个人']
    assert (flagged[0].start, flagged[0].end) == (2.2, 4)


def test_stopping_the_task_is_never_turned_into_a_result():
    def stop():
        raise CancelledError('用户停止')
    cues = [SubtitleCue(1, 0, 1, '一句')]
    context = type('Context', (), dict(grouping_pending=[]))()
    with pytest.raises(CancelledError):
        kept.grouped(stop, [segment(1, 0, 1, '一句')], core, context, True)
    with pytest.raises(CancelledError):
        kept.finalized(stop, cues, [segment(1, 0, 1, '一句')], core)
    with pytest.raises(CancelledError):
        kept.optional(stop, cues, core, step='x')


def test_an_empty_transcript_still_fails():
    context = type('Context', (), dict(grouping_pending=[]))()
    with pytest.raises(ValueError):
        kept.grouped(_broken(), [segment(1, 0, 1, '…')], core, context, True)


def test_ai_line_breaking_that_fails_can_be_asked_again():
    """The range is recorded the same way as a refused batch, so 重试断句 finds it."""
    context = type('Context', (), dict(grouping_pending=[dict(batch_id='earlier')]))()

    def half_way():
        context.grouping_pending.append(dict(batch_id=2))
        raise ValueError('合并时对不上')
    with core.capture_review_items() as reviews:
        out = kept.grouped(half_way, [segment(7, 1, 2, '一句'), segment(8, 3, 4, '两句')], core, context, True)
    assert [c.text for c in out] == ['一句', '两句'] and out.pending_ranges
    assert [p['batch_id'] for p in context.grouping_pending] == ['earlier', 'whole-1']
    assert context.grouping_pending[-1]['source_segment_ids'] == [7, 8]
    assert reviews[0]['severity'] == 'warning'


def test_impossible_times_use_the_recognized_sentence():
    cue = SubtitleCue(1, float('nan'), 3, '一句')
    cue.source_spans = [dict(source_time=[1.5, 2.5])]
    beyond = SubtitleCue(2, 12, 11, '两句')
    fine = SubtitleCue(3, 4, 5, '三句')
    changed = kept.repair_times([cue, beyond, fine], 10, 25)
    assert changed == [cue, beyond]
    assert (cue.start, cue.end) == (1.5, 2.5)
    assert 0 <= beyond.start < beyond.end <= 10
    assert (fine.start, fine.end) == (4, 5)


def test_a_failed_improvement_leaves_no_half_finished_change():
    cues = [SubtitleCue(1, 0, 1, '一句'), SubtitleCue(2, 2, 3, '两句')]
    before = copy.deepcopy(cues)

    def half_way():
        cues[0].end = 1.8
        cues[0].forced_alignment = {}
        cues.pop()
        raise RuntimeError('模型退出')
    with core.capture_review_items() as reviews:
        assert kept.optional(half_way, cues, core, step='x', category='字级对齐失败', detail='…', default='d') == 'd'
    assert cues == before and not hasattr(cues[0], 'forced_alignment')
    assert reviews[0]['category'] == '字级对齐失败'


def test_missing_voiceprint_model_keeps_the_words(monkeypatch):
    import moss_firered_pipeline as pipeline
    monkeypatch.setattr(pipeline, '_compute_chunk_speaker_embeddings',
                        _broken('缺少 ECAPA 声纹模型，已停止分块说话人拼接。'))
    rows = lambda *texts: [dict(start=2. * n, end=2. * n + 1.5, speaker='S01', text=t) for n, t in enumerate(texts)]
    payload = dict(result_type='MOSSResult', schema_version='1.0', chunks=[
        dict(chunk_id=1, offset=0., duration=100., segments=rows('第一段开头', '第一段中间')),
        dict(chunk_id=2, offset=90., duration=60., segments=rows('重叠的一句', '第二段开头', '第二段中间', '第二段后来', '第二段结尾'))])
    try:
        with core.capture_review_items() as reviews:
            result = pipeline._merge_moss_chunks(payload, 150.0, core)
    except pipeline.SchemaContractError as error:
        pytest.fail(str(error))
    assert '第二段结尾' in ''.join(r['text'] for r in result['segments'])
    assert any(r['category'] == '跨片声纹待复核' for r in reviews)


def test_a_long_recording_hands_each_pieces_unfinished_ranges_to_the_task():
    """The pieces renumber their sentences; a range that kept the old numbers pointed at nothing."""
    from types import SimpleNamespace
    from twobyteasr.recognition.shard_identity import namespace_result
    piece = SimpleNamespace(index=1, segments=[SimpleNamespace(segment_id=1), SimpleNamespace(segment_id=2)], cues=[],
                            reviews=[], grouping_pending=[dict(batch_id='whole-1', source_segment_ids=[1, 2])])
    namespace_result(piece)
    assert piece.grouping_pending == [dict(batch_id='r002-whole-1', source_segment_ids=[s.segment_id for s in piece.segments])]
