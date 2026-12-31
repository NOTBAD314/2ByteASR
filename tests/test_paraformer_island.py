"""Synthetic PCM and raw model replies. No inference and no external service."""
import copy

import numpy as np
import pytest
import subtitle_core  # load the production facade
from twobyteasr.recognition import asr, paraformer_pause as pause


RATE = 16_000


def voice(start, stop):
    audio = np.zeros(RATE * 12, np.float32)
    audio[start * RATE:stop * RATE] = .08
    return audio


def words(at):
    return [dict(start=at + i * .25, end=at + (i + 1) * .25, text=c, source='paraformer')
            for i, c in enumerate('开始说话')]


@pytest.mark.parametrize('start,bad', [(8, .5), (0, 10.), (11, 0.), (4, 10.5)])
def test_one_island_moves_only_on_a_contradiction(monkeypatch, start, bad):
    audio = voice(start, start+1)
    calls = []

    def decode(pcm, windows, rate):
        calls.append(windows)
        assert rate == RATE and pcm is audio and len(windows) == 1
        a, b, first, last = windows[0]
        assert (first, last) == (start*RATE, (start+1)*RATE)
        assert (a, b) == (max(0, first-1920), min(len(audio), last+1920))
        lead = (first-a) // 16
        return [dict(text='开始说话', timestamp=[[lead+i*250, lead+(i+1)*250] for i in range(4)])]

    monkeypatch.setattr(pause, 'recheck', decode)
    original = words(bad)
    before = copy.deepcopy(original)
    row, = pause.recover(audio, original, RATE)
    assert original == before == row['paraformer_pause']['original_cif']
    assert (row['start'], row['end']) == (start, start+1)
    assert [w['start'] for w in row['tokens']] == [start+i*.25 for i in range(4)]
    assert pause.recover(audio, words(start), RATE) is None
    assert pause.recover(voice(0, 0), original, RATE) is None
    assert len(calls) == 1


@pytest.mark.parametrize('text,n', [('开始', 3), ('甲乙丙', 2), ('Final Fantasy VII', 2), ('去', 3)])
def test_cif_cardinality_is_not_a_measured_word_map(text, n):
    slots = [[i*250, (i+1)*250] for i in range(n)]
    raw = dict(text=text, timestamp=copy.deepcopy(slots))
    tokens = asr.funasr_timestamp_tokens(raw, base_start=4800.)
    assert tokens and {t['source'] for t in tokens} == {'paraformer-distributed'}
    assert asr._join_word_texts(t['text'] for t in tokens) == text
    assert tokens[0]['start'] == 4800. and tokens[-1]['end'] == 4800. + n*.25
    assert all(a['start'] < a['end'] <= b['start'] for a, b in zip(tokens, tokens[1:]))
    assert [s for t in tokens for s in t['cif_projection']['slots_ms']] == slots
    assert {t['cif_projection']['base_start_s'] for t in tokens} == {4800.}
    assert raw == dict(text=text, timestamp=slots)


def test_explicit_word_units_outrank_character_counts():
    raw = dict(text='开始说话', tokens=['开始', '说话'], timestamp=[[0, 400], [800, 1150]])
    tokens = asr.funasr_timestamp_tokens(raw)
    assert [(t['text'], t['source']) for t in tokens] == [('开始', 'paraformer'), ('说话', 'paraformer')]


def test_unproven_recheck_keeps_original_and_marks_estimated(monkeypatch):
    notes = []
    monkeypatch.setattr(asr, 'add_review_item', lambda *a, **k: notes.append(a))
    monkeypatch.setattr(pause, 'recheck', lambda *a: [
        dict(text='开始说话', timestamp=[[120, 340], [340, 560], [560, 1120]])])
    row, = pause.recover(voice(8, 9), words(0), RATE)
    assert row['text'] == '开始说话' and not row['tokens'] and notes
    evidence = row['paraformer_pause']
    assert not evidence['words_usable']
    assert all(w['source'] == 'paraformer-distributed' for w in evidence['local_cif'])


def test_single_island_disagreement_does_not_replace_transcript(monkeypatch):
    notes = []
    monkeypatch.setattr(asr, 'add_review_item', lambda *a, **k: notes.append(a))
    monkeypatch.setattr(pause, 'recheck', lambda *args: [dict(text='另外一段')])
    assert not pause.recover(voice(8, 9), words(0), RATE)
    assert notes


