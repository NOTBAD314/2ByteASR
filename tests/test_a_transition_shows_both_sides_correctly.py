"""轉場期間，前一段要自然播下去、後一段要提早進來，兩邊都不跳格、不讀到素材外面。

轉場只借用切點兩側沒用到的素材，不移動剪輯。預期值用「沒有轉場時這一段在那一刻會播到哪裡」直接推算，
預覽與匯出用的是同一份資料。
"""
import copy
import math

import pytest

from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack, load_project, save_project
from twobyteasr.timeline.clip_time_mapper import project_to_source
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_media_pool import active_video_clips, sync_linked_av_contract
from twobyteasr.timeline.studio_transitions import (
    longest, reconcile_transitions, set_transition, transition_effect, transition_gain, transition_records, transition_volume_expression, transition_windows,
)

LENGTH = 30000
CUT = 8000


def project(left=(4000, 8000), right=(12000, 16000), left_rate=1.0, right_rate=1.0):
    """V2 上兩段相接在 8 秒：左段播素材 left、右段播素材 right。"""
    p = SubtitleProject(media=StudioMedia(path="test.mp4", duration_ms=LENGTH, width=320, height=180))
    p.validate()
    p.video_tracks[0].enabled = False
    p.media_pool[0].offline = False
    asset = p.media_pool[0].asset_id
    before, after = round((left[1] - left[0]) / left_rate), round((right[1] - right[0]) / right_rate)
    p.video_tracks.append(VideoTrack("V2", "剪輯", z_index=1, clips=[
        VideoClip("left", asset, *left, CUT - before, CUT, playback_rate=left_rate),
        VideoClip("right", asset, *right, CUT, CUT + after, playback_rate=right_rate)]))
    sync_linked_av_contract(p)
    return p


def shown(p, at):
    """這一刻看得到哪幾段，各播到素材的哪裡、多不透明。"""
    windows = transition_windows(p, "video")
    out = {}
    for track, clip in active_video_clips(p, at):
        envelopes = windows.get((track.id, clip.id), {}).get("envelopes", [])
        out[clip.id] = (project_to_source(windows.get((track.id, clip.id), clip), at), transition_gain(envelopes, at))
    return out


def natural(p, name, at):
    clip = next(c for c in p.video_tracks[1].clips if c.id == name)
    return clip.source_in_ms + (at - clip.timeline_in_ms) * clip.playback_rate


@pytest.mark.parametrize("look", [None, "push", "flash"])
@pytest.mark.parametrize("left_rate, right_rate", [(1.0, 1.0), (2.0, 0.5), (0.5, 2.0)])
@pytest.mark.parametrize("duration", [200, 501, 1000])
def test_both_clips_keep_playing_through_the_cut(duration, left_rate, right_rate, look):
    p = project(left_rate=left_rate, right_rate=right_rate)
    kept = copy.deepcopy(p.video_tracks)
    item = set_transition(p, "video", "V2", "left", "right", duration_ms=duration, look=look)
    start, end = CUT - duration // 2, CUT - duration // 2 + duration
    assert (item["start_ms"], item["end_ms"], item["duration_ms"]) == (start, end, duration)
    assert p.video_tracks == kept, "轉場不移動剪輯"
    for at in (start, start + 1, CUT - 1, CUT, CUT + 1, end - 1):
        now = shown(p, at)
        assert set(now) == {"left", "right"}, at
        for name, (source, _opacity) in now.items():
            assert abs(source - natural(p, name, at)) <= 1, (at, name)
    assert set(shown(p, start - 1)) == {"left"} and set(shown(p, end)) == {"right"}
    assert abs(shown(p, start - 1)["left"][0] - natural(p, "left", start - 1)) <= 1
    assert abs(shown(p, end)["right"][0] - natural(p, "right", end)) <= 1


def test_the_new_picture_fades_in_over_the_old_one():
    p = project()
    set_transition(p, "video", "V2", "left", "right", duration_ms=1000)
    seen = [shown(p, at) for at in (7500, 7750, 8000, 8250, 8499)]
    assert [round(now["right"][1], 3) for now in seen] == [0, .25, .5, .75, .999]
    assert {now["left"][1] for now in seen} == {1.0}, "底下的畫面不變淡，否則中間會透出黑色"
    assert shown(p, 7499) == {"left": (7499, 1.0)} and shown(p, 8500) == {"right": (12500, 1.0)}


