"""拖動一整組、按 Q／W、複製貼上：落點、刪掉的範圍與貼上的內容，都用另一套獨立的算法核對。"""
import copy
import random

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_ripple_keeps_every_moment import seen, spoken, timeline
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.media_clipboard import capture, paste_command
from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of
from twobyteasr.timeline.studio_group_snap import snap_group_delta
from twobyteasr.timeline.studio_media_pool import create_audio_track, create_video_track
from twobyteasr.timeline.studio_ripple_target import resolve
from twobyteasr.timeline.studio_selection import ClipSelection


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 吸附

def parts(p, selection):
    """會跟著動的（軌道、開始、結束）與不動的（軌道、開始、結束）。"""
    linked = {group.id for group in p.av_track_groups if group.linked}
    moving, fixed = [], []
    for kind, tracks in (("video", p.video_tracks), ("audio", p.audio_tracks)):
        for track in tracks:
            for clip in track.clips:
                goes = clip.id in (selection.video_ids if kind == "video" else selection.audio_ids) or kind == "audio" and clip.link_group_id in linked and clip.linked_video_clip_id in selection.video_ids
                (moving if goes else fixed).append(((kind, track.id), clip.timeline_in_ms, clip.timeline_out_ms))
    for cue in p.cues:
        (moving if cue.id in selection.cue_ids else fixed).append((("subtitle", cue.speaker_id), cue.start_ms, cue.end_ms))
    return moving, fixed


def best(p, selection, delta, playhead, threshold):
    """逐一試每個可對齊的點：同軌與播放頭、標記、零點在門檻內優先，其次才是別軌的邊緣（門檻的 3/8），再來才比遠近。"""
    moving, fixed = parts(p, selection)
    delta = max(-min(start for _lane, start, _end in moving), delta)
    points = [(None, 0), (None, playhead), *((None, mark.time_ms) for mark in sequence_of(p).markers), *((lane, value) for lane, start, end in fixed for value in (start, end))]
    choices = []
    for lane, start, end in moving:
        for edge in (start, end):
            for other, target in points:
                cross = other is not None and other != lane
                distance = abs(target - edge - delta)
                if distance > (threshold * 3 / 8 if cross else threshold) or any(begin + target - edge < 0 for _lane, begin, _end in moving):
                    continue
                if any(mine == theirs and mine[0] != "subtitle" and begin + target - edge < stop and finish + target - edge > first for mine, begin, finish in moving for theirs, first, stop in fixed):
                    continue
                choices.append((cross, distance, target - edge))
    return (min(choice[:2] for choice in choices), {choice[2] for choice in choices if choice[:2] == min(other[:2] for other in choices)}) if choices else (None, {delta})


@pytest.mark.parametrize("seed", range(60))
def test_a_group_snaps_to_the_nearest_allowed_edge(seed, tmp_path):
    rng = random.Random(seed)
    p = timeline(rng, tmp_path)
    sequence_of(p).markers = [TimelineMarker(id=f"m{number}", time_ms=rng.randint(0, 7000)) for number in range(2)]
    pictures = [clip.id for track in p.video_tracks for clip in track.clips]
    selection = ClipSelection(set(rng.sample(pictures, rng.randint(1, min(2, len(pictures))))), set(), set(rng.sample([cue.id for cue in p.cues], rng.randint(0, 2))))
    before = copy.deepcopy((p.video_tracks, p.audio_tracks, p.cues))
    for _ in range(12):
        delta, playhead, threshold = rng.randint(-2500, 2500), rng.randint(0, 8000), rng.choice([40, 120, 300])
        why, allowed = best(p, selection, delta, playhead, threshold)
        moved, guide = snap_group_delta(p, selection, delta, playhead=playhead, threshold=threshold)
        assert moved in allowed and (guide is None) == (why is None), (delta, playhead, threshold, why)
        if guide:
            edges = {value + moved for _lane, start, end in parts(p, selection)[0] for value in (start, end)}
            assert guide["time"] in edges and guide["label"]
    assert (p.video_tracks, p.audio_tracks, p.cues) == before