def test_cancel_after_empty_response_suppresses_fallback(monkeypatch):
    def cancel():
        raise asr.CancelledError('stop')

    def decode(*args):
        monkeypatch.setattr(asr, '_raise_if_queue_cancelled', cancel)
        return []

    monkeypatch.setattr(pause, 'recheck', decode)
    with pytest.raises(asr.CancelledError):
        pause.recover(voice(8, 9), words(0), RATE)


def test_live_cif_recheck_offsets_exactly_once_and_reuses_cache(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.recognition import local_live

    offset = 26.1
    base = round(offset * RATE)
    signal = np.concatenate([np.full(base, .08, np.float32), voice(8, 9)])
    monkeypatch.setattr(local_live, 'windows', lambda pcm, rate: [(0, base), (base, len(signal))])
    calls = []

    def decode(pcm, force):
        calls.append(len(pcm))
        return words(0.)

    monkeypatch.setattr(asr, 'transcribe_paraformer_timeline', decode)

    def second(pcm, windows, rate):
        calls.append(windows)
        return [dict(text='开始说话', timestamp=[[120+i*250, 370+i*250] for i in range(4)])]

    monkeypatch.setattr(pause, 'recheck', second)
    batches = []
    graph = SimpleNamespace(audio=signal, root=tmp_path, cache_context={'identity':'island'}, speech_regions=[],
        legacy=SimpleNamespace(AUDIO_SAMPLE_RATE=RATE, record_run_event=lambda *a, **kw:None),
        context=SimpleNamespace(primary_ready_callback=batches.append, force_refresh_api_cache=False),
        _check=lambda:None)
    first, last = local_live.transcribe(graph)
    assert first['start'] == 0.
    assert (last['start'], last['end']) == (offset+8, offset+9)
    assert last['tokens'][0]['start'] == offset+8
    evidence = last['paraformer_pause']
    assert evidence['active_samples'] == [base+8*RATE, base+9*RATE]
    assert evidence['sample_range'] == [base+8*RATE-1920, base+9*RATE+1920]
    assert evidence['original_cif'][0]['start'] == offset
    assert evidence['local_cif'][0]['start'] == offset+8
    assert local_live.transcribe(graph) == [first, last]
    assert calls == [base, 12*RATE, [(8*RATE-1920, 9*RATE+1920, 8*RATE, 9*RATE)]]
    assert len(batches) == 4


def test_uncertain_cif_never_regains_measured_status_in_primary(monkeypatch):
    original = words(0.)
    saved = copy.deepcopy(original)
    monkeypatch.setattr(asr, 'transcribe_paraformer_timeline', lambda *a, **k: original)
    monkeypatch.setattr(asr, 'add_review_item', lambda *a, **k: None)
    monkeypatch.setattr(pause, 'recheck', lambda *args: [dict(text='另一段话')])
    row, = asr.transcribe_primary_reference('paraformer', '', [], voice(8, 9), 12.)
    assert row['text'] == '开始说话'
    assert {w['source'] for w in row['tokens']} == {'paraformer-distributed'}
    assert original == saved == row['paraformer_pause']['original_cif']
    assert not row['paraformer_pause']['words_usable']


def test_repeated_islands_are_distinct_when_local_clocks_match(monkeypatch):
    audio = voice(2, 3) + voice(8, 9)
    initial = words(.1) + words(1.1)
    monkeypatch.setattr(pause, 'recheck', lambda *args: [
        dict(text='开始说话', timestamp=[[120+i*250, 370+i*250] for i in range(4)]) for _ in range(2)])
    rows = pause.recover(audio, initial, RATE, sample_offset=37*RATE)
    assert [(r['text'], r['start'], r['end']) for r in rows] == [
        ('开始说话', 39., 40.), ('开始说话', 45., 46.)]
    assert [r['tokens'][0]['start'] for r in rows] == [39., 45.]
    assert [r['paraformer_pause']['original_cif'][0]['start'] for r in rows] == [37.1, 38.1]


def test_long_single_token_crossing_edge_silence_is_suspect():
    broad = [dict(text='走', start=0., end=12.)]
    assert pause.speech_windows(voice(5, 7), RATE, broad, lambda: None) == [
        (5*RATE-1920, 7*RATE+1920, 5*RATE, 7*RATE)]


def test_conflicting_token_labels_and_serialized_grid_are_display_only():
    slots = [[-20, 110], [161, 230]]
    raw = dict(text='开门', tokens=['开', '始'], timestamp=str(slots))
    tokens = asr.funasr_timestamp_tokens(raw)
    assert [t['text'] for t in tokens] == ['开', '门']
    assert all(t['source'] == 'paraformer-distributed' for t in tokens)
    assert [s for t in tokens for s in t['cif_projection']['slots_ms']] == slots


def test_live_cancel_preserves_old_files_and_has_no_partial_receipt(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.recognition import local_live

    monkeypatch.setattr(asr, 'transcribe_paraformer_timeline', lambda *a, **k: words(0))
    cancelled = False

    def stop(*args):
        nonlocal cancelled
        cancelled = True
        return [dict(text='开始说话')]

    def check():
        if cancelled:
            raise asr.CancelledError('cancelled')

    monkeypatch.setattr(pause, 'recheck', stop)
    monkeypatch.setattr(asr, 'add_review_item', lambda *a, **k: None)
    batches = []
    graph = SimpleNamespace(audio=voice(8, 9), root=tmp_path, cache_context={'identity':'island'},
        speech_regions=[], legacy=SimpleNamespace(AUDIO_SAMPLE_RATE=RATE),
        context=SimpleNamespace(primary_ready_callback=batches.append, force_refresh_api_cache=False),
        _check=check)
    folder = tmp_path/'local-primary'
    folder.mkdir()
    old = folder/'other.json'
    old.write_bytes(b'previous-result')
    with pytest.raises(asr.CancelledError):
        local_live.transcribe(graph)
    assert list(folder.iterdir()) == [old] and old.read_bytes() == b'previous-result'
    assert not batches


def test_unresolved_only_downgrades_the_colliding_range(monkeypatch):
    notes = []
    monkeypatch.setattr(asr, 'add_review_item', lambda *a, **k: notes.append(a))
    monkeypatch.setattr(pause, 'recheck', lambda *a: [dict(text='完全不同')])
    original = words(2.) + words(6.)
    first, last = pause.primary_rows(voice(2, 3) + voice(8, 9), original, RATE,
                                     [dict(start=2., end=3.), dict(start=6., end=7.)])
    assert first['tokens'] == original[:4] and 'paraformer_pause' not in first
    assert last['paraformer_pause']['original_cif'] == original[4:]
    assert all(t['source'] == 'paraformer-distributed' for t in last['tokens'])
    assert len(notes) == 1 and notes[0][0] == 6.


def test_insufficient_activity_does_not_promote_conflicting_clocks(monkeypatch):
    notes = []
    monkeypatch.setattr(asr, 'add_review_item', lambda *a, **k: notes.append(a))
    monkeypatch.setattr(pause, 'recheck', lambda *a: pytest.fail('too quiet to justify recheck'))
    row, = pause.primary_rows(voice(8, 9)*.01, words(0.), RATE, [])
    assert notes and row['paraformer_pause']['reason'] == 'unresolved_silence_conflict'
    assert all(t['source'] == 'paraformer-distributed' for t in row['tokens'])


def test_partially_repaired_cif_retains_raw_slots_and_bad_clock_identity():
    slots = [[-40, 240], [300, 190], [630, 890]]
    tokens = asr.funasr_timestamp_tokens(dict(text='先别走', timestamp=slots), duration=1.)
    assert [w['source'] for w in tokens] == ['paraformer', 'paraformer-distributed', 'paraformer']
    assert [s for w in tokens for s in w['cif_projection']['slots_ms']] == slots
    assert slots[1] == [300, 190]


def test_cif_projection_reaches_primary_segment_without_promoting_a_display_guess():
    import subtitle_core as core
    from moss_firered_pipeline import build_alternate_primary_segments

    slots = [[0, 180], [180, 290], [290, 530]]
    tokens = asr.funasr_timestamp_tokens(dict(text='开门', timestamp=slots))
    refs = asr.tokens_to_reference_chunks(tokens, [], source='paraformer-primary')
    segment, = build_alternate_primary_segments(refs, [], core, "paraformer")
    arb = segment.caption_arbitration
    assert arb["word_timing"]["basis"] == "uniform_display_estimate"
    assert arb["paraformer_clock_review"]
    original = arb["paraformer_cif_projection"]
    assert [s for token in original for s in token["cif_projection"]["slots_ms"]] == slots
    assert segment.text == '开门'
    refs[0]['tokens'][0]['cif_projection']['slots_ms'].clear()
    assert original[0]['cif_projection']['slots_ms']
