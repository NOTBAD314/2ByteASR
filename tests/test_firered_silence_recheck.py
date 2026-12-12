"""2026-12-11 user report: FireRed answered all 26 windows of a 15-minute game
recording with a lone ``<sil>`` and the task ended as "no parsed tokens"."""
import json
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.recognition import firered_silence_recheck as recheck
from twobyteasr.recognition.firered_checkpoints import VERSION

RATE = 16000


def decoded(text, confidence=.9, **changes):
    words = [dict(text=char, start=.5+i*.2, end=.7+i*.2) for i, char in enumerate(text)] or [
        dict(text='<sil>', start=.4, end=9.)]
    return dict(dict(text=text, confidence=confidence, timestamp=words, decode_stop='eos', evidence_version=VERSION,
                     transcription_status='success', alignment_status='aligned',
                     timestamp_source='ctc_forced_alignment', timestamp_reliability='measured',
                     timestamp_geometry='validated'), **changes)


def test_pieces_cover_the_window_once_and_cut_at_the_quiet_spot():
    pcm = np.full(38*RATE, 8000, dtype='<i2')
    pcm[int(8.7*RATE):int(8.9*RATE)] = 0
    bounds = recheck.piece_bounds(pcm, RATE)
    assert bounds[0][0] == 0 and bounds[-1][1] == len(pcm) and len(bounds) == 4
    assert all(left[1] == right[0] for left, right in zip(bounds, bounds[1:]))
    assert all(5 < (b-a)/RATE <= 13 for a, b in bounds)
    assert 8.7 <= bounds[0][1]/RATE <= 8.9


def test_a_window_already_as_short_as_a_piece_is_not_decoded_again():
    assert recheck.piece_bounds(np.zeros(9*RATE, dtype='<i2'), RATE) == []


def test_only_a_normal_silent_answer_is_listened_to_again():
    assert recheck.silence_only(decoded(''))
    assert recheck.silence_only(decoded('<sil>'))
    assert not recheck.silence_only(decoded('好'))
    assert not recheck.silence_only(decoded('', decode_stop='degenerate', transcription_status='rejected_degenerate'))
    assert not recheck.silence_only(dict(text='', transcription_status='skipped_silence'))


def test_words_return_on_the_window_clock_and_doubtful_pieces_stay_out():
    bounds = [(i*10*RATE, (i+1)*10*RATE) for i in range(5)]
    row = recheck.merge(dict(decoded(''), segment_id=7), bounds,
                        [decoded('前面'), decoded('电影', .5), decoded('小心', timestamp_reliability='estimated'),
                         None, decoded('后面', .7)], RATE)
    assert row['segment_id'] == 7 and row['text'] == '前面后面'
    assert [(w['text'], w['start']) for w in row['timestamp']] == [('前', .5), ('面', .7), ('后', 40.5), ('面', 40.7)]
    assert row['confidence'] == .8 and row['timestamp_reliability'] == 'measured'
    assert [p.get('reason') for p in row['silence_recheck']['pieces']] == [
        None, 'low_confidence', 'untrusted_timing', 'decode_failed', None]
    assert recheck.counts([row, decoded('')]) == (1, 1)


def test_english_pieces_keep_a_space_between_them():
    row = recheck.merge(decoded(''), [(0, RATE), (RATE, 2*RATE)], [decoded('pills here'), decoded('grab them')], RATE)
    assert row['text'] == 'pills here grab them'


def test_silence_everywhere_stays_silence():
    row = recheck.merge(decoded(''), [(0, RATE), (RATE, 2*RATE)], [decoded(''), decoded('')], RATE)
    assert row['text'] == '' and row['silence_recheck']['recovered'] is False
    assert row['timestamp'][0]['text'] == '<sil>'


