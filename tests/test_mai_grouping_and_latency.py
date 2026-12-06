"""Regression coverage for MAI source clocks and its recognition critical path."""
import base64
from contextlib import ExitStack
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.providers.asr_provider_snapshot import GroupedBatchResult
from twobyteasr.providers.mai_transcribe import PROTOCOLS, GATEWAY_25
from twobyteasr.recognition import asr
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue
from twobyteasr.subtitle_rules import grouping
from twobyteasr.subtitle_rules.grouping_quality import cues_from_quality, quality_for_segments
from twobyteasr.subtitle_rules.language_rules import language_scope


def test_source_cut_uses_provider_clock_on_both_sides():
    source = SpeechSegment(32, 164.52, 170.02, '欢迎大家试试看', .8, [], speaker='S01')
    source.caption_arbitration['provider_source'] = {'valid_word_times': [
        dict(start=164.52, end=165.40, text='欢迎'),
        dict(start=165.40, end=167.72, text='大家'),
        dict(start=168.02, end=170.02, text='试试看'),
    ]}
    with language_scope('zh'):
        quality = quality_for_segments([source])
        quality.acoustic_ends[2] = (165.58, 'firered_ctc_measured')
        quality.acoustic_starts[2] = (165.4, 'firered_ctc_measured')
        cues, _, _ = cues_from_quality([source], [2, 4, 7], repair=False, quality=quality)
    assert cues[0].end == pytest.approx(165.4)
    assert cues[1].start == pytest.approx(165.4)
    assert cues[0].end_timing_basis == cues[1].start_timing_basis == 'provider_words'
    assert all(source.start <= c.start < c.end <= source.end for c in cues)
    assert all(a.end <= b.start for a, b in zip(cues, cues[1:]))


def test_legacy_cut_drift_is_repaired_without_pending(monkeypatch):
    source = SpeechSegment(32, 164.52, 167.73, '先来看看下一段', .8, [], speaker='S01')
    cues = [SubtitleCue(1, 164.52, 165.58, '先来看看', speaker='S01'),
            SubtitleCue(2, 165.40, 167.729, '下一段', speaker='S01')]
    value = GroupedBatchResult(cues, origin='ai', validated=True)
    monkeypatch.setattr(grouping, 'record_run_event', lambda *a, **k: None)
    with language_scope('zh'):
        grouping._reconcile_grouping_playback({1: value}, [(1, [source])])
    assert cues[0].end == cues[1].start == pytest.approx(165.49)
    assert grouping._grouping_range_is_complete(value, True)


def test_inverted_source_has_a_local_chinese_fallback(monkeypatch):
    text = '欢迎大家一起观看新的预告。' * 12
    rows = [SpeechSegment(1, 0, 2, '第一段', .8, [], speaker='S01'),
            SpeechSegment(32, 2, 52, text, .8, [], speaker='S01'),
            SpeechSegment(3, 52, 54, '最后一段', .8, [], speaker='S02')]
    before = SubtitleCue(1, 0, 2, rows[0].text, speaker='S01')
    after = SubtitleCue(4, 52, 54, rows[2].text, speaker='S02')
    value = GroupedBatchResult([before, SubtitleCue(2, 32, 51, text[:70], speaker='S01'),
        SubtitleCue(3, 3, 30, text[70:], speaker='S01'), after], origin='ai', validated=True)
    monkeypatch.setattr(grouping, 'record_run_event', lambda *a, **k: None)
    monkeypatch.setattr(grouping, 'add_review_item', lambda *a, **k: None)
    with language_scope('zh'):
        grouping._reconcile_grouping_playback({1: value}, [(1, rows)])
    assert value[0] is before and value[-1] is after
    assert not grouping._grouping_range_is_complete(value, True)
    retained = value[1:-1]
    assert ''.join(c.text for c in retained) == text
    assert max(grouping.display_length(c.text) for c in retained) <= 25
    assert all(c.grouping_boundary_receipt['source_segment_ids'] == [32] for c in retained)