def test_a_snap_is_held_a_little_longer_than_it_is_caught(tmp_path):
    p = timeline(random.Random(1), tmp_path)
    p.cues, sequence_of(p).markers = [], [TimelineMarker(id="m", time_ms=20000)]
    clip = p.video_tracks[1].clips[0]
    selection = ClipSelection({clip.id})
    way = 20000 - clip.timeline_in_ms
    caught, guide = snap_group_delta(p, selection, way + 90, playhead=0, threshold=100)
    assert caught == way and guide["time"] == 20000
    assert snap_group_delta(p, selection, way + 140, playhead=0, threshold=100) == (way + 140, None)
    held, again = snap_group_delta(p, selection, way + 140, playhead=0, threshold=100, held=guide)
    assert held == way and again["snap_key"] == guide["snap_key"]
    assert snap_group_delta(p, selection, way + 160, playhead=0, threshold=100, held=guide) == (way + 160, None)
    extra = snap_group_delta(p, selection, 30010 - clip.timeline_in_ms, playhead=0, threshold=100, extra_targets=lambda value, radius: [(30000, "鏡頭切換")] if abs(value - 30000) <= radius else [])
    assert extra[0] == 30000 - clip.timeline_in_ms and extra[1]["label"] == "鏡頭切換"


# ---------------------------------------------------------------- Q／W 刪哪一段

class View:
    def __init__(self, **chosen):
        vars(self).update(chosen)


def three_lanes(folder):
    """V2 有 1000–5000，V3 有 2000–4000，配樂 500–3500。"""
    p = timeline(random.Random(4), folder)
    low, high = p.video_tracks[1], p.video_tracks[2]
    low.clips, high.clips = low.clips[:1], high.clips[:1]
    for clip, start, end in ((low.clips[0], 1000, 5000), (high.clips[0], 2000, 4000)):
        clip.playback_rate, clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms = 1.0, 0, end - start, start, end
    song = next(lane for lane in p.audio_tracks if any(not clip.linked_video_clip_id for clip in lane.clips))
    music = next(clip for clip in song.clips if not clip.linked_video_clip_id)
    song.clips = [music]
    music.timeline_in_ms, music.timeline_out_ms = 500, 3500
    from twobyteasr.projects.studio_project import sync_linked_av_contract
    sync_linked_av_contract(p)
    p.cues = []
    return p, low, high, song, music


def test_the_top_picture_decides_unless_something_else_is_chosen(tmp_path):
    p, low, high, song, music = three_lanes(tmp_path)
    span = lambda point, before, **chosen: (lambda found: (found.start, found.end))(resolve(p, point, before, timeline=View(**chosen) if chosen else None))
    assert span(3000, True) == (2000, 3000) and span(3000, False) == (3000, 4000)
    assert span(3000, True, selected_track_header=("video", low.id)) == (1000, 3000) and span(3000, False, selected_video_track_id=low.id) == (3000, 5000)
    assert span(3000, False, selected_segment_ids=[low.clips[0].id]) == (3000, 5000) and span(3000, True, selected_video_clip_id=low.clips[0].id) == (1000, 3000)
    assert span(3000, True, selected_audio_clip_ids=[music.id], selected_audio_track_id=song.id) == (500, 3000)
    assert span(1500, True, selected_segment_ids=[high.clips[0].id]) == (1000, 1500)              # 選到的不在播放頭下，不算
    assert (lambda found: (found.start, found.end))(resolve(p, 3000, False, track_id=low.id)) == (3000, 5000)
    high.clips[0].enabled = False
    assert span(3000, True) == (1000, 3000)                                                       # 隱藏的片段讓位
    high.clips[0].enabled = True
    high.locked = True
    assert span(3000, True) == (1000, 3000)
    low.locked = True
    found = resolve(p, 3000, True)
    assert (found.start, found.end) == (500, 3000) and found.independent_audio and low.id not in found.video_ids and high.id not in found.video_ids
    song.locked = True
    with pytest.raises(ValueError):
        resolve(p, 3000, True)


