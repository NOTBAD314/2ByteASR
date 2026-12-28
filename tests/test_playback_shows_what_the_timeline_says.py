"""播放計畫只是時間軸的索引：任何一刻該出現哪些畫面、哪些聲音、下一個切點在哪裡，都要和時間軸逐格對得上。

對照組直接看時間軸上每一段的起訖，不使用任何索引。
"""
import random

import pytest
from PySide6.QtGui import QUndoStack

from twobyteasr.playback.playback_plan import IntervalIndex, PlaybackPlan, playback_plan
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import sync_linked_av_contract
from twobyteasr.timeline.studio_transitions import set_transition

LENGTH = 60000


def timeline(seed, tracks=3, clips=6):
    """每軌幾段長短不一、互相重疊或留空的影片；有些停用、有些素材已離線。"""
    pick = random.Random(seed)
    p = SubtitleProject(media=StudioMedia(path="test.mp4", duration_ms=LENGTH, width=320, height=180))
    p.validate()
    p.video_tracks[0].clips.clear()
    p.media_pool[0].offline = False
    p.media_pool.append(MediaAsset("gone", "gone.mp4", duration_ms=LENGTH, offline=True))
    here = p.media_pool[0].asset_id
    for number in range(tracks):
        lane = p.video_tracks[0] if number == 0 else VideoTrack(f"V{number + 1}", f"V{number + 1}", z_index=number)
        if number:
            p.video_tracks.append(lane)
        lane.enabled = number == 0 or pick.random() < .8
        for index in range(clips):
            start, length, rate = pick.randrange(0, 20000, 100), pick.randrange(100, 6000, 100), pick.choice((1.0, 1.0, 2.0, 0.5))
            source = pick.randrange(0, 30000, 50)
            lane.clips.append(VideoClip(f"{lane.id}-{index}", "gone" if pick.random() < .15 else here, source, source + round(length * rate),
                                        start, start + length, playback_rate=rate, enabled=pick.random() < .85))
    pick.shuffle(p.video_tracks)
    return p


def visible(p):
    offline = {asset.asset_id for asset in p.media_pool if asset.offline}
    return [(track, [clip for clip in track.clips if clip.enabled and clip.asset_id not in offline])
            for track in sorted(p.video_tracks, key=lambda track: track.z_index) if track.enabled]


def moments(p):
    edges = {edge for track in p.video_tracks for clip in track.clips for edge in (clip.timeline_in_ms, clip.timeline_out_ms)}
    return sorted({max(0, edge + step) for edge in edges for step in (-1, 0, 1)} | {0, LENGTH - 1})


@pytest.mark.parametrize("seed", range(12))
def test_every_moment_shows_the_topmost_clip_of_each_track(seed):
    p = timeline(seed)
    plan = PlaybackPlan(p, 0)
    for at in moments(p):
        expected = []
        for track, clips in visible(p):
            here = [clip.id for clip in clips if clip.timeline_in_ms <= at < clip.timeline_out_ms]
            expected += [(track.id, name) for name in here[-1:]]  # 同一軌重疊時，後放的蓋在上面
        assert [(track.id, clip.id) for track, clip in plan.video_at(at)] == expected, at


@pytest.mark.parametrize("seed", range(12))
def test_the_next_change_of_picture_is_never_missed(seed):
    p = timeline(seed)
    plan = PlaybackPlan(p, 0)
    edges = sorted({edge for _, clips in visible(p) for clip in clips for edge in (clip.timeline_in_ms, clip.timeline_out_ms)})
    starts = sorted(clip.timeline_in_ms for _, clips in visible(p) for clip in clips)
    end = plan.duration_ms
    assert end >= max(clip.timeline_out_ms for _, clips in visible(p) for clip in clips)
    for at in moments(p):
        assert plan.next_video_boundary(at) == min([edge for edge in (*edges, end) if edge > at], default=end), at
        assert plan.next_video_start(at) == min([start for start in starts if start > at], default=None), at


