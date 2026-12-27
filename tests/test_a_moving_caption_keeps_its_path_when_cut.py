"""字幕加了移動或淡入淡出的關鍵幀後，切成兩句、剪掉句首或中間，留下來的每一刻都要在原來的位置，不能從頭再播一次。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.caption_keyframes import shown
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoClip, VideoTrack, load_project, save_project,
)
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import BatchTimingCommand, merge_cues_command, split_cue_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of

APP = QApplication.instance() or QApplication([])
LANGUAGES = ("original", "translation")


def film():
    """一句 1–9 秒的字幕：原文從左走到右並淡入淡出，譯文由上往下。"""
    cue = StudioCue("words", 1000, 9000, "一二三四五六七八", "A")
    cue.transform = {"language_layers": {
        "original": {"keyframes": {"position_x": [[0, 0.0, "linear"], [8000, 800.0, "linear"]],
                                   "opacity": [[0, 0.0, "linear"], [500, 1.0, "linear"], [7500, 1.0, "linear"], [8000, 0.0, "linear"]]}},
        "translation": {"keyframes": {"position_y": [[0, 100.0, "linear"], [8000, 900.0, "linear"]]}}}}
    project = SubtitleProject(StudioMedia("D:/film.mkv", duration_ms=60_000), cues=[cue], speakers=[StudioSpeaker("A", "甲")])
    project.validate()
    asset = project.media_pool[0].asset_id
    project.video_tracks[0].clips.clear()
    project.video_tracks[0].locked = False
    sequence_of(project).video_track_locked = False
    project.render_settings["_cue_domain"] = "timeline"
    project.video_tracks.append(VideoTrack("V2", "画面", [VideoClip("clip", asset, 0, 20_000, 0, 20_000, audio_enabled=False)], z_index=1))
    project.validate()
    return project


def path(project):
    """每 100 毫秒兩種語言的位置與透明度。"""
    found = {}
    for cue in project.cues:
        for time in range(cue.start_ms, cue.end_ms, 100):
            poses = [shown(cue, language, {"position_x": 0.0, "position_y": 0.0}, time) for language in LANGUAGES]
            found[time] = [round(pose[name], 2) for pose in poses for name in ("position_x", "position_y", "opacity")]
    return found


def cut(project, what):
    if what == "two captions":
        return split_cue_command(project, "words", 5000, "一二三四", "五六七八"), lambda time: time
    if what == "front":
        return playhead_edit_command(project, "ripple_start", 3000), lambda time: time + 3000
    if what == "end":
        return playhead_edit_command(project, "ripple_end", 7000), lambda time: time
    return ripple_ranges_command(project, [(4000, 6000)]), lambda time: time if time < 4000 else time + 2000


AGAIN = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "字幕的關鍵幀從句首起算，切開或剪掉句首、中間時沒有一起換算：後半句從頭再播一次動畫，字幕跳回起點"))


@pytest.mark.parametrize("what, length", [("end", 60), pytest.param("two captions", 80, marks=AGAIN), pytest.param("front", 60, marks=AGAIN),
                                          pytest.param("middle", 60, marks=AGAIN)])
def test_every_kept_moment_is_at_the_same_place(what, length):
    project = film()
    before = path(project)
    assert before[1000][0] == 0 and before[5000][0] == 400 and before[8950 // 100 * 100][2] < 0.5
    command, came_from = cut(project, what)
    command.redo()
    after = path(project)
    assert len(after) == length
    assert {time: pose for time, pose in after.items() if pose != before[came_from(time)]} == {}


@pytest.mark.parametrize("what", ["two captions", "front", "end", "middle"])
def test_undo_brings_the_whole_path_back(what, tmp_path):
    project = film()
    before, state = path(project), copy.deepcopy(project.cues[0].transform)
    command, _ = cut(project, what)
    for _ in range(2):
        command.redo()
        command.undo()
        assert path(project) == before and [cue.transform for cue in project.cues] == [state]
    assert path(load_project(save_project(project, tmp_path / "again.2byteproj"))) == before


def test_putting_the_two_halves_together_again_gives_the_whole_path():
    project = film()
    before = path(project)
    split_cue_command(project, "words", 5000, "一二三四", "五六七八").redo()
    merge_cues_command(project, tuple(cue.id for cue in project.cues)).redo()
    assert [cue.text for cue in project.cues] == ["一二三四五六七八"] and path(project) == before


@pytest.mark.parametrize("delta", [-1000, 2500])
def test_a_caption_that_is_moved_takes_its_path_along(delta):
    project = film()
    before = path(project)
    BatchTimingCommand(project, {"words": (1000 + delta, 9000 + delta)}).redo()
    assert path(project) == {time + delta: pose for time, pose in before.items()}
