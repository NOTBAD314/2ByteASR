"""波紋刪除之後，留下的每一刻，畫面、聲音與字幕都還是原本那一刻。

用固定種子產生各種時間軸（空隙、變速、貼著片段邊緣的切點），不管用哪個入口刪掉
[a, b)，新時間 t 的內容必須等於舊時間 t（刪除點之前）或 t + (b - a)（之後）。
"""
import random

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, sync_linked_av_contract
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_media_asset, add_video_clip, create_video_track


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def timeline(rng, folder):
    """主畫面切成幾段（有的變速、有的留空隙），上面一條疊加片段，下面一條配樂，字幕散在各處。"""
    for name in ("main.mp4", "over.mp4", "song.wav"):
        (folder / name).write_bytes(b"x")
    p = SubtitleProject(media=StudioMedia(str(folder / "main.mp4"), duration_ms=60000, width=1920, height=1080))
    p.validate()
    p.media_pool[0].audio_metadata["has_audio"] = True
    p.video_tracks[0].locked = False
    sequence_of(p).video_track_locked = False
    p.render_settings["_cue_domain"] = "timeline"
    main = p.media_pool[0].asset_id
    over = add_media_asset(p, folder / "over.mp4", duration_ms=30000, video_metadata={"has_video": True},
                           audio_metadata={"has_audio": True}).asset_id
    song = add_media_asset(p, folder / "song.wav", duration_ms=30000, video_metadata={"has_video": False},
                           audio_metadata={"has_audio": True}).asset_id
    first, second = create_video_track(p), create_video_track(p)
    for track, asset, position in ((first, main, 0), (second, over, 700)):
        for _ in range(rng.randint(1, 4)):
            clip = add_video_clip(p, track.id, asset, timeline_in_ms=position)
            rate, length = rng.choice([1, 1, 1, 2, 0.5]), rng.randint(300, 2500)
            clip.playback_rate = float(rate)
            clip.source_in_ms = rng.randint(0, 9000)
            clip.source_out_ms = clip.source_in_ms + round(length * rate)
            clip.timeline_out_ms = position + length
            position = clip.timeline_out_ms + rng.choice([0, 0, 0, 450])
    p.video_tracks[0].clips.clear()
    grouped = {group.audio_track_id for group in p.av_track_groups}
    for lane in p.audio_tracks:
        lane.clips = [clip for clip in lane.clips if clip.asset_id != song]
    lane = next(lane for lane in p.audio_tracks if lane.id not in grouped)
    clip = add_audio_clip(p, lane.id, song, timeline_in_ms=rng.randint(0, 900))
    clip.timeline_out_ms = clip.timeline_in_ms + 3000
    clip.source_out_ms = clip.source_in_ms + 3000
    sync_linked_av_contract(p)
    p.cues = [StudioCue(f"cue-{n}", at, at + rng.randint(200, 900), f"字幕{n}")
              for n, at in enumerate(range(100, 6000, 1000))]
    p.validate()
    return p


def seen(p, ms):
    """這一刻每條軌道播放的素材與素材時間。"""
    found = {}
    for track in (*p.video_tracks, *p.audio_tracks):
        for clip in track.clips:
            if clip.timeline_in_ms <= ms < clip.timeline_out_ms:
                rate = (clip.source_out_ms - clip.source_in_ms) / (clip.timeline_out_ms - clip.timeline_in_ms)
                assert track.id not in found, "同一條軌道同時有兩個片段"
                found[track.id] = clip.asset_id, clip.source_in_ms + (ms - clip.timeline_in_ms) * rate
    return found


def spoken(p, ms):
    return sorted(cue.text for cue in p.cues if cue.start_ms <= ms < cue.end_ms)


def length(p):
    return max(clip.timeline_out_ms for track in (*p.video_tracks, *p.audio_tracks) for clip in track.clips)


def song_lane(p):
    grouped = {group.audio_track_id for group in p.av_track_groups}
    lane = next(lane for lane in p.audio_tracks if lane.id not in grouped)
    return lane.id, [(clip.id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms) for clip in lane.clips]


def assert_same_moments(before, after, a, b, without=None):
    for ms in range(0, max(1, length(after)), 13):
        old = ms if ms < a else ms + b - a
        expected, actual = before[old][0], seen(after, ms)
        actual.pop(without, None)
        assert expected.keys() == actual.keys(), (ms, old)
        for lane in expected:
            assert expected[lane][0] == actual[lane][0], (ms, old, lane)
            # 變速片段切開時，素材時間只能取到整毫秒。
            assert abs(expected[lane][1] - actual[lane][1]) <= 2, (ms, old, lane)
        assert before[old][1] == spoken(after, ms), (ms, old)


def record(p):
    return [(seen(p, ms), spoken(p, ms)) for ms in range(length(p) + 6000)]


def points(rng, p):
    """一半的切點貼著片段邊緣（0–45 毫秒），其餘隨機。"""
    edges = [edge for track in p.video_tracks for clip in track.clips for edge in (clip.timeline_in_ms, clip.timeline_out_ms)]
    near = lambda: max(0, rng.choice(edges) + rng.randint(-45, 45))
    a, b = sorted(near() if rng.random() < 0.5 else rng.randint(0, length(p)) for _ in range(2))
    return a, max(b, a + 1)


@pytest.mark.parametrize("seed", range(40))
def test_removing_a_range(tmp_path, seed):
    rng = random.Random(seed)
    p = timeline(rng, tmp_path)
    a, b = points(rng, p)
    before = record(p)
    command = ripple_ranges_command(p, [(a, b)], include_independent_audio=True)
    command.redo()
    assert_same_moments(before, p, a, b)
    command.undo()
    assert record(p) == before


@pytest.mark.parametrize("action", ["ripple_start", "ripple_end"])
@pytest.mark.parametrize("seed", range(20))
def test_q_and_w_remove_from_the_playhead_to_the_edge_of_the_clip(tmp_path, seed, action):
    """Q 刪到片段開頭、W 刪到片段結尾：每條畫面與字幕一起閉合，獨立的配樂留在原位。"""
    rng = random.Random(1000 + seed)
    p = timeline(rng, tmp_path)
    track = rng.choice([track for track in p.video_tracks if track.clips])
    clip = rng.choice(track.clips)
    start, end = clip.timeline_in_ms, clip.timeline_out_ms
    playhead = rng.choice([start + rng.randint(1, 45), end - rng.randint(1, 45), rng.randint(start + 1, end - 1)])
    a, b = (start, playhead) if action == "ripple_start" else (playhead, end)
    before, music = record(p), song_lane(p)
    command = playhead_edit_command(p, action, playhead, target_track_id=track.id)
    command.redo()
    assert song_lane(p) == music
    lane = music[0]
    assert_same_moments([({key: value for key, value in moment.items() if key != lane}, text) for moment, text in before],
                        p, a, b, without=lane)
    command.undo()
    assert record(p) == before


@pytest.mark.parametrize("seed", range(20))
def test_a_razor_cut_changes_no_moment(tmp_path, seed):
    rng = random.Random(2000 + seed)
    p = timeline(rng, tmp_path)
    before = record(p)
    try:
        playhead_edit_command(p, "split", points(rng, p)[0]).redo()
    except ValueError:
        return
    assert_same_moments(before, p, 0, 0)
