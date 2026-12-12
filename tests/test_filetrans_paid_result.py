import json
import numpy as np
import pytest
from .test_native_asr_backends import Response, Storage, FILETRANS
from twobyteasr.providers import cloud_asr_jobs as jobs

@pytest.mark.parametrize('malformed',[False,True])
def test_paid_file_is_durable_before_validation(tmp_path,malformed):
    words=[dict(text='你',begin_time=10,end_time=510),dict(text='好',begin_time=900,end_time=1120),
           dict(text='啊',begin_time=1400,end_time=1500)]
    payload={'transcripts':[{'sentences':[dict(begin_time=0,end_time=1000,text='你好啊',words=words)]}]} if not malformed else {'error_shape':1}
    class Client:
        def post(self,*a,**k):return Response(dict(output=dict(task_id='x')))
        def get(self,url,**k):
            if '/tasks/' in url:return Response(dict(output=dict(task_status='SUCCEEDED',results=[dict(subtask_status='SUCCEEDED',transcription_url='https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/r')])))
            return Response(json.loads(json.dumps(payload)))
    ep=dict(model=FILETRANS,protocol='dashscope_filetrans',provider='qwen31_filetrans',url='https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription',api_key='test')
    def run():return jobs.filetrans(np.zeros(32000),ep,tmp_path,Storage(),client=Client(),sleep=lambda _:None)
    if malformed:
        with pytest.raises(jobs.ASRProtocolError):run()
    else:
        rows=run()
        assert ''.join(r['text'] for r in rows)=='你好啊'
        stat=json.loads(next(tmp_path.rglob('task.json')).read_text('utf8'))
        assert stat['word_timing_repair']=={'clipped':1,'discarded':1}
    assert json.loads(next(tmp_path.rglob('result.json')).read_text('utf8'))==payload

def test_cloud_worker_forwards_filetrans_corrections_to_host_report(tmp_path,monkeypatch,capsys):
    import subtitle_core
    from twobyteasr.providers import cloud_api_worker
    from twobyteasr.recognition import asr
    ep=dict(model=FILETRANS,protocol='dashscope_filetrans',provider='qwen31_filetrans',
            url='https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription',api_key='test')
    audio=np.zeros(32000,dtype=np.float32); file=tmp_path/'audio.npy';np.save(file,audio)
    root=jobs.job_root(audio,ep,tmp_path)
    jobs.save(root/'result.json',dict(transcripts=[dict(sentences=[dict(begin_time=50,end_time=900,text='你好',
        words=[dict(begin_time=20,end_time=500,text='你'),dict(begin_time=1400,end_time=1600,text='好')])])]))
    monkeypatch.setattr(cloud_api_worker,'filetrans_storage',lambda *args:Storage())
    monkeypatch.setattr(subtitle_core,'RUNTIME_SETTINGS',{})
    monkeypatch.setattr(asr,'CLOUD_BATCH_WORKERS',1)
    result=cloud_api_worker.run(dict(job_id='D2-report',audio_array=str(file),chunks=[],workers=1,settings={},
        endpoint=ep,native_job=True,requested_language='zh',cache_root=str(tmp_path),cancel_file=str(tmp_path/'cancel')))
    assert result[0]['text']=='你好'
    events=[json.loads(s.removeprefix('[2BYTEASR_API] ')) for s in capsys.readouterr().out.splitlines()
            if s.startswith('[2BYTEASR_API] ')]
    repair,=[e['payload'] for e in events if e['kind']=='filetrans_word_timing_repair']
    assert repair['discarded']==1 and repair['clipped']==1
