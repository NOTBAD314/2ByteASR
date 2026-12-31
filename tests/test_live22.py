import hashlib
import json
import wave
from types import SimpleNamespace
import pytest

def test_primary_coverage_and_corruption(tmp_path,monkeypatch):
    import numpy as np
    from twobyteasr.recognition import asr,local_live
    calls=[]
    audio=np.zeros(16000*65,dtype='float32')
    def tokens(pcm,force):
        calls.append(len(pcm))
        return [dict(start=0.,end=1.,text='测试')]
    monkeypatch.setattr(asr,'transcribe_paraformer_timeline',tokens)
    batches=[]
    graph=SimpleNamespace(audio=audio,root=tmp_path,cache_context={'identity':{'audio':'test'}},speech_regions=[],
        legacy=SimpleNamespace(AUDIO_SAMPLE_RATE=16000,record_run_event=lambda *a,**kw:None),
        context=SimpleNamespace(primary_ready_callback=batches.append,force_refresh_api_cache=False),_check=lambda:None)
    local_live.transcribe(graph)
    assert sum(calls)==len(audio) and len(batches)==3
    assert batches[1]['rows'][0]['start']==calls[0]/16000
    calls.clear()
    local_live.transcribe(graph)
    assert not calls
    next((tmp_path/'local-primary').glob('0001-*.json')).write_text('broken')
    local_live.transcribe(graph)
    assert calls==[int(26.1*16000)]


def test_actual_26(tmp_path):
    from tests.live22_real import recognize,source
    from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia
    audio=source()
    media=tmp_path/'speech26.wav'
    with wave.open(str(media),'wb') as out:
        out.setparams((1,2,16000,0,'NONE',''))
        out.writeframes((audio*32768).astype('<i2').tobytes())
    project=SubtitleProject(StudioMedia(str(media),duration_ms=1560000))
    snap=dict(live_edit=True,project_id=project.project_id,project=project.to_dict(),duration_ms=1560000,
              fingerprint=hashlib.sha256(audio.tobytes()).hexdigest())
    def event(ev):
        if ev.kind!='long_pipeline_progress':
            print(ev.kind,ev.payload.get('request_index'),ev.payload.get('shard_id'),ev.payload.get('reason'),ev.payload.get('cues'),flush=True)
    cues=recognize(tmp_path,snap,event)
    assert cues[-1].end>1500 and cues[0].start<30


def test_one_frame_overlap_does_not_lose_a_window():
    from twobyteasr.recognition.local_live import bounded_rows
    a=bounded_rows([[170200,173200,'甲','S00',1]],(145000,173000))
    b=bounded_rows([[173160,174560,'乙','S00',2]],(173000,201000))
    assert a[0][1]<=b[0][0] and [a[0][2],b[0][2]]==['甲','乙']
    with pytest.raises(ValueError):
        bounded_rows(a,(180000,190000))

