"""一次動很多東西的操作（讀舊工程、整批貼上、刪整條軌道、整批改樣式）：只動該動的，順序不亂，復原後畫面也回到原樣。"""
import copy
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

from tests.test_a_copied_caption_is_complete_and_separate import app, by_id, paste, source  # noqa: F401  (fixture)
from tests.test_changing_many_captions_look_changes_only_that import film, look
from tests.test_track_solo_delete import project  # noqa: F401  (fixture)
from twobyteasr.caption_style.style_field_patch import style_fields_command
from twobyteasr.playback.audio_graph import capture_audio_graph, preview_audio_layers
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, ProjectValidationError, StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.timeline.caption_copy_command import capture_captions
from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand


# ---- 讀進來的聲音軌 ----------------------------------------------------------------------------------------------

def lane(**fields):
    clip = lambda name, start: AudioClip(name, "asset", 0, 1000, start, start + 1000)
    return AudioTrack("AX", "音樂", [clip("late", 6000), clip("first", 0), clip("middle", 3000)], **fields)


def test_an_audio_lane_from_an_older_file_is_put_in_order():
    """舊檔裡片段存放的順序、數字寫的開關、空的種類：讀進來都要變成正常的一條軌。"""
    track = lane(muted=1, soloed=0, locked=1, enabled=1, kind="", stream_ordinal=-7)
    track.validate()
    assert [clip.id for clip in track.clips] == ["first", "middle", "late"]
    assert (track.muted, track.soloed, track.locked, track.enabled) == (True, False, True, True)
    assert all(type(value) is bool for value in (track.muted, track.soloed, track.locked, track.enabled))
    assert track.kind == "audio" and track.stream_ordinal == -1


@pytest.mark.parametrize("ordinal", [0, 1])
def test_a_lane_only_follows_a_stream_when_it_belongs_to_a_picture(ordinal):
    alone, attached = lane(stream_ordinal=ordinal), lane(stream_ordinal=ordinal, linked_video_track_id="V1")
    alone.validate(), attached.validate()
    assert (alone.stream_ordinal, attached.stream_ordinal) == (-1, ordinal)


@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_broken_audio_lane_is_refused_wherever_the_fault_is(position):
    twice = lane()
    twice.clips[position].id = twice.clips[position - 1].id
    with pytest.raises(ProjectValidationError, match="duplicate audio clip id"):
        twice.validate()
    with pytest.raises(ProjectValidationError, match="invalid kind"):
        lane(kind="video").validate()


@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_clip_with_an_impossible_length_is_repaired_from_its_source(position):
    """時間軸長度與來源長度對不上的片段，讀進來時依來源長度算回來；其他片段不動。"""
    track = lane()
    track.clips[position].timeline_out_ms += 700
    track.validate()
    assert [(clip.id, clip.timeline_in_ms, clip.timeline_out_ms) for clip in track.clips] == [("first", 0, 1000), ("middle", 3000, 4000), ("late", 6000, 7000)]


# ---- 整批貼上 ----------------------------------------------------------------------------------------------------

def test_captions_pasted_in_any_order_sit_in_time_order():
    """貼上的內容不管記在剪貼簿裡的順序，放進去都依時間排；同一時間原有的字幕順序不變。"""
    work = source()
    payload = capture_captions(work, ["c3", "c5", "c6"])
    payload["rows"].reverse()
    others = [cue.id for cue in work.cues]
    _, copies = paste(work, payload, 7300)
    order = [(cue.start_ms, cue.end_ms, cue.id) for cue in work.cues]
    assert order == sorted(order) and [cue.id for cue in work.cues if cue.id in others] == others
    assert len(copies) == 3


def test_a_pasted_translation_joins_the_ones_already_there():
    """目的地已有自己的譯文時，貼上只多幾筆，原有的一筆都不動；復原後只拿掉貼上的。"""
    work = source()
    before = copy.deepcopy(work.generation_metadata.get("translations"))
    records = copy.deepcopy(work.generation_metadata.get("translation_records"))
    command, copies = paste(work, capture_captions(work, ["c3", "c5"]), 100_000)
    after = work.generation_metadata["translations"]
    assert {key: after[key] for key in before} == before and set(after) - set(before) == {cue.id for cue in copies}
    kept = work.generation_metadata["translation_records"]["records"]
    assert set(kept) >= set(before) and all(kept[key]["text"] == before[key] for key in before)
    command.undo()
    assert work.generation_metadata.get("translations") == before and work.generation_metadata.get("translation_records") == records


