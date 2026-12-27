"""沒做完的步驟：每一項都要列出來、對到正確的字幕，重試過或已完成的不再重複要求；做過什麼也照實記下。"""
import copy

import pytest

from tests.test_stage_recovery import fixture
from tests.test_unfinished_steps_visible import _project, _report
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.recognition.processing_recovery import ACTIVE_KEYS, KEY, capture_unit, recover_units
from twobyteasr.storage import project_stage_history as history


def units(project, report, stage):
    return {unit["key"].split(":", 2)[2]: unit for unit in recover_units(project, report) if unit["stage"] == stage}


def fallback(index, start, end, **extra):
    return dict(event="grouping_api_fallback", batch_index=index, segment_start=start, segment_end=end, **extra)


def evidence(project):
    """每句字幕各有一段辨識原文。"""
    for cue in project.cues:
        cue.evidence_refs = [f"segment:{cue.id}"]
        project.asr_evidence[f"segment:{cue.id}"] = dict(text=cue.text, start_ms=cue.start_ms, end_ms=cue.end_ms)


def test_a_failed_batch_names_exactly_the_captions_it_covered():
    """只知道時間的失敗批次：那段時間裡的字幕全列，連最後一句也要；前後只碰到邊的不算。"""
    project = _project(4)
    evidence(project)
    report = _report()
    report["events"] = [fallback(3, 2.0, 7.5)]
    unit, = units(project, report, "grouping").values()
    assert unit["cue_ids"] == ["c1", "c2", "c3"] and unit["retryable"] and unit["key"] == "job:grouping:batch-3"
    assert unit["input"]["text"] == "第1条字幕第2条字幕第3条字幕"
    report["events"] = [fallback(3, 3.49, 6.01)]                       # 前後兩句各只碰到 10 毫秒
    unit, = units(project, report, "grouping").values()
    assert unit["cue_ids"] == ["c2"]


def test_two_failed_batches_are_two_tasks():
    project = _project(4)
    evidence(project)
    report = _report()
    report["events"] = [fallback(1, 0, 3.5), fallback(2, 4, 7.5)]
    found = units(project, report, "grouping")
    assert {key: unit["cue_ids"] for key, unit in found.items()} == {"batch-1": ["c0", "c1"], "batch-2": ["c2", "c3"]}


def test_a_whole_failed_translation_is_offered_in_the_order_it_is_spoken():
    """翻譯整步失敗時分批重試；每批都是時間上相連的一段，空白字幕不送。"""
    project = _project(90)
    project.cues[7].text = "  "
    project.cues.reverse()
    report = _report()
    report["events"] = [dict(event="subtitle_translation_failed")]
    found = units(project, report, "translation")
    expected = [f"c{number}" for number in range(90) if number != 7]
    assert [found[f"whole-{number}"]["cue_ids"] for number in (1, 2, 3)] == [expected[:40], expected[40:80], expected[80:]]


@pytest.mark.parametrize("status", ["completed", "completed_no_change", "proposals_pending", "applied", "removed"])
def test_a_finished_retry_is_not_asked_for_again(status):
    """重試做完的那一項維持「已完成」，連同它當時的結果。"""
    project, report = fixture()
    unit, = recover_units(project, report)
    done = {**copy.deepcopy(unit), "status": status, "reason": "當時的說明", "result": {"kept": 1}}
    project.generation_metadata[KEY] = {"units": {done["key"]: done}}
    again, = recover_units(project, report)
    assert again == done


def test_an_interrupted_retry_can_be_retried():
    """重試到一半程式就關了：再打開時顯示失敗、可以再試；正在做的那一項則保持進行中。"""
    project, report = fixture()
    unit, = recover_units(project, report)
    project.generation_metadata[KEY] = {"units": {unit["key"]: {**copy.deepcopy(unit), "status": "running"}}}
    after, = recover_units(project, report)
    assert after["status"] == "failed" and after["retryable"] and "中断" in after["reason"]
    ACTIVE_KEYS.add(unit["key"])
    try:
        assert recover_units(project, report)[0]["status"] == "running"
    finally:
        ACTIVE_KEYS.discard(unit["key"])


