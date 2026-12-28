"""付過費的辨識、採用過的建議、量到的時間與停頓：再用一次時內容、狀態、位置都要跟原本一致。"""
import copy
import json
from types import SimpleNamespace

import pytest

import subtitle_core as core
from tests.test_proofread_controls import review  # noqa: F401  (fixture)
from tests.test_stage9_cache_and_budget import context  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject


# ---- 付費辨識 --------------------------------------------------------------------------------------------

def flash_chunks(folder, sent, **options):
    import numpy as np
    from twobyteasr.providers import cloud_asr_jobs as jobs
    endpoint = dict(model=jobs.FLASH, provider="qwen31_flash", url="https://dashscope.aliyuncs.com/x", api_key="k", speaker_source="single")

    def caller(audio, endpoint, check):
        sent.append(len(audio))
        return dict(text="你好", segments=[dict(start=0., end=1., text="你好")], words=[])
    return jobs.transcribe_chunks(np.zeros(16000 * 2, dtype="float32"), endpoint, folder, caller=caller, **options)


def test_a_received_piece_is_used_even_if_its_marker_was_left_behind(tmp_path):
    """結果已經存好、「送出中」記號還沒刪掉時程式關掉了：再開啟要直接用那份結果，不擋、也不再付一次。"""
    sent = []
    first = flash_chunks(tmp_path, sent)
    saved, = tmp_path.rglob("chunk-*.json")
    saved.with_suffix(".pending").write_text(json.dumps(dict(state="dispatching", chunk=0)), "utf-8")
    assert flash_chunks(tmp_path, sent) == first and len(sent) == 1


def test_a_piece_that_was_sent_without_an_answer_is_not_sent_again_unasked(tmp_path):
    from twobyteasr.providers.cloud_asr_jobs import ASRProtocolError
    sent = []
    first = flash_chunks(tmp_path, sent)
    saved, = tmp_path.rglob("chunk-*.json")
    saved.with_suffix(".pending").write_text(json.dumps(dict(state="dispatching", chunk=0)), "utf-8")
    saved.unlink()
    with pytest.raises(ASRProtocolError) as refused:
        flash_chunks(tmp_path, sent)
    assert refused.value.category == "submission_uncertain" and len(sent) == 1
    assert flash_chunks(tmp_path, sent, restart_terminal=True) == first and len(sent) == 2


@pytest.mark.parametrize("hours, seconds", [(0.1, 3600), (1, 3600), (3, 38 * 200 + 120), (10, 124 * 200 + 120)])
def test_a_long_recording_gets_time_for_every_request_and_no_more(hours, seconds):
    from twobyteasr.providers import cloud_asr_jobs as jobs
    assert jobs.worker_timeout(jobs.FLASH, round(hours * 3600 * 16000)) == seconds


@pytest.mark.parametrize("field", ["identity", "signature", "dependency_hash", "schema"])
def test_a_saved_answer_that_belongs_to_something_else_is_asked_again(context, tmp_path, field):  # noqa: F811
    from twobyteasr.recognition.cache import run_cached_api_batch
    legacy, _ctx, cache = context
    asked = []

    def ask():
        asked.append(1)
        return [legacy.SubtitleCue(1, 0, 1, f"第{len(asked)}次的答案")]

    def run():
        return run_cached_api_batch("polished", cache, dict(text="原文"), ask, encoder=legacy.serialize_cues, decoder=legacy.deserialize_cues)[0].text
    assert (run(), run(), len(asked)) == ("第1次的答案", "第1次的答案", 1)
    saved, = (path for path in tmp_path.rglob("*.json") if path.parent.name == "polished")
    row = json.loads(saved.read_text("utf-8"))
    row[field] = "something else"
    saved.write_text(json.dumps(row, ensure_ascii=False), "utf-8")
    assert run() == "第2次的答案" and len(asked) == 2


