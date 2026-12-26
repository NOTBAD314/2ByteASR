"""影片的長度就是檔案的長度，不會因為剪輯而改變；拖曳時看到的和放手後的一樣；採用審核建議可以完整復原。"""
import copy

import pytest

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from tests.test_locks_hold_for_every_edit import app, linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject, hydrate_media_contract, load_project, save_project
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, preview_clip_edit, reassign_clips_command, split_audio_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command

STRETCHED = pytest.mark.xfail(strict=True, raises=(AssertionError, pytest.fail.Exception), reason="已知缺陷：主影片在時間軸上的結尾比檔案長時（往後搬、複製、分開放），存檔會把素材長度改成時間軸的長度")


# ---- 影片長度 ----------------------------------------------------------------------------------------------------

def recording(tmp_path, length=10_000):
    path = tmp_path / "錄影.mp4"
    path.write_bytes(b"x")
    p = SubtitleProject(StudioMedia(str(path), duration_ms=length, width=640, height=360), cues=[StudioCue("a", 1000, 2000, "一句")])
    p.validate()
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    p.render_settings["_cue_domain"] = "timeline"
    return p


def reopened(p, tmp_path):
    return load_project(save_project(p, tmp_path / "工程"))


def trimmed(p):
    clip_edit_command(p, "V1", "trim", clip_id=p.video_tracks[0].clips[0].id, start=2000, end=7000).redo()


def moved_later(p):
    clip_edit_command(p, "V1", "move", clip_id=p.video_tracks[0].clips[0].id, start=4000).redo()


def copied_behind(p):
    copy_selection_command(p, ClipSelection(video_ids={p.video_tracks[0].clips[0].id}), 10_000).redo()


def parted(p):
    clip_edit_command(p, "V1", "split", clip_id=p.video_tracks[0].clips[0].id, time_ms=5000).redo()
    clip_edit_command(p, "V1", "move", clip_id=p.video_tracks[0].clips[1].id, start=8000).redo()


EDITS = [pytest.param(trimmed), pytest.param(moved_later, marks=STRETCHED), pytest.param(copied_behind, marks=STRETCHED), pytest.param(parted, marks=STRETCHED)]


@pytest.mark.parametrize("edit", EDITS)
def test_editing_and_saving_does_not_change_how_long_the_film_is(tmp_path, edit):
    p = recording(tmp_path)
    edit(p)
    before = [(clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) for clip in p.video_tracks[0].clips]
    again = reopened(p, tmp_path)
    assert [(clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) for clip in again.video_tracks[0].clips] == before
    assert (again.media.duration_ms, again.media_pool[0].duration_ms) == (10_000, 10_000)


@pytest.mark.parametrize("edit", EDITS)
def test_a_reopened_clip_cannot_be_pulled_past_the_end_of_its_file(tmp_path, edit):
    """影片只有十秒：不管之前怎麼剪，片段都不能拉到第十秒以後，那裡沒有畫面。"""
    p = recording(tmp_path)
    edit(p)
    again = reopened(p, tmp_path)
    track = again.video_tracks[0]
    clip = track.clips[-1]
    room = 10_000 - clip.source_out_ms
    with pytest.raises(ValueError, match="超出"):
        clip_edit_command(again, "V1", "trim", clip_id=clip.id, start=clip.timeline_in_ms, end=clip.timeline_out_ms + room + 1000)
    if room:
        clip_edit_command(again, "V1", "trim", clip_id=clip.id, start=clip.timeline_in_ms, end=clip.timeline_out_ms + room).redo()
        assert again.video_tracks[0].clips[-1].source_out_ms == 10_000


@STRETCHED
def test_reading_the_file_again_gives_its_real_length(tmp_path):
    p = recording(tmp_path)
    moved_later(p)
    p = reopened(p, tmp_path)
    hydrate_media_contract(p, dict(duration_ms=10_000, width=640, height=360, has_video=True, has_audio=True), source_path=p.media.path)
    assert (p.media.duration_ms, p.media_pool[0].duration_ms) == (10_000, 10_000)


def test_an_old_project_without_lengths_takes_them_from_its_only_piece(tmp_path):
    """很舊的工程沒有存影片長度，也有長度為零的段落：從剪輯段落補回來，從原本的起點往後算。"""
    path = tmp_path / "錄影.mp4"
    path.write_bytes(b"x")
    p = SubtitleProject(StudioMedia(str(path), duration_ms=8000), edit_sequence=dict(source_path="", source_duration_ms=0, segments=[
        dict(id="a", source_path=str(path), source_in_ms=500, source_out_ms=500, timeline_in_ms=300, timeline_out_ms=300)]))
    p.validate()
    row = p.edit_sequence["segments"][0]
    assert (row["source_in_ms"], row["source_out_ms"], row["timeline_in_ms"], row["timeline_out_ms"]) == (500, 8500, 300, 8300)
    assert p.edit_sequence["source_duration_ms"] == 8000 and p.edit_sequence["source_path"] == str(path)


