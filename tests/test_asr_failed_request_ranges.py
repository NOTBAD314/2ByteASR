import numpy as np
import pytest
import subtitle_core
from twobyteasr.recognition import asr,cohere_backend
from types import SimpleNamespace

def test_failed_cloud_chunk_returns_scoped_gap(monkeypatch,tmp_path,capsys):
    ep=dict(provider='groq',protocol='openai_transcription',model='x',url='https://example.invalid/v1/audio/transcriptions',api_key='fake',audit_root=str(tmp_path))
    def fake(*a,endpoint=None,**k):
        if endpoint['language_request_index']==1: raise RuntimeError('HTTP 503')
        return '完成'
    monkeypatch.setattr(asr,'call_qwen_asr_api',fake)
    audio=np.zeros(1600)
    rows=asr._transcribe_qwen_api('none.wav',[dict(start=i*10,end=(i+1)*10,audio=(audio,)) for i in range(3)],_endpoint=ep,_context='')
    gap,=[r for r in rows if r.get('cloud_gap')]
    assert (gap['start'],gap['end'],gap['cloud_gap']['segment'])==(10,20,[2,3])
    assert '约 10 秒' in capsys.readouterr().out

def test_partial_cohere_returns_window(monkeypatch):
    audio=np.zeros(32000,dtype=np.float32)
    monkeypatch.setattr(asr,'build_qwen_asr_chunks',lambda *a,**k:[dict(start=0,end=1),dict(start=1,end=2)])
    def worker(task,backend,audio,jobs,on_event=None):
        return dict(results=[dict(jobs[0],status='transcribed',text='はい',chunks=[]),dict(jobs[1],status='decoder_failed')])
    monkeypatch.setattr(cohere_backend,'_run_worker',worker)
    rows=cohere_backend.transcribe('cohere_transcribe',audio,[],SimpleNamespace(requested_language='ja'))
    assert [r['text'] for r in rows if r['text']]==['はい']
    gap,=[r for r in rows if r.get('cloud_gap')]
    assert (gap['start'],gap['end'])==(1.,2.)

def test_one_elapsed_budget_spans_all_http_retries(monkeypatch):
    import requests
    clock=[20.]
    monkeypatch.setattr(asr.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(asr.time,'sleep',lambda delay:clock.__setitem__(0,clock[0]+delay))
    ep=dict(provider='groq',protocol='openai_transcription',model='whisper-large-v3-turbo',url='https://api.groq.com/openai/v1/audio/transcriptions',api_key='fake')
    attempts=[]
    class Client:
        def post(self,*args,timeout=None,**kw):
            attempts.append(timeout)
            clock[0]+=sum(timeout)
            raise requests.exceptions.ReadTimeout('slow')
    with pytest.raises(RuntimeError):
        asr.call_qwen_asr_api(np.zeros(16000), '', endpoint=ep,requests_module=Client())
    assert clock[0]-20 <= 240.1 and 1<=len(attempts)<6
