"""臨界的一格與剩下的東西：剛好拖到開頭、剛好接上的空隙、一樣長卻被改過的附件、句子以外的時間、
打不開的編輯框、不夠用的顯示記憶體、只記得「哪些查過了」的重查。"""
import copy
import gzip
from types import SimpleNamespace

import pytest

import subtitle_core as core
from tests.test_editor_draft_file_is_never_lost_or_revived import Editing, drafts, saved as save_draft  # noqa: F401  (fixture)
from tests.test_export_auto_acceleration import setup  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import needs_ffmpeg
from tests.test_optional_terminology_execution import context, cue, search_provider  # noqa: F401  (fixture)
from tests.test_recognition_evidence_is_never_lost_or_swapped import attachments, opened, payload, saved  # noqa: F401  (fixture)
from tests.test_waveform_clicks_set_the_right_times import desk  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


# ---- 時間軸 --------------------------------------------------------------------------------------

def test_a_caption_can_be_dragged_to_the_very_start_of_the_film(desk):  # noqa: F811
    desk.drag(2000, 1000, -50)
    (row,) = desk.saved
    assert (row["b"][0], row["b"][1]) == (0, 3000)


@pytest.mark.parametrize("removed, closes", [((500, 1200), True), ((1000, 1300), True), ((500, 1000), False), ((200, 700), False)],
                         ids=["reached into the gap", "filled the gap", "ended where the gap begins", "ended before"])
def test_deleting_a_track_only_closes_gaps_its_captions_really_filled(removed, closes):
    from twobyteasr.timeline.studio_track_delete import uncovered_display_edges
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=10_000), speakers=[StudioSpeaker("S1", "甲"), StudioSpeaker("S2", "乙")], cues=[
        StudioCue("left", 0, 1000, "前一句", "S1"), StudioCue("right", 1300, 2000, "後一句", "S1"), StudioCue("gone", *removed, "刪掉的", "S2")])
    p.validate()
    before = copy.deepcopy(p.to_dict()["cues"])
    edges = uncovered_display_edges(p, [cue for cue in p.cues if cue.id == "gone"], p.speakers[:1])
    assert list(edges) == (["left"] if closes else [])
    if closes:
        assert (edges["left"][0], edges["left"][2]) == (1000, 1300)
    assert p.to_dict()["cues"] == before, "只是計畫，還沒有動到字幕"


# ---- 附件與草稿 -----------------------------------------------------------------------------------

def test_a_changed_attachment_of_the_same_length_is_noticed(saved):  # noqa: F811
    blob, = attachments(saved.parent)
    good = gzip.decompress(blob.read_bytes())
    changed = good.replace("第7段".encode(), "第8段".encode(), 1)
    assert len(changed) == len(good) and changed != good
    blob.write_bytes(gzip.compress(changed))
    with pytest.raises(ValueError):
        opened(saved)


def test_a_draft_whose_editor_does_not_open_is_not_reported_as_restored(drafts):  # noqa: F811
    from twobyteasr.projects import editor_recovery
    save_draft(drafts, "a")
    row, = editor_recovery.candidates("p")
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=10_000), cues=[StudioCue("c", 0, 1000, "原句")], project_id="p")

    class Stuck(Editing):
        def _open_caption_editor(self, key, layer):
            """這一條目前不能編輯，編輯框沒有打開。"""
    assert editor_recovery.restore_into_editor(Editing(p), row) is True
    assert editor_recovery.restore_into_editor(Stuck(p), row) is False
    assert p.cues[0].text == "原句" and editor_recovery.candidates("p") == [row], "草稿還在，下次還能再試"


# ---- 辨識時間 -------------------------------------------------------------------------------------

def test_a_boundary_outside_the_real_sound_does_not_count_as_measured():
    """前後補的靜音是人工加的；落在那裡的字界是模型猜的，不能當成量到的時間。"""
    from twobyteasr import forced_alignment as fa
    from twobyteasr.recognition.alignment_measurements import decoded_units
    units = [fa.AlignUnit(word, n, n + 1, "word", n) for n, word in enumerate("甲乙丙丁")]
    real = dict(model_to_original_shift_ms=0, valid_original_samples=[16_000, 48_000])          # 1000–3000 毫秒才是真的聲音
    times = [1000, 1400, 1400, 1800, 1840, 2400, 2480, 2920]
    rows = decoded_units(units, (times, times, None), 0, 64_000, real, fa)
    assert [(row.start_basis, row.end_basis) for row in rows] == [("window_edge", "model"), ("model", "model"), ("model", "model"), ("model", "window_edge")]
    assert [(row.start_ms, row.end_ms) for row in rows] == list(zip(times[::2], times[1::2]))


def test_a_line_that_starts_before_its_sentence_is_cut_again():
    from twobyteasr.subtitle_rules.subtitle_fidelity import recover_final_content
    source = [SpeechSegment(1, 10.0, 12.0, "今天天气很好我们出去", 1.0, [], speaker="S01")]

    def lines(start):
        rows = [SubtitleCue(1, start, 11.0, "今天天气很好"), SubtitleCue(2, 11.0, 12.0, "我们出去")]
        for row in rows:
            row.speaker = "S01"
        return rows
    kept = recover_final_content([], lines(10.0), source, [], core)
    assert [(row.start, row.end, row.text) for row in kept] == [(10.0, 11.0, "今天天气很好"), (11.0, 12.0, "我们出去")]
    redone = recover_final_content([], lines(8.0), source, [], core)
    assert "".join(row.text for row in redone) == source[0].text
    assert all(9.8 <= row.start < row.end <= 12.05 for row in redone), "字幕不可以在還沒開口前兩秒就出現"


