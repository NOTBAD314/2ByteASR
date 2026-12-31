"""Hearing many short stretches in one go (兔白处理, 2026-12-24)."""
import wave

import pytest

from twobyteasr.app import completion_ai_listen as ears
from twobyteasr.recognition.asr import NoRecognizedTextError


def _cut(loud=True):
    def cut(start_ms, end_ms, path):
        with wave.open(str(path), 'wb') as out:
            out.setparams((1, 2, 16000, 0, 'NONE', ''))
            out.writeframes((b'\x00\x10' if loud is True or start_ms in loud else b'\x05\x00') * ((end_ms - start_ms) * 16))
    return cut


def _listen(tmp_path, spans, transcribe, *, backend='local', cut=None, **more):
    return ears.listen(spans, cut=cut or _cut(), transcribe=transcribe, backend=backend, folder=str(tmp_path), **more)


def test_neighbouring_stretches_stay_separate_for_a_local_model(tmp_path):
    from twobyteasr.recognition.asr import build_qwen_asr_chunks, decode_audio_to_array
    seen = {}

    def transcribe(path, regions, backend):
        seen['chunks'] = build_qwen_asr_chunks(decode_audio_to_array(path), regions, 16000)
        return [dict(start=c['start'], end=c['end'], text=str(i)) for i, c in enumerate(seen['chunks'])]
    texts, failed = _listen(tmp_path, [('a', 0, 900), ('b', 1000, 2500), ('c', 2600, 3000)], transcribe)
    assert len(seen['chunks']) == 3 and texts == {'a': '0', 'b': '1', 'c': '2'} and not failed
    assert not list(tmp_path.iterdir())                                  # nothing of the film stays behind


def test_silence_is_an_answer(tmp_path):
    def nothing(path, regions, backend):
        raise NoRecognizedTextError('没有')
    assert _listen(tmp_path, [('a', 0, 900), ('b', 1000, 2000)], nothing)[0] == {'a': '', 'b': ''}
    # Local models leave out what they heard as silence.
    texts, _ = _listen(tmp_path, [('a', 0, 900), ('b', 1000, 2000)], lambda p, regions, b: [dict(regions[1], text='好')])
    assert texts == {'a': '', 'b': '好'}


def test_a_stretch_without_sound_is_never_sent(tmp_path):
    sent = []

    def transcribe(path, regions, backend):
        sent.extend(regions)
        return [dict(region, text='you') for region in regions]
    texts, _ = _listen(tmp_path, [('quiet', 0, 900), ('loud', 1000, 2000)], transcribe, cut=_cut(loud={1000}))
    assert texts == {'quiet': '', 'loud': 'you'} and len(sent) == 1
    assert _listen(tmp_path, [('quiet', 0, 900)], lambda *a: pytest.fail('nothing to hear'), cut=_cut(loud=()))[0] == {'quiet': ''}


@pytest.mark.parametrize('rows', [
    lambda regions: [],                                                                    # no answer at all
    lambda regions: [dict(text='一整段')],                                                  # one text for two stretches
    lambda regions: [dict(start=regions[0]['start'], end=regions[1]['end'], text='一整段')],  # the same, with times
    lambda regions: [dict(region, text='', cloud_gap=True) for region in regions],          # the service lost them
    lambda regions: ['文字', '文字'],
])
def test_an_answer_that_fits_no_stretch_is_not_a_hearing(tmp_path, rows):
    texts, _ = _listen(tmp_path, [('a', 0, 900), ('b', 1000, 2000)], lambda p, regions, b: rows(regions))
    assert texts == {'a': None, 'b': None}


def test_a_clip_that_cannot_be_taken_leaves_the_others(tmp_path):
    def cut(start, end, path):
        if start == 0:
            raise RuntimeError('没有声音轨')
        _cut()(start, end, path)
    texts, failed = _listen(tmp_path, [('a', 0, 900), ('b', 1000, 2000)],
                            lambda p, regions, b: [dict(region, text='好') for region in regions], cut=cut)
    assert texts == {'b': '好'} and failed == {'a': '没有声音轨'}


def test_batches_report_progress_and_stop_when_cancelled(tmp_path):
    spans, steps, runs = [(i, i * 500, i * 500 + 400) for i in range(ears.LOCAL_BATCH + 3)], [], []

    def transcribe(path, regions, backend):
        runs.append(len(regions))
        return [dict(region, text='好') for region in regions]
    texts, _ = _listen(tmp_path, spans, transcribe, progress=steps.append)
    assert runs == [ears.LOCAL_BATCH, 3] and steps == [ears.LOCAL_BATCH, ears.LOCAL_BATCH + 3] and len(texts) == len(spans)

    class Stop(Exception):
        pass

    def check():
        if runs:
            raise Stop
    runs.clear()
    with pytest.raises(Stop):
        _listen(tmp_path, spans, transcribe, check=check)
    assert runs == [ears.LOCAL_BATCH]


def test_a_cloud_model_is_not_billed_for_long_gaps(tmp_path):
    long = {}

    def transcribe(path, regions, backend):
        with wave.open(path) as tape:
            long['seconds'] = tape.getnframes() / 16000
        return [dict(region, text='好') for region in regions]
    _listen(tmp_path, [(i, i * 2000, i * 2000 + 1000) for i in range(10)], transcribe, backend='api')
    assert long['seconds'] <= 10 * (1 + ears.CLOUD_GAP) + .1