@pytest.mark.parametrize("seed", range(6))
def test_a_layer_is_made_ready_before_it_appears(seed):
    p = timeline(seed)
    plan = PlaybackPlan(p, 0)
    layers = [clip for track, clips in visible(p) if track.id != plan.primary_track_id for clip in clips]
    for at in moments(p):
        ready = plan.prewarm_at(at, 1500)
        assert [row[0] for row in ready] == sorted(clip.timeline_in_ms for clip in layers if at < clip.timeline_in_ms <= at + 1500), at
        assert {row[2].id for row in ready} == {clip.id for clip in layers if at < clip.timeline_in_ms <= at + 1500}
        assert all(row[3].asset_id == row[2].asset_id and row[2] in row[1].clips for row in ready)


def sounds():
    p = timeline(1, tracks=1, clips=0)
    here = p.media_pool[0].asset_id
    p.audio_tracks = [AudioTrack("A1", "配樂", clips=[
        AudioClip("song", here, 5000, 9000, 1000, 5000), AudioClip("fast", here, 0, 4000, 6000, 8000, playback_rate=2.0)]),
        AudioTrack("A2", "旁白", clips=[AudioClip("voice", here, 20000, 23000, 3000, 6000), AudioClip("off", here, 0, 1000, 7000, 8000, enabled=False)])]
    return p


def heard(p, at):
    return {row["clip_id"]: row["source_ms"] for row in PlaybackPlan(p, 0).audio_at(at)}


def test_every_moment_plays_the_right_place_of_the_right_sounds():
    p = sounds()
    assert [heard(p, at) for at in (999, 1000, 2999, 3000, 4999, 5000, 5999, 6000, 7000, 7999, 8000)] == [
        {}, {"song": 5000}, {"song": 6999}, {"song": 7000, "voice": 20000}, {"song": 8999, "voice": 21999},
        {"voice": 22000}, {"voice": 22999}, {"fast": 0}, {"fast": 2000}, {"fast": 3998}, {}]
    p.audio_tracks[0].muted = True
    assert heard(p, 3500) == {"voice": 20500}
    p.audio_tracks[0].muted, p.audio_tracks[1].soloed = False, True
    assert heard(p, 3500) == {"voice": 20500}
    p.media_pool[0].offline = True
    assert heard(p, 3500) == {}


def test_overlapping_spans_are_all_found():
    """一段很長的蓋住很多短的：不能因為先看到已結束的短段就停下來。"""
    pick = random.Random(7)
    for _round in range(40):
        rows = [(start, start + pick.randrange(1, 60)) for start in (pick.randrange(100) for _ in range(pick.randrange(12)))]
        index = IntervalIndex(rows, lambda row: row[0], lambda row: row[1])
        for at in range(-1, 170):
            assert list(index.at(at)) == [row for row in rows if row[0] <= at < row[1]], (rows, at)


def test_the_plan_follows_the_edit():
    p = sounds()
    plan = playback_plan(p)
    assert playback_plan(p) is plan, "沒有剪輯時不重算"
    from twobyteasr.projects.studio_runtime_state import state_for
    p.audio_tracks[1].clips[0].timeline_in_ms, p.audio_tracks[1].clips[0].timeline_out_ms = 13000, 16000
    runtime = state_for(p)
    runtime.playback_revision = getattr(runtime, "playback_revision", 0) + 1
    assert [row["clip_id"] for row in playback_plan(p).audio_at(13500)] == ["voice"]
    assert [row["clip_id"] for row in playback_plan(p).audio_at(3500)] == ["song"]


# ---- 切一刀只更新切到的那一段 -------------------------------------------------

def recording(spans, *, rate=1.0):
    """一條影片軌，聲音跟著影片；spans 是每段在時間軸上的起訖，各播不同的素材位置。"""
    p = SubtitleProject(media=StudioMedia(path="test.mp4", duration_ms=LENGTH, width=320, height=180))
    p.validate()
    p.media_pool[0].offline = False
    p.media_pool[0].audio_metadata = {"has_audio": True}
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    here = p.media_pool[0].asset_id
    p.video_tracks[0].clips = [VideoClip(f"c{index}", here, 30000 - index * 5000, 30000 - index * 5000 + round((end - start) * rate), start, end, playback_rate=rate)
                               for index, (start, end) in enumerate(spans)]
    sync_linked_av_contract(p)
    return p


