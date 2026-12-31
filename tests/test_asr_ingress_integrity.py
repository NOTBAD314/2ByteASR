"""Synthetic ASR payloads only. Never invoke a service or a recognizer."""
from copy import deepcopy

import pytest
import subtitle_core
from twobyteasr.recognition import asr, asr_schema


TEXT = '小明说 "Go, now!"\n第1段。'
CHUNK = dict(start=8, end=14)


def test_embedded_newline_is_not_a_word_boundary():
    source = dict(text=TEXT, start=0, end=2, speaker=0)
    before = deepcopy(source)
    rows = asr._api_transcription_rows(dict(segments=[source]), CHUNK)
    assert source == before
    assert rows[0]['text'] == TEXT
    assert rows[0]['speaker'] == 'S00'
    assert not rows[0].get('tokens')


@pytest.mark.parametrize('bad', [dict(text=None), dict(text=[]), dict(text=17), dict(start=None),
                                 dict(end=float('inf')), dict(start=float('nan')), dict(end=0)])
def test_bad_middle_segment_is_not_silently_dropped(bad):
    payload = dict(segments=[dict(text='前', start=0, end=1),
                             dict(dict(text='中', start=1, end=2), **bad),
                             dict(text='后', start=2, end=3)])
    before = deepcopy(payload)
    with pytest.raises(ValueError, match='segments'):
        asr._extract_transcription_segments(payload)
    assert payload == before


@pytest.mark.parametrize('bad', [dict(start=float('nan')), dict(end=float('inf')), dict(text=42)])
def test_moss_rejects_nonfinite_or_wrong_text_type(bad):
    raw = dict(segments=[dict(dict(text='原稿', start=0, end=2), **bad)])
    before = deepcopy(raw)
    with pytest.raises(asr_schema.SchemaContractError):
        asr_schema.normalize_moss_result(raw)
    assert raw == before


def test_empty_top_words_does_not_hide_nested_timing():
    raw = dict(words=[], segments=[dict(words=[dict(word='明', start=.4, end=.8)])])
    words = asr._extract_transcription_words(raw)
    assert [(w['text'], w['start'], w['end']) for w in words] == [('明', .4, .8)]


def test_filetrans_missing_clocks_never_turn_into_twenty_milliseconds():
    sentence = dict(text='你', begin_time=0, end_time=1000, words=[dict(text='你')])
    payload = dict(transcripts=[dict(sentences=[sentence])])
    before = deepcopy(payload)
    with pytest.raises(ValueError, match='words'):
        data = asr._filetrans_task_rows(payload, 6)
        asr._api_transcription_rows(data, CHUNK)
    assert payload == before


def test_silent_chunk_and_untimed_transcript_are_distinct():
    assert asr._api_transcription_rows(dict(text='', segments=[], words=[]), CHUNK) == []
    rows = asr._api_transcription_rows(dict(text=TEXT), CHUNK)
    assert rows[0]['text'] == TEXT and not rows[0].get('tokens')


def test_overlapping_rows_with_the_same_start_keep_provider_order():
    import moss_firered_pipeline as pipeline
    result = [dict(text='先说', start=0, end=3, speaker='S00'),
              dict(text='再说', start=0, end=1, speaker='S01')]
    out = pipeline.build_alternate_primary_segments(result, [], subtitle_core, 'api')
    assert [(s.text, s.speaker) for s in out] == [('先说', 'S00'), ('再说', 'S01')]

@pytest.mark.parametrize('channel', ['azure','gateway'])
def test_mai_malformed_response_does_not_lose_second_phrase(channel):
    from twobyteasr.providers import mai_transcribe as mai
    if channel == 'azure':
        payload = dict(phrases=[dict(offsetMilliseconds=0, durationMilliseconds=800, text='前'),
                                dict(offsetMilliseconds=850, text='后')])
        parse = mai.azure_to_verbose
    else:
        payload = dict(segments=[dict(startSecond=0, endSecond=1, text='前'), dict(endSecond=2, text='后')])
        parse = mai.vercel_to_verbose
    before = deepcopy(payload)
    with pytest.raises(ValueError):
        parse(payload)
    assert payload == before


def test_qwen_missing_text_is_not_none_string():
    payload = dict(output=dict(choices=[dict(message=dict(content=[dict(text='前'), dict(text=None)]))]))
    with pytest.raises(ValueError):
        asr._qwen_api_text(payload)


def test_pro_missing_text_is_not_silence():
    from twobyteasr.providers.mosi_asr import result_rows
    payload = dict(segments=[dict(start=0, end=1, text='前'), dict(start=1, end=2, text=None)])
    with pytest.raises(ValueError):
        result_rows(payload, offset=0, duration=3)


def test_filetrans_rejects_missing_sentence_text():
    with pytest.raises(ValueError):
        asr._filetrans_task_rows(dict(transcripts=[dict(sentences=[
            dict(begin_time=0, end_time=1000, text=None)])]), 3)


def test_reference_does_not_invent_an_end():
    import moss_firered_pipeline as pipeline
    with pytest.raises(ValueError):
        pipeline.build_alternate_primary_segments([dict(start=1, end=1, text='中')], [], subtitle_core, 'api')


def test_chinese_display_cleanup_does_not_rewrite_ai_source():
    import moss_firered_pipeline as pipeline
    from twobyteasr.subtitle_rules.language_rules import language_scope
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules.grouping_contract import capture_grouping_source
    with language_scope('zh'), activate_runtime_context(RuntimeContext(task_language='zh'), legacy=subtitle_core):
        data = dict(segments=[dict(start=0, end=2, text=TEXT)])
        rows = asr._api_transcription_rows(dict(segments=asr._extract_transcription_segments(data)), CHUNK)
        segments = pipeline.build_alternate_primary_segments(rows, [], subtitle_core, 'api')
        assert capture_grouping_source(segments).source_text == TEXT

