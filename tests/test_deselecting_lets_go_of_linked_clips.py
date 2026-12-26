"""按住 Ctrl 再點一次取消選取：連動的畫面和每一條聲音一起放開，其他片段照樣選著。"""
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
                              for i, a, b in spans], linked_video_track_id="V", stream_ordinal=1),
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