# ---- 拖曳 --------------------------------------------------------------------------------------------------------

def places(tracks):
    return {track.id: [(clip.id, clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) for clip in track.clips] for track in tracks}


def in_order(tracks):
    return {name: sorted(rows, key=lambda row: row[3]) for name, rows in places(tracks).items()}


def dragging(p, track, clip, mode, start, end, *, group=(), **more):
    return dict(track_id=track.id, clip_id=clip.id, mode=mode, origin_in=clip.timeline_in_ms, origin_out=clip.timeline_out_ms, preview_in=start, preview_out=end,
                group_intervals={row.id: (row.timeline_in_ms, row.timeline_out_ms) for row in group}, **more)


@pytest.mark.parametrize("mode, start, end", [("move", 30_000, 35_000), ("move", 15_000, 20_000), ("trim", 11_000, 14_000)])
def test_what_is_seen_while_dragging_is_what_letting_go_gives(project, mode, start, end):  # noqa: F811
    """拖到另一段後面，順序也跟著換；畫面、聲音與主軌段落都和真的放手一樣，而且還沒放手時工程不變。"""
    track = second_track(project)
    clip = track.clips[0]
    before = copy.deepcopy((places(project.video_tracks), places(project.audio_tracks)))
    videos, audios, _groups, sequence = preview_clip_edit(project, dragging(project, track, clip, mode, start, end))
    assert (places(project.video_tracks), places(project.audio_tracks)) == before
    clip_edit_command(project, track.id, mode, clip_id=clip.id, **(dict(start=start) if mode == "move" else dict(start=start, end=end))).redo()
    assert places(videos) == places(project.video_tracks) and in_order(audios) == in_order(project.audio_tracks) != before[1]
    assert [vars(row) for row in sequence.segments] == [vars(row) for row in sequence_of(project).segments]


def test_dragging_the_main_picture_shows_its_own_part_of_the_file(project):  # noqa: F811
    main = project.video_tracks[0]
    clip = main.clips[0]
    _videos, _audios, _groups, sequence = preview_clip_edit(project, dragging(project, main, clip, "trim", 5000, 50_000))
    assert [(row.id, row.source_in_ms, row.source_out_ms, row.timeline_in_ms, row.timeline_out_ms) for row in sequence.segments] == [(clip.id, 5000, 50_000, 5000, 50_000)]


@pytest.mark.parametrize("grabbed", [0, 1])
def test_dragging_a_group_to_another_track_keeps_its_spacing(project, grabbed):  # noqa: F811
    """抓著其中一段把兩段一起拖到別的軌：不管抓哪一段，兩段的間隔不變，抓著的那段在游標的位置。"""
    track, other = second_track(project), project.video_tracks[2]
    clip = track.clips[grabbed]
    target = clip.timeline_in_ms + 3000
    shown = places(preview_clip_edit(project, dragging(project, track, clip, "move", target, target + 5000, group=track.clips, target_track_id=other.id))[0])
    assert shown[other.id] == [(row.id, 0, 5000, at, at + 5000) for row, at in zip(track.clips, (13_000, 23_000))] and not shown.get(track.id)


@pytest.mark.parametrize("grabbed, start, fine", [(1, 9999, False), (1, 10_000, True), (0, 0, True), (0, -1, False)])
def test_dragging_a_group_above_every_track_is_checked_before_letting_go(project, grabbed, start, fine):  # noqa: F811
    """拖到最上面會新增一軌：最前面那一段會跑到時間 0 以前時，放手前就要說不行。"""
    track = second_track(project)
    clip = track.clips[grabbed]
    drag = dragging(project, track, clip, "move", start, start + 5000, group=track.clips, new_track_index=3)
    before = copy.deepcopy((places(project.video_tracks), places(project.audio_tracks)))
    if fine:
        assert preview_clip_edit(project, drag) is None
    else:
        with pytest.raises(ValueError, match="负时间"):
            preview_clip_edit(project, drag)
    assert (places(project.video_tracks), places(project.audio_tracks)) == before


