"""The voice detector alone never removes a recognised line (2026-12-26)."""
import types

import numpy as np
import pytest

import moss_firered_pipeline as pipeline
import subtitle_core as core
from twobyteasr.recognition import vad
from twobyteasr.recognition.voice_evidence import (KEPT_UNCONFIRMED, judge_line, native_confidence,
                                                   nothing_to_hear)

RATE = 16000
rng = np.random.default_rng(3)


@pytest.fixture(autouse=True)
def quiet_items():
    core.reset_review_items()
    yield
    core.reset_review_items()


def audio(seconds, level=.05):
    return (rng.normal(0, 1, int(seconds * RATE)) * level).astype(np.float32)


def moss(rows):
    return dict(result_type='ASRResult', segments=[dict(start=a, end=b, speaker=who, text=text, **more)
                                                   for a, b, who, text, more in rows], metadata={})


def words(text, start, step=.2, **more):
    return [dict(text=char, start=start + k * step, end=start + k * step + step * .8, confidence=.9, **more)
            for k, char in enumerate(text)]


def build(rows, *, voice=(), tokens=(), sound=None, mode='all_dialogue', hosts=1):
    context = types.SimpleNamespace(dialogue_coverage_mode=mode, expected_speakers=hosts, speech_coverage={},
                                    task_language='zh', asr_settings_snapshot={}, speaker_recovery={})
    seconds = max(row[1] for row in rows) + 1
    return pipeline.build_moss_host_primary_segments(
        moss(rows), list(tokens), [dict(start=a, end=b, detector='firered_vad') for a, b in voice], seconds, core,
        shared_audio=audio(seconds) if sound is None else sound, runtime_context=context)


def details():
    return [item['detail'] for item in core.RUN_REVIEW_ITEMS if '没有在这里听到人声' in item['detail']]


# The rule --------------------------------------------------------------------

@pytest.mark.parametrize('item, voice, support, silent, expected', [
    ({}, 1.0, 0, False, (True, 'voice')),
    ({}, 0.0, .9, False, (True, 'heard_by_another_recogniser')),
    ({}, 0.0, 0, False, (True, KEPT_UNCONFIRMED)),
    ({}, 0.0, 0, True, (False, 'nothing_to_hear')),
    ({'confidence': .1}, 1.0, 0, False, (False, 'low_confidence_and_unsupported')),
    ({'confidence': .1}, 1.0, .8, False, (True, 'voice')),
    ({'confidence': .1}, 0.0, .8, False, (True, 'heard_by_another_recogniser')),
    ({'confidence': 0.0}, 1.0, 0, False, (True, 'voice')),
    ({'confidence': None}, 1.0, 0, False, (True, 'voice')),
])
def test_what_each_witness_can_do(item, voice, support, silent, expected):
    assert judge_line(item, voice_seconds=voice, duration=1.0, support=support, silent=silent) == expected


@pytest.mark.parametrize('value, expected', [(None, None), (0, None), (0.0, None), ('x', None), (float('nan'), None),
                                             (1.5, None), (.4, .4), ('0.4', .4), (1.0, 1.0)])
def test_a_score_of_zero_means_not_given(value, expected):
    assert native_confidence({'confidence': value}) == expected


def test_only_an_empty_recording_has_nothing_to_hear():
    sound = np.concatenate([np.zeros(RATE, np.float32), audio(1, .002), audio(1, .05)])
    assert nothing_to_hear(sound, 0, 1)
    assert not nothing_to_hear(sound, 1, 2)                  # about -54 dBFS: a very quiet voice
    assert not nothing_to_hear(sound, 2, 3)
    assert not nothing_to_hear(None, 0, 1)


# MOSS lines ------------------------------------------------------------------

@pytest.mark.parametrize('text', ['冰心', '嗯', '哈哈哈哈', '唉', '太暴力了', '就能比较稳定的击杀了这就尬住了'])
def test_a_line_the_detector_missed_stays_and_is_listed(text):
    rows = build([(0, 2, 'S01', '今天我们来打这个首领', {}), (3, 4, 'S01', text, {})], voice=[(0, 2)])
    assert [row.text for row in rows] == ['今天我们来打这个首领', text]
    assert rows[1].caption_arbitration['voice_evidence'] == KEPT_UNCONFIRMED
    assert len(details()) == 1
    assert core.RUN_REVIEW_ITEMS[-1]['segment_id'] == rows[1].segment_id


