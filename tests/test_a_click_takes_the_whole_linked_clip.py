"""點選與取消選取：連動的畫面和每一條聲音一起選上、一起放開；鎖定的軌道選不到，其他片段不受影響。"""
import copy

import pytest

from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, AVTrackGroup, StudioMedia, SubtitleProject, VideoClip,
                                                VideoTrack)
from twobyteasr.timeline.studio_selection import ClipSelection, expand_linked_selection, remove_linked_selection


@pytest.fixture
def project():
    """三個片段，每個有連動的聲音和第二條跟隨的音軌；另有一條不連動的配樂。"""
    spans = [(index, index * 1000, index * 1000 + 1000) for index in range(3)]
    p = SubtitleProject(StudioMedia("main.mp4", duration_ms=3000))
    p.video_tracks = [VideoTrack("V", "V", [VideoClip(f"v{i}", "asset", a, b, a, b) for i, a, b in spans])]
    p.audio_tracks = [
        AudioTrack("A", "A", [AudioClip(f"a{i}", "asset", a, b, a, b, linked_video_clip_id=f"v{i}", link_group_id="G")
                              for i, a, b in spans], linked_video_track_id="V"),
        AudioTrack("F", "F", [AudioClip(f"f{i}", "asset", a, b, a, b, stream_index=1, linked_video_clip_id=f"v{i}")
                              for i, a, b in spans], linked_video_track_id="V", stream_ordinal=0),
        AudioTrack("M", "M", [AudioClip(f"m{i}", "song", a, b, a, b) for i, a, b in spans])]
    p.av_track_groups = [AVTrackGroup("G", "V", "A")]
    return p


def everything(project):
    return ClipSelection({clip.id for track in project.video_tracks for clip in track.clips},
                         {clip.id for track in project.audio_tracks for clip in track.clips}, {"cue"})


def chosen(selection):
    return selection.video_ids | selection.audio_ids | selection.cue_ids


@pytest.mark.parametrize("index", range(3))
@pytest.mark.parametrize("lane", "vaf")
def test_any_part_of_a_linked_clip_lets_go_of_the_whole(project, lane, index):
    selection = everything(project)
    before = chosen(selection)
    remove_linked_selection(project, selection, "video" if lane == "v" else "audio", f"{lane}{index}")
    assert before - chosen(selection) == {f"{each}{index}" for each in "vaf"}
    kept = chosen(selection)
    assert chosen(expand_linked_selection(project, copy.deepcopy(selection))) == kept, "放開的不會又被帶回來"


@pytest.mark.parametrize("index", range(3))
def test_what_is_not_linked_goes_alone(project, index):
    selection = everything(project)
    before = chosen(selection)
    remove_linked_selection(project, selection, "audio", f"m{index}")
    remove_linked_selection(project, selection, "subtitle", "cue")
    assert before - chosen(selection) == {f"m{index}", "cue"}


def test_a_group_that_was_unlinked_goes_alone(project):
    project.av_track_groups[0].linked = False
    selection = everything(project)
    before = chosen(selection)
    remove_linked_selection(project, selection, "audio", "a2")
    assert before - chosen(selection) == {"a2"}
    assert clicked(project, "a2") == {"a2"} and clicked(project, "v2") == {"v2", "f2"}


def clicked(project, name, **values):
    selection = ClipSelection({name} if name[0] == "v" else set(), {name} if name[0] != "v" else set(), **values)
    return chosen(expand_linked_selection(project, selection))


def lock(project, *names):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    sequence_of(project).video_track_locked = "V" in names
    for track in (*project.video_tracks, *project.audio_tracks):
        track.locked = track.id in names


@pytest.fixture(autouse=True)
def nothing_is_locked(project):
    lock(project)


@pytest.mark.parametrize("index", range(3))
def test_a_click_on_any_part_takes_the_whole_clip(project, index):
    group = {f"{lane}{index}" for lane in "vaf"}
    for name in sorted(group):
        assert clicked(project, name) == group
        assert clicked(project, name, alone=True) == {name}, "Alt＋點只選這一個"
    assert clicked(project, f"m{index}") == {f"m{index}"}


def test_a_locked_picture_keeps_its_sound_where_it_is(project):
    lock(project, "V")
    for lane in "vaf":
        assert clicked(project, f"{lane}1") == set()
    assert clicked(project, "v1", alone=True) == set()
    assert clicked(project, "m1") == {"m1"}
    assert chosen(expand_linked_selection(project, everything(project))) == {"m0", "m1", "m2", "cue"}


def test_a_locked_sound_is_left_out(project):
    lock(project, "A", "M")
    assert clicked(project, "v2") == clicked(project, "f2") == {"v2", "f2"}
    assert clicked(project, "a2") == clicked(project, "m2") == clicked(project, "a2", alone=True) == set()


def test_clips_deleted_meanwhile_are_forgotten(project):
    selection = expand_linked_selection(project, ClipSelection({"v0", "gone"}, {"m1", "lost"}))
    assert chosen(selection) == {"v0", "a0", "f0", "m1"} and selection.count == 4
    alone = expand_linked_selection(project, ClipSelection({"v0", "gone"}, {"m1", "lost"}, {"cue"}, alone=True))
    assert chosen(alone) == {"v0", "m1", "cue"} and alone.count == 3


def test_a_sound_whose_picture_was_deleted_is_chosen_alone(project):
    project.video_tracks[0].clips.pop(1)
    assert clicked(project, "a1") == {"a1"} and clicked(project, "f1") == {"f1"}
    assert clicked(project, "a2") == {"v2", "a2", "f2"}


def test_letting_go_of_a_caption_leaves_a_clip_with_the_same_name(project):
    selection = ClipSelection({"v0"}, {"a0", "f0"}, {"a0", "cue"})
    remove_linked_selection(project, selection, "subtitle", "a0")
    assert (selection.video_ids, selection.audio_ids, selection.cue_ids) == ({"v0"}, {"a0", "f0"}, {"cue"})
