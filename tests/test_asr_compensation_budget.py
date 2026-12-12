from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest
import requests
import subtitle_core

from twobyteasr.providers import cloud_http_post
from twobyteasr.recognition import asr, asr_request_budget as limits


def setup_call(tmp_path, monkeypatch, n):
    monkeypatch.setattr(asr, 'CLOUD_BATCH_WORKERS', 1)
    ep = dict(provider='groq',protocol='openai_transcription',model='fake',
              url='https://example.invalid/v1/audio/transcriptions',api_key='fake',audit_root=str(tmp_path/'audit'))
    chunks = [dict(start=i,end=i+1,audio=(np.full(160,i/20,dtype=np.float32),16000)) for i in range(n)]
    return lambda: asr._transcribe_qwen_api('absent.wav',chunks,_endpoint=ep,_context='')


@pytest.mark.parametrize('outage_ends', [True, False])
def test_long_task_retries_early_refusals_with_a_fresh_bounded_allowance(tmp_path, monkeypatch, outage_ends):
    run=setup_call(tmp_path,monkeypatch,20)
    clock=[0.]
    monkeypatch.setattr(limits,'time',SimpleNamespace(monotonic=lambda: clock[0]))
    sends=Counter()
    def service(audio, context, *, endpoint):
        index=endpoint['language_request_index']
        phase='sweep' if '-retry' in endpoint['audit_request'] else 'main'
        budget=endpoint['_chunk_budget']
        for _ in range(6):
            budget.timeout((1,1))  # charge each simulated POST, just as the real transport does
            sends[index,phase]+=1
            if clock[0]<90 or (not outage_ends and index<4):
                clock[0]+=3.75  # four ranges spend 6 POSTs each before connectivity returns
                continue
            clock[0]+=20
            return f'有效{index}'
        raise RuntimeError('HTTP 429')
    monkeypatch.setattr(asr,'call_qwen_asr_api',service)
    rows=run()
    failed=[r for r in rows if r.get('cloud_gap')]
    print('recovery gaps',len(failed),'elapsed',clock[0],'main/sweep',sum(v for (i,p),v in sends.items() if p=='main'),
          sum(v for (i,p),v in sends.items() if p=='sweep'))
    assert len(rows)==20 and len(failed)==(0 if outage_ends else 4)
    for i in range(4):
        assert sends[i,'main']==6 and 1<=sends[i,'sweep']<=2
    assert clock[0]>240


@pytest.mark.parametrize('reason', ['read_timeout', 'body_read_timeout', 'wall_deadline', 'gateway_timeout'])
def test_no_automatic_second_post_when_server_may_already_have_audio(tmp_path, monkeypatch, reason):
    run=setup_call(tmp_path,monkeypatch,2)
    sends=[]
    def post(*args, **kw):
        # The second window has distinct nonzero audio. Only the first one stalls.
        is_first=kw['files']['file'][1][-2:]==b'\0\0'
        sends.append(is_first)
        if is_first and sends.count(True)==1:
            if reason=='read_timeout':raise requests.ReadTimeout('no response yet')
            if reason=='body_read_timeout':raise requests.ConnectionError('Read timed out.')
            if reason=='wall_deadline':raise limits.Exhausted('in-flight clock expired')
            response=requests.Response()
            response.status_code=504
            return response
        response=requests.Response()
        response.status_code=200
        response._content=b'{"text":"ok"}'
        return response
    monkeypatch.setattr(cloud_http_post,'post',post)
    rows=run()
    assert sends.count(True)==1 and sends.count(False)==1
    assert len(rows)==2 and rows[0]['cloud_gap']['reason']=='submission_uncertain' and rows[1]['text']=='ok'


def test_no_second_recovery_allowance_after_its_own_deadline(tmp_path,monkeypatch):
    run=setup_call(tmp_path,monkeypatch,2)
    clock=[0.]
    monkeypatch.setattr(limits,'time',SimpleNamespace(monotonic=lambda: clock[0]))
    recovery=[]
    def service(audio,context,*,endpoint):
        budget=endpoint['_chunk_budget']
        budget.timeout((1,1))
        if endpoint['language_request_index']==1:
            return 'ok'
        if '-retry' in endpoint['audit_request']:
            recovery.append(budget.deadline-clock[0])
            clock[0]+=121
        raise RuntimeError('HTTP 429')
    monkeypatch.setattr(asr,'call_qwen_asr_api',service)
    rows=run()
    assert recovery==[120.] and rows[0]['cloud_gap']['reason']=='request_failed'

