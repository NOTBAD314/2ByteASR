import numpy as np
import pytest
import subtitle_core
from twobyteasr.recognition import asr
from twobyteasr.recognition.run_context import RuntimeContext,activate_runtime_context


@pytest.mark.parametrize('failure',['error','cancel'])
def test_second_run_sends_only_unfinished_chunks(tmp_path,monkeypatch,failure):
    ep=dict(provider='openrouter_word',protocol='openrouter_verbose_json',model='microsoft/mai-transcribe-2.5',
            url='https://example.invalid/v1/audio/transcriptions',api_key='not-a-key',audit_root=str(tmp_path/'audit'))
    sends=[]
    fail=[True]
    def fake(audio,context,*,endpoint,**kw):
        i=endpoint['language_request_index']
        sends.append(i)
        if i==2 and fail[0]:
            if failure=='cancel':raise asr.CancelledError('cancel')
            raise asr._MaiTransient('502')
        return dict(text=str(i),segments=[dict(start=0.,end=.5,text=str(i))],words=[])
    monkeypatch.setattr(asr,'call_qwen_asr_api',fake)
    monkeypatch.setattr(asr,'CLOUD_BATCH_WORKERS',1)
    chunks=[dict(start=i,end=i+1,audio=(np.full(16000,i/10.,dtype=np.float32),16000)) for i in range(4)]
    def run(ep):
        with activate_runtime_context(RuntimeContext(requested_language='zh')):
            return asr._transcribe_qwen_api('none.wav',chunks,_endpoint=ep,_context='')
    with pytest.raises((RuntimeError,asr.CancelledError)):run(ep)
    paid=set(sends)-{2}
    sends.clear();fail[0]=False
    assert len(run(ep))==4
    assert set(sends)==set(range(4))-paid
    sends.clear()
    assert len(run(dict(ep,style='verbatim')))==4 and set(sends)==set(range(4))


def test_a_new_key_does_not_pay_for_the_same_sound_again(tmp_path):
    """Running out of money is exactly when the key is changed. What was kept under the old address still counts."""
    from twobyteasr.recognition.paid_asr_cache import PaidChunks
    ep = dict(provider='openrouter_word', model='m', url='https://example.invalid', api_key='old')
    audio = np.zeros(1600, dtype=np.float32)
    before = PaidChunks(tmp_path, ep, 'names', 'zh')                                    # as it was kept until now
    before.save(before.path(audio, 0, 0., .1, 0, 1600), response=dict(text='old'))
    now = PaidChunks(tmp_path, ep, 'names', 'zh', same_account=False)
    assert now.read(now.path(audio, 0, 0., .1, 0, 1600)) == dict(response=dict(text='old'))
    now.save(now.path(audio, 1, 0., .1, 0, 1600), response=dict(text='new'))
    other = PaidChunks(tmp_path, dict(ep, api_key='another'), 'names', 'zh', same_account=False)
    assert other.read(other.path(audio, 1, 0., .1, 0, 1600)) == dict(response=dict(text='new'))
    assert other.read(other.path(audio, 0, 0., .1, 0, 1600)) == {}
    model = PaidChunks(tmp_path, dict(ep, model='m2'), 'names', 'zh', same_account=False)
    assert model.read(model.path(audio, 1, 0., .1, 0, 1600)) == {}