def test_lines_kept_for_review_are_all_listed_and_counted():
    from twobyteasr.recognition import last_good_result as kept
    rows = [SubtitleCue(n, n, n + 1, f"第{n}句") for n in range(1, 5)]
    kept.flag(rows[1], "数字对不上")
    kept.flag(rows[3], "时间对不上")
    listed = []
    legacy = SimpleNamespace(add_review_item=lambda at, category, reason, text, **more: listed.append((at, reason, text)))
    assert kept.report_flagged(rows, legacy) == 2
    assert listed == [(2, "数字对不上", "第2句"), (4, "时间对不上", "第4句")]
    assert kept.report_flagged(rows, legacy) == 0 and len(listed) == 2, "同一條不重複列"


# ---- 重查名詞 -------------------------------------------------------------------------------------

def test_a_name_search_retry_skips_what_was_already_checked(context, monkeypatch):  # noqa: F811
    """舊報告只記得哪些已經查過；重查只能查剩下的，不能全部重新付費。"""
    from twobyteasr.glossary import domain_terms
    _owner, calls = search_provider(context, monkeypatch, lambda ids: ({"checked_ids": ids, "unchecked_ids": [], "mappings": []}, True))
    for name, value in dict(load_glossary=[], load_verified_game_terms=[], load_content_context="測試", collect_stable_moss_term_candidates=[]).items():
        monkeypatch.setattr(domain_terms, name, lambda *_args, _value=value, **_more: _value)
    rows = [cue(1, "已核验"), cue(2, "失败术语"), cue(3, "已核验")]
    result = domain_terms.retry_pending_term_verification(rows, "素材", {"verified_ids": [1, 3]}, context[2])
    assert calls == [[2]] and result.checked_ids == {2}
    calls.clear()
    assert domain_terms.retry_pending_term_verification(rows, "素材", {"verified_ids": [1, 2, 3]}, context[2]).status == "not_run" and calls == []


def test_a_fallen_back_range_is_retried_on_exactly_its_captions():
    from twobyteasr.recognition.processing_recovery import recover_units
    p = SubtitleProject(StudioMedia("a.mp4", duration_ms=60_000), cues=[StudioCue(f"c{n}", n * 1000, n * 1000 + 900, f"第{n}句", evidence_refs=[f"segment:{n}"]) for n in range(10)],
                        asr_evidence={f"segment:{n}": dict(text=f"第{n}句", start_ms=n * 1000, end_ms=n * 1000 + 900) for n in range(10)}, generation_metadata=dict(job_id="j"))
    p.validate()
    report = dict(job_id="j", events=[dict(event="grouping_api_fallback", batch_index=2, segment_start=3.0, segment_end=5.9, category="timeout")])
    unit, = [unit for unit in recover_units(p, report) if unit["stage"] == "grouping"]
    assert unit["cue_ids"] == ["c3", "c4", "c5"] and unit["retryable"]


# ---- 匯出 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("free_mb, sessions", [(8192, 4), (1300, 3), (900, 2), (700, 1)])
def test_parallel_encoding_never_asks_for_more_than_the_card_can_hold(setup, free_mb, sessions):  # noqa: F811
    from twobyteasr.exports.parallel_export_policy import parallel_decision
    job, device = setup
    job.export_context = dict(native_windows=dict(width=1920, height=1080, runs=(), windows=()))
    device["free_vram_bytes"] = free_mb * 1024 ** 2
    assert parallel_decision(job, "ffmpeg")["segments"] == sessions


def test_reading_a_jianying_draft_only_reads_its_captions():
    import json
    from twobyteasr.exports import subtitle_formats_extra as extra
    rows = [extra.Row(1000, 2500, "第一句", "字幕"), extra.Row(3000, 4500, "第二句", "字幕")]
    draft = json.loads(extra.compile_jianying(rows, name="測試", fps=30)[0])
    draft["tracks"].insert(0, dict(type="video", name="", segments=[dict(material_id="影片", target_timerange=dict(start=0, duration=9_000_000))]))
    text = json.dumps(draft, ensure_ascii=False)
    assert extra.parse_jianying(text) == rows and extra.verify_rows("jianying", text, rows) == (2, [], True)


@needs_ffmpeg
def test_every_sound_format_is_tried_before_it_is_offered():
    from tests.test_a_film_made_in_parts_is_the_same_film import FFMPEG
    from twobyteasr.exports.audio_delivery import FORMATS, format_capabilities
    found = format_capabilities(FFMPEG)
    assert list(found) == list(FORMATS) and all(row["available"] or row["reason"] for row in found.values())
    assert found["wav"]["available"] and found["flac"]["available"]


@needs_ffmpeg
def test_parts_are_finished_while_nobody_pressed_cancel(tmp_path):
    import subprocess
    from tests.test_a_film_made_in_parts_is_the_same_film import FFMPEG
    from twobyteasr.exports.parallel_video_export import render_parallel_native
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=160x90:r=30:d=4", "-f", "lavfi", "-i", "sine=d=4", "-c:v", "libx264",
                    "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp_path / "a.mp4")], check=True, timeout=60)
    job = RenderJob(str(tmp_path / "a.mp4"), "", str(tmp_path / "out.mp4"),
                    RenderSettings(encoder="libx264", preset="ultrafast", quality_mode="crf", quality=20, width=160, height=90, fps=30, audio_codec="aac"),
                    start_seconds=0, duration_seconds=4, export_context=dict(parallel_segments=2))
    asked, reports = [], []
    assert render_parallel_native(FFMPEG, job, progress=reports.append, cancelled=lambda: bool(asked.append(1))) == (tmp_path / "out.mp4").resolve()
    counted = [int(row["frame"]) for row in reports if str(row.get("frame", "")).isdigit()]
    assert asked and max(counted) == 120, "進度不會超過全片的格數"
