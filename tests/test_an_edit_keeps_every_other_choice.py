"""剪輯時，沒有選到的、鎖定的、以及使用者先前做過的決定都要保留；拖曳時看到的要和放開後一樣。"""
import copy

import pytest

from tests.test_a_sound_can_only_grow_into_free_space import app, lane  # noqa: F401  (fixture)
from tests.test_highlights_make_the_cut_they_promise import after_new_analysis, pick, simple
from tests.test_locks_hold_for_every_edit import linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.projects.project_range import set_range
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline import audio_clip_trim as trim
from twobyteasr.timeline.studio_clip_edit import preview_clip_edit, reassign_clips_command
from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand
from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_pool import primary_video_track_id, set_video_clip_enabled, trim_video_clip
from twobyteasr.timeline.studio_ripple_target import resolve
from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand


def places(tracks):
    return {track.id: [(clip.id, clip.timeline_in_ms, clip.timeline_out_ms) for clip in track.clips] for track in tracks}


# ---- 一次改好幾段 ------------------------------------------------------------------------------------------------

def test_every_chosen_sound_under_the_playhead_is_cut_there(lane, tmp_path):
    """兩軌的聲音都在播放頭下：兩段都要縮到播放頭，不能漏掉最後一段。"""
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    page, _track, (a, _b, _c), song = lane
    known = {clip.id for track in page.project.audio_tracks for clip in track.clips}
    page.undo_stack.push(SourceInsertCommand(page.project, SourceSelection(song.asset_id, 0, 5000, "audio"), 3000, "new", "new"))
    other, = (clip.id for track in page.project.audio_tracks for clip in track.clips if clip.id not in known)
    assert trim.to_playhead(page.project, [a, other], "end", 6000) == ({a: (4000, 6000), other: (3000, 6000)}, "")
    assert trim.to_playhead(page.project, [other, a], "end", 6000) == ({a: (4000, 6000), other: (3000, 6000)}, "")


# ---- 移到別的軌道、拖曳預覽 ----------------------------------------------------------------------------------------

def test_moving_clips_refuses_a_choice_that_is_no_longer_there(project):
    source, target = project.video_tracks[1], project.video_tracks[2]
    before = copy.deepcopy(project.video_tracks)
    for ids in ([], ["不見了"], [source.clips[0].id, "不見了"]):
        with pytest.raises(ValueError, match="所选片段已改变"):
            reassign_clips_command(project, source.id, target.id, ids, start=0)
    assert project.video_tracks == before


@pytest.mark.parametrize("main_first", [True, False])
def test_a_new_track_goes_under_the_others_but_never_under_the_main_picture(project, main_first):
    """主畫面在最底層時，新軌道最低只能放在它上面；使用者自己把別的軌道排到最底層時，就照使用者指定的位置。"""
    main = primary_video_track_id(project)
    if not main_first:
        project.video_tracks.insert(0, project.video_tracks.pop(1))
        for index, track in enumerate(project.video_tracks):
            track.z_index = index
    assert (project.video_tracks[0].id == main) is main_first
    order = [track.id for track in project.video_tracks]
    source = next(track for track in project.video_tracks if track.id != main and track.clips)
    clip = source.clips[0]
    reassign_clips_command(project, source.id, "", [clip.id], start=clip.timeline_in_ms, new_track_index=0).redo()
    made = next(track for track in project.video_tracks if clip.id in {item.id for item in track.clips})
    assert made.id not in order
    assert project.video_tracks.index(made) == (1 if main_first else 0)


def test_dragging_several_clips_shows_all_of_them_moving(project):
    track, sound = second_track(project), linked_lane(project, second_track(project))
    first, second = track.clips
    before = (places(project.video_tracks), places(project.audio_tracks))
    drag = dict(track_id=track.id, clip_id=first.id, mode="move", origin_in=first.timeline_in_ms, origin_out=first.timeline_out_ms,
                group_intervals={clip.id: (clip.timeline_in_ms, clip.timeline_out_ms) for clip in track.clips}, preview_in=first.timeline_in_ms + 700, preview_out=first.timeline_out_ms + 700)
    videos, audios, _groups, _sequence = preview_clip_edit(project, drag)
    assert places(videos)[track.id] == [(first.id, 10_700, 15_700), (second.id, 20_700, 25_700)]
    assert [row[1:] for row in places(audios)[sound.id]] == [(10_700, 15_700), (20_700, 25_700)]
    assert places(audios)[song_lane(project).id] == before[1][song_lane(project).id]
    assert (places(project.video_tracks), places(project.audio_tracks)) == before
    track.locked = True
    with pytest.raises(ValueError, match="锁定"):
        preview_clip_edit(project, drag)


# ---- 鎖定 --------------------------------------------------------------------------------------------------------

def test_a_locked_track_keeps_its_length_and_its_switch(project):
    track = second_track(project)
    clip = track.clips[0]
    trim_video_clip(project, track.id, clip.id, source_in_ms=500, source_out_ms=3000)
    set_video_clip_enabled(project, track.id, clip.id, False)
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.enabled) == (10_000, 12_500, False)
    for change in (lambda key: trim_video_clip(project, track.id, key, source_in_ms=0, source_out_ms=1000), lambda key: set_video_clip_enabled(project, track.id, key, True)):
        with pytest.raises(KeyError):
            change("不見了")
        track.locked = True
        with pytest.raises(ValueError, match="locked"):
            change(clip.id)
        track.locked = False
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.enabled) == (10_000, 12_500, False)


