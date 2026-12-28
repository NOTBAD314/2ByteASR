"""失敗就要說失敗、超出範圍就要拒絕，而且長的一句分開處理時一個字都不能少。"""
import json
import sys
import time
from types import SimpleNamespace

import pytest

from tests.test_a_lock_holds_at_every_other_way_in import project, second_track, song_lane  # noqa: F401  (fixture)
from tests.test_studio_av_placement import app  # noqa: F401  (fixture)
from tests.test_unfinished_task_shows_only_verified_parts import task  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


# ---- 匯出 ------------------------------------------------------------------------------------------------

def test_a_sound_export_that_fails_is_never_called_done():
    from twobyteasr.exports.audio_delivery import run_audio_process
    with pytest.raises(RuntimeError, match="寫不進去"):
        run_audio_process([sys.executable, "-c", "import sys; sys.stderr.reconfigure(encoding='utf8'); sys.stderr.write('寫不進去\\n'); sys.exit(3)"])
    with pytest.raises(RuntimeError):
        run_audio_process([sys.executable, "-c", "raise SystemExit(1)"])
    assert run_audio_process([sys.executable, "-c", "pass"]) is None


def test_checking_the_encoders_stops_at_once_when_cancelled(monkeypatch):
    from twobyteasr.exports import studio_render
    begun = time.monotonic()
    with pytest.raises(InterruptedError):
        studio_render.probe_encoder_detail("不存在的程式", "libx264", cancelled=lambda: True)
    assert time.monotonic() - begun < 5


@pytest.mark.parametrize("spoil", [dict(end_ms=0), dict(text=7), dict(id="")], ids=["ends before it starts", "text is a number", "no id"])
def test_a_damaged_line_is_reported_instead_of_left_out(tmp_path, spoil):
    from twobyteasr.exports.export_consistency import SubtitleDataError
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    made = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[StudioCue("a", 0, 900, "好的一句"), StudioCue("b", 1000, 1900, "壞的一句")])
    made.validate()
    for name, value in spoil.items():
        setattr(made.cues[1], name, value)
    with pytest.raises(SubtitleDataError):
        export_subtitle_artifacts(made, tmp_path, "片", SubtitleExportOptions(frozenset({"srt"})))
    assert not list(tmp_path.rglob("*.srt"))


# ---- 素材範圍 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("start, end", [(5000, 5000), (6000, 4000), (-1, 4000), (0, 5001), (0, 6000)])
def test_adding_a_part_outside_the_clip_is_refused(project, tmp_path, start, end):  # noqa: F811
    from twobyteasr.timeline.source_selection import SourceSelection
    asset = next(asset for asset in project.media_pool if asset.display_name == "clip.mp4")
    asset.offline = False
    whole = SourceSelection(asset.asset_id, 0, 5000, "video", 0)
    whole.validate(project)
    with pytest.raises(ValueError, match="入出点"):
        SourceSelection(asset.asset_id, start, end, "video", 0).validate(project)


@pytest.mark.parametrize("value", [24.01, -60.01, float("nan"), float("inf"), -1000])
def test_the_volume_of_the_whole_film_stays_in_its_range(value):
    from twobyteasr.playback.project_loudness import project_gain_command, project_gain_db
    made = SubtitleProject(StudioMedia("", duration_ms=9000))
    with pytest.raises(ValueError):
        project_gain_command(made, value)
    for limit in (24, -60, 0):
        project_gain_command(made, limit).redo()
        assert project_gain_db(made) == limit


def test_nothing_that_can_move_is_said_so(project):  # noqa: F811
    from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
    lane = song_lane(project)
    lane.locked = True
    with pytest.raises(ValueError, match="没有可移动"):
        move_selection_command(project, ClipSelection(audio_ids={lane.clips[0].id}), 500)
    lane.locked = False
    with pytest.raises(ValueError, match="没有可移动"):
        move_selection_command(project, ClipSelection(audio_ids={"已經刪掉的一段"}), 500)


def test_putting_a_clip_over_the_middle_of_another_keeps_both_ends():
    """覆寫插入：被蓋住的那一段不見，前後兩端照原來的畫面留著，不能又多出一份。"""
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, overwrite_insert_segment
    before = EditSequence(source_path="主.mp4", segments=[VideoSegment("a", "主.mp4", 0, 10_000, 0, 10_000), VideoSegment("b", "主.mp4", 20_000, 30_000, 10_000, 20_000)])
    for at, length, expected in (
            (3000, 2000, [("主.mp4", 0, 3000, 0, 3000), ("別.mp4", 500, 2500, 3000, 5000), ("主.mp4", 5000, 10_000, 5000, 10_000), ("主.mp4", 20_000, 30_000, 10_000, 20_000)]),
            (8000, 4000, [("主.mp4", 0, 8000, 0, 8000), ("別.mp4", 500, 4500, 8000, 12_000), ("主.mp4", 22_000, 30_000, 12_000, 20_000)]),
            (10_000, 10_000, [("主.mp4", 0, 10_000, 0, 10_000), ("別.mp4", 500, 10_500, 10_000, 20_000)])):
        after = overwrite_insert_segment(before, at_ms=at, source_path="別.mp4", source_in_ms=500, source_out_ms=500 + length)
        assert [(row.source_path, row.source_in_ms, row.source_out_ms, row.timeline_in_ms, row.timeline_out_ms) for row in after.segments] == expected
        assert len({row.id for row in after.segments}) == len(after.segments)