@pytest.mark.parametrize("left, right, allowed", [
    ((26000, 29900), (12000, 16000), 200),
    ((4000, 8000), (150, 4150), 300),
    ((26000, 29900), (30, 4030), 60),
    ((4000, 8000), (12000, 12300), 300),
    ((4000, 4250), (12000, 16000), 250),
])
def test_a_transition_is_no_longer_than_the_spare_material_or_the_clips(left, right, allowed):
    p = project(left, right)
    notices = []
    item = set_transition(p, "video", "V2", "left", "right", duration_ms=1000, notices=notices)
    assert item["duration_ms"] == allowed and longest(p, item) == allowed and "缩短" in notices[0]
    for at in range(item["start_ms"], item["end_ms"], 7):
        for name, (source, _opacity) in shown(p, at).items():
            assert abs(source - natural(p, name, at)) <= 1 and 0 <= source <= LENGTH


@pytest.mark.parametrize("left, right, rates, allowed", [
    ((26000, 29900), (12000, 16000), (2.0, 1.0), 100),
    ((26000, 29900), (12000, 16000), (0.5, 1.0), 400),
    ((4000, 8000), (300, 4300), (1.0, 2.0), 300),
    ((4000, 8000), (100, 4100), (1.0, 0.5), 400),
])
def test_spare_material_counts_at_the_speed_it_plays(left, right, rates, allowed):
    """兩倍速的片段，100 毫秒的多餘素材只夠 50 毫秒的畫面。"""
    p = project(left, right, *rates)
    item = set_transition(p, "video", "V2", "left", "right", duration_ms=1000)
    assert item["duration_ms"] == allowed
    for at in (item["start_ms"], CUT, item["end_ms"] - 1):
        for name, (source, _opacity) in shown(p, at).items():
            assert abs(source - natural(p, name, at)) <= 1