def test_ripple_over_locked_material_says_it_is_locked(project):
    """播放頭上只有鎖定的內容：說明是因為鎖定，不能當成空白處去刪。"""
    for track in project.video_tracks:
        track.clips = []
    for track in project.audio_tracks:
        track.clips = [clip for clip in track.clips if not clip.linked_video_clip_id]
    song = song_lane(project)
    assert places(project.audio_tracks)[song.id][0][1:] == (12_000, 20_000)
    assert resolve(project, 15_000, before=True).start == 12_000
    song.locked = True
    for point in (12_000, 15_000, 20_000):
        with pytest.raises(ValueError, match="锁定轨道保持原位"):
            resolve(project, point, before=True)


@pytest.mark.parametrize("independent", [True, False])
def test_the_whole_recording_does_not_come_back_onto_a_locked_picture(tmp_path, independent):
    from twobyteasr.timeline.studio_edit_commands import generate_edit_command, set_video_lock_command
    project = simple(tmp_path)
    generate_edit_command(project, [pick("a", 1000, 5000)]).redo()
    if independent:
        project.render_settings["_cue_domain"] = "timeline"
    set_video_lock_command(project, True).redo()
    before = places(project.video_tracks)
    with pytest.raises(ValueError, match="已锁定"):
        restore_full_sequence_command(project)
    assert places(project.video_tracks) == before


# ---- 刪除片段 ----------------------------------------------------------------------------------------------------

def test_deleting_clips_that_are_gone_deletes_nothing(project):
    track = second_track(project)
    before = copy.deepcopy((project.video_tracks, project.audio_tracks))
    for ids in ([], ["不見了"], [track.clips[0].id, "不見了"]):
        with pytest.raises(KeyError):
            DeleteTrackCommand(project, "video", track.id, clip_ids=ids)
    assert (project.video_tracks, project.audio_tracks) == before


@pytest.mark.parametrize("marks, after", [((30_000, 40_000), (None, None)), ((25_000, 40_000), (None, None)), ((20_000, 40_000), (20_000, 25_000)), ((1000, 2000), (1000, 2000))])
def test_the_marked_range_stays_inside_what_is_left(project, marks, after):
    """刪掉最長的軌道後時間軸變短：標記縮到新的結尾；整段都在外面就取消，不能留下長度為零的範圍。"""
    set_range(project, *marks)
    command = DeleteTrackCommand(project, "video", primary_video_track_id(project))
    command.redo()
    now = sequence_of(project)
    assert (now.in_point_ms, now.out_point_ms) == after
    command.undo()
    now = sequence_of(project)
    assert (now.in_point_ms, now.out_point_ms) == marks


# ---- 先前做過的決定 ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("start, end, same", [
    (10_000, 20_000, True), (15_000, 25_000, True), (15_001, 25_001, False), (5000, 15_000, True), (4999, 14_999, False),
    (20_000, 30_000, False), (0, 10_000, False), (30_000, 40_000, False), (12_000, 13_000, True), (0, 40_000, True)])
def test_a_choice_follows_only_the_same_moment_after_a_new_analysis(tmp_path, start, end, same):
    """重新分析後，重疊至少一半才算同一段；已忽略的那段不會讓別的片段跟著被忽略。"""
    project = simple(tmp_path)
    old = pick("舊", 10_000, 20_000, status="ignored", source_path=project.media.path)
    found, _command = after_new_analysis(project, [old], [pick("新", start, end, status="suggested")])
    if same:
        assert set(found) == {"舊"} and found["舊"].status == "ignored"
    else:
        assert found["新"].status == "suggested" and found["舊"].status == "ignored"


@pytest.mark.parametrize("kept", [None, "2026-01-01"])
def test_undoing_an_adopted_text_leaves_no_trace_of_the_review(kept):
    """採用建議後復原：原本沒有審核紀錄的，復原後也不能多出一筆空的。"""
    project = SubtitleProject(media=StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "原句"), StudioCue("b", 2000, 3000, "別句")])
    project.validate()
    project.studio_state.update(cue_statuses={"b": "done"}, review_confirmations={"b": "昨天"})
    if kept:
        project.studio_state["cue_statuses"]["a"] = "open"
        project.studio_state["review_confirmations"]["a"] = kept
    before = copy.deepcopy(project.studio_state)
    command = AdoptReviewCandidateCommand(project, "a", "改好的句子", "2026-12-26")
    for _round in range(2):
        command.redo()
        assert project.cues[0].text == "改好的句子"
        assert project.studio_state["cue_statuses"] == {"a": "done", "b": "done"} and project.studio_state["review_confirmations"] == {"a": "2026-12-26", "b": "昨天"}
        command.undo()
        assert project.cues[0].text == "原句"
        assert {key: project.studio_state[key] for key in ("cue_statuses", "review_confirmations")} == {key: before[key] for key in ("cue_statuses", "review_confirmations")}
