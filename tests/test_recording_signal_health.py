"""Ablations on the real worker inputs. All media and profiles are process private."""
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio import highlight_acoustics, highlight_visual, studio_highlight_analyzer
from twobyteasr.studio.highlight_links import event_trace, source_ranges


def pair(path, speakers=True):
    rows = [(0,"猎人在寻找狐狸。"),(2200,"狐狸在寻找猎人。"),(4510,"他俩都跟丢了。"),
            (37000,"粉丝在拍摄演员。"),(39200,"演员在拍摄粉丝。"),(41700,"镜头全对反了。")]
    return make(path,rows,speakers)


def make(path, rows, speakers=True):
    p = SubtitleProject(media=StudioMedia(path=str(path), duration_ms=rows[-1][0]+3500),
                        speakers=[StudioSpeaker(k,k) for k in "ABC"] if speakers else [],
                        cues=[StudioCue(str(n),ms,ms+1860,text,"ABC"[n%3] if speakers else "S00")
                              for n,(ms,text) in enumerate(rows)])
    p.validate()
    return p


def run(p, **kwargs):
    out = studio_highlight_analyzer.analyze_highlights(p,mode="local",runtime_settings={},**kwargs)
    assert out["llm_status"]=="local_only"
    return out


def clip_order(result):
    return [c.key_moment_ms for c in result["candidates"] if c.clip_range]


def test_visual_decoder_recovers_a_sustained_change_but_not_a_flash(tmp_path):
    import av

    def video(filename, interval):
        p=tmp_path/filename
        with av.open(str(p),"w",format="matroska") as out:
            s=out.add_stream("ffv1",rate=8)
            s.width,s.height,s.pix_fmt=80,48,"bgr0"
            s.codec_context.thread_count=1
            for at in range(0,46000,125):
                pixels=np.full((48,80,3),170 if interval[0]<=at<interval[1] else 55,dtype=np.uint8)
                pixels[39:47] = 255 if at%250 else 0
                frame=av.VideoFrame.from_ndarray(pixels,format="rgb24")
                for pkt in s.encode(frame):
                    out.mux(pkt)
            for pkt in s.encode():
                out.mux(pkt)
        return pair(p)

    stable=run(video("static.mkv",(0,0)))
    change=run(video("change.mkv",(39375,42000)))
    flash=run(video("flash.mkv",(39875,40000)))
    assert clip_order(stable)==clip_order(flash)==[2200,39200]
    assert clip_order(change)==[39200,2200]
    assert change["signals"]["modalities"]["video"]["used"]==1
    assert not stable["signals"]["modalities"]["video"]["used"]
    assert not flash["signals"]["modalities"]["video"]["used"]
    assert change["signals"]["modalities"]["audio"]["state"]=="failed"
    assert event_trace(change["candidates"][0])["weights"]["video"]>0


def test_labeled_events_neutral_emotion_and_music_are_not_laughter(tmp_path,monkeypatch):
    p=pair(tmp_path/"no-media",speakers=False)
    def signal(emotion,event,pattern=""):
        monkeypatch.setattr(highlight_acoustics,"review",lambda *a:(
            {4:dict(event=event,emotion=emotion,pattern=pattern,audible=True)},
            dict(selected=1,checked=1,audible=1,classified=1,model="已分析 1 窗")))
        return run(p)
    for cause in ("掌声","哭声","笑声"):
        out=signal("中性",cause)
        assert clip_order(out)==[39200,2200]
        health=out["signals"]["modalities"]
        assert health["speaker"]["state"]=="unavailable"
        assert health["emotion"]["state"]=="no_support"
        assert health["laughter" if cause=="笑声" else "sound_event"]["used"]==1
        assert health["audio"]["used"]==1
    assert clip_order(signal("中性","语音"))==[2200,39200]
    assert clip_order(signal("惊讶","语音"))==[39200,2200]
    music=signal("中性","背景音乐","疑似连笑节奏")
    assert clip_order(music)==[2200,39200]
    assert not music["signals"]["modalities"]["laughter"]["used"]


def test_abort_during_visual_and_same_path_replacement(tmp_path,monkeypatch):
    path=tmp_path/"source.wav"
    path.write_bytes(b"local fixture")
    p=pair(path)
    def bad(*args):raise OSError()
    monkeypatch.setattr(highlight_visual,"review",bad)
    res=run(p)
    assert clip_order(res)==[2200,39200]
    assert res["signals"]["modalities"]["video"]["state"]=="unavailable"
    def replacement(*args):
        path.write_bytes(b"changed local fixture")
        return {},dict(selected=0,checked=0,changes=0,note="test")
    monkeypatch.setattr(highlight_visual,"review",replacement)
    with pytest.raises(ValueError,match="更换"):
        run(p)
    progress=[]
    with pytest.raises(RuntimeError,match="取消"):
        run(p,cancel_check=lambda:bool(progress and progress[-1]>=43),
            progress=lambda text,pct:progress.append(pct))
    assert 100 not in progress