@pytest.mark.parametrize("place, order", [(0, ["V1", "新", "second", "third"]), (1, ["V1", "新", "second", "third"]), (2, ["V1", "second", "新", "third"]), (99, ["V1", "second", "third", "新"])])
def test_a_new_track_is_made_where_it_was_dropped(project, place, order):  # noqa: F811
    """新軌插在放開的地方；主影片永遠在最下面；疊放的順序就是軌道的順序，不會重複。"""
    names = {track.id: name for track, name in zip(project.video_tracks, ("V1", "second", "third"))}
    track = second_track(project)
    reassign_clips_command(project, track.id, "", [track.clips[0].id], start=30_000, new_track_index=place).redo()
    assert [names.get(row.id, "新") for row in project.video_tracks] == order and [row.z_index for row in project.video_tracks] == [0, 1, 2, 3]
    made = next(row for row in project.video_tracks if row.id not in names)
    assert [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in made.clips] == [(30_000, 35_000)]


# ---- 切開音樂 ----------------------------------------------------------------------------------------------------

def test_music_cut_twice_stays_in_order_and_whole(project):  # noqa: F811
    song = song_lane(project)
    name = song.clips[0].id
    split_audio_command(project, song.id, name, 17_000).redo()
    split_audio_command(project, song.id, name, 14_000).redo()
    lane = next(track for track in project.audio_tracks if track.id == song.id)
    assert [(clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms) for clip in lane.clips] == [(0, 2000, 12_000, 14_000), (2000, 5000, 14_000, 17_000), (5000, 8000, 17_000, 20_000)]
    assert len({clip.id for clip in lane.clips}) == 3
    lane.locked = True
    with pytest.raises(ValueError, match="已锁定"):
        split_audio_command(project, song.id, name, 13_000)


# ---- 採用審核建議 ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("statuses, confirmations", [({}, {}), (dict(a="open", b="done"), dict(a="昨天", b="前天")), (dict(a="open"), {}), ({}, dict(a="昨天"))])
def test_accepting_a_suggestion_marks_the_line_done_and_undo_takes_all_of_it_back(statuses, confirmations):
    from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "原文"), StudioCue("b", 1000, 2000, "別句")])
    p.studio_state["cue_statuses"], p.studio_state["review_confirmations"] = dict(statuses), dict(confirmations)
    told = []
    command = AdoptReviewCandidateCommand(p, "a", "改好", "今天", text_applied=told.append)
    for _ in range(2):
        command.redo()
        assert p.cues[0].text == "改好" and p.studio_state["cue_statuses"] == {**statuses, "a": "done"} and p.studio_state["review_confirmations"] == {**confirmations, "a": "今天"}
        command.undo()
        assert p.cues[0].text == "原文" and p.studio_state["cue_statuses"] == statuses and p.studio_state["review_confirmations"] == confirmations
    assert told == ["改好", "原文"] * 2


def test_accepting_only_the_text_leaves_the_line_for_review():
    from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "原文")])
    p.studio_state["cue_statuses"] = {"a": "open"}
    command = AdoptReviewCandidateCommand(p, "a", "改好", "今天", resolve_review=False)
    command.redo()
    assert p.cues[0].text == "改好" and p.studio_state["cue_statuses"] == {"a": "open"} and "review_confirmations" not in p.studio_state
    command.undo()
    assert p.cues[0].text == "原文" and p.studio_state["cue_statuses"] == {"a": "open"}


# ---- 整批移動字幕 ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("offset, expected", [
    (500, [(500, 1500), (2500, 3500), (8500, 9000)]), (-1000, [(0, 1000), (1000, 2000), (7000, 8000)]), (-1500, [(0, 1000), (500, 1500), (6500, 7500)]), (1000, [(1000, 2000), (3000, 4000), (8000, 9000)])])
def test_moving_lines_together_keeps_them_inside_the_film(offset, expected):
    """往前推到開頭以前、往後推到片尾以外的部分截掉；整句都在外面的那句留在原位，不會變成零長度。"""
    from twobyteasr.timeline.studio_commands import set_cues_timing_offset_command
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=9000), cues=[StudioCue("a", 0, 1000, "一"), StudioCue("b", 2000, 3000, "二"), StudioCue("c", 8000, 9000, "三")])
    command = set_cues_timing_offset_command(p, ["a", "b", "c"], offset)
    command.redo()
    assert [(cue.start_ms, cue.end_ms) for cue in p.cues] == expected
    command.undo()
    assert [(cue.start_ms, cue.end_ms) for cue in p.cues] == [(0, 1000), (2000, 3000), (8000, 9000)]
