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