@pytest.mark.parametrize("left, right", [
    ((26000, 30000), (12000, 16000)), ((4000, 8000), (0, 4000)), ((26000, 30000), (0, 4000)),
])
@pytest.mark.parametrize("duration", [600, 1000])
def test_without_spare_material_the_edge_picture_is_held(left, right, duration):
    p = project(left, right)
    notices = []
    item = set_transition(p, "video", "V2", "left", "right", duration_ms=duration, notices=notices)
    assert item["duration_ms"] == duration and "保持首尾帧" in notices[0]
    windows = transition_windows(p, "video")
    assert windows[("V2", "left")]["source_out_ms"] == min(LENGTH, left[1] + duration // 2)
    assert bool(windows[("V2", "left")].get("hold_tail")) is (left[1] == LENGTH)
    assert not windows[("V2", "right")].get("hold_tail")
    for at in range(item["start_ms"], item["end_ms"], 13):
        now = shown(p, at)
        assert set(now) == {"left", "right"}
        assert abs(now["right"][0] - max(0, natural(p, "right", at))) <= 1
        assert natural(p, "left", at) >= LENGTH - 1 or abs(now["left"][0] - natural(p, "left", at)) <= 1
        assert now["left"][0] <= LENGTH


@pytest.mark.parametrize("edge, name, gains", [("in", "left", (0, .25, .5, 1)), ("out", "right", (1, .75, .5, 0))])
def test_a_fade_at_one_end_touches_only_that_end(edge, name, gains):
    p = project()
    clip = next(c for c in p.video_tracks[1].clips if c.id == name)
    item = set_transition(p, "video", "V2", edge=edge, duration_ms=800, **{("right" if edge == "in" else "left") + "_clip_id": name})
    start = clip.timeline_in_ms if edge == "in" else clip.timeline_out_ms - 800
    assert (item["start_ms"], item["end_ms"]) == (start, start + 800)
    envelopes = transition_windows(p, "video")[name]["envelopes"]
    assert [round(transition_gain(envelopes, start + step), 3) for step in (0, 200, 400, 800)] == list(gains)
    for at in range(clip.timeline_in_ms, clip.timeline_out_ms, 97):
        assert set(shown(p, at)) == {name} and abs(shown(p, at)[name][0] - natural(p, name, at)) <= 1


@pytest.mark.parametrize("direction, axis, sign", [("left", "dx", -1), ("right", "dx", 1), ("up", "dy", -1), ("down", "dy", 1)])
def test_a_push_starts_and_ends_exactly_on_the_transition(direction, axis, sign):
    """推移：開始時前段還在原位、後段剛好在畫面外；結束時前段剛好出去、後段到位。"""
    p = project()
    set_transition(p, "video", "V2", "left", "right", duration_ms=1000, look=dict(id="push", direction=direction))
    windows = transition_windows(p, "video")

    def where(at):
        return [round(transition_effect(windows[name]["envelopes"], at)[axis], 6) for name in ("left", "right")]
    assert where(7500) == [0, -sign] and where(8500) == [sign, 0] and where(8000) == [sign / 2, -sign / 2]
    for at in range(7500, 8501, 50):
        before, after = where(at)
        assert before - after == pytest.approx(sign), "兩個畫面始終相接，中間沒有縫"
        assert [transition_gain(windows[name]["envelopes"], at) for name in ("left", "right")] == [1, 1], "推移不變淡"
    assert 0 < abs(where(7540)[0]) < .01 and 0 < abs(where(8460)[1]) < .01


def test_changing_the_length_keeps_the_chosen_look():
    p = project()
    chosen = set_transition(p, "video", "V2", "left", "right", duration_ms=1000, look=dict(id="whip", direction="up", intensity=1.2))
    again = set_transition(p, "video", "V2", "left", "right", duration_ms=600)
    assert again == dict(chosen, duration_ms=600, start_ms=7700, end_ms=8300) and transition_records(p) == [again]
    plain = set_transition(p, "video", "V2", "left", "right", duration_ms=600, look="cross_dissolve")
    assert "look" not in plain and transition_records(p) == [plain]
    p.studio_state["clip_transitions"][0]["look"] = {"id": "made-by-a-newer-version", "extra": 3}
    kept = set_transition(p, "video", "V2", "left", "right", duration_ms=400)
    assert kept["look"] == {"id": "made-by-a-newer-version", "extra": 3}
    assert [round(shown(p, at)["right"][1], 2) for at in (7800, 8000)] == [0, .5], "不認得的樣式當作淡入淡出播放"


@pytest.mark.parametrize("media", ["video", "audio"])
def test_every_transition_stays_at_its_own_end_after_a_split(media):
    """把兩段各切一刀：開頭淡入留在最前面那段，結尾淡出留在最後面那段，中間的轉場留在原來的接縫。"""
    p = project()
    track, left, right = ("V2", "left", "right") if media == "video" else (lambda row: (row[0].id, row[1].id, row[2].id))(audio_of(p))
    set_transition(p, media, track, right_clip_id=left, edge="in", duration_ms=300)
    set_transition(p, media, track, left, right, duration_ms=400)
    set_transition(p, media, track, left_clip_id=right, edge="out", duration_ms=500)

    def spans():
        return sorted((row["edge"], row["start_ms"], row["end_ms"]) for row in transition_records(p, media))
    before = spans()
    assert before == [("in", 4000, 4300), ("out", 11500, 12000), ("seam", 7800, 8200)]
    for at in (6000, 10000):
        clip = next(c for c in p.video_tracks[1].clips if c.timeline_in_ms < at < c.timeline_out_ms)
        clip_edit_command(p, "V2", "split", clip_id=clip.id, time_ms=at).redo()
    assert spans() == before
    lanes = p.video_tracks[1] if media == "video" else audio_of(p)[0]
    clips = sorted(lanes.clips, key=lambda clip: clip.timeline_in_ms)
    assert [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in clips] == [(4000, 6000), (6000, 8000), (8000, 10000), (10000, 12000)]
    rows = {row["edge"]: row for row in transition_records(p, media)}
    assert rows["in"]["right_clip_id"] == clips[0].id and rows["out"]["left_clip_id"] == clips[3].id
    assert (rows["seam"]["left_clip_id"], rows["seam"]["right_clip_id"]) == (clips[1].id, clips[2].id)


def audio_of(p):
    track = next(t for t in p.audio_tracks if t.linked_video_track_id == "V2")
    return track, *track.clips[:2]


def loudness(p, at):
    track, *clips = audio_of(p)
    windows = transition_windows(p, "audio")
    out = []
    for clip in clips:
        window = windows.get((track.id, clip.id), dict(vars(clip), envelopes=[]))
        out.append(transition_gain(window["envelopes"], at) if window["timeline_in_ms"] <= at < window["timeline_out_ms"] else 0.0)
    return out


def test_sound_keeps_its_strength_through_a_crossfade():
    p = project()
    track, left, right = audio_of(p)
    set_transition(p, "audio", track.id, left.id, right.id, duration_ms=1000)
    for at in range(6000, 10000, 50):
        before, after = loudness(p, at)
        assert before ** 2 + after ** 2 == pytest.approx(1), at
        assert (after == 0) is (at <= 7500) and (before == 0) is (at >= 8500)
    windows = transition_windows(p, "audio")
    assert abs(project_to_source(windows[left.id], 8400) - 8400) <= 1 and abs(project_to_source(windows[right.id], 7600) - 11600) <= 1


def test_sound_without_spare_material_fades_to_silence_at_the_cut():
    """沒有多餘的聲音可以重疊：前段先收、後段再起，不重複也不讀到檔案外。"""
    p = project((26000, 30000), (0, 4000))
    track, left, right = audio_of(p)
    set_transition(p, "audio", track.id, left.id, right.id, duration_ms=1000)
    windows = transition_windows(p, "audio")
    for clip in (left, right):
        assert [windows[clip.id][key] for key in ("timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms")] == [
            clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms]
    level = [sum(loudness(p, at)) for at in (7499, 7750, 7999, 8000, 8001, 8250, 8500)]
    assert level == pytest.approx([1, math.cos(math.pi / 4), 0, 0, 0, math.sin(math.pi / 4), 1], abs=.004)


@pytest.mark.parametrize("origin", [0, 7000, 7800])
def test_the_exported_volume_curve_is_the_one_that_was_heard(origin):
    """匯出交給 ffmpeg 的算式，算出來要等於預覽聽到的音量。"""
    p = project()
    track, left, right = audio_of(p)
    set_transition(p, "audio", track.id, left.id, right.id, duration_ms=1000)
    set_transition(p, "audio", track.id, right_clip_id=left.id, edge="in", duration_ms=600)
    windows = transition_windows(p, "audio")
    names = {"sin": math.sin, "cos": math.cos, "PI": math.pi, "clip": lambda value, low, high: max(low, min(high, value))}
    for clip in (left, right):
        text = transition_volume_expression(windows[clip.id]["envelopes"], origin_ms=origin)
        for at in range(3500, 12500, 125):
            assert eval(text, {"__builtins__": {}}, dict(names, t=(at - origin) / 1000)) == pytest.approx(
                transition_gain(windows[clip.id]["envelopes"], at)), (clip.id, at)
    assert transition_volume_expression([]) == "1"


def test_a_transition_shrinks_or_goes_with_the_edit(tmp_path):
    p = project()
    first = set_transition(p, "video", "V2", "left", "right", duration_ms=1000, look="push")
    p = load_project(save_project(p, tmp_path / "saved.2byteproj"))
    assert transition_records(p, "video") == [first] and transition_records(p, "audio") == []
    right = p.video_tracks[1].clips[1]
    right.source_out_ms, right.timeline_out_ms = 12400, 8400
    assert [(row["id"], row["duration_ms"], row["start_ms"], row["look"]) for row in reconcile_transitions(p)] == [
        (first["id"], 400, 7800, first["look"])]
    right.timeline_in_ms, right.timeline_out_ms = 8001, 8401
    assert reconcile_transitions(p) == [] and transition_windows(p, "video") == {}


def test_a_transition_needs_two_touching_clips_on_an_open_track():
    p = project()
    p.video_tracks[1].clips[1].timeline_in_ms += 1
    p.video_tracks[1].clips[1].timeline_out_ms += 1
    with pytest.raises(ValueError):
        set_transition(p, "video", "V2", "left", "right")
    p = project()
    for arguments in (("video", "V2", "left"), ("video", "V2", "", "right"), ("video", "missing", "left", "right"), ("text", "V2", "left", "right")):
        with pytest.raises(ValueError):
            set_transition(p, *arguments)
    for arguments in (("left", "", "in"), ("", "right", "out"), ("left", "right", "middle")):
        with pytest.raises(ValueError):
            set_transition(p, "video", "V2", *arguments)
    p.video_tracks[1].locked = True
    with pytest.raises(ValueError):
        set_transition(p, "video", "V2", "left", "right")
    assert transition_records(p) == []


@pytest.mark.parametrize("length, allowed", [(1, None), (2, 2), (3, 3)])
def test_the_shortest_possible_transition(length, allowed):
    p = project((8000 - length, 8000))
    if allowed is None:
        with pytest.raises(ValueError):
            set_transition(p, "video", "V2", "left", "right")
    else:
        assert set_transition(p, "video", "V2", "left", "right")["duration_ms"] == allowed


def test_a_held_photo_never_runs_out():
    p = project()
    p.media_pool.append(MediaAsset("photo", "photo.png", duration_ms=5000, offline=False))
    clip = p.video_tracks[1].clips[0]
    clip.asset_id, clip.source_in_ms, clip.source_out_ms = "photo", 1000, 5000
    item = set_transition(p, "video", "V2", "left", "right", duration_ms=1000)
    assert item["duration_ms"] == 1000 and not transition_windows(p, "video")["left"].get("hold_tail")
