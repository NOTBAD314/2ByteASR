"""Source-local host hints cannot authorize deletion or turn a negative cosine into background."""
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from twobyteasr.studio import studio_host_audio as host


def _wav(path):
    pcm = np.sin(np.arange(160000)*2*np.pi*440/16000)*3500
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,16000,0,"NONE",""))
        w.writeframes(pcm.astype("<i2").tobytes())
    return path


def _analyze(path, voices, reference, cache=None, track=""):
    cue = SimpleNamespace(id="a",speaker_id="S00",text="介绍",start_ms=0,end_ms=2000)
    return host.host_analysis([cue],voices,10000,path,reference,track,
                              cache if cache is not None else {},lambda:None,lambda *a:None)


def test_single_speaker_not_assumed_host_and_review_only_on_music(tmp_path):
    evidence,rows,_ = _analyze(_wav(tmp_path/"v.wav"),[(0,2000),(9900,10000)],{"speaker":"S00"})
    assert evidence == [(2000,10000,"混音待复核")]
    assert rows[0]["review_ms"] == [(3200,8700)]
    assert rows[0]["voice_ms"] == 100


def test_mic_unknown_and_cache_reuse(tmp_path, monkeypatch):
    cache={}
    path=_wav(tmp_path/"v.wav")
    evidence,rows,_=_analyze(path,[],{},cache,track="mic")
    assert evidence==[(2000,10000,"混音待复核")] and not rows[0]["review_ms"]
    monkeypatch.setattr(host,"_window",lambda *a:pytest.fail("重复计算"))
    assert _analyze(path,[],{},cache,track="mic")[1]==rows


def test_failed_match_never_implies_background(tmp_path, monkeypatch):
    path=_wav(tmp_path/"v.wav")
    monkeypatch.setattr(host,"_vectors",lambda *a:{(2000,7000):np.array([1.,0.]),(0,2000):np.array([0.,1.])})
    reference=dict(embedding=[0.,1.])
    evidence,rows,_=_analyze(path,[(0,10000)],reference)
    assert evidence==[(0,2000,"高相似主播发言"),(2000,10000,"混音待复核")]
    assert rows[0]["similarity"]==0 and not rows[0]["review_ms"]
    evidence,_,_=_analyze(path,[(0,10000)],dict(embedding=[1.,0.]))
    assert evidence==[(2000,10000,"无字幕疑似主播")]


def test_short_probe_and_disagreeing_reference_abstain(tmp_path, monkeypatch):
    path=_wav(tmp_path/"v.wav")
    monkeypatch.setattr(host,"_vectors",lambda *a:pytest.fail("不应为短语音猜身份"))
    _,rows,note=_analyze(path,[(2500,2700)],dict(embedding=[1.,0.]))
    assert rows[0]["similarity"] is None and "未确认" in note
    monkeypatch.setattr(host,"_vectors",lambda *a:{(0,2000):np.array([1.,0.]),(2000,4000):np.array([0.,1.])})
    with pytest.raises(ValueError,match="不一致"):
        host._match(path,{(0,2000):(0,2000)},[(0,2000),(2000,4000)],None,{},lambda:None)
