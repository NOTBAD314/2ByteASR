"""Privacy-safe reproductions of live decision shapes and audio policy boundaries."""
from types import SimpleNamespace
import wave

import numpy as np

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.rough_cut_decisions import parse
from twobyteasr.studio.rough_cut_timeline import _reactions
from twobyteasr.studio.studio_speech_cut import analyze_pause_regions, analyze_speech_pauses


def test_explicit_keep_does_not_need_a_retry_but_removal_does():
    batch = [dict(candidate_id=str(i),cue_id=str(i)) for i in range(4)]
    votes = [dict(candidate_id=str(i),decision=d,importance=.2,reason="测试")
             for i,d in enumerate(("keep","remove","review","keep"))]
    votes[-1]["context_required"] = "false"
    results, errors, warnings = parse(dict(decisions=votes),batch,"tight")
    assert results == {"0":("keep","测试",True),"2":("review","测试",False)}
    assert errors == {"1":"parse_error","3":"parse_error"} and warnings


def test_immediate_echo_is_protected_but_a_retake_or_delayed_repeat_is_not():
    rows = [dict(candidate_id=str(i),cue_id=str(i),start_ms=i*2000,end_ms=i*2000+1500,
                 speaker="S",text=text) for i,text in enumerate((
                 "这次真是好家伙了","真是好家伙了","重来这一句","重来这一句","来来来来","等一会再讲","等一会再讲"))]
    rows[-1]["start_ms"] += 900
    assert _reactions(rows) == {"0","1","4"}


def test_subtitle_gap_does_not_require_audio_codec_or_vad(tmp_path,monkeypatch):
    p = SubtitleProject(StudioMedia("missing.mp4",duration_ms=8000),
                        cues=[StudioCue("a",1000,2400,"看下一页")])
    p.validate()
    p.audio_tracks.clear()
    from twobyteasr.studio import studio_speech_cut
    monkeypatch.setattr(studio_speech_cut, "_render_audio",lambda *args:1/0)
    info = analyze_speech_pauses(p,tmp_path,mode="gaps")
    assert info["stats"]["voice_ms"] is None
    assert not info["audio_path"] and not info["removed_ms"]
    assert info["candidates"] and all(r["review"] for r in info["candidates"])


def test_music_transition_requires_opt_in_and_no_spike_or_voice(tmp_path):
    pcm = (np.sin(np.arange(160000)*2*np.pi*440/16000)*3000).astype("<i2")
    path=tmp_path/"mix.wav"
    def store():
        with wave.open(str(path),"wb") as w:
            w.setparams((1,2,16000,0,"NONE",""))
            w.writeframes(pcm.tobytes())
    store()
    cues=[SimpleNamespace(start_ms=0,end_ms=1000,text="看下一张",speaker_id="host")]
    def analyze(mode,voices=((0,1000),(9000,10000))):
        return analyze_pause_regions(cues,voices,[(0,10000)],10000,1000,200,path,policy=mode)[0]
    assert analyze("smart")[0]["review"]
    assert analyze("compress")[0]["transition"]
    assert not analyze("compress",[(0,10000)])
    pcm[60000:62000]*=9
    store()
    assert analyze("compress")[0]["review"]
    cues.append(SimpleNamespace(start_ms=500,end_ms=5000,text="旁白",speaker_id="GAME_BACKGROUND"))
    result = analyze("host",[(0,10000)])
    assert len(result)==1 and result[0]["review"] and result[0]["start_ms"]>=1200



def test_sentence_connectors_are_reviewed_even_when_model_calls_them_filler():
    import json
    from twobyteasr.studio.ai_rough_cut import analyze_cues_with_ai
    p = SubtitleProject(StudioMedia("clip.mp4",duration_ms=8000),
        cues=[StudioCue("c1",0,500,"如果"),StudioCue("c2",800,3500,"现在就有这个功能的话")])
    p.validate()
    def provider(messages):
        rows=json.loads(messages[-1]["content"])["candidates"]
        return {"decisions":[dict(candidate_id=x["candidate_id"],decision="remove" if x["cue_id"]=="c1" else "keep",
                                   reason="句首口癖",importance=.2,context_required=False) for x in rows]}
    result=analyze_cues_with_ai(p,provider=provider)
    assert not result.suggestions and "c1" in result.intervals["review_cues"]