@pytest.mark.parametrize('protocol', PROTOCOLS)
def test_mai_primary_uses_whole_waveform_in_bounded_requests(monkeypatch, protocol):
    endpoint = {'protocol': protocol, 'model': GATEWAY_25}
    assert asr.api_uploads_whole_file(endpoint)
    context = SimpleNamespace(asr_endpoint_snapshot=endpoint)
    monkeypatch.setattr(asr, 'get_runtime_context', lambda: context)
    monkeypatch.setattr('twobyteasr.providers.llm_config.validate_qwen_asr_endpoint', lambda _: None)
    monkeypatch.setattr(asr, '_transcribe_api_owned', lambda path, chunks, **kw: chunks)
    audio = np.broadcast_to(np.float32(0), (1205 * 16000,))
    chunks = asr.transcribe_qwen_reference('offline', [], audio, backend_override='api')
    limit = 300 if protocol == 'openrouter_verbose_json' else 360
    assert [(c['start'], c['end']) for c in chunks] == [(i, min(i+limit, 1205)) for i in range(0,1205,limit)]
    assert sum(len(c['audio'][0]) for c in chunks) == len(audio)


def test_voiceprint_can_start_during_cloud_work_and_filters_final_overlap(monkeypatch):
    import moss_firered_pipeline as pipeline
    from twobyteasr.recognition.scoped_voiceprint import constrain_to_final_cues

    ran, finish = threading.Event(), threading.Event()
    received = []
    def analyze(rows, *_):
        received.extend(rows)
        ran.set()
        assert finish.wait(2)
        return {'pair_scores': [
            {'labels': ['R001_S00', 'R002_S00'], 'whole': .9, 'tier': 'automatic'}]}

    monkeypatch.setattr(pipeline, '_analyze_scoped_voiceprints', analyze)
    legacy = SimpleNamespace(record_run_event=lambda *a, **k: None)
    source = SimpleNamespace(start=0, end=4, speaker='R001_S00')
    with ExitStack() as background:
        future = pipeline.start_scoped_voiceprint_review(background, [source], None, legacy, None, {})
        assert ran.wait(2) and not future.done()
        source.speaker = 'modified'
        finish.set()
        review = future.result(timeout=2)
    assert received[0]['speaker'] == 'R001_S00'
    cues = [SubtitleCue(1, 0, 2, '甲', speaker='R001_S00'),
            SubtitleCue(2, 1, 3, '乙', speaker='R002_S00')]
    checked = constrain_to_final_cues(review, cues)
    assert not checked['automatic_groups']
    assert checked['conflicts'][0]['reason'] == 'final_overlap'


@pytest.mark.parametrize('failure', [400, 415, 422, 500, 502])
def test_openrouter_mp3_rejection_retries_wav_with_same_timing_options(monkeypatch, failure):
    calls = []
    def post(url, **kwargs):
        calls.append(kwargs)
        response = SimpleNamespace(status_code=failure if len(calls)==1 else 200, reason='fixture')
        response.json = lambda: {'text': '你好', 'segments': [{'text': '你好', 'start': 0., 'end': 1.}]}
        return response
    monkeypatch.setattr(asr, '_mp3_upload_bytes', lambda _: b'ID3 fixture')
    endpoint = dict(protocol='openrouter_verbose_json', provider='openrouter_word',
        model=GATEWAY_25, url='https://openrouter.ai/api/v1/audio/transcriptions', api_key='fixture-key')
    result = asr.call_qwen_asr_api(np.zeros(16000, dtype=np.float32), '', endpoint=endpoint,
                                  requests_module=SimpleNamespace(post=post))
    assert result['text'] == '你好'
    assert [req['json']['input_audio']['format'] for req in calls] == ['mp3', 'wav']
    assert base64.b64decode(calls[1]['json']['input_audio']['data']).startswith(b'RIFF')
    assert all(req['timeout'] == (10, 100) for req in calls)
    first, retry = [dict(req['json']) for req in calls]
    first.pop('input_audio')
    retry.pop('input_audio')
    assert first == retry