def test_detached_or_invalid_vector_model_stays_local_and_does_not_invent_signal(tmp_path,monkeypatch):
    from twobyteasr import runtime_paths
    (tmp_path/"model.safetensors.index.json").write_text("{}",encoding="utf8")
    monkeypatch.setattr(runtime_paths,"resolve_model_dir",lambda *a,**k:tmp_path)
    monkeypatch.setattr(studio_highlight_analyzer,"provider_for_stage",lambda *a,**k:pytest.fail("network"))
    result=run(pair(tmp_path/"absent"))
    assert "降级" in result["signal_summary"]
    assert result["signals"]["modalities"]["semantic"]["state"]=="unavailable"
    assert not result["signals"]["modalities"]["semantic"]["used"]
    assert len(clip_order(result))==2


def test_semantic_postings_resolve_synonym_after_many_distractors(tmp_path,monkeypatch):
    rows=[(300,"只要找到失踪的医生就可以下班。")]
    rows += [(12000+i*13000,f"我保证这批货物有{i+3}箱。") for i in range(23)]
    rows += [(637200,"还记得之前要找的人吗？"),(639600,"结果大夫自己跑回来了。"),
             (641700,"可以回家吃饭了！")]
    p=make(tmp_path/"none",rows)
    neutral=run(p)
    assert not any(len(source_ranges(c))==2 for c in neutral["candidates"]), [c.clip_reason for c in neutral["candidates"]]
    # Inject only a small word-space, never a ranking, cut, or matched cue.
    import twobyteasr.studio.highlight_vectors as vectors
    from twobyteasr import runtime_paths
    (tmp_path/"model.safetensors.index.json").write_text("{}",encoding="utf8")
    monkeypatch.setattr(runtime_paths,"resolve_model_dir",lambda *a,**k:tmp_path)
    data={"医生":np.array([1.,0.]),"大夫":np.array([.96,.28]),"货物":np.array([0.,1.])}
    monkeypatch.setattr(vectors,"_embeddings",lambda *a:data)
    result=run(p)
    row,=[c for c in result["candidates"] if len(source_ranges(c))==2]
    assert source_ranges(row)==((300,2160),(637200,643560))
    assert row.key_moment_ms==639600 and event_trace(row)["weights"]["semantic"]>0
    # Two equally good distant subjects must not authorize a choice.
    feats=[SimpleNamespace(actors=("医生","院长"),promise=True,turn=False,reply=False,explicit_return=False),
           SimpleNamespace(actors=("大夫",),promise=False,turn=True,reply=False,explicit_return=True)]
    data["院长"]=data["医生"]
    assert not vectors._alias_index(feats,data,lambda *a:None)


def test_pronunciation_independent_predicate_reversal_and_unrelated_conjunction(tmp_path):
    for a,b,expected in (("雕塑在等画家。","画家在等雕塑。",True),
                         ("花盆推倒守卫。","守卫推倒花盆。",True),
                         ("手套和帽子。","帽子和手套。",False)):
        p=make(tmp_path/"none",[(500,a),(2700,b),(4900,"大家都在等下一轮。")])
        assert bool(clip_order(run(p)))==expected


def test_shared_modal_words_are_not_a_subject(tmp_path):
    p=make(tmp_path/"none",[(2100,"只要找到失踪的医生就可以下班。"),
                 (90400,"走过这座桥。"),(320500,"还记得之前要找的人吗？"),
                 (322700,"结果画家住在海边。"),(324900,"可以过去看画了！")])
    assert all(len(source_ranges(c))!=2 for c in run(p)["candidates"])


def test_six_hour_continuous_caption_stream_keeps_only_the_distant_commitment_and_reaction(tmp_path):
    # There is never a two-second break in the source. A long pause is not a
    # prerequisite for returning to an earlier bet. No actual full-length play.
    n=30000
    def start(i):
        return min(i,500)*1880+min(max(0,i-500),29000)*680+max(0,i-29500)*1880
    assert start(n)==6*3600000
    p=SubtitleProject(media=StudioMedia(path=str(tmp_path/"none"),duration_ms=start(n)),
        speakers=[StudioSpeaker(k,k) for k in "ABC"],
        cues=[StudioCue(str(i),start(i),start(i+1)-65,"往前走。","ABC"[i%3]) for i in range(n)])
    p.cues[12].text="打赌谁碰了花瓶谁就要收拾花园。"
    p.cues[n-30].text="还记得那只花瓶吗？"
    p.cues[n-29].text="结果花瓶被我碰翻了！"
    p.cues[n-28].text="那就把草坪也修一下吧！"
    p.validate()
    progress=[]
    result=run(p,progress=lambda msg,pct:progress.append(pct))
    choices=[c for c in result["candidates"] if c.clip_range and c.key_moment_ms==start(n-29)]
    assert len(choices)==1
    c=choices[0]
    assert source_ranges(c)==((start(12),start(13)-65),(start(n-30),start(n-27)-65))
    assert progress[-1]==100 and progress==sorted(progress)
    assert result["signals"]["local_review"]["selected"]<=12
    assert len(c.evidence)==4


@pytest.mark.parametrize("broken", [[(0,float("nan"))],[(100,1),(99,1)],[(0,-.5)],[(180000,1)],[(0,)]])
def test_invalid_direct_waveform_cannot_distort_ranking(tmp_path, broken):
    result=run(pair(tmp_path/"absent"),audio_peaks=broken)
    assert clip_order(result)==[2200,39200]
    assert not result["signals"]["audio_bins"]
    assert result["signals"]["modalities"]["waveform"]["state"]=="unavailable"
    assert "异常" in result["signals"]["audio_note"]
