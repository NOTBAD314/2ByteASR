"""Distinguish an absent sound track from unreadable, partly read, or silent audio."""
import wave
import pytest

from twobyteasr.studio import highlight_acoustics as audio
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights


def _read(path):
    p=SubtitleProject(media=StudioMedia(path=str(path),duration_ms=7500),
                      cues=[StudioCue(str(i),2500*i,2500*i+2000,text) for i,text in enumerate(
                           ["我以为今天要领奖。","结果要给每个人颁奖。","站了足足一整天。"])])
    p.validate()
    return analyze_highlights(p,mode="local",runtime_settings={})["signals"]


def test_video_without_any_audio_track(tmp_path,monkeypatch):
    import av
    import numpy as np
    file=tmp_path/"picture-only.mkv"
    with av.open(str(file),"w",format="matroska") as out:
        s=out.add_stream("ffv1",rate=4)
        s.width,s.height,s.pix_fmt=80,48,"bgr0"
        s.codec_context.thread_count=1
        for i in range(30):
            frame=av.VideoFrame.from_ndarray(np.full((48,80,3),60+i,dtype=np.uint8),format="rgb24")
            for packet in s.encode(frame):
                out.mux(packet)
        for packet in s.encode():
            out.mux(packet)
    invoked=[]
    run=audio._run
    def trace(command,*args,**kwargs):
        invoked.append(command)
        return run(command,*args,**kwargs)
    monkeypatch.setattr(audio,"_run",trace)
    signals=_read(file)
    review=signals["local_review"]
    assert len(invoked)==1, "A missing track affects the whole source"
    assert len(review["windows"])==review["selected"]==3
    assert [r["state"] for r in review["windows"]]==["no_track"]*3
    assert "没有音轨" in signals["modalities"]["audio"]["note"]
    assert not any(signals["modalities"][k]["used"] for k in ("audio","emotion","laughter","sound_event"))


@pytest.mark.parametrize("available",[0,1,3])
def test_missing_parts_and_silence_have_different_receipts(tmp_path,monkeypatch,available):
    file=tmp_path/"silent.wav"
    with wave.open(str(file),"wb") as out:
        out.setparams((1,2,16000,0,"NONE","not compressed"))
        out.writeframes(bytes(240000))
    run=audio._run
    calls=[]
    def damage(command,*args,**kwargs):
        calls.append(command)
        if len(calls)>available:
            raise OSError("controlled unreadable window")
        return run(command,*args,**kwargs)
    monkeypatch.setattr(audio,"_run",damage)
    data=_read(file)
    signal=data["modalities"]["audio"]
    assert len(calls)==3 and signal["checked"]==available
    assert not signal["used"] and not data["local_review"]["audible"]
    if not available:
        assert signal["state"]=="failed" and "全部" in signal["note"] and "部分" not in signal["note"]
    elif available==1:
        assert signal["state"]=="partial" and "部分" in signal["note"]
    else:
        assert signal["state"]=="no_support" and "静音" in signal["note"]
    assert not any(x["state"]=="no_track" for x in data["local_review"]["windows"])
