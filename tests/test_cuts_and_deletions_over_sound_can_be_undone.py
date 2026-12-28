"""剪輯動到聲音之後，復原、重做、跳回歷史與存檔重開都要回到一模一樣的內容。

兩個實際發生過的問題：
* 切割點上另有一段重疊的獨立聲音時，切割做得到、復原卻失敗，切口就留在工程裡。
* 漣漪刪除拿走某條軌最後一段有聲音的片段、只剩靜音片段時，產生紀錄的那一步出錯：刪除已經生效，歷史裡卻沒有它。
"""
import copy
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects.studio_project import (
    AudioClip, MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoClip, VideoTrack, load_project,
    save_project)
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command

HOUR = 3_600_000


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def film(*lanes):
    """每條軌是 ``(起點, 終點, 有沒有聲音)`` 的清單；素材從頭播。"""
    project = SubtitleProject(
        media=StudioMedia("/film/a.mp4", duration_ms=HOUR),
        media_pool=[MediaAsset("m", "/film/a.mp4", duration_ms=HOUR, video_metadata={"width": 100, "height": 100},
                               audio_metadata={"has_audio": True, "streams": [{"index": 0, "codec_type": "audio"}]})],
        cues=[StudioCue("c", 100, 900, "第一句", speaker_id="s")], speakers=[StudioSpeaker("s", "甲")],
        render_settings={"_cue_domain": "timeline"})
    project.video_tracks = [
        VideoTrack(f"V{number}", f"V{number}", z_index=number - 1, clips=[
            VideoClip(f"v{number}{index}", "m", 0, end - start, start, end, audio_enabled=sound)
            for index, (start, end, sound) in enumerate(lane)]) for number, lane in enumerate(lanes, 1)]
    project.audio_tracks = []
    project.validate()
    return project


def lane_of(project, video_track):
    group = next((group for group in project.av_track_groups if group.video_track_id == video_track), None)
    return next((track for track in project.audio_tracks if group and track.id == group.audio_track_id), None)


def there_and_back(project, folder, command):
    """做一步，復原、重做，從歷史跳回去再跳回來，存檔重開後再跳一次。"""
    page, stack = workspace(project)
    start, before = head(project), content(project)
    stack.push(command(project))
    end, after = head(project), content(project)
    assert end != start and after != before
    stack.undo()
    assert head(project) == start and content(project) == before
    stack.redo()
    assert head(project) == end and content(project) == after
    assert stack.checkout(start) and content(project) == before
    assert stack.checkout(end) and content(project) == after
    again = opened(save_project(project, folder / "again.2byteproj"))
    page, stack = workspace(again)
    assert content(again)["audio_tracks"] == after["audio_tracks"]
    assert stack.checkout(start) and content(again)["audio_tracks"] == before["audio_tracks"]
    assert content(again)["video_tracks"] == before["video_tracks"]
    return project


# 另一段聲音相對於 0～4000 的片段：之前、開頭一起、中間、跨過切點、從切點開始、之後、整段一樣長、更長。
OTHER = [(1000, 1500), (0, 1500), (0, 3000), (0, 4000), (0, 6000), (1000, 3500), (1999, 2001), (2000, 2500), (2000, 4000),
         (3000, 3500), (3000, 6000), (4000, 5000), (5000, 6000)]


@pytest.mark.parametrize("managed", [True, False], ids=["opened from a file", "never saved"])
@pytest.mark.parametrize("name", ["a", "z"], ids=["name before", "name after"])
@pytest.mark.parametrize("start, end", OTHER)
def test_a_cut_beside_other_sound_can_be_undone(tmp_path, start, end, name, managed):
    project = film([(0, 4000, True)])
    lane_of(project, "V1").clips.append(AudioClip(name, "m", 0, end - start, start, end))
    if managed:
        project = opened(save_project(project, tmp_path / "work.2byteproj"))
    else:
        project.validate()
    other = copy.deepcopy(next(clip for clip in lane_of(project, "V1").clips if clip.id == name))
    there_and_back(project, tmp_path, lambda p: clip_edit_command(p, "V1", "split", clip_id="v10", time_ms=2000))
    sounds = lane_of(project, "V1").clips
    assert sorted((clip.timeline_in_ms, clip.timeline_out_ms) for clip in sounds if clip.id != name) == [(0, 2000), (2000, 4000)]
    assert next(clip for clip in sounds if clip.id == name) == other
    assert {clip.linked_video_clip_id for clip in sounds if clip.id != name} == {clip.id for clip in project.video_tracks[0].clips}


def test_a_cut_through_two_lanes_beside_other_sound_can_be_undone(tmp_path):
    project = film([(0, 4000, True)], [(500, 3500, True)])
    lane_of(project, "V2").clips.append(AudioClip("other", "m", 0, 2500, 500, 3000))
    project = opened(save_project(project, tmp_path / "work.2byteproj"))
    there_and_back(project, tmp_path, lambda p: playhead_edit_command(p, "split", 2000))
    assert [len(track.clips) for track in project.video_tracks] == [2, 2]


LAST_SOUND_GOES = {
    "ripple": lambda p: ripple_ranges_command(p, [(0, 1000)], locked_speakers=set()),
    "delete": lambda p: delete_selection_command(p, ClipSelection(video_ids={"v10"})),
}


@pytest.mark.parametrize("managed", [True, False], ids=["opened from a file", "never saved"])
@pytest.mark.parametrize("way", LAST_SOUND_GOES)
@pytest.mark.parametrize("above", [False, True], ids=["one lane", "with a lane above"])
def test_removing_the_last_clip_with_sound_can_be_undone(tmp_path, way, above, managed):
    project = film([(0, 1000, True), (1000, 3000, False)], *([[(1200, 2200, True)]] if above else []))
    if managed:
        project = opened(save_project(project, tmp_path / "work.2byteproj"))
    there_and_back(project, tmp_path, LAST_SOUND_GOES[way])
    assert [clip.audio_enabled for clip in project.video_tracks[0].clips] == [False]
    assert not any(clip.linked_video_clip_id == "v10" for track in project.audio_tracks for clip in track.clips)


def test_other_sound_on_the_lane_stays_when_the_last_clip_with_sound_goes(tmp_path):
    project = film([(0, 1000, True), (1000, 3000, False)])
    lane_of(project, "V1").clips.append(AudioClip("music", "m", 0, 2000, 5000, 7000))
    project = opened(save_project(project, tmp_path / "work.2byteproj"))
    there_and_back(project, tmp_path, LAST_SOUND_GOES["delete"])
    assert [clip.id for track in project.audio_tracks for clip in track.clips] == ["music"]