@pytest.mark.parametrize('bad', [dict(start=-1), dict(end=True), dict(start=False)])
def test_invalid_moss_clocks_do_not_become_measured_times(bad):
    sample = dict(segments=[dict(dict(start=0, end=2, text='甲'), **bad)])
    with pytest.raises(asr_schema.SchemaContractError):
        asr_schema.normalize_moss_result(sample)


def test_missing_word_text_cannot_materialize_a_token():
    data = dict(words=[dict(start=0, end=1, text=None)])
    with pytest.raises(ValueError, match='words'):
        asr._api_transcription_rows(data, CHUNK)


def test_outside_second_sentence_does_not_look_successfully_consumed():
    data = dict(segments=[dict(start=0, end=1, text='前'), dict(start=7, end=9, text='后')])
    original = deepcopy(data)
    with pytest.warns(RuntimeWarning, match='outside'):
        rows = asr._api_transcription_rows(data, CHUNK)
    assert data == original and [r['text'] for r in rows] == ['前']
    assert rows[0]['provider_source']['normalization_errors'] == [
        {'index': 1, 'reason': 'outside_request'}]
    with pytest.raises(ValueError, match='outside'):
        asr._api_transcription_rows(dict(segments=data['segments'][1:]), CHUNK)


def test_unusable_pro_text_reported_before_cleaning():
    from twobyteasr.providers.mosi_asr import ASRProtocolError, usable_segments
    data = dict(segments=[dict(start=0, end=1, text='前'), dict(start=1, end=2, text=None)])
    before = deepcopy(data)
    with pytest.raises(ASRProtocolError):
        usable_segments(data, 3)
    assert data == before


def test_qwen_final_null_text_is_not_a_literal():
    from twobyteasr.providers.qwen31_asr import ASRProtocolError, SentenceRevisions
    data = dict(output=dict(sentences=[dict(sentence_id=0, sentence_end=True,
                                            begin_time=0, end_time=1200, text=None)]))
    stream = SentenceRevisions()
    with pytest.raises(ASRProtocolError):
        stream.consume(data)
        stream.result(2)


@pytest.mark.parametrize('measured', [False, True])
def test_group_input_does_not_promote_display_subdivisions(measured):
    import moss_firered_pipeline as pipeline
    from twobyteasr.subtitle_rules.grouping_contract import capture_grouping_source
    row = dict(start=1, end=2, text='春天')
    if measured:
        row['tokens'] = [dict(start=1, end=2, text='春天', confidence=.8)]
    segment, = pipeline.build_alternate_primary_segments([row], [], subtitle_core, 'api')
    source, = capture_grouping_source([segment]).rows
    assert source.words == (((1.0, 2.0, '春天'),) if measured else ())
    assert bool(source.audible_basis) == measured


@pytest.mark.parametrize('measured', [False, True])
def test_polish_window_clock_never_promotes_subdivided_display_words(measured):
    import moss_firered_pipeline as pipeline
    from twobyteasr.recognition.polish_input_windows import request_windows
    text = '春天' * 145
    row = dict(start=1, end=45, text=text)
    if measured:
        row['tokens'] = [dict(start=1, end=45, text=text, confidence=.8)]
    segment, = pipeline.build_alternate_primary_segments([row], [], subtitle_core, 'api')
    original = deepcopy(segment.words)
    windows = request_windows(segment)
    assert len(windows) > 1
    assert ''.join(w.text for w in windows) == text
    assert all(w.caption_arbitration['polish_request_clock'] == 'request_only_estimate' for w in windows)
    assert not any(w.words for w in windows)
    assert segment.words == original


def test_long_polish_request_keeps_original_provider_word_units():
    import moss_firered_pipeline as pipeline
    from twobyteasr.recognition.polish_input_windows import request_windows
    tokens = [dict(start=i*.5, end=i*.5+.4, text='春天', confidence=.8) for i in range(145)]
    row = dict(start=0, end=73, text='春天'*145, tokens=tokens)
    segment, = pipeline.build_alternate_primary_segments([row], [], subtitle_core, 'api')
    windows = request_windows(segment)
    assert len(windows) > 1
    assert all(w.caption_arbitration['polish_request_clock'] == 'source_word_intervals' for w in windows)
    assert [(t.text, t.start, t.end) for w in windows for t in w.words] == [
        ('春天', t['start'], t['end']) for t in tokens]


@pytest.mark.parametrize('backend', ['cohere', 'haas', 'firered', 'spark'])
def test_missing_worker_text_never_turns_into_silence_or_none(backend):
    if backend == 'cohere':
        from twobyteasr.recognition.cohere_units import transcription_rows
        with pytest.raises(ValueError):
            transcription_rows(None, [], start=0, end=1, source='cohere_transcribe')
    elif backend == 'haas':
        from twobyteasr.recognition.haas_backend import parse_transcription
        with pytest.raises(ValueError):
            parse_transcription(dict(transcription=[dict(text=None, t0=0, t1=80)]), 0, 16000)
    elif backend == 'firered':
        with pytest.raises(asr_schema.SchemaContractError):
            asr_schema.normalize_firered_worker_result(dict(results=[dict(text=None)]), [dict(offset=0, duration=1)])
    else:
        import base64
        from twobyteasr.providers.spark_asr import DynamicTranscript, ASRProtocolError
        packet = base64.b64encode(b'{"sn":1,"ws":[{"cw":[{"w":null}]}]}').decode()
        with pytest.raises(ASRProtocolError):
            DynamicTranscript().consume(dict(header=dict(status=2), payload=dict(result=dict(text=packet))))