@pytest.mark.parametrize('enabled, batch_fails', [(True, False), (True, True), (False, False)])
def test_worker_listens_again_in_pieces_only_when_the_job_asks(tmp_path, monkeypatch, enabled, batch_fails):
    import firered_aed_worker as worker
    from scipy.io import wavfile
    from twobyteasr import model_integrity, read_only_weights
    from twobyteasr.recognition import native_tokenizer_paths
    torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False, is_bf16_supported=lambda: False,
                                                 OutOfMemoryError=MemoryError),
                            backends=SimpleNamespace(), inference_mode=nullcontext)
    monkeypatch.setitem(sys.modules, 'torch', torch)
    monkeypatch.setitem(sys.modules, 'kaldiio', SimpleNamespace(load_mat=lambda path: None))
    monkeypatch.setattr(native_tokenizer_paths, 'prepare_sentencepiece_unicode_paths', lambda: None)
    monkeypatch.setattr(model_integrity, 'verify_model_files', lambda *a, **k: None)
    monkeypatch.setattr(worker, '_install_forced_align_dtype_probe', lambda torch: None)
    monkeypatch.setattr(read_only_weights, 'load', lambda torch, make, *a, **k: (make(), 'fixture'))
    calls = []

    class Model:
        """Gives up on a long noisy window, hears the same audio in short pieces."""
        @classmethod
        def from_pretrained(cls, *a):
            return cls()

        def __init__(self):
            self.model = SimpleNamespace(
                encoder=SimpleNamespace(forward=lambda *a: None),
                decoder=SimpleNamespace(batch_beam_search=lambda *a: None),
                get_token_timestamp_torchaudio=lambda *a: None,
                parameters=lambda: iter([SimpleNamespace(dtype='fp32', device='cpu')]))
            self.feat_extractor = lambda samples, ids: (
                ids, [wavfile.read(item) if isinstance(item, str) else item for item in samples])

        def _get_and_fix_timestamp(self, hyp, ids, duration):
            return [(hyp['token'], hyp['timestamp'][0][0], hyp['timestamp'][1][0])]

        def transcribe(self, ids, samples):
            if batch_fails and len(ids) > 1:  # FireRed swallows a CUDA failure like this
                return []
            return self.transcribe_features(self.feat_extractor(samples, ids))

        def transcribe_features(self, prepared):
            rows = []
            for name, (rate, pcm) in zip(*prepared):
                seconds = len(pcm)/rate
                calls.append(seconds)
                heard = seconds < 15 and int(pcm[len(pcm)//2]) == 9000
                token = '好' if heard else '<sil>'
                stamp = self._get_and_fix_timestamp(dict(token=token, timestamp_geometry='validated',
                                                         timestamp=([1.], [1.5])), [1], seconds)
                rows.append(dict(uttid=name, text='好' if heard else '', timestamp=stamp, confidence=.9, decode_stop='eos'))
            return rows

    monkeypatch.setitem(sys.modules, 'fireredasr2s.fireredasr2',
                        SimpleNamespace(FireRedAsr2=Model, FireRedAsr2Config=SimpleNamespace))
    pcm = np.full(38*RATE, 9000, dtype='<i2')
    pcm[20*RATE:] = 3000
    path = tmp_path/'window.wav'
    wavfile.write(path, RATE, pcm)
    manifest, output = tmp_path/'in.json', tmp_path/'out.json'
    manifest.write_text(json.dumps(dict(silence_recheck=enabled, jobs=[
        dict(segment_id=1, offset=36., duration=38., path=str(path))])), 'utf8')
    monkeypatch.setattr(sys, 'argv', ['firered_aed_worker.py', '--manifest', str(manifest), '--output', str(output),
                                      '--model-dir', str(tmp_path), '--device', 'cpu'])
    worker.main()
    row = json.loads(output.read_text('utf8'))['results'][0]
    if not enabled:
        assert calls == [38.] and row['text'] == '' and 'silence_recheck' not in row
        return
    assert len(calls) == 5 and row['text'] == '好好' and row['silence_recheck']['recovered']
    assert row['timestamp_reliability'] == 'measured' and row['timestamp'][0]['start'] == 1.
    assert 9 < row['timestamp'][1]['start'] < 13
    from twobyteasr.recognition.asr_schema import flatten_segment_tokens, normalize_firered_worker_result
    tokens = flatten_segment_tokens(normalize_firered_worker_result(
        dict(results=[row]), [dict(offset=36., duration=38.)]))
    assert [t['text'] for t in tokens] == ['好', '好'] and tokens[0]['start'] == 37.


WORKER = '''
import argparse, json
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument('--manifest'); p.add_argument('--output'); p.add_argument('--model-dir'); p.add_argument('--beam-size')
a = p.parse_args()
manifest = json.loads(Path(a.manifest).read_text(encoding='utf8'))
rows = [dict(segment_id=job['segment_id'], text='', confidence=.9, decode_stop='eos', transcription_status='success',
             alignment_status='aligned', timestamp=[dict(text='<sil>', start=.4, end=.9)],
             **(dict(silence_recheck=dict(recovered=False, pieces=[])) if manifest.get('silence_recheck') else {}))
        for job in manifest['jobs']]
Path(a.output).write_text(json.dumps(dict(results=rows)), encoding='utf8')
'''


@pytest.fixture
def silent_worker(tmp_path, monkeypatch):
    from twobyteasr.recognition import asr, cache
    (tmp_path/'firered_aed_worker.py').write_text(WORKER, encoding='utf8')
    monkeypatch.setattr(asr, 'SCRIPT_DIR', str(tmp_path))
    monkeypatch.setattr(asr, '_main_worker_python', lambda: sys.executable)
    monkeypatch.setattr(asr, '_raise_if_queue_cancelled', lambda: None)
    events = []
    monkeypatch.setattr(cache, 'record_run_event', lambda event, **values: events.append(dict(values, event=event)))
    return asr, events


def test_nothing_heard_is_reported_in_plain_words(silent_worker, tmp_path):
    asr, events = silent_worker
    audio = np.full(70*RATE, .2, dtype=np.float32)
    with pytest.raises(asr.NoRecognizedTextError) as caught:
        asr._transcribe_firered_worker(audio, 70., str(tmp_path/'model'), recheck_silence=True)
    assert '没有认出任何说话内容' in str(caught.value) and '1 分 10 秒' in str(caught.value)
    assert 'parsed tokens' not in str(caught.value)
    done = next(e for e in events if e['event'] == 'firered_review_completed')
    assert (done['silence_rechecked_windows'], done['silence_recovered_windows']) == (2, 0)


def test_evidence_pass_does_not_spend_time_on_a_second_listen(silent_worker, tmp_path):
    asr, events = silent_worker
    with pytest.raises(asr.NoRecognizedTextError):
        asr._transcribe_firered_worker(np.full(70*RATE, .2, dtype=np.float32), 70., str(tmp_path/'model'))
    assert next(e for e in events if e['event'] == 'firered_review_completed')['silence_rechecked_windows'] == 0


def test_main_transcript_asks_for_the_second_listen(monkeypatch, tmp_path):
    from twobyteasr import runtime_paths
    from twobyteasr.recognition import asr
    seen = {}
    monkeypatch.setattr(runtime_paths, 'resolve_model_dir', lambda name: tmp_path)
    monkeypatch.setattr(asr, 'FIRERED_SOURCE_DIR', str(tmp_path))
    monkeypatch.setattr(asr, '_transcribe_firered_worker', lambda audio, seconds, model, **kw: seen.update(kw) or dict(
        schema_version=1, result_type='ASRResult', segments=[dict(start=0., end=1., text='好')]))
    monkeypatch.setattr(asr, 'flatten_segment_tokens', lambda value, **kw: value['segments'], raising=False)
    rows = asr.transcribe_primary_reference('firered', 'unused.wav', [dict(start=0, end=1)],
                                            np.zeros(RATE, dtype=np.float32), 1.)
    assert [row['text'] for row in rows] == ['好'] and seen['recheck_silence'] is True


@pytest.mark.parametrize('error', [
    'FireRed worker returned no parsed tokens',  # reports written before this fix
    'FireRed 听完了 15 分 31 秒的音频，没有认出任何说话内容。'])
def test_the_report_explains_itself(error):
    from tests.test_run_diagnosis import ids
    found = ids(dict(status='failed', result=dict(error=error)), ai_ready=True)
    assert found[0] == 'empty_result' and 'unknown_failure' not in found
