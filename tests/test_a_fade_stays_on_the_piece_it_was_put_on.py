"""片段切成幾段後，淡入、淡出或轉場設在哪一段的哪一端，就留在那裡；之後編輯別的東西不能讓它換地方。"""
import random

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_ripple_keeps_every_moment import timeline
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline.clip_gain import clip_gains_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import create_video_track
from twobyteasr.timeline.studio_transitions import set_transition, transition_effect, transition_windows

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def pieces(tmp_path):
    """第一段由前往後切成相接的三段。回傳工程、畫面軌編號、它的聲音軌編號、三段的切點。"""
    project = timeline(random.Random(3), tmp_path)
    track = next(track for track in project.video_tracks if track.clips)
    first = track.clips[0]
    cuts = [first.timeline_in_ms + (first.timeline_out_ms - first.timeline_in_ms) * n // 3 for n in range(4)]
    for cut in cuts[1:3]:
        whole = next(clip for item in project.video_tracks if item.id == track.id for clip in item.clips
                     if clip.timeline_in_ms < cut < clip.timeline_out_ms)
        clip_edit_command(project, track.id, "split", clip_id=whole.id, time_ms=cut).redo()
    group = next(group for group in project.av_track_groups if group.video_track_id == track.id)
    return project, track.id, group.audio_track_id, cuts


def lane(project, media, track, sound):
    tracks, key = (project.video_tracks, track) if media == "video" else (project.audio_tracks, sound)
    return next(item for item in tracks if item.id == key)


def strength(project, media, track, sound, until):
    """每 10 毫秒，這條軌的畫面或聲音剩多少（1 是完整）。只看切開的那幾段。"""
    windows, found = transition_windows(project, media), {}
    row = lane(project, media, track, sound)
    for clip in row.clips:
        window = windows.get((row.id, clip.id), {})
        for time in range(-(-clip.timeline_in_ms // 10) * 10, min(clip.timeline_out_ms, until), 10):
            found[time] = round(transition_effect(window.get("envelopes") or [], time)["opacity"], 3)
    return found


def others(project, track):
    """不碰這條軌的幾種編輯。"""
    other = next(item for item in project.video_tracks if item.clips and item.id != track)
    clip = other.clips[-1]
    sound = next(item for item in project.audio_tracks if item.clips)
    yield clip_edit_command(project, other.id, "move", clip_id=clip.id, start=clip.timeline_in_ms + 700)
    yield media_graph_command(project, "新轨道", create_video_track)
    yield clip_gains_command(project, {(sound.id, sound.clips[0].id): -3.0})


JUMPS = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "片段切開後，淡出設在前面的段落上；之後編輯任何別的東西，淡出就跳到最後一段的結尾"))


@pytest.mark.parametrize("media", ["video", "audio"])
@pytest.mark.parametrize("piece, edge", [(0, "in"), (1, "in"), (2, "in"), (2, "out"),
                                         pytest.param(0, "out", marks=JUMPS), pytest.param(1, "out", marks=JUMPS)])
def test_a_fade_is_not_carried_off_by_another_edit(pieces, media, piece, edge):
    project, track, sound, cuts = pieces
    clip = lane(project, media, track, sound).clips[piece]
    ends = ("", clip.id) if edge == "in" else (clip.id, "")
    media_graph_command(project, "淡化", lambda working: set_transition(
        working, media, track if media == "video" else sound, *ends, edge, 150)).redo()
    before = strength(project, media, track, sound, cuts[3])
    faded = {time for time, left in before.items() if left < 1}
    assert faded and (min(faded) >= cuts[piece] and max(faded) < cuts[piece + 1])
    for command in others(project, track):
        command.redo()
        assert strength(project, media, track, sound, cuts[3]) == before


@pytest.mark.parametrize("media", ["video", "audio"])
@pytest.mark.parametrize("seam", [0, 1])
def test_a_crossing_between_two_pieces_stays_between_them(pieces, tmp_path, media, seam):
    project, track, sound, cuts = pieces
    left, right = lane(project, media, track, sound).clips[seam:seam + 2]
    media_graph_command(project, "转场", lambda working: set_transition(
        working, media, track if media == "video" else sound, left.id, right.id, "seam", 120)).redo()
    before = strength(project, media, track, sound, cuts[3])
    assert any(left < 1 for time, left in before.items() if abs(time - cuts[seam + 1]) <= 60)
    for command in others(project, track):
        command.redo()
        assert strength(project, media, track, sound, cuts[3]) == before
    again = load_project(save_project(project, tmp_path / "again.2byteproj"))
    assert strength(again, media, track, sound, cuts[3]) == before


@pytest.mark.parametrize("media", ["video", "audio"])
def test_a_later_cut_leaves_the_fades_at_both_ends(pieces, media):
    """開頭淡入、結尾淡出，再把中間那段切開：兩端照舊，切點上沒有新的淡化。"""
    project, track, sound, cuts = pieces
    clips = lane(project, media, track, sound).clips
    for ends, edge in ((("", clips[0].id), "in"), ((clips[2].id, ""), "out")):
        media_graph_command(project, "淡化", lambda working: set_transition(
            working, media, track if media == "video" else sound, *ends, edge, 150)).redo()
    before = strength(project, media, track, sound, cuts[3])
    command = playhead_edit_command(project, "split", (cuts[1] + cuts[2]) // 2)
    command.redo()
    assert len(lane(project, media, track, sound).clips) >= 4 and strength(project, media, track, sound, cuts[3]) == before
    command.undo()
    assert strength(project, media, track, sound, cuts[3]) == before