@pytest.mark.parametrize("field", ["provider_fingerprint", "producer", "validation"])
def test_line_breaking_saved_by_something_else_is_not_taken_for_this_models(context, tmp_path, field):  # noqa: F811
    """AI 斷句的存檔要由同一個服務設定、由 AI、經過原文核對產生；少一樣就重新問。"""
    from twobyteasr.providers.asr_provider_snapshot import GroupedBatchResult
    from twobyteasr.recognition.cache import run_cached_api_batch
    legacy, active, cache = context
    asked = []

    def ask():
        asked.append(1)
        return GroupedBatchResult([legacy.SubtitleCue(1, 0, 1, "你好世界")], validated=True)

    def run():
        return run_cached_api_batch("grouped", cache, dict(content="你好世界"), ask, encoder=legacy.serialize_cues, decoder=legacy.deserialize_cues, provider_snapshot=active.provider_snapshot, validator=lambda rows: rows[0].text == "你好世界")
    run()
    assert run().cache_hit and len(asked) == 1
    saved, = (path for path in tmp_path.rglob("*.json") if path.parent.name == "grouped")
    row = json.loads(saved.read_text("utf-8"))
    assert row[field]
    row[field] = "something else"
    saved.write_text(json.dumps(row, ensure_ascii=False), "utf-8")
    assert not run().cache_hit and len(asked) == 2


# ---- 採用與復原 ------------------------------------------------------------------------------------------

def talk(*texts):
    made = SubtitleProject(StudioMedia("", duration_ms=20_000), cues=[StudioCue(key, n * 1000, n * 1000 + 900, text) for n, (key, text) in enumerate(zip("abcdef", texts))])
    made.validate()
    return made


@pytest.mark.parametrize("before", [None, ("todo", "2026-01-01")])
def test_adopting_a_suggestion_settles_the_question_and_undo_reopens_it(before):
    from twobyteasr.timeline.studio_commands import AdoptReviewCandidateCommand
    made = talk("原來的字", "別的一句")
    if before:
        made.studio_state["cue_statuses"], made.studio_state["review_confirmations"] = {"a": before[0]}, {"a": before[1]}
    state = lambda: (made.cues[0].text, (made.studio_state.get("cue_statuses") or {}).get("a"), (made.studio_state.get("review_confirmations") or {}).get("a"))
    start = state()
    command = AdoptReviewCandidateCommand(made, "a", "建議的字", "2026-12-26T10:00:00")
    command.redo()
    assert state() == ("建議的字", "done", "2026-12-26T10:00:00") and "b" not in made.studio_state["cue_statuses"]
    command.undo()
    assert state() == start == ("原來的字", *(before or (None, None)))
    command.redo()
    assert state() == ("建議的字", "done", "2026-12-26T10:00:00")


def test_a_repaired_ending_says_why_and_undo_takes_the_note_away():
    """收口兩個人交接的結尾：字幕記下原本的時間與原因；復原後時間和這筆記錄一起消失。"""
    from tests.test_display_handoff_policy import pair
    from twobyteasr.subtitle_rules.display_timing import project_display_tail_plan
    from twobyteasr.timeline.studio_commands import RepairDisplayHandoffsCommand
    made = pair()
    made.asr_evidence["a"]["moss_end"] = 34.0
    before = copy.deepcopy([row.transform for row in made.cues])
    command = RepairDisplayHandoffsCommand(made, *project_display_tail_plan(made))
    for _ in range(2):
        command.redo()
        note = made.cues[0].transform["display_handoff"]
        assert (note["base_display_interval_ms"], note["display_interval_ms"], note["successor_id"]) == ([32560, 34130], [32560, 34033], "in")
        assert "display_handoff" not in (made.cues[1].transform or {})
        command.undo()
        assert [row.transform for row in made.cues] == before