def test_another_recogniser_hearing_it_is_enough_and_needs_no_check():
    rows = build([(0, 2, 'S01', '今天我们来打这个首领', {}), (3, 4, 'S01', '太暴力了', {})], voice=[(0, 2)],
                 tokens=words('今天我们来打这个首领', 0) + words('太暴力了', 3))
    assert len(rows) == 2 and not details()
    assert rows[1].caption_arbitration['voice_evidence'] == 'heard_by_another_recogniser'


def test_overlapping_speakers_both_stay():
    rows = build([(0, 3, 'S01', '今天我们来打这个首领', {}), (1, 2, 'S02', '等一下等一下', {})], voice=[(0, .5)])
    assert len(rows) == 2


@pytest.mark.parametrize('start, end', [(0.0, .4), (29.8, 30.2), (59.7, 60.0)])
def test_lines_at_slice_edges_stay(start, end):
    rows = build([(5, 8, 'S01', '今天我们来打这个首领', {}), (start, end, 'S01', '好的', {})], voice=[(5, 8)])
    assert '好的' in [row.text for row in rows]


def test_a_barely_overlapping_detector_edge_does_not_matter():
    rows = build([(0, 2, 'S01', '今天我们来打这个首领', {}), (2.1, 3.5, 'S01', '然后往左走', {})], voice=[(0, 2.15)])
    assert [row.text for row in rows][-1] == '然后往左走'


@pytest.mark.parametrize('text', ['[音乐]', '（笑声）', '掌声'])
def test_a_description_of_a_sound_is_still_not_a_subtitle(text):
    rows = build([(0, 2, 'S01', '今天我们来打这个首领', {}), (3, 4, 'S01', text, {})], voice=[(0, 4)])
    assert len(rows) == 1


def test_words_over_an_empty_recording_go_but_leave_a_trace(monkeypatch):
    events = []
    monkeypatch.setattr(core, 'record_run_event', lambda name, **more: events.append((name, more)))
    sound = np.concatenate([audio(2.5), np.zeros(int(2.5 * RATE), np.float32)])
    rows = build([(0, 2, 'S01', '今天我们来打这个首领', {}), (3, 4, 'S01', '谢谢观看', {})], voice=[(0, 2)], sound=sound)
    assert len(rows) == 1
    [dropped] = [more for name, more in events if name == 'dialogue_lines_dropped']
    assert dropped['lines'] == [dict(start=3.0, end=4.0, text='谢谢观看', reason='nothing_to_hear')]


def test_a_film_in_which_the_detector_finds_nothing_keeps_its_text_with_every_review_entry():
    rows = build([(k * 2.0, k * 2.0 + 1.5, 'S01', f'这是第{k}句话来的', {}) for k in range(40)])
    assert len(rows) == 40
    assert len(details()) == 40 and all('另外还有' not in detail for detail in details())


def test_a_doubted_line_needs_somebody_else():
    line = (3, 4, 'S01', '太暴力了', dict(confidence=.1))
    first = (0, 2, 'S01', '今天我们来打这个首领', {})
    assert len(build([first, line], voice=[(0, 4)])) == 1
    assert len(build([first, line], voice=[(0, 4)], tokens=words('太暴力了', 3))) == 2


def test_host_priority_silence_of_the_other_recogniser_is_no_proof():
    host = [(k * 2.0, k * 2.0 + 1.5, 'S01', f'主播一直在说话{k}', {}) for k in range(6)]
    guest = (12.5, 14, 'S02', '我是另外一个人', {})
    tokens = [token for a, _b, _who, text, _more in host for token in words(text, a, .1)]
    everywhere = [(0, 15)]
    kept = build([*host, guest], voice=everywhere, tokens=tokens, mode='host_priority')
    assert '我是另外一个人' in [row.text for row in kept]
    other = build([*host, guest], voice=everywhere, tokens=tokens + words('完全不同的游戏台词', 12.6, .1), mode='host_priority')
    assert '我是另外一个人' not in [row.text for row in other]


