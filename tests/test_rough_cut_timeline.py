"""Edited-clock coverage and non-destructive rough-cut acceptance, no network."""
import copy
import json
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.studio.ai_rough_cut import (
    analyze_cues_with_ai, clear_rough_cut_marks, merge_analysis_result, plan_project_rough_cut,
    set_cue_cut_mark, set_gap_cut,
)
from twobyteasr.studio.rough_cut_timeline import INTERVALS, candidates, capture
from twobyteasr.studio.studio_autocut import rough_cut_apply_command
from twobyteasr.timeline.studio_edit_sequence import (
    HighlightCandidate, TimelineMarker, sequence_of, timeline_duration_ms,
)


def game():
    project = SubtitleProject(StudioMedia("demo.mp4", duration_ms=60000), cues=[
        StudioCue(f"c{i}", a*1000, b*1000, text)
        for i, (a,b,text) in enumerate([(7,11,"等加载"), (24,28,"开打了"), (34,37,"那个那个"), (49,53,"赢了")])
    ])
    project.validate()
    sequence_of(project).clip_candidates = [HighlightCandidate("h", "战斗", 28000, 34000, status="accepted")]
    return project


def reply(row, choice):
    return dict(candidate_id=row["candidate_id"], decision=choice, reason="加载等待",
                importance=.8 if choice=="keep" else .2, context_required=False)


def model(messages):
    rows = json.loads(messages[-1]["content"])["candidates"]
    return {"decisions": [reply(r, "keep" if r["cue_id"] in ("c1","c3") else "remove") for r in rows]}


def quiet():
    return dict(duration_ms=60000, mode="energy", candidates=[
        dict(start_ms=a*1000, end_ms=b*1000) for a,b in [(0,7),(11,24),(53,60)]
    ])


def test_game_keep_first_full_coverage_nonverbal_review_and_one_undo(tmp_path):
    p = game()
    rows = candidates(capture(p), quiet())
    assert rows[0]["start_ms"] == 0 and rows[-1]["end_ms"] == 60000
    assert all(left["end_ms"] == right["start_ms"] for left,right in zip(rows, rows[1:]))
    assert sum(r["gap_ms"] for r in rows) == 45000
    result = analyze_cues_with_ai(p, provider=model, tightness="highlights", pause_analysis=quiet())
    assert not p.studio_state.get(INTERVALS)
    assert result.batches_run == 1
    merge_analysis_result(p, result)
    assert [(g["start_ms"],g["decision"]) for g in result.intervals["gaps"]] == [
        (0,"remove"), (11000,"remove"), (28000,"keep"), (37000,"review"), (53000,"remove")]
    plan = plan_project_rough_cut(p)
    assert plan.cut_ranges == [(0,23850), (34000,37000), (53150,60000)]
    assert plan_project_rough_cut(load_project(save_project(p,tmp_path/"plan.2byteproj"))) == plan
    before = copy.deepcopy((p.video_tracks,p.audio_tracks))
    cmd = rough_cut_apply_command(p, plan.cut_ranges, cue_ids=plan.marked_cue_ids)
    for _ in range(2):
        cmd.redo()
        assert timeline_duration_ms(p) == 26300 and INTERVALS not in p.studio_state
        assert [(c.start_ms,c.end_ms) for c in p.cues] == [(150,4150),(22150,26150)]
        def edges(track):
            return [(c.timeline_in_ms,c.timeline_out_ms,c.source_in_ms,c.source_out_ms) for c in track.clips]
        assert edges(p.video_tracks[0]) == edges(p.audio_tracks[0])
        cmd.undo()
        assert plan_project_rough_cut(p) == plan
        assert (p.video_tracks,p.audio_tracks) == before
    clear_rough_cut_marks(p)
    assert not plan_project_rough_cut(p).cut_ranges


