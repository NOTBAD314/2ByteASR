import numpy as np
import pytest
import requests
from .test_native_asr_backends import Response, Storage, FILETRANS
from twobyteasr.providers import cloud_asr_jobs as jobs, mosi_asr as mosi

@pytest.mark.parametrize('service',['filetrans','mosi'])
def test_poll_recovers_without_paid_resubmit(tmp_path, service):
    calls=[]
    statuses=iter([429,502,None,200])
    result_url='https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/result'
    class Client:
        def post(self,*args,**kw):
            calls.append('post')
            return Response(dict(output=dict(task_id='id1',task_status='PENDING')))
        def get(self,url,**kw):
            if url==result_url:return Response(dict(transcripts=[dict(sentences=[dict(begin_time=0,end_time=900,text='好')])]))
            calls.append(url)
            code=next(statuses)
            if code is None:raise requests.exceptions.ConnectionError('reset')
            if code!=200:return Response({'error':'busy'},code)
            return Response({'status':'SUCCESS','text':'好','output':{'task_status':'SUCCEEDED','results':[{'subtask_status':'SUCCEEDED','transcription_url':result_url}]}})
    client=Client()
    if service=='filetrans':
        ep=dict(model=FILETRANS,protocol='dashscope_filetrans',provider='qwen31_filetrans',url='https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription',api_key='fake')
        assert jobs.filetrans(np.zeros(16000),ep,tmp_path,Storage(),client=client,sleep=lambda _:None)
        assert calls.pop(0)=='post'
    else:
        ep={'url':'https://api.mosi.cn/v1','api_key':'fake'}
        assert mosi.poll(ep,client=client,state_path=tmp_path/'state.json',state={'task_id':'id1'},duration=1,sleep=lambda _:None)['status']=='SUCCESS'
    assert len(calls)==4 and len(set(calls))==1
