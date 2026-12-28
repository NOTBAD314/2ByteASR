"""貼上的字幕、匯出後的核對、獨奏與吸附、重試與存檔時的分塊：都要照工程現在真正的內容，不能照舊的或別條的。"""
import copy
import json
import random
from types import SimpleNamespace

import pytest

from tests.test_a_copied_caption_is_complete_and_separate import by_id, paste, source, words
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, AVTrackGroup, MediaAsset, StudioCue, StudioMedia, SubtitleProject,
                                                VideoClip, VideoTrack)
from twobyteasr.timeline.caption_copy_command import capture_captions


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 貼上的字幕 ---------------------------------------------------------------------------------------

def test_a_pasted_caption_keeps_its_words_in_step_when_moved_again():
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    p = source()
    heard = words(p, by_id(p, "c5"))
    _command, (new,) = paste(p, capture_captions(p, ["c5"]), 100_000)
    length = new.end_ms - new.start_ms
    assert heard and words(p, new) == heard
    for start in (130_000, 90_000):
        SetCueFieldsCommand(p, new.id, {"start_ms": start, "end_ms": start + length}, "字幕").redo()
        assert words(p, by_id(p, new.id)) == heard, "再搬一次，字和字幕的相對時間不能變"


@pytest.mark.parametrize("length", [300, 3000])
def test_a_caption_pasted_at_the_same_start_takes_its_place_by_its_end(length):
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("來源", 0, length, "短"), StudioCue("原有", 10_000, 11_000, "長"), StudioCue("後面", 20_000, 21_000, "尾")])
    p.validate()
    _command, (new,) = paste(p, capture_captions(p, ["來源"]), 10_000)
    assert [(cue.start_ms, cue.end_ms) for cue in p.cues] == sorted((cue.start_ms, cue.end_ms) for cue in p.cues)
    assert (p.cues.index(new) < p.cues.index(by_id(p, "原有"))) == (length < 1000)


# ---- 匯出後讀回來核對 ----------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["vtt", "bcc"])
def test_a_written_subtitle_file_with_a_wrong_time_is_reported(kind):
    from twobyteasr.exports import subtitle_formats_extra as extra
    rows = [extra.Row(1000, 2500, "第一句"), extra.Row(3000, 4500, "第二句")]
    write = dict(vtt=extra.compile_vtt, bcc=extra.compile_bcc)[kind]
    assert extra.verify_rows(kind, write(rows), rows) == (2, [], True)
    for wrong, field in ((extra.Row(3040, 4500, "第二句"), "timestamps"), (extra.Row(3000, 4460, "第二句"), "timestamps"), (extra.Row(3000, 4500, "別句"), "text")):
        count, found, readable = extra.verify_rows(kind, write([rows[0], wrong]), rows)
        assert (count, readable) == (2, True) and [(row["subtitle_number"], row["field"]) for row in found] == [(2, field)]
    count, found, _readable = extra.verify_rows(kind, write(rows[:1]), rows)
    assert count == 1 and [(row["subtitle_number"], row["field"]) for row in found] == [(2, "count")]


# ---- 獨奏與吸附 ---------------------------------------------------------------------------------------

def movie(linked):
    """一段影片和它自己的兩條聲音；第二條是同一個檔案裡的另一條音軌。"""
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=20_000, width=640, height=360))
    p.media_pool = [MediaAsset("a", "a.mp4", "a.mp4", duration_ms=20_000, video_metadata=dict(has_video=True, width=640, height=360, fps=25), audio_metadata=dict(has_audio=True))]
    p.video_tracks = [VideoTrack("V1", name="V1", clips=[VideoClip("v", "a", 0, 4000, 1000, 5000)])]
    p.audio_tracks = [AudioTrack("A1", name="A1", clips=[AudioClip("s1", "a", 0, 4000, 1000, 5000, linked_video_clip_id="v", link_group_id="g")]),
                      AudioTrack("A2", name="A2", stream_ordinal=1, clips=[AudioClip("s2", "a", 0, 4000, 1000, 5000, linked_video_clip_id="v")])]
    p.av_track_groups = [AVTrackGroup("g", "V1", "A1", linked=linked)]
    return p