def everything(plan, edges):
    """一份計畫在每個切點前後看得到、聽得到的內容。"""
    out = {}
    for at in sorted({max(0, edge + step) for edge in edges for step in (-1, 0, 1)}):
        out[at] = ([(track.id, clip.id, clip.source_in_ms, clip.timeline_in_ms, clip.timeline_out_ms) for track, clip in plan.video_at(at)],
                   plan.audio_at(at), [row.get("decoder_span") for row in plan.audio_at(at, decoder_spans=True)],
                   plan.next_video_boundary(at), plan.next_video_start(at))
    return out


CLOSE = [(0, 4000), (4000, 7000), (7000, 12000)]


@pytest.mark.parametrize("spans, prepare", [
    (CLOSE, None), ([(500, 4000), (5000, 7000), (9000, 12000)], None), ([(0, 12000)], None),
    (CLOSE, "fade"), (CLOSE, "second track"), (CLOSE, "music"), (CLOSE, "muted"), (CLOSE, "double speed"),
], ids=["touching", "gaps", "one clip", "fade", "second track", "music", "muted", "double speed"])
def test_after_every_cut_the_plan_equals_a_new_one(spans, prepare):
    """切割與復原只換掉受影響的一小段索引，結果必須和整份重算完全相同。"""
    p = recording(spans, rate=2.0 if prepare == "double speed" else 1.0)
    lane, sound = p.video_tracks[0], p.audio_tracks[0]
    if prepare == "fade":
        set_transition(p, "audio", sound.id, right_clip_id=sound.clips[0].id, edge="in", duration_ms=800)
    elif prepare == "second track":
        p.video_tracks.append(VideoTrack("V9", "V9", z_index=9, clips=[VideoClip("top", lane.clips[0].asset_id, 0, 3000, 2000, 5000)]))
        sync_linked_av_contract(p)
    elif prepare == "music":
        p.audio_tracks.append(AudioTrack("M", "配樂", clips=[AudioClip("song", lane.clips[0].asset_id, 0, 8000, 1000, 9000)]))
    elif prepare == "muted":
        sound.muted = True
    stack = QUndoStack()
    checked = 0

    def check():
        nonlocal checked
        plan, fresh = playback_plan(p), PlaybackPlan(p, 0)
        edges = {edge for track in p.video_tracks for clip in track.clips for edge in (clip.timeline_in_ms, clip.timeline_out_ms)}
        assert everything(plan, edges) == everything(fresh, edges)
        assert plan.audio_graph == fresh.audio_graph
        checked += 1
    check()
    cuts = (1000, 3500, 5500, 6000, 9500, 11999, 1001, 2500)
    for at in cuts:
        clip = next((c for c in p.video_tracks[0].clips if c.timeline_in_ms < at < c.timeline_out_ms), None)
        if clip is None:
            continue
        stack.push(clip_edit_command(p, p.video_tracks[0].id, "split", clip_id=clip.id, time_ms=at))
        check()
    done = stack.count()
    assert done >= 6
    for _ in range(done):
        stack.undo()
        check()
    for _ in range(done):
        stack.redo()
        check()
    assert checked == 1 + 3 * done


def ready(p, at, horizon=1500):
    """提前準備好的：從什麼時候開始、哪一段、從素材哪裡開始。"""
    return [(start, clip.id, clip.source_in_ms, clip.timeline_in_ms) for start, _track, clip, _asset in PlaybackPlan(p, 0).prewarm_at(at, horizon)]


