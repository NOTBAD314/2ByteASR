"""A locked lane can only be retained when its audible source is provable."""
import copy

import pytest

from tests.test_a_nest_keeps_every_sound import film, lanes, heard, everything
from tests.test_the_sound_of_a_nest_follows_its_picture import drawn
from twobyteasr.timeline import nested_sequences as nests


@pytest.mark.parametrize("case", ["no-table", "wrong-stream", "ambiguous", "alias", "offline",
                                   "undecodable", "missing-extra"])
def test_unknown_source_keeps_the_locked_link_and_does_not_render(case):
    project = film(3 if case == "missing-extra" else 1)
    lane = lanes(project)[-1]
    lane.locked = True
    asset = next(item for item in project.media_pool if item.asset_id == "x")
    streams = asset.audio_metadata["streams"]
    if case == "no-table":
        asset.audio_metadata.pop("streams")
    elif case == "wrong-stream":
        streams[0]["ordinal"] += 1
    elif case == "ambiguous":
        streams.append(dict(streams[0], index=2))
    elif case == "alias":
        streams.append(dict(streams[0], ordinal=1))
    elif case == "offline":
        asset.offline = True
    elif case == "undecodable":
        streams[0]["decodable"] = False
    else:
        streams.pop()
    original = copy.deepcopy((project.audio_tracks, project.video_tracks, project.av_track_groups))
    calls = []
    reason = nests.refusal(project, ["cx"])
    with pytest.raises(ValueError, match="锁定"):
        nests.nest_command(project, ["cx"], render=lambda *args: calls.append("unexpected") or drawn(*args))
    assert not calls and "锁定" in reason
    assert (project.audio_tracks, project.video_tracks, project.av_track_groups) == original


@pytest.mark.parametrize("streams", [1, 3])
def test_verified_whole_locked_lane_keeps_clip_and_exact_sound(streams):
    project = film(streams)
    for lane in lanes(project):
        lane.locked = True
    expected = everything(project)
    audible = heard(project)
    clips = [(lane.id, clip.id, clip.stream_index) for lane in lanes(project) for clip in lane.clips]
    assert not nests.refusal(project, ["cx"])
    command, _ = nests.nest_command(project, ["cx"], render=drawn)
    command.redo()
    assert all(lane.locked for lane in lanes(project))
    assert [(lane.id, clip.id, clip.stream_index) for lane in lanes(project) for clip in lane.clips] == clips
    assert heard(project) == audible
    command.undo()
    assert everything(project) == expected
    command.redo()
    assert heard(project) == audible

def test_unrelated_locked_standalone_sound_is_not_relinked():
    project = film(1)
    from twobyteasr.projects.studio_project import AudioTrack, AudioClip
    track = AudioTrack("A20", "獨立音效", [AudioClip("solo", "x", 1000, 7000, 25000, 31000)], locked=True)
    project.audio_tracks.append(track)
    project.validate()
    expected = copy.deepcopy(track)
    command, _ = nests.nest_command(project, ["cx"], render=drawn)
    for operation in (command.redo, command.undo, command.redo):
        operation()
        assert next(item for item in project.audio_tracks if item.id == "A20") == expected
