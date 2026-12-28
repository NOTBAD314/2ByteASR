"""在一條聲音軌上畫好的音量關鍵幀，不會因為那條軌暫時沒有片段就跟著不見。

最後一段聲音或畫面刪掉後，軌道和關鍵幀都留著；復原、重做、在歷史裡跳來跳去也一樣，再放聲音回來仍然有效。
"""
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.studio_project import save_project
from twobyteasr.timeline.audio_keyframes import KEY, Keyframe, edit_keyframe_command, track_curve
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command, move_selection_command


@pytest.fixture(scope="module", autouse=True)
def qapp():
    yield QApplication.instance() or QApplication([])


def film():
    """V1 with sound, V2 with a silent picture (its sound lane is there, empty), V3 with sound."""
    project = sp.SubtitleProject(media=sp.StudioMedia("/lab/film.mp4", "film.mp4", 6000, "film", width=100, height=100),
                                 cues=[sp.StudioCue("cue", 0, 900, "字幕")])
    project.validate()
    project.media_pool.append(sp.MediaAsset("silent", "/lab/silent.mp4", "silent.mp4", "silent", 3000,
                                            {"has_video": True, "width": 100, "height": 100}, {"has_audio": False, "streams": []}))
    first = project.media_pool[0].asset_id
    project.video_tracks += [sp.VideoTrack("V2", "V2", [sp.VideoClip("mute", "silent", 0, 2000, 0, 2000)], z_index=1),
                             sp.VideoTrack("V3", "V3", [sp.VideoClip("top", first, 0, 1000, 3000, 4000)], z_index=2)]
    project.validate()
    assert [(track.id, len(track.clips)) for track in project.audio_tracks] == [("A1", 1), ("A2", 0), ("A3", 1)]
    return project


@pytest.fixture(params=["never saved", "opened from a file"])
def desk(request, tmp_path):
    project = film()
    if request.param != "never saved":
        project = opened(save_project(project, tmp_path / "work.2byteproj"))
    page, stack = workspace(project)
    yield project, stack
    page.deleteLater()


def key(project, lane, ms=500, gain=-6.0):
    return edit_keyframe_command(project, lane, point=Keyframe(ms, gain, "linear"))


def lanes(project):
    return [track.id for track in project.audio_tracks]


def rows(project, lane):
    return [tuple(row[:2]) for row in track_curve(project, lane).rows()]


def sound_of(project, lane):
    return next(track for track in project.audio_tracks if track.id == lane).clips


REMOVE = {
    "the last sound": ("A3", lambda project: delete_selection_command(
        project, ClipSelection(audio_ids={sound_of(project, "A3")[0].id}, alone=True))),
    "the last picture with its sound": ("A3", lambda project: delete_selection_command(project, ClipSelection(video_ids={"top"}))),
    "the last silent picture": ("A2", lambda project: delete_selection_command(project, ClipSelection(video_ids={"mute"}))),
    "the only sound of the film": ("A1", lambda project: delete_selection_command(
        project, ClipSelection(audio_ids={sound_of(project, "A1")[0].id}, alone=True))),
}


@pytest.mark.parametrize("what", REMOVE)
def test_the_keys_stay_with_their_track(desk, what):
    project, stack = desk
    lane, remove = REMOVE[what]
    stack.push(key(project, lane))
    drawn = content(project)
    stack.push(remove(project))
    assert not sound_of(project, lane) and rows(project, lane) == [(500, -6.0)] and lanes(project) == ["A1", "A2", "A3"]
    removed = content(project)
    stack.undo()
    assert content(project) == drawn
    stack.redo()
    assert content(project) == removed


@pytest.mark.parametrize("what", REMOVE)
def test_the_track_is_still_there_after_saving(tmp_path, what):
    project = film()
    lane, remove = REMOVE[what]
    _page, stack = workspace(project)
    stack.push(key(project, lane))
    stack.push(remove(project))
    again = opened(save_project(project, tmp_path / "work.2byteproj"))
    assert rows(again, lane) == [(500, -6.0)] and lanes(again) == ["A1", "A2", "A3"]


def test_a_jump_in_the_history_leaves_the_empty_track_in_its_place(desk):
    project, stack = desk
    stack.push(key(project, "A3"))
    stack.push(REMOVE["the last sound"][1](project))
    seen = {head(project): content(project)}
    for shift in (200, 300, 400):
        stack.push(move_selection_command(project, ClipSelection(video_ids={"mute"}), shift))
        seen[head(project)] = content(project)
    for node, was in [*seen.items(), *reversed([*seen.items()][:-1])]:
        assert stack.checkout(node) and content(project) == was
        assert rows(project, "A3") == [(500, -6.0)] and lanes(project) == ["A1", "A2", "A3"]


@pytest.mark.parametrize("what", ["the last sound", "the last silent picture"])
def test_taking_the_last_key_off_an_empty_track_can_be_undone(desk, what):
    project, stack = desk
    lane, remove = REMOVE[what]
    stack.push(key(project, lane))
    stack.push(remove(project))
    before = content(project)
    stack.push(edit_keyframe_command(project, lane, previous_ms=500))
    after = content(project)
    assert not rows(project, lane) and KEY not in after["studio_state"]
    for _ in range(2):
        stack.undo()
        assert content(project) == before
        stack.redo()
        assert content(project) == after


@pytest.mark.parametrize("what", ["the last picture with its sound", "the last silent picture"])
def test_a_track_nobody_touched_still_goes_with_its_last_clip(desk, what):
    project, stack = desk
    lane, remove = REMOVE[what]
    before = content(project)
    stack.push(remove(project))
    assert lane not in lanes(project)
    stack.undo()
    assert content(project) == before


def test_cutting_and_trimming_beside_an_empty_track_keeps_its_keys(desk):
    project, stack = desk
    stack.push(key(project, "A3"))
    stack.push(REMOVE["the last picture with its sound"][1](project))
    clip = project.video_tracks[0].clips[0]
    before = content(project)
    stack.push(clip_edit_command(project, "V1", "split", clip_id=clip.id, time_ms=2000))
    assert rows(project, "A3") == [(500, -6.0)] and "A3" in lanes(project)
    stack.undo()
    assert content(project) == before