@pytest.mark.parametrize("rate", [1.0, 2.0])
def test_both_sides_of_a_transition_are_ready_when_it_starts(rate):
    """主軌由播放器直接播，只有轉場兩側要另外解碼：從轉場第一格開始，前段要從它當時播到的位置接上。"""
    p = recording([(0, 4000), (4000, 9000)], rate=rate)
    lane = p.video_tracks[0]
    lane.clips[1].source_in_ms, lane.clips[1].source_out_ms = 40000, 40000 + round(5000 * rate)
    item = set_transition(p, "video", lane.id, "c0", "c1", duration_ms=1000)
    assert (item["start_ms"], item["end_ms"]) == (3500, 4500)
    outgoing = (3500, "c0", 30000 + round(3500 * rate), 3500)
    incoming = (3500, "c1", 40000 - round(500 * rate), 3500)
    assert ready(p, 2000) == [outgoing, incoming] == ready(p, 3499) == ready(p, 2500)
    assert ready(p, 1999) == [] and ready(p, 3500) == [], "太早不佔資源；已經開始就不再準備"
    assert ready(p, 1999, 1501) == [outgoing, incoming]


@pytest.mark.parametrize("change", [
    lambda clip: setattr(clip.transform, "rotation", 15.0), lambda clip: setattr(clip.transform, "opacity", .5),
    lambda clip: setattr(clip.transform, "scale_x", 1.2), lambda clip: clip.effects.update(blendMode="screen"),
    lambda clip: clip.effects.update(video_keyframes={"rotation": [[0, 0, "linear"], [1000, 20, "linear"]]}),
    lambda clip: clip.effects.update(video_keyframes={"opacity": [[0, 1, "linear"], [1000, 0, "linear"]]}),
], ids=["turned", "see-through", "stretched", "blended", "turning", "fading"])
def test_a_changed_clip_on_the_main_track_is_ready_before_its_cut(change):
    p = recording([(0, 4000), (4000, 9000), (9000, 12000)])
    assert ready(p, 3000) == [], "沒改過的片段不必另外解碼"
    change(p.video_tracks[0].clips[1])
    assert ready(p, 3000) == [(4000, "c1", 25000, 4000)] == ready(p, 2500)
    assert ready(p, 2499) == ready(p, 4000) == ready(p, 7600) == []


def test_layers_and_the_main_track_are_ready_in_the_order_they_appear():
    p = recording([(0, 4000), (4000, 9000)])
    lane = p.video_tracks[0]
    lane.clips[1].transform.rotation = 10.0
    p.video_tracks.append(VideoTrack("V9", "V9", z_index=9, clips=[
        VideoClip("late", lane.clips[0].asset_id, 0, 1000, 4200, 5200), VideoClip("early", lane.clips[0].asset_id, 0, 500, 3500, 4000)]))
    assert [name for _, name, _, _ in ready(p, 3000)] == ["early", "c1", "late"]


def spans_at(p, at):
    return [row["decoder_span"][:4] if row.get("decoder_span") else None for row in PlaybackPlan(p, 0).audio_at(at, decoder_spans=True)]


def test_sound_is_decoded_in_one_go_only_while_nothing_changes():
    """切開但沒動過的錄音可以一口氣解碼；一旦中間跳了、音量或速度不同，就要分開。"""
    p = recording([(0, 12000)])
    for at in (4000, 7000):
        clip = next(c for c in p.video_tracks[0].clips if c.timeline_in_ms < at < c.timeline_out_ms)
        clip_edit_command(p, p.video_tracks[0].id, "split", clip_id=clip.id, time_ms=at).redo()
    assert spans_at(p, 5000) == [(0, 12000, 30000, 42000)] == spans_at(p, 0) == spans_at(p, 11999)
    sounds_ = sorted(p.audio_tracks[0].clips, key=lambda clip: clip.timeline_in_ms)
    sounds_[1].gain_db = -6.0
    assert [spans_at(p, at) for at in (100, 5000, 8000)] == [[(0, 4000, 30000, 34000)], [(4000, 7000, 34000, 37000)], [(7000, 12000, 37000, 42000)]]
    sounds_[1].gain_db = 0.0
    set_transition(p, "audio", p.audio_tracks[0].id, left_clip_id=sounds_[2].id, edge="out", duration_ms=500)
    assert [spans_at(p, at) for at in (5000, 8000)] == [[(0, 7000, 30000, 37000)], [None]]