@pytest.mark.parametrize("point, before", [(2000, True), (4000, False), (2000, False), (4000, True)])
def test_exactly_on_a_cut_nothing_is_removed(tmp_path, point, before):
    p, low, high, song, _music = three_lanes(tmp_path)
    low.clips, song.clips = [], []
    with pytest.raises(ValueError):
        resolve(p, point, before)


def test_in_an_empty_place_only_the_gap_is_closed(tmp_path):
    p, low, high, song, _music = three_lanes(tmp_path)
    for lane in p.audio_tracks:
        lane.clips = []
    low.clips[0].timeline_in_ms, low.clips[0].timeline_out_ms = 1000, 1800
    before, after = resolve(p, 1900, True), resolve(p, 1900, False)
    assert (before.start, before.end, before.gap) == (1800, 1900, True) and (after.start, after.end) == (1900, 2000)
    assert (resolve(p, 400, True).start, resolve(p, 400, False).end) == (0, 1000)
    for bad in (4500, 0):
        with pytest.raises(ValueError):
            resolve(p, bad, True)
    p.cues = [StudioCue("inside", 1850, 1950, "空隙裡的字")]
    with pytest.raises(ValueError):
        resolve(p, 1900, False)
    p.cues = [StudioCue("before", 100, 1900, "剛好結束"), StudioCue("later", 2000, 2500, "後面", speaker_id="S5")]
    assert resolve(p, 1900, False).end == 2000
    with pytest.raises(ValueError):
        resolve(p, 1900, False, locked_speakers={"S5"})
    p.cues = []
    high.locked = True
    with pytest.raises(ValueError):
        resolve(p, 1900, False)
    high.clips = []
    assert resolve(p, 400, False).end == 1000


# ---------------------------------------------------------------- 複製貼上

def film(folder):
    p = timeline(random.Random(11), folder)
    subtitle_translation.set_manual(p, "cue-0", "譯文零")
    return p


def test_a_pasted_group_is_the_same_group_later(tmp_path):
    p = film(tmp_path)
    clip = p.video_tracks[1].clips[0]
    selection = ClipSelection({clip.id}, set(), {"cue-0"})
    data = capture(p, selection)
    start = min(clip.timeline_in_ms, p.cues[0].start_ms)
    whole = copy.deepcopy((p.video_tracks, p.audio_tracks, p.cues))
    p.cues[0].text = "複製之後才改的"                                                              # 剪貼簿是複製那一刻的內容
    at = 20000
    before = {moment: (seen(p, moment), spoken(p, moment)) for moment in range(0, 8000, 170)}
    command = paste_command(p, data, at)
    assert (p.video_tracks, p.audio_tracks) == whole[:2]
    stack = QUndoStack()
    stack.push(command)
    for moment in range(clip.timeline_in_ms, clip.timeline_out_ms, 90):
        old = {lane: value for lane, value in seen(p, moment).items() if any(item.id == clip.id or getattr(item, "linked_video_clip_id", "") == clip.id for track in (*p.video_tracks, *p.audio_tracks) if track.id == lane for item in track.clips if item.timeline_in_ms <= moment < item.timeline_out_ms)}
        assert old and seen(p, moment - start + at) == old, moment
    assert spoken(p, p.cues[0].start_ms - start + at) == ["字幕0"]
    assert {moment: (seen(p, moment), spoken(p, moment)) for moment in before} == before
    fresh = next(cue for cue in p.cues if cue.text == "字幕0")
    assert p.generation_metadata["translation_records"]["records"][fresh.id]["text"] == "譯文零"
    ids = [item.id for track in (*p.video_tracks, *p.audio_tracks) for item in track.clips]
    assert len(set(ids)) == len(ids) and command.clipboard_selection.video_ids <= set(ids) and len(command.clipboard_selection.cue_ids) == 1
    pasted = next(iter(command.clipboard_selection.video_ids))
    assert all(item.linked_video_clip_id == pasted for track in p.audio_tracks for item in track.clips if item.id in command.clipboard_selection.audio_ids)
    p.validate()
    stack.undo()
    assert (p.video_tracks, p.audio_tracks) == whole[:2]
    stack.redo()
    paste_command(p, data, at + 10000).redo()                                                     # 同一份可以一直貼
    assert spoken(p, p.cues[0].start_ms - start + at + 10000) == ["字幕0"]


