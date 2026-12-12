import numpy as np
import wave

import subtitle_core
from twobyteasr.recognition import asr, incremental_asr as inc


def test_inner_cut_uses_real_pause_before_25s():
    rate = 16000
    pcm = np.ones(30*rate, dtype=np.float32)*.15
    pcm[24*rate:int(24.5*rate)] = 0
    chunks = asr.build_qwen_asr_chunks(pcm,[dict(start=0,end=30)],rate)
    assert 24 < chunks[0]['end'] < 24.5
    assert chunks[0]['end'] == chunks[1]['start']
    assert sum(len(c['audio'][0]) for c in chunks) == len(pcm)


def test_adjacent_requests_share_no_audio_and_resume_without_redecode(tmp_path):
    src=tmp_path/'media.wav'
    rate=16000
    pcm=np.full(120*rate, 4000, dtype=np.int16)
    pcm[int(44.4*rate):int(44.75*rate)]=0
    pcm[int(89.3*rate):int(89.7*rate)]=0
    with wave.open(str(src),'wb') as w:
        w.setparams((1,2,rate,0,'NONE','not compressed'))
        w.writeframes(pcm.tobytes())
    calls=[]
    def recognize(path,spec):
        calls.append((spec.start_ms,spec.end_ms))
        return [dict(start=0,end=(spec.end_ms-spec.start_ms)/1000,text=''.join(
            chr(0x4e00+i) for i in range(480) if spec.start_ms <= 125+i*250 < spec.end_ms))]
    pip=inc.IncrementalASRPipeline(src, duration_ms=120000,backend='sensevoice',model_revision='test',
        settings={},ffmpeg_path=src,cache_root=tmp_path/'cache',recognize_chunk=recognize)
    def extract(spec,path):
        path.parent.mkdir(parents=True,exist_ok=True)
        with wave.open(str(path),'wb') as w:
            w.setparams((1,2,rate,0,'NONE','not compressed'))
            w.writeframes(pcm[spec.start_ms*16:spec.end_ms*16].tobytes())
    pip._extract_chunk=extract
    result=pip.run()
    assert ''.join(r['text'] for r in result)==''.join(chr(0x4e00+i) for i in range(480))
    assert calls[0][1]==calls[1][0] and 44400<calls[0][1]<44750
    assert calls[1][1]==calls[2][0] and 89300<calls[1][1]<89700
    pip._extract_chunk=lambda *_: (_ for _ in ()).throw(AssertionError('unnecessary decode'))
    assert pip.run()==result and len(calls)==3
