"""Offline recovery and bounded local audio checks on the edited clock."""
import json
import wave
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.ai_rough_cut import (
    analyze_cues_with_ai, get_rough_cut_marks, merge_analysis_result, plan_project_rough_cut, set_cue_cut_mark,
)
from twobyteasr.studio.rough_cut_timeline import (
    INTERVALS, analyze_background, capture, merge_background_result,
)
from twobyteasr.studio.studio_speech_cut import analyze_pause_regions


def project(n=10):
    p = SubtitleProject(StudioMedia("test.mp4", duration_ms=3080*n), cues=[
        StudioCue(f"c{i}", 3080*i, 3080*(i+1)-(800 if i<518 else 0), "同学大家好") for i in range(n)])
    p.validate()
    return p


def reply(r, choice="keep", why="重录废稿"):
    return dict(candidate_id=r["candidate_id"], decision=choice, reason=why, importance=.3, context_required=False)


def test_partial_recovery_1868_rows_and_explicit_retry():
    p = project(1350)
    attempts = Counter()

    def provider(messages):
        batch = json.loads(messages[-1]["content"])["candidates"]
        answers = []
        for r in batch:
            cid = r["cue_id"]
            attempts[cid] += 1
            if cid == "c0":
                continue
            if cid == "c1" and attempts[cid] == 1:
                answers.append(reply(r, "remove"))
            if cid == "c2":
                answers.append(dict(reply(r), importance=False))
                continue
            answers.append(reply(r, "remove" if cid == "c5" else "keep"))
        return {"decisions": answers + [{"candidate_id":"1"}]}

    result = analyze_cues_with_ai(p, provider=provider)
    info = result.intervals
    assert info["count"] == 1868 and info["failed"] == 2
    assert result.suggestions == {"c5":"重录废稿"}
    assert Counter(r["status"] for r in info["records"]) == {
        "keep":1865, "missing":1, "parse_error":1, "remove":1}
    assert len(attempts) == 1350 and {k for k,v in attempts.items() if v == 2} == {"c0","c1","c2"}
    assert max(attempts.values()) == 2
    merge_analysis_result(p,result)
    set_cue_cut_mark(p,"c5", marked=False)
    retried = []

    def repair(messages):
        batch = json.loads(messages[-1]["content"])["candidates"]
        retried.extend(r["cue_id"] for r in batch)
        return {"decisions":[reply(r) for r in batch]}

    again = analyze_cues_with_ai(p, provider=repair, retry_intervals=info)
    assert retried == ["c0","c2"] and again.ok and again.intervals["failed"] == 0
    merge_analysis_result(p,again)
    assert get_rough_cut_marks(p)["c5"]["keep"]
    p.cues[0].text += "已改"
    stale = analyze_cues_with_ai(p, provider=repair, retry_intervals=info)
    assert not stale.ok and retried == ["c0","c2"]


def test_truncated_and_service_stop_are_different():
    p = project(8)
    calls = []

    def provider(messages):
        batch = json.loads(messages[-1]["content"])["candidates"]
        calls.append([r["cue_id"] for r in batch])
        if len(calls)==1:
            return '{"decisions":['+json.dumps(reply(batch[0],"remove"))+',{"candidate_id":'
        raise OSError("network")

    result = analyze_cues_with_ai(p, provider=provider, window_size=2)
    assert result.ok and result.suggestions == {"c0":"重录废稿"}
    assert Counter(r["status"] for r in result.intervals["records"] if r["cue_id"]) == {
        "parse_error":1, "request_failed":4, "unsent":2, "remove":1}
    assert len(calls)==3


def test_all_failed_has_retryable_receipt_and_no_suggestions():
    def fail(messages):
        raise TimeoutError()
    result = analyze_cues_with_ai(project(), provider=fail)
    assert not result.ok and result.intervals["failed"] == 10 and not result.suggestions
    assert all(r["status"] == "request_failed" for r in result.intervals["records"] if r["cue_id"])


@pytest.mark.parametrize("mode", ["light","tight","highlights"])
def test_protect_reaction_and_preserve_retakes(mode):
    p = project()
    for cue, text in zip(p.cues, ["啊？","卧槽","真的假的","等一下","哈哈哈","弹幕说啥","开门","我来","重来重来","等加载"]):
        cue.text = text
    p.cues[6].speaker_id, p.cues[7].speaker_id = "S1","S2"
    p.cues[7].start_ms -= 850

    def provider(messages):
        return {"decisions":[reply(r,"remove","冷场过渡" if r["cue_id"]=="c9" else "重录废稿")
                             for r in json.loads(messages[-1]["content"])["candidates"]]}
    result = analyze_cues_with_ai(p, provider=provider, tightness=mode)
    assert set(result.suggestions) == ({"c8"} if mode=="light" else {"c8","c9"})
    assert len([r for r in result.intervals["records"] if r["reaction"]]) == 8
    assert result.intervals["protection_counts"]["疑似 Reaction"] == 8