@pytest.mark.parametrize("linked, listened", [(True, "V1"), (False, "A1")])
def test_solo_on_a_sound_track_only_stands_for_the_picture_while_they_are_linked(linked, listened):
    from twobyteasr.playback.audio_playback_graph import set_audio_track_solo, solo_track_ids
    p = movie(linked)
    set_audio_track_solo(p, "A1", True)
    assert p.studio_state["audio_solo_track_ids"] == [listened] and solo_track_ids(p) == {listened}
    set_audio_track_solo(p, "A1", False)
    assert p.studio_state["audio_solo_track_ids"] == [] and not solo_track_ids(p)


def test_a_dragged_film_does_not_stick_to_its_own_second_sound():
    """第二條音軌跟著畫面一起走，它原本的位置不能把正在拖的片段吸回去。"""
    from twobyteasr.timeline.studio_group_snap import snap_group_delta
    from twobyteasr.timeline.studio_selection import ClipSelection
    p = movie(True)
    assert snap_group_delta(p, ClipSelection(video_ids={"v"}), 20, playhead=15_000, threshold=100) == (20, None)
    delta, guide = snap_group_delta(p, ClipSelection(video_ids={"v"}), 20, playhead=1030, threshold=100)
    assert delta == 30 and guide is not None, "真的有東西可以對齊時照樣吸過去"


def test_what_plays_is_right_directly_after_cutting_and_undoing():
    """剪一刀時沿用先前算好的播放安排；沿用的結果要和重新算的一模一樣。"""
    from PySide6.QtGui import QUndoStack
    from twobyteasr.playback.playback_plan import PlaybackPlan, playback_plan
    from twobyteasr.timeline.razor_splice import RazorSplice
    from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
    p, stack = movie(True), QUndoStack()
    p.audio_tracks.pop()
    p.validate()
    ensure_independent_captions(p)

    def plays(plan):
        return [([(track.id, clip.id) for track, clip in plan.video_at(at)], [(row["clip_id"], row["audio_clip_id"], row["source_ms"]) for row in plan.audio_at(at)],
                 plan.next_video_boundary(at)) for at in range(0, 6000, 250)]

    def check(boundary):
        assert plays(playback_plan(p)) == plays(PlaybackPlan(p, 0)) and playback_plan(p).next_video_boundary(1500) == boundary
    check(5000)
    for at, boundary in ((3000, 3000), (4000, 3000), (2000, 2000)):
        command = playhead_edit_command(p, "split", at)
        assert isinstance(command, RazorSplice)
        stack.push(command)
        check(boundary)
    assert len(p.video_tracks[0].clips) == 4
    for boundary in (3000, 3000, 5000):
        stack.undo()
        check(boundary)


# ---- 對齊、重試、信任紀錄 -------------------------------------------------------------------------------

def test_words_measured_in_an_impossible_order_are_not_used():
    from tests.test_word_times_survive_a_bad_alignment import answer, three
    from twobyteasr.recognition.cue_forced_alignment import alignment_jobs, attach_results
    cues = three()
    jobs, runs = alignment_jobs(cues, language="English")
    rows = [answer(job) for job in jobs]
    rows[1]["segments"][0]["end_ms"] = rows[1]["segments"][1]["start_ms"] + 30          # 第一個字還沒講完，第二個字已經開始
    assert attach_results(cues, runs, dict(model="m", results=rows)) == 2
    assert cues[1].forced_alignment["segments"] == [] and cues[1].forced_alignment["degraded"] is True
    assert all(cue.forced_alignment["segments"] for cue in (cues[0], cues[2]))


