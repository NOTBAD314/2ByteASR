"""刪掉時間軸上的空白：後面的畫面、聲音、配樂與字幕一起往前；有鎖定或別的內容擋著就整個不做。順便檢查新軌道順序與貼邊切開。"""
import json

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, sync_linked_av_contract
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, lane_gap, playhead_edit_command, reassign_clips_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_media_asset, add_video_clip, create_video_track

GAP = (2000, 5000)


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def project(tmp_path):
    """主畫面 0–2 秒、5–8 秒（帶聲音）；第二軌 6–7 秒；配樂 5.5–9 秒；字幕 0.5–1、5.2–6、7–7.5 秒。"""
    for name in ("main.mp4", "clip.mp4", "song.wav"):
        (tmp_path / name).write_bytes(b"x")
    p = SubtitleProject(StudioMedia(str(tmp_path / "main.mp4"), duration_ms=60_000, width=1920, height=1080), speakers=[StudioSpeaker("S1", "甲"), StudioSpeaker("S2", "乙")],
                        cues=[StudioCue("before", 500, 1000, "前", speaker_id="S1"), StudioCue("after", 5200, 6000, "後", speaker_id="S1"),
                              StudioCue("guest", 7000, 7500, "來賓", speaker_id="S2")])
    p.validate()
    p.media_pool[0].audio_metadata["has_audio"] = True
    p.render_settings["_cue_domain"] = "timeline"
    main = p.video_tracks[0]
    main.locked = sequence_of(p).video_track_locked = False
    main.clips = []
    for at, length, source in ((0, 2000, 0), (5000, 3000, 30_000)):
        clip = add_video_clip(p, main.id, p.media_pool[0].asset_id, timeline_in_ms=at)
        clip = clip if hasattr(clip, "source_in_ms") else next(c for c in main.clips if c.timeline_in_ms == at)
        clip.source_in_ms, clip.source_out_ms, clip.timeline_out_ms = source, source + length, at + length
    sound = add_media_asset(p, tmp_path / "clip.mp4", duration_ms=1000, video_metadata={"has_video": True}, audio_metadata={"has_audio": True})
    second = create_video_track(p)
    add_video_clip(p, second.id, sound.asset_id, timeline_in_ms=6000)
    song = add_media_asset(p, tmp_path / "song.wav", duration_ms=3500, video_metadata={"has_video": False}, audio_metadata={"has_audio": True})
    create_video_track(p)
    for lane in p.audio_tracks:
        lane.clips = [item for item in lane.clips if item.asset_id != song.asset_id]
    free = next(lane for lane in p.audio_tracks if not any(group.audio_track_id == lane.id for group in p.av_track_groups))
    add_audio_clip(p, free.id, song.asset_id, timeline_in_ms=5500)
    sync_linked_av_contract(p)
    p.song_lane = free.id
    return p


def places(p):
    """每條軌道、每句字幕現在在哪裡。"""
    lanes = {track.id: [(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms) for c in track.clips] for track in (*p.video_tracks, *p.audio_tracks)}
    return {**{key: rows for key, rows in lanes.items() if rows}, "字幕": [(c.text, c.start_ms, c.end_ms) for c in p.cues]}


def everything(p):
    payload = json.loads(json.dumps(p.to_dict(), ensure_ascii=False))
    payload.pop("updated_at", None)
    return payload


def closed(value):
    return value if value <= GAP[0] else value - (GAP[1] - GAP[0])


def moved(before):
    after = {key: [(closed(a), closed(b), *rest) for a, b, *rest in rows] for key, rows in before.items() if key != "字幕"}
    return {**after, "字幕": [(text, closed(a), closed(b)) for text, a, b in before["字幕"]]}


@pytest.mark.parametrize("from_sound", [False, True], ids=["picture lane", "sound lane"])
def test_everything_after_the_gap_moves_by_the_same_amount(project, from_sound):
    lane = project.video_tracks[0].id if not from_sound else next(g.audio_track_id for g in project.av_track_groups if g.video_track_id == project.video_tracks[0].id)
    before, whole = places(project), everything(project)
    assert len(before) == 6, "主畫面、第二軌、各自的聲音、配樂、字幕"
    command = clip_edit_command(project, lane, "gap", start=GAP[0], end=GAP[1])
    assert places(project) == before, "準備好但還沒做，不能先動"
    command.redo()
    assert places(project) == moved(before)
    command.undo()
    assert everything(project) == whole


def refuse(project, message, **options):
    before = everything(project)
    with pytest.raises(ValueError, match=message):
        clip_edit_command(project, options.pop("lane", project.video_tracks[0].id), "gap", **{"start": GAP[0], "end": GAP[1], **options})
    assert everything(project) == before


def test_a_locked_lane_with_later_content_stops_the_whole_edit(project):
    for tracks in (project.video_tracks, project.audio_tracks):
        for track in tracks:
            if not any(clip.timeline_out_ms > GAP[0] for clip in track.clips):
                continue
            track.locked = True
            refuse(project, "锁定")
            track.locked = False
    sound = next(g.audio_track_id for g in project.av_track_groups if g.video_track_id == project.video_tracks[0].id)
    next(track for track in project.audio_tracks if track.id == sound).locked = True
    refuse(project, "锁定", lane=sound)


def test_a_locked_lane_with_only_earlier_content_does_not_matter(project):
    song = next(track for track in project.audio_tracks if track.id == project.song_lane)
    song.clips[0].timeline_in_ms, song.clips[0].timeline_out_ms, song.clips[0].source_out_ms = 0, 1500, 1500
    song.locked = True
    before = places(project)
    clip_edit_command(project, project.video_tracks[0].id, "gap", start=GAP[0], end=GAP[1]).redo()
    assert places(project) == moved(before)


