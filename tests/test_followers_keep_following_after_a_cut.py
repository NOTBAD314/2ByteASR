"""圖片或字幕「跟隨」一個會移動的片段之後，剪掉前面、中間或後面，留下來的每一刻都要跟剪之前同一個位置。"""
import pytest
from PySide6.QtWidgets import QApplication

from tests.studio_layers import studio
from tests.test_caption_parents import cue_of, pose
from tests.test_parenting import corners, same
from twobyteasr.caption_style import caption_parents
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoClip, VideoTrack, load_project, save_project,
)
from twobyteasr.timeline import parenting
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.video_keyframes import MOTION

APP = QApplication.instance() or QApplication([])
STEP = 250


def film():
    """「leader」10 秒內從左走到右；「arrow」圖層與一句 10 秒的字幕跟著它。"""
    project = SubtitleProject(StudioMedia("D:/film.mkv", duration_ms=60_000, width=1920, height=1080),
                              cues=[StudioCue("words", 0, 10_000, "跟着走", "A")], speakers=[StudioSpeaker("A", "甲")])
    project.validate()
    asset = project.media_pool[0].asset_id
    project.media_pool[0].video_metadata.update(has_video=True, width=1280, height=720)
    project.video_tracks[0].clips.clear()
    project.video_tracks[0].locked = False
    sequence_of(project).video_track_locked = False
    project.render_settings.update(_cue_domain="timeline", play_res_x=1920, play_res_y=1080)
    leader = VideoClip("leader", asset, 0, 10_000, 0, 10_000, audio_enabled=False)
    leader.effects = {MOTION: {"position_x": [[0, 0.1, "linear"], [10_000, 0.9, "linear"]]}}
    arrow = VideoClip("arrow", asset, 20_000, 30_000, 0, 10_000, audio_enabled=False)
    arrow.transform.scale_x = arrow.transform.scale_y = 0.2
    project.video_tracks += [VideoTrack("L", "领头", [leader], z_index=1), VideoTrack("F", "跟随", [arrow], z_index=2)]
    project.validate()
    parenting.bind(project, "arrow", "leader", 0)
    caption_parents.bind_command(project, ["words"], "leader", 0).redo()
    project.validate()
    return project


def pictures(project, lane):
    """這條軌每一刻的畫面四角：{時間: 四角}。"""
    return {time: corners(project, clip.id, time) for track in project.video_tracks if track.id == lane
            for clip in track.clips for time in range(clip.timeline_in_ms, clip.timeline_out_ms, STEP)}


def words(project):
    """字幕每一刻的位置。剪開後可能是兩句。"""
    return {time: (pose(project, time, cue.id)["position_x"], pose(project, time, cue.id)["position_y"])
            for cue in project.cues for time in range(cue.start_ms, cue.end_ms, STEP)}


def cut(project, what):
    if what == "middle":
        return ripple_ranges_command(project, [(4000, 6000)]), lambda time: time if time < 4000 else time + 2000 if time < 8000 else None
    if what == "front":
        return playhead_edit_command(project, "ripple_start", 3000), lambda time: time + 3000 if time < 7000 else None
    if what == "end":
        return playhead_edit_command(project, "ripple_end", 7000), lambda time: time if time < 7000 else None
    return clip_edit_command(project, "L", "split", clip_id="leader", time_ms=5000), lambda time: time


LOST = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "剪掉前面或中間之後，留下來的那一段換了新的編號，跟隨它的圖層與字幕還記著舊的：不再跟隨，或照剪掉前的位置計算"))
CUTS = pytest.mark.parametrize("what", ["split", "end", pytest.param("front", marks=LOST), pytest.param("middle", marks=LOST)])


@CUTS
def test_a_layer_stays_where_it_was_on_the_one_it_follows(what):
    project = film()
    before, leader = pictures(project, "F"), pictures(project, "L")
    assert not same(before[0], before[5000], 100)
    command, came_from = cut(project, what)
    caption_parents.keep_children(project, command, 3000).redo()
    after = pictures(project, "F")
    assert {came_from(time) for time in after} <= set(before) and len(after) > 20
    assert all(same(square, leader[came_from(time)], 1) for time, square in pictures(project, "L").items())
    assert [time for time, square in after.items() if not same(square, before[came_from(time)], 1)] == []


@CUTS
def test_a_caption_stays_where_it_was_on_the_one_it_follows(what):
    project = film()
    before = words(project)
    assert abs(before[0][0] - before[5000][0]) > 0.1
    command, came_from = cut(project, what)
    caption_parents.keep_children(project, command, 3000).redo()
    after = words(project)
    assert len(after) > 20
    assert [time for time, place in after.items() if place != pytest.approx(before[came_from(time)], abs=0.002)] == []


@pytest.mark.parametrize("what", ["split", "end", "front", "middle"])
def test_undo_brings_back_the_same_places(what, tmp_path):
    project = film()
    layer, caption = pictures(project, "F"), words(project)
    command, _ = cut(project, what)
    command = caption_parents.keep_children(project, command, 3000)
    for _ in range(2):
        command.redo()
        command.undo()
        assert all(same(square, layer[time]) for time, square in pictures(project, "F").items()) and words(project) == caption
        assert cue_of(project, "words").end_ms == 10_000
    again = load_project(save_project(project, tmp_path / "again.2byteproj"))
    assert all(same(square, layer[time]) for time, square in pictures(again, "F").items()) and words(again) == caption


@LOST
def test_q_on_the_real_page_keeps_the_arrow_on_its_leader(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch, cues=[StudioCue("cue", 0, 900, "字幕")]) as page:
        project = page.project
        asset = project.media_pool[0].asset_id
        project.video_tracks[0].locked = False
        sequence_of(project).video_track_locked = False
        leader = VideoClip("leader", asset, 0, 1000, 0, 1000, audio_enabled=False)
        leader.effects = {MOTION: {"position_x": [[0, 0.1, "linear"], [1000, 0.9, "linear"]]}}
        arrow = VideoClip("arrow", asset, 0, 1000, 0, 1000, audio_enabled=False)
        arrow.transform.scale_x = arrow.transform.scale_y = 0.2
        project.video_tracks += [VideoTrack("L", "领头", [leader], z_index=8), VideoTrack("F", "跟随", [arrow], z_index=9)]
        parenting.bind(project, "arrow", "leader", 0)
        before = {time: corners(project, "arrow", time) for time in range(0, 1000, 100)}
        page.timeline.playhead_ms = 400
        assert page._commit_playhead_edit("ripple_start") is True
        (left,) = next(track for track in project.video_tracks if track.id == "F").clips
        assert (left.timeline_in_ms, left.timeline_out_ms) == (0, 600)
        after = {time: corners(project, left.id, time) for time in range(0, 600, 100)}
        assert [time for time, square in after.items() if not same(square, before[time + 400], 1)] == []
