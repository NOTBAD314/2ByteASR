"""鎖定的軌道，不管用哪一種剪輯操作都不會變；連動的畫面與聲音永遠對齊。

每一種剪輯操作 × 每一種鎖定。操作可以直接拒絕，也可以避開鎖定的軌道，
但不可以動到鎖定的內容，也不可以只動畫面、留下對不上的聲音。
"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, sync_linked_av_contract
from twobyteasr.timeline.studio_clip_edit import (
    clip_edit_command, playhead_edit_command, reassign_clips_command, ripple_ranges_command, split_audio_command)
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_media_asset, add_video_clip, create_video_track
from twobyteasr.timeline.studio_selection import (
    ClipSelection, copy_selection_command, delete_selection_command, move_selection_command)


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def project(tmp_path):
    """主畫面 0–60 秒；第二條軌道 10–15、20–25 秒有帶聲音的片段；配樂 12–20 秒；兩位說話人。"""
    for name in ("main.mp4", "clip.mp4", "song.wav"):
        (tmp_path / name).write_bytes(b"x")
    p = SubtitleProject(media=StudioMedia(str(tmp_path / "main.mp4"), duration_ms=60000, width=1920, height=1080), cues=[
        StudioCue("host", 11000, 13000, "主持人", speaker_id="S1"), StudioCue("guest", 21000, 23000, "来宾", speaker_id="S2")])
    p.validate()
    p.media_pool[0].audio_metadata["has_audio"] = True
    p.video_tracks[0].locked = False
    sequence_of(p).video_track_locked = False
    p.render_settings["_cue_domain"] = "timeline"
    clip = add_media_asset(p, tmp_path / "clip.mp4", duration_ms=5000, video_metadata={"has_video": True},
                           audio_metadata={"has_audio": True})
    second = create_video_track(p)
    add_video_clip(p, second.id, clip.asset_id, timeline_in_ms=10000)
    add_video_clip(p, second.id, clip.asset_id, timeline_in_ms=20000)
    create_video_track(p)
    song = add_media_asset(p, tmp_path / "song.wav", duration_ms=8000, video_metadata={"has_video": False},
                           audio_metadata={"has_audio": True})
    for lane in p.audio_tracks:
        lane.clips = [item for item in lane.clips if item.asset_id != song.asset_id]
    free = next(lane for lane in p.audio_tracks if not any(group.audio_track_id == lane.id for group in p.av_track_groups))
    add_audio_clip(p, free.id, song.asset_id, timeline_in_ms=12000)
    sync_linked_av_contract(p)
    return p


def second_track(p):
    return p.video_tracks[1]


def linked_lane(p, track):
    lane_id = next(group.audio_track_id for group in p.av_track_groups if group.video_track_id == track.id)
    return next(lane for lane in p.audio_tracks if lane.id == lane_id)


def song_lane(p):
    grouped = {group.audio_track_id for group in p.av_track_groups}
    return next(lane for lane in p.audio_tracks if lane.id not in grouped and lane.clips)


def edit(action, **values):
    return lambda p: clip_edit_command(p, second_track(p).id, action, clip_id=second_track(p).clips[0].id, **values)


def locks(p):
    """畫面上每個入口都這樣把鎖定的說話人交給剪輯命令。"""
    return {"locked_speakers": set(p.studio_state.get("locked_speakers", ()))}


def both(p):
    return ClipSelection(video_ids={clip.id for clip in second_track(p).clips})


EDITS = {
    "split clip": edit("split", time_ms=12000),
    "trim clip": edit("trim", start=11000, end=14000),
    "move clip": edit("move", start=12000),
    "ripple clip start": edit("ripple_start", time_ms=12000),
    "ripple clip end": edit("ripple_end", time_ms=12000),
    "split at playhead": lambda p: playhead_edit_command(p, "split", 12000),
    "Q": lambda p: playhead_edit_command(p, "ripple_start", 12000),
    "W": lambda p: playhead_edit_command(p, "ripple_end", 12000),
    "Q on second track": lambda p: playhead_edit_command(p, "ripple_start", 12000, target_track_id=second_track(p).id),
    "W on second track": lambda p: playhead_edit_command(p, "ripple_end", 12000, target_track_id=second_track(p).id),
    "ripple range": lambda p: ripple_ranges_command(p, [(11000, 12500), (22000, 23000)]),
    "delete clips": lambda p: delete_selection_command(p, both(p), **locks(p)),
    "move clips": lambda p: move_selection_command(p, both(p), 1500, **locks(p)),
    "copy clips": lambda p: copy_selection_command(p, both(p), 20000, **locks(p)),
    "delete everything": lambda p: delete_selection_command(p, everything(p), **locks(p)),
    "move everything": lambda p: move_selection_command(p, everything(p), 1500, **locks(p)),
    "change track": lambda p: reassign_clips_command(p, second_track(p).id, p.video_tracks[2].id,
                                                     [second_track(p).clips[0].id], start=10000),
    "split song": lambda p: split_audio_command(p, song_lane(p).id, song_lane(p).clips[0].id, 15000),
}


def everything(p):
    return ClipSelection(video_ids={clip.id for track in p.video_tracks[1:] for clip in track.clips},
                         audio_ids={clip.id for lane in p.audio_tracks[1:] for clip in lane.clips}, cue_ids={"host", "guest"})


LOCKS = {
    "nothing": lambda p: None,
    "main picture": lambda p: setattr(p.video_tracks[0], "locked", True),
    "main sound": lambda p: setattr(linked_lane(p, p.video_tracks[0]), "locked", True),
    "second picture": lambda p: setattr(second_track(p), "locked", True),
    "second sound": lambda p: setattr(linked_lane(p, second_track(p)), "locked", True),
    "song": lambda p: setattr(song_lane(p), "locked", True),
}


def times(clip):
    return clip.id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms


def locked_content(p):
    return {track.id: [times(clip) for clip in track.clips] for track in (*p.video_tracks, *p.audio_tracks) if track.locked}


def out_of_step(p):
    """連動的聲音，時間與素材範圍都要跟自己的畫面一樣。"""
    pictures = {clip.id: times(clip)[1:] for track in p.video_tracks for clip in track.clips}
    groups = {group.id for group in p.av_track_groups if group.linked}
    return [clip.id for lane in p.audio_tracks for clip in lane.clips
            if clip.link_group_id in groups and clip.linked_video_clip_id
            and pictures.get(clip.linked_video_clip_id) != times(clip)[1:]]


@pytest.mark.parametrize("lock", LOCKS)
@pytest.mark.parametrize("name", EDITS)
def test_locked_tracks_never_change_and_linked_sound_stays_with_its_picture(project, name, lock):
    LOCKS[lock](project)
    locked, before = locked_content(project), copy.deepcopy(project.to_dict())
    assert out_of_step(project) == []
    try:
        command = EDITS[name](project)
    except ValueError as refused:
        assert lock != "nothing", refused
        assert project.to_dict() == before
        return
    command.redo()
    assert locked_content(project) == locked
    assert out_of_step(project) == []


@pytest.mark.parametrize("name", [name for name in EDITS if "song" not in name and "everything" not in name])
def test_an_edit_of_a_locked_pair_is_refused_or_leaves_it_alone(project, name):
    """只鎖聲音：畫面不可以單獨被剪掉或移走。"""
    LOCKS["second sound"](project)
    pictures = [times(clip) for clip in second_track(project).clips]
    try:
        EDITS[name](project).redo()
    except ValueError:
        return
    kept = {row[0]: row for row in map(times, second_track(project).clips)}
    assert [kept.get(row[0]) for row in pictures] == pictures


@pytest.mark.parametrize("name", EDITS)
def test_captions_of_a_locked_speaker_stay(project, name):
    project.studio_state["locked_speakers"] = ["S1"]
    try:
        EDITS[name](project).redo()
    except ValueError:
        return
    host = next(cue for cue in project.cues if cue.id == "host")
    assert (host.start_ms, host.end_ms, host.text) == (11000, 13000, "主持人")