def test_unsubtitled_voice_and_overlap_are_not_automatic_removals():
    p = project(4)
    p.cues[1].start_ms = 1600
    p.cues[1].speaker_id = p.cues[3].speaker_id = "GAME_BACKGROUND"
    s = capture(p)
    analysis = dict(mode="smart",duration_ms=s.duration,voices=[(5700,6100)],candidates=[])
    local = analyze_background(s, {"c1","c3"}, analysis)
    assert set(local.suggestions) == {"c3"}
    assert any(r["audio_type"]=="疑似背景人声" and r["decision"]=="review" for r in local.intervals["records"])
    merge_background_result(p, local)
    assert set(get_rough_cut_marks(p))=={"c3"}
    assert not any(a<6100 and b>5700 for a,b in plan_project_rough_cut(p).cut_ranges)
    set_cue_cut_mark(p,"c3",marked=False)
    merge_background_result(p, local)
    assert get_rough_cut_marks(p)["c3"]["keep"]


def test_local_pass_preserves_model_marks_and_retry_receipt():
    p = project(4)
    def provider(messages):
        rows=json.loads(messages[-1]["content"])["candidates"]
        return {"decisions":[reply(r,"remove" if r["cue_id"]=="c0" else "keep") for r in rows if r["cue_id"]!="c1"]}
    merge_analysis_result(p, analyze_cues_with_ai(p, provider=provider))
    merge_background_result(p, analyze_background(capture(p), {"c1","c3"}))
    assert set(get_rough_cut_marks(p)) == {"c0","c3"}
    assert p.studio_state[INTERVALS]["failed"] == 1


@pytest.mark.parametrize("extra", [
    {"status": "review", "decision": "review"},
    {"paragraph": "review-group"},
    {"reaction": True},
])
def test_speaker_action_cannot_approve_review_items(extra):
    p = project(5)
    baseline = analyze_background(capture(p), {"c0"})
    merge_background_result(p, baseline)
    row = next(r for r in p.studio_state[INTERVALS]["records"] if r["cue_id"] == "c3")
    row.update(extra)
    saved = dict(row)
    again = analyze_background(capture(p), {"c3"})
    assert "c3" in again.suggestions
    merge_background_result(p, again)
    assert "c3" not in get_rough_cut_marks(p)
    assert saved in p.studio_state[INTERVALS]["records"]


def test_pcm_music_impulses_mixed_voice_and_tails(tmp_path):
    path = tmp_path/"mix.wav"
    samples = np.zeros(16000*21, dtype="<i2")
    samples[:16000*6] = (15000*np.sin(np.arange(16000*6)*2*np.pi*440/16000)).astype("<i2")
    samples[-16000:-15200] = 20000
    with wave.open(str(path),"wb") as f:
        f.setparams((1,2,16000,0,"NONE","not compressed"))
        f.writeframes(samples.tobytes())
    cues = [SimpleNamespace(start_ms=6000,end_ms=7500,text="继续")]
    args=(cues,[(6000,7500),(9000,11000),(14500,16000)],[(0,8000),(8000,21000)],21000,1000,200,path)
    smart, stats, diagnostic, _ = analyze_pause_regions(*args)
    assert [r["audio_type"] for r in smart]==["疑似背景音乐","近静音","近静音","疑似游戏音效"]
    assert stats["voice_ms"]==5000 and stats["longest_gap_ms"]==13500 and stats["protected_pauses"]==2
    assert smart[0]["review"] and smart[-1]["review"]
    assert "无字幕 2 处" in diagnostic
    live, *_ = analyze_pause_regions(*args, live=True)
    assert len(live)==6 and all(r["review"] for r in live if r["has_voice"])
    mic, *_ = analyze_pause_regions(*args, track="mic")
    assert len(mic)==4 and all(r["review"] for r in mic)
    whole, *_ = analyze_pause_regions([],[],[(0,21000)],21000,1000,200,path)
    assert len(whole)==1 and whole[0]["review"]


def test_three_profiles_separate_retakes_waits_and_highlight_only_omissions():
    p = project(4)
    for cue, text in zip(p.cues, ("重来重来", "等加载", "今天吃了饭", "卧槽")):
        cue.text = text
    def provider(messages):
        reasons = {"c0":"重录废稿", "c1":"冷场过渡", "c2":"非高光", "c3":"口癖水话"}
        return {"decisions":[reply(r, "remove", reasons[r["cue_id"]])
                             for r in json.loads(messages[-1]["content"])["candidates"]]}
    for mode, n in (("light",1), ("tight",2), ("highlights",3)):
        result = analyze_cues_with_ai(p, provider=provider, tightness=mode)
        info = result.intervals
        assert info["count"] == 8 and len(result.suggestions) == n
        assert info["protection_counts"]["疑似 Reaction"] == 1
        assert info["review_ms"] == 2280*(3-n)
        assert info["suggested_ms"] == 2280*n