def test_copying_needs_something_that_can_be_moved(tmp_path):
    p = film(tmp_path)
    clip = p.video_tracks[1].clips[0]
    with pytest.raises(ValueError):
        capture(p, ClipSelection())
    with pytest.raises(ValueError):
        capture(p, ClipSelection(set(), set(), {"cue-0"}))
    with pytest.raises(ValueError):
        capture(p, ClipSelection({"gone"}))
    with pytest.raises(ValueError):
        capture(p, ClipSelection({clip.id}, set(), {"cue-0"}), locked={p.cues[0].speaker_id})
    with pytest.raises(ValueError):
        capture(p, ClipSelection({clip.id}, set(), {"gone"}))
    sound = next(track for track in p.audio_tracks if any(item.linked_video_clip_id == clip.id for item in track.clips))
    sound.locked = True
    with pytest.raises(ValueError):
        capture(p, ClipSelection({clip.id}))
    sound.locked = False
    p.video_tracks[1].locked = True
    with pytest.raises(ValueError):
        capture(p, ClipSelection({clip.id}))


def test_pasting_is_refused_where_it_cannot_go(tmp_path):
    p = film(tmp_path)
    clip = p.video_tracks[1].clips[0]
    song = next(item for track in p.audio_tracks for item in track.clips if not item.linked_video_clip_id)
    data, music = capture(p, ClipSelection({clip.id})), capture(p, ClipSelection(set(), {song.id}))
    before = copy.deepcopy((p.video_tracks, p.audio_tracks, p.cues))
    follows = next(track for track in p.audio_tracks if any(item.linked_video_clip_id == clip.id for item in track.clips))
    other = film(tmp_path)
    for project, what, at, target in ((other, data, 20000, None), (p, data, 20000, ("video", "gone")), (p, data, clip.timeline_in_ms + 1, None), (p, music, song.timeline_in_ms + 10, None), (p, music, 20000, ("audio", "gone"))):
        if project is other:
            other.project_id = "another"
        with pytest.raises(ValueError):
            paste_command(project, what, at, target=target)
    follows.locked = True
    with pytest.raises(ValueError):
        paste_command(p, data, 20000)
    follows.locked = False
    p.media_pool = [asset for asset in p.media_pool if asset.asset_id != clip.asset_id]
    with pytest.raises(ValueError):
        paste_command(p, data, 20000)
    assert (p.video_tracks, p.audio_tracks, p.cues) == before


def test_pasting_onto_another_track(tmp_path):
    p = film(tmp_path)
    clip = p.video_tracks[1].clips[0]
    data = capture(p, ClipSelection({clip.id}))
    empty = create_video_track(p)
    paste_command(p, data, 1234, target=("video", empty.id)).redo()
    landed = next(track for track in p.video_tracks if track.id == empty.id).clips
    assert [(item.asset_id, item.source_in_ms, item.source_out_ms, item.timeline_in_ms) for item in landed] == [(clip.asset_id, clip.source_in_ms, clip.source_out_ms, 1234)]
    song = next(item for track in p.audio_tracks for item in track.clips if not item.linked_video_clip_id)
    lane = create_audio_track(p)
    paste_command(p, capture(p, ClipSelection(set(), {song.id})), 0, target=("audio", lane.id)).redo()
    landed = next(track for track in p.audio_tracks if track.id == lane.id).clips
    assert [(item.asset_id, item.timeline_in_ms, item.linked_video_clip_id) for item in landed] == [(song.asset_id, 0, "")]