def test_partial_duplicate_invalid_and_cancel():
    p = game()
    def broken(messages):
        rows = json.loads(messages[-1]["content"])["candidates"]
        return {"decisions":[reply(rows[0],"remove"), reply(rows[0],"remove"),
                             dict(reply(rows[1],"remove"), importance=5),
                             dict(reply(rows[3],"remove"), candidate_id="invalid"),
                             reply(rows[4],"remove")]}
    result = analyze_cues_with_ai(p,provider=broken,tightness="highlights",pause_analysis=quiet())
    assert result.warnings and result.suggestions == {"c2":"冷场过渡"}
    assert result.intervals["gaps"][0]["decision"] == "review"
    called = []
    def cancel(messages):
        called.append(1)
        return model(messages)
    result = analyze_cues_with_ai(p,provider=cancel,window_size=2,cancel_check=lambda: bool(called))
    assert not result.ok and len(called)==1 and not result.intervals


def test_preflight_locks_and_stale_ranges():
    p = game()
    result = analyze_cues_with_ai(p,provider=model,tightness="highlights",pause_analysis=quiet())
    merge_analysis_result(p,result)
    plan = plan_project_rough_cut(p)
    for lane in [p.video_tracks[0],p.audio_tracks[0]]:
        lane.locked = True
        with pytest.raises(ValueError):
            rough_cut_apply_command(p,plan.cut_ranges)
        lane.locked = False
    p.cues[0].text = "新内容"
    assert plan_project_rough_cut(p).stale and not plan_project_rough_cut(p).cut_ranges



def test_cached_waveform_splits_music_and_silence_and_preserves_vad(tmp_path):
    from twobyteasr.recognition.vad import receipt
    p = game()
    # 16 ms peak pairs from the current audio clip. Non-zero game audio and
    # music may be valuable even if a text-only model says 'remove'.
    peaks = np.zeros((3750,2), dtype=np.float32)
    peaks[2750:3063] = (-.6, .6)
    peaks.tofile(tmp_path/"lod0.f32")
    cache = SimpleNamespace(root=tmp_path, metadata=SimpleNamespace(
        audio_stream=0, source_path=p.media_pool[0].canonical_source, incomplete=False,
        sample_timeline_origin_ms=0, levels=[SimpleNamespace(
            milliseconds_per_frame=16, file="lod0.f32", frames=len(peaks))]))
    execution = receipt("firered_vad","firered_vad",60)
    (tmp_path/"voice-regions.json").write_text(json.dumps(dict(
        execution=execution, regions=[{"start":37,"end":44}])),"utf8")
    analysis = dict(mode="smart",duration_ms=60000,work_dir=str(tmp_path),candidates=[])
    snap = capture(p,caches=[cache])
    result = analyze_cues_with_ai(snap,provider=model,tightness="highlights",pause_analysis=analysis)
    gaps = result.intervals["gaps"]
    assert [(g["start_ms"],g["decision"]) for g in gaps] == [
        (0,"remove"),(11000,"remove"),(28000,"keep"),(37000,"keep"),(44000,"review"),(53000,"remove")]
    merge_analysis_result(p,result)
    assert plan_project_rough_cut(p).total_cut_ms == 33700
    assert not set_gap_cut(p,gaps[3]["id"],True)
    assert set_gap_cut(p,gaps[4]["id"],True)
    assert plan_project_rough_cut(p).total_cut_ms == 38550
    assert set_gap_cut(p,gaps[4]["id"],False)
    assert plan_project_rough_cut(p).total_cut_ms == 33700


def test_overlapping_context_and_combined_priority():
    p = game()
    sequence_of(p).markers = [TimelineMarker("manual",4000,"保护开场")]
    seen = []
    def model_with_context(messages):
        window = json.loads(messages[-1]["content"])
        seen.append(window)
        return {"decisions":[dict(reply(r,"keep" if r["cue_id"]=="c3" else "remove"),
                                   context_required=r["cue_id"]=="c3") for r in window["candidates"]]}
    result = analyze_cues_with_ai(p,provider=model_with_context,tightness="highlights",
                                  pause_analysis=quiet(),highlights_only=True,background_ids=["c2"],
                                  window_size=2,overlap=1)
    assert len(seen)>1 and seen[0]["after"] and seen[1]["before"]
    ids = [r["candidate_id"] for w in seen for r in w["candidates"]]
    assert len(set(ids)) == len(ids)
    assert not {"c1","c2","c3"}.intersection(result.suggestions)
    merge_analysis_result(p,result)
    assert not any(a<=4000<b for a,b in plan_project_rough_cut(p).cut_ranges)