def test_the_review_does_not_list_such_a_line_twice(monkeypatch):
    monkeypatch.setattr(core, 'FIRERED_ASR_BACKEND', 'local', raising=False)
    monkeypatch.setattr(core, 'QWEN_ASR_BACKEND', 'local', raising=False)
    rows = build([(0, 2, 'S01', '今天我们来打这个首领', {}), (3, 4, 'S01', '太暴力了吧这个', {})], voice=[(0, 2)])
    rows[1].qwen_asr_text = '完全不是一回事'
    before = len(core.RUN_REVIEW_ITEMS)
    pipeline.reconcile_firered_moss_qwen(rows, core)
    assert rows[1].text == '太暴力了吧这个'
    assert rows[1].caption_arbitration['voice_evidence'] == KEPT_UNCONFIRMED
    assert [item for item in core.RUN_REVIEW_ITEMS[before:] if item.get('segment_id') == rows[1].segment_id] == []


def test_a_film_without_a_second_recogniser_is_not_scored_as_disputed():
    [row] = build([(0, 2, 'S01', '今天我们来打这个首领', {})], voice=[(0, 2)])
    assert row.confidence == .64


# Very quiet recordings -------------------------------------------------------

@pytest.mark.parametrize('level_db, lifted', [(-9, False), (-26, False), (-36, False), (-45, True), (-60, True), (-95, False)])
def test_only_a_very_quiet_recording_is_lifted(level_db, lifted):
    gain = vad.quiet_gain_db(audio(20, 10 ** (level_db / 20)))
    assert (gain > 0) == lifted and gain <= vad.QUIET_MAX_GAIN_DB


def test_one_loud_bang_does_not_hide_a_quiet_recording_and_silence_stays_silence():
    sound = audio(200, 10 ** (-50 / 20))
    sound[:RATE // 2] = audio(.5, .5)
    assert vad.quiet_gain_db(sound) > 20
    assert vad.quiet_gain_db(np.zeros(20 * RATE, np.float32)) == 0.0
    assert vad.quiet_gain_db(np.zeros(10, np.float32)) == 0.0


def test_the_detector_hears_the_lifted_copy(tmp_path, monkeypatch):
    import contextlib
    import sys
    import wave
    from firered_vad_worker import detect_chunks
    monkeypatch.setitem(sys.modules, 'torch', types.SimpleNamespace(inference_mode=contextlib.nullcontext))
    path = tmp_path / 'quiet.wav'
    with wave.open(str(path), 'wb') as output:
        output.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        output.writeframes(np.full(RATE * 2, 100, dtype='<i2').tobytes())
    heard = []

    class Model:
        def detect(self, samples):
            heard.append((samples.dtype, int(samples.max())))
            return {'timestamps': []}, None
    _regions, plain = detect_chunks(Model(), path)
    _regions, lifted = detect_chunks(Model(), path, gain_db=20.0)
    _regions, loud = detect_chunks(Model(), path, gain_db=60.0)
    assert [value for _kind, value in heard] == [100, 1000, 32767] and all(str(kind) == 'int16' for kind, _ in heard)
    assert 'gain_db' not in plain and lifted['gain_db'] == 20.0


@pytest.mark.parametrize('piece, lifted', [(False, True), (True, False)])
def test_only_a_whole_recording_is_judged_as_quiet(monkeypatch, tmp_path, piece, lifted):
    from twobyteasr.recognition import asr
    sent = []

    def worker(command, *_a, **_k):
        sent.append([str(part) for part in command])
        raise RuntimeError('stop here')
    monkeypatch.setattr(asr, '_run_isolated_asr_worker', worker)
    monkeypatch.setattr(pipeline, '_script_paths', lambda _legacy: dict(firered_vad=str(tmp_path)))
    monkeypatch.setattr('twobyteasr.model_integrity.verify_model_files', lambda *_a, **_k: None)
    monkeypatch.setattr('twobyteasr.system.runtime_registry.resolve_runtime_python', lambda _name: __import__('sys').executable)
    with pytest.raises(RuntimeError, match='stop here'):
        pipeline.detect_firered_vad(audio(20, 10 ** (-50 / 20)), core, _owned_polling=piece)
    assert ('--gain-db' in sent[0]) == lifted