def test_a_new_failure_starts_as_failed():
    project, report = fixture()
    unit, = recover_units(project, report)
    assert unit["status"] == "failed" and unit["retryable"]


def test_the_same_sentence_said_twice_is_told_apart_by_its_time():
    """兩句內容一樣的失敗紀錄靠時間分辨；沒有時間就不能猜。"""
    project, report = fixture()
    first = project.asr_evidence["segment:67"]
    project.cues.append(StudioCue("again", 60000, 62000, "人工名", evidence_refs=["segment:90"]))
    project.asr_evidence["segment:90"] = {**copy.deepcopy(first), "start_ms": 60000, "end_ms": 62000}
    hint = report["review_items"][0]
    for seconds, expected in ((0, ["split-a", "split-b"]), (60.05, ["again"]), (60, ["again"])):
        hint["timestamp"] = seconds
        unit, = recover_units(project, report)
        assert unit["cue_ids"] == expected and unit["retryable"], seconds
    for unknown in (None, 30):
        hint["timestamp"] = unknown
        unit, = recover_units(project, report)
        assert unit["status"] == "blocked" and not unit["cue_ids"] and not unit["retryable"], unknown


def test_a_retry_sends_only_the_captions_that_belong_to_the_sentence():
    """被切成幾句的原文，重試時依時間接起來；隔壁只碰到一格的那一句不算，沒有共用原文的也不算。"""
    project, _report_ = fixture()
    unit = dict(evidence_refs=["segment:67"], source_range_ms=[0, 2000])
    project.cues = [StudioCue("next", 1990, 4000, "下一句", evidence_refs=["segment:67"]), project.cues[1], project.cues[0],
                    StudioCue("other", 500, 900, "別人插話", evidence_refs=["segment:69"])]
    captured = capture_unit(project, unit)
    assert [part["cue_id"] for part in captured["parts"]] == ["split-a", "split-b"]
    assert captured["text"] == "人工名第一句人工名第二句"
    assert [captured["text"][part["offset"]:part["offset"] + len(part["text"])] for part in captured["parts"]] == ["人工名第一句", "人工名第二句"]
    project.cues[0].start_ms = 1700                                     # 重疊得夠多，就真的是這一句的一部分
    assert [part["cue_id"] for part in capture_unit(project, unit)["parts"]] == ["split-a", "split-b", "next"]


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "_database", lambda: tmp_path / "history" / "stages.sqlite3")


@pytest.mark.parametrize("outcome", ["completed", "partial", "suggestion", "failed", "cancelled", "unchanged"])
def test_every_way_a_step_can_end_is_recorded_as_it_ended(ledger, outcome):
    history.record_stage("影片", "recognition", outcome, source="recognition_pipeline", done=3).result(timeout=5)
    assert history.recent_stages("影片").result(timeout=5) == [
        dict(stage="recognition", outcome=outcome, counts={"done": 3}, source="recognition_pipeline")]


def test_history_only_repeats_sources_it_knows(ledger):
    """來源只收固定的幾種名字：路徑或別的內容不會被記下，也不會被顯示。"""
    for source in ("C:/影片/私人.mp4", 7, None):
        history.record_stage("影片", "import", "completed", source=source, files=1).result(timeout=5)
    assert history.recent_stages("影片").result(timeout=5) == [dict(stage="import", outcome="completed", counts={"files": 1})] * 3


def test_reading_history_before_anything_was_done_creates_nothing(ledger, tmp_path):
    assert history.recent_stages("影片").result(timeout=5) == [] == history.latest_stages("影片").result(timeout=5)
    assert history.stage_page("影片").result(timeout=5) == ([], None)
    assert not (tmp_path / "history").exists()


def test_history_pages_join_up(ledger):
    for number in range(7):
        history.record_stage("影片", "export", "completed", number=number).result(timeout=5)
        history.record_stage("別的", "export", "failed", number=number).result(timeout=5)
    seen, cursor, pages = [], None, 0
    while pages == 0 or cursor is not None:
        rows, cursor = history.stage_page("影片", cursor, 3).result(timeout=5)
        seen += [row["counts"]["number"] for row in rows]
        pages += 1
    assert seen == [6, 5, 4, 3, 2, 1, 0] and pages == 3