def test_multitrack_ripple_preserves_linked_audio_and_marker():
    from twobyteasr.timeline.studio_media_pool import create_video_track, add_video_clip
    p = game()
    track = create_video_track(p)
    add_video_clip(p,track.id,p.media_pool[0].asset_id,timeline_in_ms=8000,source_out_ms=32000)
    sequence_of(p).markers = [TimelineMarker("win",50500,"胜利")]
    for ms in (9999, 10000, 13500, 20000, 35000, 37000):
        sequence_of(p).markers.append(TimelineMarker(str(ms), ms, str(ms)))
    original = [(m.id, m.time_ms) for m in sequence_of(p).markers]
    before = copy.deepcopy((p.video_tracks,p.audio_tracks))
    cmd = rough_cut_apply_command(p,[(10000,20000),(35000,37000)])
    cmd.redo()
    assert timeline_duration_ms(p) == 48000
    expected = dict(zip((key for key, _ in original), (38500, 9999, 10000, 10000, 10000, 25000, 25000)))
    assert {m.id: m.time_ms for m in sequence_of(p).markers} == expected
    assert [(c.timeline_in_ms,c.timeline_out_ms) for c in p.video_tracks[1].clips] == [(8000,10000),(10000,25000),(25000,28000)]
    videos = {c.id:c for track in p.video_tracks for c in track.clips}
    for lane in p.audio_tracks:
        for c in lane.clips:
            v = videos[c.linked_video_clip_id]
            assert (c.timeline_in_ms,c.timeline_out_ms) == (v.timeline_in_ms,v.timeline_out_ms)
    cmd.undo()
    assert before == (p.video_tracks,p.audio_tracks)
    assert {m.id: m.time_ms for m in sequence_of(p).markers} == dict(original)
    cmd.redo()
    assert {m.id: m.time_ms for m in sequence_of(p).markers} == expected


def test_mapped_highlights_do_not_reappear_after_source_removed():
    from twobyteasr.studio.ai_rough_cut import compute_keep_highlights_marks
    p = game()
    cmd = rough_cut_apply_command(p,[(0,10000)])
    cmd.redo()
    assert compute_keep_highlights_marks(p,pad_ms=0)[1] == [(18000,24000)]
    removed = HighlightCandidate("gone","开头",1000,5000,source_path="demo.mp4")
    other = HighlightCandidate("foreign","其他素材",20000,26000,source_path="other.mp4")
    assert compute_keep_highlights_marks(p,[removed,other],pad_ms=0) == ({},[])


def test_manual_restore_survives_reanalysis():
    p = game()
    result = analyze_cues_with_ai(p,provider=model,tightness="highlights",pause_analysis=quiet())
    merge_analysis_result(p,result)
    set_gap_cut(p,result.intervals["gaps"][0]["id"],False)
    set_cue_cut_mark(p,"c2",marked=False)
    p.cues[-1].text = "赢了！"
    again = analyze_cues_with_ai(p,provider=model,tightness="highlights",pause_analysis=quiet())
    merge_analysis_result(p,again)
    plan = plan_project_rough_cut(p)
    assert plan.cut_ranges[0][0] == 7000 and "c2" not in plan.marked_cue_ids