@pytest.mark.parametrize("change", [dict(end_ms=2400), dict(start_ms=1100), dict(text="改過"), dict(speaker_id="S02"), None])
def test_a_retry_never_lands_on_a_caption_edited_meanwhile(change):
    from twobyteasr.recognition.processing_recovery import capture_unit, input_matches
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("a", 1000, 2500, "一", "S01"), StudioCue("b", 3000, 4000, "二", "S01")])
    p.validate()
    captured = capture_unit(p, dict(capture_by_id=True, cue_ids=["a"]))
    p.cues[1].text = "別句改了不相干"
    for name, value in (change or {}).items():
        setattr(p.cues[0], name, value)
    assert input_matches(p, captured) is (change is None)


def test_captions_that_start_together_are_retried_in_the_order_they_are_shown():
    from twobyteasr.recognition.processing_recovery import capture_unit
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue("z", 1000, 2000, "先說完", "S01"), StudioCue("a", 1000, 3000, "後說完", "S02")])
    p.validate()
    assert [part["cue_id"] for part in capture_unit(p, dict(capture_by_id=True, cue_ids=["a", "z"]))["parts"]] == ["z", "a"]


def test_a_retry_result_for_another_project_is_not_saved(tmp_path):
    from twobyteasr.projects.studio_project import save_project
    from twobyteasr.recognition.processing_recovery import save_unit_states
    p = SubtitleProject(StudioMedia("", duration_ms=60_000), cues=[StudioCue("a", 1000, 2500, "一", "S01")])
    p.validate()
    path = save_project(p, tmp_path / "a.2byteproj")
    before, metadata = path.read_bytes(), copy.deepcopy(p.generation_metadata)
    with pytest.raises(ValueError):
        save_unit_states(p, {}, [dict(key="k", project_id="另一個工程", status="completed")], path=path)
    assert path.read_bytes() == before and p.generation_metadata == metadata


def test_a_rule_keeps_its_record_when_the_series_is_saved_and_read_again():
    from dataclasses import asdict
    from twobyteasr.projects.series_store import RuleTrustRecord
    rule = RuleTrustRecord("alias:元神->原神", "元神", clean_streak=4, episode_ids=["e1", "e2"], graduated=True, declined=False, updated_at="2026-01-02T03:04:05+00:00")
    assert RuleTrustRecord.from_dict(json.loads(json.dumps(asdict(rule)))) == rule


def test_changing_a_few_rows_leaves_every_other_row_as_it_was():
    """逐字紀錄分塊保存；只改幾條時，只能動到那幾條。"""
    from twobyteasr.projects.studio_revisions import FrozenReceiptRows
    pick = random.Random(3)
    rows = {f"c{n}": dict(text=f"第{n}句", words=[dict(start_ms=n, end_ms=n + 5)]) for n in range(700)}
    kept = FrozenReceiptRows.capture(rows)
    for _round in range(8):
        now = copy.deepcopy(rows)
        changed = pick.sample(sorted(rows), 6)
        for key in changed[:3]:
            now[key]["text"] += "改"
        for key in changed[3:5]:
            del now[key]
        now[f"新{_round}"] = dict(text="新的", words=[])
        patched = kept.patch(now, [*changed, f"新{_round}"])
        assert patched.thaw() == now and patched.blocks == FrozenReceiptRows.capture(now).blocks
        assert kept.thaw() == rows, "先前的版本還要留給復原"
        rows, kept = now, patched
    assert kept.patch(rows, ["c5"]) is kept


# ---- 貼進來的詞 ---------------------------------------------------------------------------------------

def test_a_whole_sentence_before_a_list_is_not_a_category():
    from twobyteasr.glossary.glossary_words import read_words
    named = {word.target: word.category for word in read_words("武器：\n千古洑流\n苍鳞千嶂").words}
    assert len(named) == 2 and set(named.values()) == {"武器/装备"}
    loose = {word.target: word.category for word in read_words("这个版本新增加的武器名称如下：\n千古洑流\n苍鳞千嶂").words}
    assert set(named) <= set(loose) and all(loose[key] != "武器/装备" for key in named)