@pytest.mark.parametrize("key", ["locked_speakers", "caption_ripple_disabled_speakers"])
def test_captions_that_must_stay_stop_the_edit(project, key):
    project.studio_state[key] = ["S2"]
    refuse(project, "字幕")
    project.cues = [cue for cue in project.cues if cue.speaker_id != "S2"] + [StudioCue("early", 100, 400, "早", speaker_id="S2")]
    project.cues.sort(key=lambda cue: cue.start_ms)
    clip_edit_command(project, project.video_tracks[0].id, "gap", start=GAP[0], end=GAP[1]).redo()
    assert [(cue.text, cue.start_ms) for cue in project.cues] == [("早", 100), ("前", 500), ("後", 2200)]


def test_a_gap_that_changed_or_is_not_empty_elsewhere_is_refused(project):
    refuse(project, "已改变", start=1900)
    refuse(project, "已改变", end=4900)
    refuse(project, "已改变", start=8000, end=9000)
    song = next(track for track in project.audio_tracks if track.id == project.song_lane)
    song.clips[0].timeline_in_ms, song.clips[0].source_out_ms, song.clips[0].timeline_out_ms = 4999, 1000, 5999
    refuse(project, "有素材")


def test_where_the_gaps_of_a_lane_are(project):
    lane = project.video_tracks[0]
    lane.clips.reverse()
    assert [lane_gap(project, lane.id, at) for at in (0, 1999, 2000, 4999, 5000, 7999, 8000)] == [None, None, GAP, GAP, None, None, None]
    assert lane_gap(project, project.song_lane, 0) == (0, 5500) and lane_gap(project, project.song_lane, 9000) is None


@pytest.mark.parametrize("marks, after", [((1000, 6000), (1000, 3000)), ((2500, 6000), (2000, 3000)), ((1000, 3000), (1000, 2000)), ((2500, 4500), (None, None)),
                                          ((2000, 5000), (None, None)), ((None, 9000), (None, 6000)), ((6000, None), (3000, None))])
def test_in_and_out_marks_follow_and_never_collapse(project, marks, after):
    sequence = sequence_of(project)
    sequence.in_point_ms, sequence.out_point_ms = marks
    command = ripple_ranges_command(project, [GAP])
    command.redo()
    now = sequence_of(project)
    assert (now.in_point_ms, now.out_point_ms) == after
    command.undo()
    now = sequence_of(project)
    assert (now.in_point_ms, now.out_point_ms) == marks


@pytest.mark.parametrize("wanted, place", [(0, 1), (1, 1), (2, 2), (3, 3), (99, 3)])
def test_a_new_lane_goes_where_it_was_dropped_but_never_under_the_main_picture(project, wanted, place):
    main, second = project.video_tracks[0].id, project.video_tracks[1].id
    order = [track.id for track in project.video_tracks]
    whole = everything(project)
    clip = project.video_tracks[1].clips[0].id
    keep = project.video_tracks[0].clips[0].id
    command = reassign_clips_command(project, main, "", [keep], start=9000, new_track_index=wanted)
    command.redo()
    made = next(track for track in project.video_tracks if any(c.id == keep for c in track.clips))
    ids = [track.id for track in project.video_tracks]
    assert made.id not in order and ids[0] == main and [(c.timeline_in_ms, c.timeline_out_ms) for c in made.clips] == [(9000, 11_000)]
    without = [key for key in ids if key != made.id]
    assert without == [key for key in order if key in ids] and ids.index(made.id) == min(place, len(ids) - 1)
    assert [track.z_index for track in project.video_tracks] == list(range(len(ids)))
    assert any(c.id == clip for track in project.video_tracks if track.id == second for c in track.clips)
    command.undo()
    assert everything(project) == whole


def test_the_playhead_cuts_every_open_lane_and_leaves_locked_ones_whole(project):
    before = places(project)
    second = project.video_tracks[1]
    second.locked = True
    playhead_edit_command(project, "split", 6500).redo()
    assert [(c.timeline_in_ms, c.timeline_out_ms) for c in project.video_tracks[0].clips] == [(0, 2000), (5000, 6500), (6500, 8000)]
    assert places(project)[second.id] == before[second.id]
    project.video_tracks[0].locked = True
    with pytest.raises(ValueError):
        playhead_edit_command(project, "split", 6400)


@pytest.mark.parametrize("at", [5000, 8000, 4999, 9000])
def test_a_cut_on_or_outside_the_edge_is_refused(project, at):
    main = project.video_tracks[0]
    before = everything(project)
    with pytest.raises(ValueError):
        clip_edit_command(project, main.id, "split", clip_id=main.clips[1].id, time_ms=at)
    assert everything(project) == before


@pytest.mark.parametrize("at, pictures", [(5001, None), (5004, None), (7996, None), (7999, None), (5006, 1), (6500, 150), (7994, 299)])
def test_a_slow_clip_is_never_cut_into_a_piece_without_pictures(project, at, pictures):
    """十倍慢放時，離邊緣幾毫秒的切點對不到新的來源畫面，要拒絕；其餘照常切開。"""
    main = project.video_tracks[0]
    clip = main.clips[1]
    clip.source_out_ms, clip.playback_rate = clip.source_in_ms + 300, 0.1
    sync_linked_av_contract(project)
    if pictures is None:
        before = everything(project)
        with pytest.raises(ValueError, match="边界"):
            clip_edit_command(project, main.id, "split", clip_id=clip.id, time_ms=at)
        assert everything(project) == before
        return
    clip_edit_command(project, main.id, "split", clip_id=clip.id, time_ms=at).redo()
    assert places(project)[main.id][1:] == [(5000, at, 30_000, 30_000 + pictures), (at, 8000, 30_000 + pictures, 30_300)]
