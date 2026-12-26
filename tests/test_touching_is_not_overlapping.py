"""時間軸上「剛好相接」和「重疊 1 毫秒」是兩回事：貼著前後片段放進去要成功，壓到 1 毫秒就要換軌或拒絕；
播放頭正好停在片段的頭尾時，往後選取、裁掉前後、拉長聲音，都不能多算或少算那一段。"""
from fractions import Fraction

import pytest

from tests.test_locks_hold_for_every_edit import app, linked_lane, locks, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.timeline.audio_clip_trim import room, trim_command
from twobyteasr.timeline.clip_time_mapper import project_to_source_exact
from twobyteasr.timeline.source_selection import SourceSelection, plan_source_insert, resolve_insert_targets
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_media_pool import placement_plan
from twobyteasr.timeline.studio_selection import forward_selection

# 第二條畫面軌有 10–15 秒與 20–25 秒兩段；要放的素材長 5 秒。能放的開始時間：5 秒以前、15 秒整、25 秒以後。
PLACES = [(5000, True), (5001, False), (14999, False), (15000, True), (15001, False), (24999, False), (25000, True)]


def clip_asset(p):
    return second_track(p).clips[0].asset_id


@pytest.mark.parametrize("start, fits", PLACES)
def test_a_clip_fits_exactly_between_two_others(project, start, fits):
    track = second_track(project)
    choice = SourceSelection.capture(project, clip_asset(project))
    if fits:
        plan = plan_source_insert(project, choice, start, track.id)
        assert (plan["start_ms"], plan["end_ms"], plan["video_track_id"], plan["audio_track_id"]) == (start, start + 5000, track.id, linked_lane(project, track).id)
    else:
        with pytest.raises(ValueError, match="重叠"):
            plan_source_insert(project, choice, start, track.id)
    assert (resolve_insert_targets(project, choice, start, track.id)[0] == track.id) is fits
    plan = placement_plan(project, clip_asset(project), timeline_in_ms=start, video_track_id=track.id)
    assert (plan["video_track_id"] == track.id) is fits


@pytest.mark.parametrize("start, fits", [(4000, True), (4001, False), (19999, False), (20000, True)])
def test_a_sound_fits_exactly_beside_the_song(project, start, fits):
    """配樂在 12–20 秒；要放的配樂長 8 秒。"""
    lane = song_lane(project)
    plan = placement_plan(project, lane.clips[0].asset_id, timeline_in_ms=start, part="audio", audio_track_id=lane.id)
    assert (plan["audio_track_id"] == lane.id, plan["new_audio_track"]) == (fits, not fits)


@pytest.mark.parametrize("moment, first", [(14999, 0), (15000, 1), (24999, 1), (25000, 2)])
def test_everything_after_the_playhead_leaves_out_what_just_ended(project, moment, first):
    track = second_track(project)
    chosen = forward_selection(project, moment)
    assert {clip.id for clip in track.clips} & chosen.video_ids == {clip.id for clip in track.clips[first:]}
    assert {clip.id for clip in linked_lane(project, track).clips} & chosen.audio_ids == {clip.id for clip in linked_lane(project, track).clips[first:]}


@pytest.mark.parametrize("moment, ids", [(12999, {"host", "guest"}), (13000, {"guest"}), (22999, {"guest"}), (23000, set())])
def test_a_caption_that_just_ended_is_not_after_the_playhead(project, moment, ids):
    assert forward_selection(project, moment).cue_ids == ids


@pytest.mark.parametrize("action, moment", [("ripple_start", 9999), ("ripple_start", 15001), ("ripple_end", 9999), ("ripple_end", 15001)])
def test_the_playhead_one_millisecond_outside_cuts_nothing(project, action, moment):
    track = second_track(project)
    with pytest.raises(ValueError, match="不在"):
        clip_edit_command(project, track.id, action, clip_id=track.clips[0].id, time_ms=moment, **locks(project))


@pytest.mark.parametrize("action, moment", [("ripple_start", 15000), ("ripple_end", 10000)])
def test_the_playhead_on_the_far_edge_takes_the_whole_clip(project, action, moment):
    track = second_track(project)
    first, second = track.clips
    clip_edit_command(project, track.id, action, clip_id=first.id, time_ms=moment, **locks(project)).redo()
    assert [(clip.id, clip.timeline_in_ms, clip.timeline_out_ms) for clip in second_track(project).clips] == [(second.id, 15000, 20000)]


def test_a_sound_stops_at_the_one_that_touches_it(project):
    """兩段配樂剛好相接：都不能再往對方那邊拉。"""
    lane = song_lane(project)
    song = lane.clips[0]
    trim_command(project, {song.id: (12000, 16000)}).redo()
    song = song_lane(project).clips[0]
    from twobyteasr.timeline.studio_media_pool import add_audio_clip
    after = add_audio_clip(project, lane.id, song.asset_id, timeline_in_ms=16000)
    lane = song_lane(project)
    assert room(project, lane, next(clip for clip in lane.clips if clip.id == song.id))[1] == 16000
    assert room(project, lane, next(clip for clip in lane.clips if clip.id == after.id))[0] == 16000
    with pytest.raises(ValueError):
        trim_command(project, {song.id: (12000, 16001)})


@pytest.mark.parametrize("moment, source", [(9.999, None), (10., 0), (Fraction(14999, 1000), Fraction(4999, 1000)), (15., None), (15.001, None)])
def test_the_picture_at_the_end_belongs_to_the_next_clip(project, moment, source):
    """片段包含第一刻，不包含最後那一刻；不然相接的兩段在接縫會多出一格。"""
    found = project_to_source_exact(second_track(project).clips[0], Fraction(moment))
    assert found == source