@pytest.mark.parametrize("pause, joined", [(None, True), (900, True), (1000, False), (1150, False), (1300, False), (1400, True)])
def test_a_gap_is_kept_only_where_the_speaker_really_paused(pause, joined):
    """兩條字幕相隔 0.3 秒：這段裡真的有停頓就留著空隙，沒有才接起來。"""
    from twobyteasr.subtitle_rules.timing import finish_display_handoffs
    rows = [core.SubtitleCue(1, 0., 1., "第一句", speaker="S00"), core.SubtitleCue(2, 1.3, 2., "第二句", speaker="S00")]
    finish_display_handoffs(rows, natural_pause_boundaries=() if pause is None else (pause,))
    assert (rows[0].end, rows[1].start) == (1.3 if joined else 1., 1.3)


def test_repeated_words_are_offered_for_cleanup_on_their_own_line(review):  # noqa: F811
    from twobyteasr.studio.studio_text_tools import TextOccurrence
    page, project = review
    page._add_stutter_issues(project, {"it", "then"}, {"then": [TextOccurrence("then", 6000, "那", "", (0, 1), source="stutter")], "it": [TextOccurrence("it", 3000, "它", "", (0, 1), source="merge_suspect")]})
    listed = {key: [(issue["kind"], tuple(issue["span"]), issue["original"]) for issue in page._by_id[key]["issues"]] for key in ("it", "then", "you")}
    assert listed == dict(it=[("merge", (0, 1), "它")], then=[("stutter", (0, 1), "那")], you=[("merge", (4, 6), "有点")])


# ---- 逐字位置 --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, spans, shown", [("行くぞ！", [(0, 2), (2, 3)], "行くぞ"), ("行く！ぞ", [(0, 2), (3, 4)], None)])
def test_every_exported_word_points_at_its_own_place_in_the_shown_text(text, spans, shown):
    """匯出的 JSON 調整標點後，每個字的位置要對到顯示出來的文字，最後一個字也一樣。"""
    from tests.test_bilingual_export import aligned_project
    from twobyteasr.exports import studio_subtitle_export as export
    from twobyteasr.recognition.cue_forced_alignment import evidence_row
    made = aligned_project()
    first = made.cues[0]
    first.text = text
    times = ((100, 420), (420, 700))
    segments = [dict(start_ms=a, end_ms=b, char_start=start, char_end=end, granularity="word", start_basis="boundary_peak", end_basis="boundary_peak") for (a, b), (start, end) in zip(times, spans)]
    made.asr_evidence["cue-align:" + first.id] = evidence_row(first.id, first.start_ms, first.end_ms, first.speaker_id, dict(text=text, model="Qwen3-ForcedAligner", status="ok", segments=segments))
    row = json.loads(export._compile_json(made))["cues"][0]
    assert row["original_text"] == text and row["text"] != text and shown in (None, row["text"])
    assert [row["text"][piece["text_char_start"]:piece["text_char_end"]] for piece in row["word_timing"]["pieces"]] == ["行く", "ぞ"]


def test_words_that_do_not_spell_the_line_prove_nothing():
    """逐字時間拼起來不是這句話時，換上詞庫寫法不能說「這個詞的發音時間已經確認」。"""
    from twobyteasr.glossary.terminology import Resolution, TermHit, remap_literal_words
    from twobyteasr.recognition.transcript_data import WordUnit
    fixed = Resolution("我用骨龙打", (TermHit(2, 4, "古龙", "骨龙", ("L",), "alias"),))
    words = [WordUnit(n * .2, n * .2 + .2, char, .9) for n, char in enumerate("我用古龙打")]
    mapped, proofs = remap_literal_words("我用古龙打", fixed, words, 0., 1.)
    assert [(round(row["audio_start"], 3), round(row["audio_end"], 3)) for row in proofs] == [(.4, .8)] and "".join(word.text for word in mapped) == "我用骨龙打"
    other = [WordUnit(n * .2, n * .2 + .2, char, .9) for n, char in enumerate("你用古城")]
    mapped, proofs = remap_literal_words("我用古龙打", fixed, other, 0., 1.)
    assert proofs == [] and "".join(word.text for word in mapped) == "我用骨龙打"
    assert all(0. <= word.start <= word.end <= 1. for word in mapped)