@pytest.mark.parametrize("at, length", [(20, 5000), (10_020, 3000), (4980, 5000), (20, 9960), (0, 9990)])
def test_a_sliver_too_short_to_keep_never_brings_the_covered_part_back(at, length):
    """落點離剪接點不到一格：那一小條不留，被蓋住的畫面也不能整段跑回來。"""
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, overwrite_insert_segment
    before = EditSequence(source_path="主.mp4", segments=[VideoSegment("a", "主.mp4", 0, 10_000, 0, 10_000), VideoSegment("b", "主.mp4", 20_000, 30_000, 10_000, 20_000)])
    rows = overwrite_insert_segment(before, at_ms=at, source_path="別.mp4", source_in_ms=500, source_out_ms=500 + length).segments
    assert [(row.source_in_ms, row.source_out_ms) for row in rows if row.source_path == "別.mp4"] == [(500, 500 + length)]
    assert all(left.timeline_out_ms == right.timeline_in_ms for left, right in zip(rows, rows[1:]))
    covered = [(at, min(10_000, at + length)), (20_000 + max(0, at - 10_000), 20_000 + max(0, at + length - 10_000))]
    for row in rows:
        if row.source_path == "主.mp4":
            assert all(row.source_out_ms <= start or row.source_in_ms >= end for start, end in covered if start < end), (row, covered)


@pytest.mark.parametrize("source, found", [(0, "a"), (1, "b"), (20_000, "b"), (20_001, "c"), (50_000, "c"), (50_001, None)])
def test_the_next_part_that_still_shows_the_moment_is_found(source, found):
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
    from twobyteasr.timeline.studio_sequence_mapper import next_segment_after_source
    film = EditSequence(source_path="主.mp4", segments=[VideoSegment("a", "", 0, 1000, 0, 1000), VideoSegment("b", "", 20_000, 21_000, 1000, 2000), VideoSegment("c", "", 50_000, 51_000, 2000, 3000)])
    result = next_segment_after_source(film, source)
    assert (result.id if result else None) == found


# ---- 長句與譯文 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("language, text", [
    ("zh", "今天我們來看一下這個新的版本到底改了什麼，" * 30), ("en", "we are going to look at the new version today, " * 30),
    ("ja", "今日は新しいバージョンを見ていきます。" * 30)])
def test_a_very_long_line_is_handled_in_parts_without_losing_a_letter(language, text):
    from twobyteasr.subtitle_rules.sentence_refine_contract import boundary_candidates
    from twobyteasr.subtitle_rules.sentence_refine_ranges import RefineRange, request_windows
    text = text.strip()
    offered = boundary_candidates(text, language)
    offered = offered if isinstance(offered, dict) else {str(number): index for number, index in enumerate(offered)}
    cue = StudioCue("long", 0, 60_000, text)
    parts = request_windows([RefineRange(cue, (cue,), offered)], language, max_chars=200)
    assert len(parts) > 2 and "".join(part.cue.text for part in parts) == text
    assert max(len(part.cue.text) for part in parts) <= 200 and min(len(part.cue.text) for part in parts[:-1]) >= 100
    for part in parts:
        for index in part.candidates.values():
            assert 0 <= index < len(part.cue.text) - 1
    short = RefineRange(StudioCue("s", 0, 900, text[:20]), (), {})
    assert request_windows([short], language, max_chars=200) == [short]


def test_a_japanese_word_is_never_offered_as_a_place_to_cut():
    from twobyteasr.subtitle_rules.language_rules import japanese_phrase_spans
    from twobyteasr.subtitle_rules.sentence_refine_contract import boundary_candidates
    text = "今日は新しいバージョンを見ていきます"
    inside = {index for start, end, _kind in japanese_phrase_spans(text) for index in range(start + 1, end)}
    offered = boundary_candidates(text, "ja")
    offered = set(offered.values() if isinstance(offered, dict) else offered)
    assert inside and offered and not {index + 1 for index in offered} & inside


def test_the_line_a_part_came_from_is_named_with_its_words():
    """一句被切開後，兩半要說得出原句與原譯文，合回去時才拿得回來。"""
    from twobyteasr.subtitle_rules.subtitle_translation import _parent_entry
    record = dict(source_text="後半", text="", origin="ai", split_from=dict(cue_id="a", source_text="完整的原句", translation="the whole line", origin="manual"))
    assert _parent_entry("b", record) == dict(cue_id="a", source_text="完整的原句", translation="the whole line", origin="manual")
    assert _parent_entry("b", dict(source_text="自己", text="self", origin="ai")) == dict(cue_id="b", source_text="自己", translation="self", origin="ai")


def test_polishing_stopped_half_way_says_so():
    from tests.test_polishing_a_translation_never_loses_a_line import Editor, film, refine, texts
    stop = []
    editor = Editor(lambda step, body: stop.append(1) if step == "reflect" else None)
    result = refine(film(75), editor, workers=3, cancel_check=lambda: bool(stop))
    assert result.refine.cancelled and set(texts(result)) == set(range(75)) and not editor.of("polish")


# ---- 工作紀錄 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("owner, used", [("partial1", True), ("another", False), (None, False)])
def test_only_the_report_of_this_very_task_is_shown(task, tmp_path, owner, used):  # noqa: F811
    from twobyteasr.recognition.task_journal import read_record, report_payload
    running, _folder = task
    report = tmp_path / "report.json"
    report.write_text(json.dumps(dict(job_id=owner, review_items=[dict(message="報告裡的提醒")]), ensure_ascii=False), "utf-8")
    running.record["task"]["reports"] = [str(report)]
    running._save()
    assert ([row.get("message") for row in report_payload(running.path).get("review_items") or []] == ["報告裡的提醒"]) is used
    assert read_record(running.path)["job_id"] == "partial1"
