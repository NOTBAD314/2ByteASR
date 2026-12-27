"""分離音頻、收成嵌套序列、把配樂切成兩段：這些動作都不該改變聽到的內容、音量、淡入淡出。"""
import copy
import random

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_ripple_keeps_every_moment import timeline
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.timeline import nested_sequences
from twobyteasr.timeline.audio_keyframes import Keyframe, edit_keyframe_command
from twobyteasr.timeline.clip_gain import clip_gains_command
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command, split_audio_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import detach_clip_audio, linked_audio_clip
from twobyteasr.timeline.studio_track_gain import gain_command
from twobyteasr.timeline.studio_transitions import set_transition, transition_gain

APP = QApplication.instance() or QApplication([])


def film(folder, seed=3):
    """兩條各有幾段的畫面（聲音連著畫面）加一條配樂。回傳工程、一條畫面軌、它的聲音軌。"""
    project = timeline(random.Random(seed), folder)
    track = next(track for track in project.video_tracks if len(track.clips) > 1)
    group = next(group for group in project.av_track_groups if group.video_track_id == track.id)
    return project, track, next(lane for lane in project.audio_tracks if lane.id == group.audio_track_id)


def heard(project):
    """每段聽得到的聲音：來源、時間、素材時間、音量、音量變化。片段編號不算在內。"""
    faded = lambda rows: sorted(tuple(sorted((key, str(value)) for key, value in row.items() if key != "transition_id")) for row in rows)
    layers = capture_audio_graph(project)["inputs"]
    return sorted((layer["source_path"], layer["timeline_in_ms"], layer["timeline_out_ms"], layer["source_in_ms"], layer["source_out_ms"],
                   layer["stream_index"], layer["playback_rate"], round(layer["gain_db"], 3), faded(layer["audio_envelopes"]))
                  for layer in layers if layer["audio_enabled"] and not layer["track_muted"])


def take_off(project, track, clip, way):
    if way == "detach":
        return media_graph_command(project, "分离音频", lambda working: detach_clip_audio(working, track.id, clip.id))
    draw = lambda _project, record: dict(path="nest.mkv", digest="d", width=64, height=36, fps=25.0)
    return nested_sequences.nest_command(project, [clip.id], playhead_ms=0, render=draw)[0]


WAYS = pytest.mark.parametrize("way", ["detach", "nest"])


@WAYS
@pytest.mark.parametrize("seed", range(6))
def test_nothing_that_is_heard_changes(tmp_path, seed, way):
    project, track, lane = film(tmp_path, seed + 10)
    clip = random.Random(seed).choice(track.clips)
    sound = linked_audio_clip(project, track.id, clip.id)
    clip_gains_command(project, {(lane.id, sound.id): -7.5}).redo()
    gain_command(project, lane.id, 3.0).redo()
    for time, db in ((0, -20.0), (3000, 0.0)):
        edit_keyframe_command(project, lane.id, point=Keyframe(time, db)).redo()
    before, state = heard(project), copy.deepcopy(project.to_dict())
    assert any(row[7] == -4.5 for row in before)
    command = take_off(project, track, clip, way)
    command.redo()
    assert heard(project) == before
    assert linked_audio_clip(project, track.id, clip.id) is None
    command.undo()
    assert heard(project) == before and not differences(state, project.to_dict())


FADE_LOST = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "分離音頻或收成嵌套序列後，聲音的淡入、淡出與交叉淡化不見了：聲音換了新的編號，轉場還記著舊的"))


@FADE_LOST
@WAYS
@pytest.mark.parametrize("edge", ["in", "out"])
def test_a_fade_stays_with_the_sound(tmp_path, edge, way):
    project, track, lane = film(tmp_path)
    clip = track.clips[0]
    sound = linked_audio_clip(project, track.id, clip.id)
    left, right = ("", sound.id) if edge == "in" else (sound.id, "")
    media_graph_command(project, "淡化", lambda working: set_transition(working, "audio", lane.id, left, right, edge, 400)).redo()
    before = heard(project)
    assert sum(bool(row[-1]) for row in before) == 1
    take_off(project, track, clip, way).redo()
    assert heard(project) == before


# ---------------------------------------------------------------- 切開配樂

def song(project):
    """沒有連著畫面的配樂：軌道與片段（3 秒）。"""
    grouped = {group.audio_track_id for group in project.av_track_groups}
    lane = next(lane for lane in project.audio_tracks if lane.id not in grouped and lane.clips)
    return lane, lane.clips[0]


def loudness(project, lane):
    """配樂每 20 毫秒播到素材的哪裡、淡化後剩多少。"""
    layers = [layer for layer in capture_audio_graph(project)["inputs"] if layer["audio_track_id"] == lane.id and layer["audio_enabled"]]
    return {time: (round(layer["source_in_ms"] + time - layer["timeline_in_ms"]), round(transition_gain(layer["audio_envelopes"], time), 3))
            for layer in layers for time in range(0, layer["timeline_out_ms"], 20) if time >= layer["timeline_in_ms"]}


def fade(project, lane, clip, edge):
    left, right = ("", clip.id) if edge == "in" else (clip.id, "")
    media_graph_command(project, "淡化", lambda working: set_transition(working, "audio", lane.id, left, right, edge, 400)).redo()


MOVED = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "切開結尾有淡出的配樂，淡出跑到切點：音樂在中間變小聲，結尾卻突然停"))


@pytest.mark.parametrize("edge", ["in", pytest.param("out", marks=MOVED)])
def test_splitting_music_changes_nothing_that_is_heard(tmp_path, edge):
    project, _, _ = film(tmp_path)
    lane, clip = song(project)
    fade(project, lane, clip, edge)
    before = loudness(project, lane)
    assert min(gain for _, gain in before.values()) < 0.2 and max(gain for _, gain in before.values()) == 1
    split_audio_command(project, lane.id, clip.id, clip.timeline_in_ms + 1500).redo()
    assert len(song(project)[0].clips) == 2 and loudness(project, song(project)[0]) == before


@pytest.mark.parametrize("edge", ["in", pytest.param("out", marks=MOVED)])
def test_deleting_the_middle_keeps_the_fade_at_its_end(tmp_path, edge):
    """從配樂中間刪掉一秒：開頭淡入、結尾淡出都還在原來那一端。"""
    project, _, _ = film(tmp_path)
    lane, clip = song(project)
    fade(project, lane, clip, edge)
    before, start = loudness(project, lane), clip.timeline_in_ms
    first = (start + 1000) // 20 * 20
    ripple_ranges_command(project, [(first, first + 1000)], include_independent_audio=True).redo()
    after = loudness(project, song(project)[0])
    assert after == {time if time < first else time - 1000: value for time, value in before.items() if not first <= time < first + 1000}