# ---- 刪整條軌道 --------------------------------------------------------------------------------------------------

def studio(project):
    timeline = WaveformTimeline()
    timeline.set_project(project)
    seen = SimpleNamespace(seek=[], drawn=[])
    page = SimpleNamespace(project=project, timeline=timeline, _defer_clip_edit_seek=False, select_cue=lambda *_: None, _seek=seen.seek.append,
                           ensure_active_subtitle_renderer=lambda reason: seen.drawn.append(reason))
    return page, seen


def test_deleting_a_track_clears_what_was_selected_on_it_and_undo_selects_it_again(project, app):
    """刪掉的軌道上選著的片段不能還算選著；復原後選取、隱藏與鎖定的說話人、播放頭都回到原來。"""
    page, seen = studio(project)
    timeline = page.timeline
    clip = next(track for track in project.video_tracks if track.id == "V2").clips[0].id
    timeline.selected_track_header, timeline.selected_video_track_id, timeline.selected_video_clip_id = ("video", "V2"), "V2", clip
    timeline.selected_segment_id, timeline.selected_segment_ids = clip, {clip}
    timeline.hidden_speakers, timeline.locked_speakers = {"S1"}, {"S2"}
    timeline.set_playhead(1500)
    command = DeleteTrackCommand(project, "video", "V2", page=page)
    command.redo()
    assert not timeline.selected_video_clip_id and not timeline.selected_segment_id and not timeline.selected_segment_ids and timeline.selected_track_header is None
    assert (timeline.playhead_ms, seen.seek[-1]) == (1500, 1.5) and len(seen.drawn) == 1
    command.undo()
    assert (timeline.selected_track_header, timeline.selected_video_clip_id, timeline.selected_segment_id, timeline.selected_segment_ids) == (("video", "V2"), clip, clip, {clip})
    assert (timeline.hidden_speakers, timeline.locked_speakers) == ({"S1"}, {"S2"})
    assert len(seen.drawn) == 2 and seen.seek[-1] == 1.5
    timeline.deleteLater()


def test_the_playhead_comes_back_inside_when_the_longest_track_goes(project, app):
    track = next(track for track in project.video_tracks if track.id == "V1")
    page, seen = studio(project)
    page.timeline.set_playhead(4500)
    command = DeleteTrackCommand(project, "video", "V1", page=page)
    command.redo()
    end = max(clip.timeline_out_ms for lane in (*project.video_tracks, *project.audio_tracks) for clip in lane.clips)
    assert end < 4500 and page.timeline.playhead_ms <= max(end, 2000) and seen.seek[-1] == page.timeline.playhead_ms / 1000
    command.undo()
    assert track.id in {lane.id for lane in project.video_tracks} and page.timeline.playhead_ms == 4500
    page.timeline.deleteLater()


def test_a_deleted_track_is_silent_at_once_and_heard_again_after_undo(project, app):
    heard = lambda: {layer["track_id"] for layer in preview_audio_layers(capture_audio_graph(project), 500)}
    before = heard()
    command = DeleteTrackCommand(project, "video", "V2")
    command.redo()
    assert heard() == before - {"V2"}
    command.undo()
    assert heard() == before


# ---- 整批改樣式 --------------------------------------------------------------------------------------------------

def test_the_same_change_twice_makes_no_extra_styles():
    """同一種改動分兩次做、或改完又改回來，工程裡不會越積越多用不到的樣式。"""
    work = film()
    sizes = []
    for size in (60, 61, 62, 60, 60):
        style_fields_command(work, ["a", "b", "c", "e"], {"font_size": size}).redo()
        sizes.append(len(work.styles))
        assert all(look(work)[name]["font_size"] == size for name in ("a", "b", "c", "e"))
        assert {cue.style_id for cue in work.cues} <= {style.id for style in work.styles}
    assert len(set(sizes)) == 1
    made = {style.id for style in work.styles if "-scope-" in style.id}
    assert made == {cue.style_id for cue in work.cues if "-scope-" in cue.style_id}


def test_a_style_still_used_by_the_last_caption_is_not_removed():
    """改前面幾句時，最後一句還在用的樣式要留著。"""
    work = film()
    style_fields_command(work, ["a", "e"], {"font_size": 60}).redo()
    last = work.cues[-1]
    assert last.id == "e"
    before = look(work)["e"]
    style_fields_command(work, ["a"], {"font_size": 90}).redo()
    assert last.style_id in {style.id for style in work.styles} and look(work)["e"] == before
