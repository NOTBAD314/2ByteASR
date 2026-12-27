"""刪掉或停用的聲音不可以再播出來，也不可以混進匯出（歷史問題：播放已刪除音訊）。

預覽與匯出共用同一張音訊圖，所以這裡直接問：某個時間點聽得到什麼、整段會輸出什麼。
"""
import os

import pytest

from tests.test_studio_av_placement import _asset, _audible, app, project  # noqa: F401  (fixtures)
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.playback.project_loudness import baseline_identity
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track, linked_audio_clip
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command


@pytest.fixture
def one_clip(project):  # noqa: F811
    """第二條軌道 2–7 秒有一段帶聲音的影片；另一條軌道上的配樂 song.wav 一直都該聽得到。"""
    project.studio_state["audio_master_mode"] = "mix_all"
    project.video_tracks[0].muted = True
    track = create_video_track(project)
    clip = add_video_clip(project, track.id, _asset(project, "clip.mp4"), timeline_in_ms=2000)
    assert _names(project) == {"clip.mp4", "song.wav"}
    return project, track.id, clip.id


def _names(project, ms=4000):  # noqa: F811
    return {name for _lane, name in _audible(project, ms)}


def _exported(project):  # noqa: F811
    return {os.path.basename(row["source_path"]) for row in capture_audio_graph(project)["segments"]}


def test_deleting_only_the_sound_leaves_silence_and_undo_brings_it_back(one_clip):
    project, track_id, clip_id = one_clip  # noqa: F811
    sound = linked_audio_clip(project, track_id, clip_id)
    command = delete_selection_command(project, ClipSelection(audio_ids={sound.id}, alone=True))
    command.redo()
    assert any(clip.id == clip_id for track in project.video_tracks for clip in track.clips)
    assert _names(project) == {"song.wav"} and _exported(project) == {"song.wav"}
    command.undo()
    assert _names(project) == {"clip.mp4", "song.wav"} and _exported(project) == {"clip.mp4", "song.wav"}


def test_deleting_the_clip_takes_its_sound_along(one_clip):
    project, _track_id, clip_id = one_clip  # noqa: F811
    delete_selection_command(project, ClipSelection(video_ids={clip_id})).redo()
    assert _names(project) == {"song.wav"} and _exported(project) == {"song.wav"}


def test_a_linked_lane_without_the_clip_is_silent_not_the_videos_own_sound(one_clip):
    """舊工程只刪了音訊軌上的片段，影片本身沒有記下「聲音已關」。"""
    project, track_id, _clip_id = one_clip  # noqa: F811
    lane_id = next(group.audio_track_id for group in project.av_track_groups if group.video_track_id == track_id)
    next(lane for lane in project.audio_tracks if lane.id == lane_id).clips.clear()
    assert _names(project) == {"song.wav"} and _exported(project) == {"song.wav"}


def test_a_disabled_sound_is_silent(one_clip, tmp_path):
    project, track_id, clip_id = one_clip  # noqa: F811
    linked_audio_clip(project, track_id, clip_id).enabled = False
    assert _names(project) == {"song.wav"} and _exported(project) == {"song.wav"}
    again = load_project(save_project(project, tmp_path / "silent.2byteproj"))
    assert _names(again) == {"song.wav"} and _exported(again) == {"song.wav"}


@pytest.mark.parametrize("change", ["delete", "disable", "louder", "move"])
def test_a_changed_sound_needs_a_new_loudness_measurement(one_clip, change):
    """量過的整片響度只適用於同一批聲音；聲音改了還沿用，匯出音量就會錯。"""
    project, track_id, clip_id = one_clip  # noqa: F811
    before = baseline_identity(project)
    assert baseline_identity(project) == before
    sound = linked_audio_clip(project, track_id, clip_id)
    if change == "delete":
        lane = next(lane for lane in project.audio_tracks if sound in lane.clips)
        lane.clips.remove(sound)
    elif change == "disable":
        sound.enabled = False
    elif change == "louder":
        sound.gain_db += 6
    else:
        sound.timeline_in_ms += 500
        sound.timeline_out_ms += 500
    assert baseline_identity(project) != before