def test_detached_and_standalone_audio_ripple_once_and_reopen(tmp_path):
    from twobyteasr.timeline.studio_media_pool import detach_clip_audio, create_audio_track, add_audio_clip
    p = game()
    video = p.video_tracks[0]
    detached = detach_clip_audio(p,video.id,video.clips[0].id)
    detached.gain_db = -4
    lane = create_audio_track(p)
    extra = add_audio_clip(p,lane.id,p.media_pool[0].asset_id,timeline_in_ms=12000,
                           source_in_ms=3000,source_out_ms=23000)
    extra.playback_rate = .5
    extra.timeline_out_ms = 52000
    lane.locked = True
    with pytest.raises(ValueError,match="音轨.*锁定"):
        rough_cut_apply_command(p,[(10000,20000)])
    lane.locked = False
    before = copy.deepcopy(p.audio_tracks)
    cmd = rough_cut_apply_command(p,[(10000,20000),(30000,34000)])
    def check(project):
        def positions(track):
            return [(c.timeline_in_ms,c.timeline_out_ms,c.source_in_ms,c.source_out_ms) for c in track.clips]
        assert timeline_duration_ms(project) == 46000
        assert positions(project.audio_tracks[0]) == [
            (0,10000,0,10000),(10000,20000,20000,30000),(20000,46000,34000,60000)]
        assert all(c.gain_db == -4 and not c.linked_video_clip_id for c in project.audio_tracks[0].clips)
        assert positions(project.audio_tracks[1]) == [(10000,20000,7000,12000),(20000,38000,14000,23000)]
    cmd.redo()
    check(p)
    cmd.undo()
    assert p.audio_tracks == before
    cmd.redo()
    check(load_project(save_project(p,tmp_path/"standalone.2byteproj")))


def test_pure_audio_cannot_silently_cut_only_the_captions():
    from twobyteasr.timeline.studio_media_pool import detach_clip_audio
    p = game()
    video = p.video_tracks[0]
    detach_clip_audio(p,video.id,video.clips[0].id)
    p.video_tracks = []
    p.av_track_groups = []
    before = copy.deepcopy((p.cues,p.audio_tracks))
    with pytest.raises(ValueError,match="只有音频"):
        rough_cut_apply_command(p,[(10000,20000)])
    assert (p.cues,p.audio_tracks) == before


def test_100ms_bridge_must_never_erase_the_program():
    p = SubtitleProject(StudioMedia("demo.mp4",duration_ms=7000),cues=[
        StudioCue("a",0,3300,"嗯"),StudioCue("b",3400,7000,"哦")])
    p.validate()
    result = analyze_cues_with_ai(p,provider=model,tightness="highlights")
    merge_analysis_result(p,result)
    plan = plan_project_rough_cut(p)
    assert not plan.cut_ranges and "整片" in plan.blocked
    with pytest.raises(ValueError,match="整片"):
        rough_cut_apply_command(p,[(0,2000),(2000,7000)])
    assert timeline_duration_ms(p)==7000 and len(p.cues)==2


def test_locked_cue_blocks_ripple_and_cannot_be_marked_by_ai():
    p = game()
    p.studio_state["locked_cue_ids"] = ["c2"]
    result = analyze_cues_with_ai(p,provider=model,tightness="highlights",pause_analysis=quiet())
    assert "c2" not in result.suggestions
    merge_analysis_result(p,result)
    plan = plan_project_rough_cut(p)
    assert plan.cut_ranges == [(53150,60000)]
    with pytest.raises(ValueError,match="锁定"):
        rough_cut_apply_command(p,[(0,2000)])
    cmd = rough_cut_apply_command(p,plan.cut_ranges,cue_ids=plan.marked_cue_ids)
    cmd.redo()
    cue = next(c for c in p.cues if c.id=="c2")
    assert (cue.start_ms,cue.end_ms)==(34000,37000)


def test_detached_group_with_legacy_owner_ids_still_follows_program_time():
    p = game()
    p.av_track_groups[0].linked = False
    before = copy.deepcopy(p.audio_tracks)
    cmd = rough_cut_apply_command(p,[(10000,20000)])
    cmd.redo()
    assert timeline_duration_ms(p) == 50000
    assert [(c.timeline_in_ms,c.timeline_out_ms) for c in p.audio_tracks[0].clips] == [(0,10000),(10000,50000)]
    cmd.undo()
    assert p.audio_tracks == before
