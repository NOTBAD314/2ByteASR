"""沒做完的工作：重試的範圍要對、重開後要接得上、模型只在真的一樣時才重用、等太久要說出來。"""
import copy
import json
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

import subtitle_core as core
from tests.test_helper_programs_always_give_an_answer_or_go_away import finish, lab, wait_gone  # noqa: F401
from tests.test_stage_recovery import fixture
from tests.test_unfinished_steps_visible import _project, _report
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.recognition import cache, delivery_checkpoint, processing_recovery, queue_process, task_journal
from twobyteasr.recognition import resident_worker as models
from twobyteasr.recognition.processing_recovery import KEY, capture_unit, effective_report, recover_units, refresh_completion_evidence
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.service import CancellationToken, RunOptions


def units(project, report, stage):
    return {unit["key"].split(":", 2)[2]: unit for unit in recover_units(project, report) if unit["stage"] == stage}


# ---------------------------------------------------------------- 重試的範圍

@pytest.mark.parametrize("by_id", [False, True])
def test_every_part_can_be_found_in_the_text_that_is_sent(by_id):
    """英文字幕之間要有空格；每一句在送出文字裡的位置也要跟著空格往後移。"""
    project, _ = fixture()
    project.generation_metadata["language"] = {"code": "en"}
    for cue, text in zip(project.cues, ("first line", "second line", "third")):
        cue.text, cue.evidence_refs = text, ["segment:67"]
    unit = dict(capture_by_id=True, cue_ids=[cue.id for cue in project.cues]) if by_id else dict(evidence_refs=["segment:67"], source_range_ms=[0, 3000])
    captured = capture_unit(project, unit)
    assert captured["text"] == "first line second line third"
    assert [captured["text"][part["offset"]:part["offset"] + len(part["text"])] for part in captured["parts"]] == ["first line", "second line", "third"]


@pytest.mark.parametrize("by_id", [False, True])
def test_two_people_talking_at_once_are_sent_in_the_order_they_began(by_id):
    project, _ = fixture()
    project.cues[0].end_ms = 2900                                               # 第一句一直講到最後，第二、三句在它中間
    for cue in project.cues:
        cue.evidence_refs = ["segment:67"]
    project.cues.reverse()
    unit = dict(capture_by_id=True, cue_ids=[cue.id for cue in project.cues]) if by_id else dict(evidence_refs=["segment:67"], source_range_ms=[0, 3000])
    assert [part["cue_id"] for part in capture_unit(project, unit)["parts"]] == ["split-a", "split-b", "success"]


def test_other_notes_in_the_project_are_not_failed_lines():
    """工程裡的其他紀錄（候選、說話人、壞掉的一筆）看起來再像，也不是失敗的字幕。"""
    project, report = fixture()
    report = dict(job_id="task-1")                                             # 舊報告沒有寫失敗的是哪幾句：只能看工程裡的紀錄
    project.asr_evidence["candidate:67"] = copy.deepcopy(project.asr_evidence["segment:67"])
    project.asr_evidence["segment:broken"] = None
    unit, = recover_units(project, report)
    assert unit["evidence_refs"] == ["segment:67"] and unit["cue_ids"] == ["split-a", "split-b"] and unit["retryable"]


def test_a_failed_line_is_found_by_the_words_that_were_sent():
    """送去校對的是整理過的文字，不是最早聽到的那句。"""
    project, report = fixture()
    detail = project.asr_evidence["segment:67"]["caption_arbitration"]["terminology_polish"]
    detail.update(input_text="整理過的句子", original_text="最早聽到的句子")
    project.asr_evidence["segment:90"] = dict(text="別句", start_ms=0, end_ms=2000, caption_arbitration=dict(terminology_polish=dict(input_text="別句", original_text="整理過的句子")))
    report["review_items"][0]["text"] = "整理過的句子"
    unit, = recover_units(project, report)
    assert unit["evidence_refs"] == ["segment:67"] and unit["retryable"]


def test_a_line_that_was_deleted_cannot_be_retried_and_says_so():
    project, report = fixture()
    project.studio_state["ai_sentence_refine"] = dict(failed_cue_ids=["success", "gone"], last_error="逾時")
    del project.cues[:2]
    polish, = units(project, report, "polish").values()
    assert polish["status"] == "blocked" and not polish["retryable"] and "缺少可确认" in polish["reason"]
    grouping = units(project, report, "grouping")
    assert (grouping["refine-success"]["status"], grouping["refine-success"]["retryable"], grouping["refine-success"]["reason"]) == ("failed", True, "逾時")
    gone = grouping["refine-gone"]
    assert gone["status"] == "blocked" and not gone["retryable"] and "已移除" in gone["reason"]


def test_a_translation_that_never_began_is_retried_in_the_order_of_the_film():
    project = _project(90)
    project.cues[5].end_ms = 170_000                                            # 一句很長的，結尾在很後面
    project.cues.reverse()
    project.cues[0].text = "   "                                                # 空白的不送
    report = dict(_report(), events=[dict(event="subtitle_translation_failed")])
    found = units(project, report, "translation")
    assert list(found) == ["whole-1", "whole-2", "whole-3"]
    assert [key for unit in found.values() for key in unit["cue_ids"]] == [f"c{number}" for number in range(89)]
    assert [len(unit["cue_ids"]) for unit in found.values()] == [40, 40, 9]


def test_an_old_failed_translation_without_details_asks_the_person_to_choose():
    report = dict(_report(), events=[dict(event="subtitle_translation", failed=3)])
    (name, unit), = units(_project(), report, "translation").items()
    assert name == "missing-input" and unit["status"] == "blocked" and not unit["retryable"]
    assert units(_project(), dict(_report(), events=[dict(event="subtitle_translation", failed=0)]), "translation") == {}


def finished(project, report):
    unit, = [unit for unit in recover_units(project, report) if unit["stage"] == "polish"]
    project.generation_metadata[KEY] = {"units": {unit["key"]: {**copy.deepcopy(unit), "status": "completed"}}}


def test_the_numbers_of_the_report_follow_a_finished_retry():
    project, report = fixture()
    report["polishing_summary"].update(success_ids=[70, 9], success_cues=2)
    before = effective_report(project, report)["polishing_summary"]
    assert (before["success_ids"], before["success_cues"], before["fallback_ids"], before["fallback_cues"]) == ([9, 70], 2, [69], 1)
    assert before["failure_categories"] == {"semantic_validation": 1} and before["failure_records"] == {"69": "semantic_validation"}
    finished(project, report)
    after = effective_report(project, report)["polishing_summary"]
    assert (after["success_ids"], after["success_cues"], after["fallback_ids"], after["fallback_cues"]) == ([9, 69, 70], 3, [], 0)
    assert report["polishing_summary"]["success_ids"] == [70, 9], "原來的報告不改"


def test_the_finished_page_is_worked_out_again_only_when_something_changed(monkeypatch):
    project, report = fixture()
    shown = dict(display_payload=copy.deepcopy(report))
    refresh_completion_evidence(project, shown)
    assert shown["stage_recovery"]["failed_tasks"] == 1
    counted = []
    real = processing_recovery.failure_summary
    monkeypatch.setattr(processing_recovery, "failure_summary", lambda *given: counted.append(1) or real(*given))
    refresh_completion_evidence(project, shown)
    assert counted == [], "什麼都沒變：六小時的字幕不該每次重畫都重算"
    finished(project, report)
    refresh_completion_evidence(project, shown)
    assert shown["stage_recovery"]["failed_tasks"] == 0 and shown["display_payload"]["polishing_summary"]["fallback_cues"] == 0
    assert shown["historical_payload"]["polishing_summary"]["fallback_cues"] == 1


# ---------------------------------------------------------------- 已付費的結果：什麼變了才要重做

def signature(monkeypatch, tmp_path, *, frozen, domain=True):
    from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
    context = RuntimeContext(task_language="zh", enable_domain_terms=domain)
    if frozen:
        context.glossary_snapshot = GlossarySnapshot((GlossaryLibrary("game", "遊戲", frozen, terms=(TermEntry("鹿克"),)),))
    with activate_runtime_context(context, legacy=core):
        return cache.cache_stage_signature("polished")


@pytest.mark.parametrize("name", ["LEARNED_TERMS_PATH", "GAME_PROFILES_PATH"])
def test_editing_the_word_list_during_a_task_does_not_throw_away_paid_answers(monkeypatch, tmp_path, name):
    """任務一開始就固定了詞庫：之後改詞庫檔，這個任務的結果仍然有效；換了詞庫版本才要重做。"""
    path = tmp_path / "words.json"
    path.write_text('{"games": {}}', "utf-8")
    for owner in (core, cache):
        monkeypatch.setattr(owner, name, str(path), raising=False)
    before = signature(monkeypatch, tmp_path, frozen="1"), signature(monkeypatch, tmp_path, frozen="")
    path.write_text('{"games": {}, "version": 2}', "utf-8")
    after = signature(monkeypatch, tmp_path, frozen="1"), signature(monkeypatch, tmp_path, frozen="")
    assert before[0] == after[0] and before[1] != after[1]
    assert signature(monkeypatch, tmp_path, frozen="2") != after[0]


@pytest.fixture
def stage(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "cache_stage_signature", lambda *_given, **_more: "signature-v1")
    with activate_runtime_context(RuntimeContext(), legacy=core):
        yield dict(identity="影片一", cache_dir=str(tmp_path))


def test_a_kept_answer_is_only_for_the_film_and_the_input_it_was_made_from(stage):
    cache.store_cached_stage_value("polished", stage, {"文字": 1}, extra_signature={"input": 1})
    valid = lambda **changes: cache.cached_stage_is_valid("polished", dict(stage, **changes), {"input": 1})
    assert valid() and not valid(identity="影片二") and not cache.cached_stage_is_valid("polished", stage, {"input": 2})
    made = []
    run = lambda where, given: cache.run_cached_stage("polished", where, lambda: made.append(1) or {"文字": 2}, extra_signature=given)
    assert run(stage, {"input": 1}) == {"文字": 1} and made == []
    assert run(dict(stage, identity="影片二"), {"input": 1}) == {"文字": 2} and made == [1]


def test_only_something_that_can_be_called_may_listen():
    for wrong in (None, "print", 3):
        with pytest.raises(TypeError):
            cache.add_run_event_observer(wrong)


# ---------------------------------------------------------------- 重開之後

def delivery(switches):
    context = RuntimeContext(task_language="ja")
    context.media_identity = {"fingerprint": "file-1"}
    context.asr_settings_snapshot = {"switches": dict(switches), "models": {}}
    return task_journal.digest(delivery_checkpoint.dependency(context))


def test_a_switch_left_as_it_always_was_does_not_ask_for_the_work_again():
    """舊任務裡還沒有這個開關：它的預設值和「沒有寫」是同一回事；真的改了才要重做。"""
    old = delivery({})
    assert delivery(dict(background_lyrics=True)) == old == delivery(dict(grouping_ai_editor=False))
    assert len({old, delivery(dict(background_lyrics=False)), delivery(dict(grouping_ai_editor=True))}) == 3


# ---------------------------------------------------------------- 留在記憶體裡的模型

def test_a_changed_program_or_another_limit_starts_a_new_one(lab, tmp_path):  # noqa: F811
    from twobyteasr.recognition.resident_worker import _identity
    script = lab.script()
    manifest = tmp_path / "work.json"
    def asked(**policy):
        manifest.write_text(json.dumps(dict(policy=dict(dict(batch_size=4, max_new_tokens=200), **policy), jobs=[dict(language="Chinese")])), "utf-8")
        return _identity([sys.executable, str(script), "--model", "same", "--device", "cpu", "--manifest", str(manifest)], 1, {})
    same = asked()
    assert asked() == same and same[1] is False
    assert len({same[0], asked(max_new_tokens=400)[0], asked(batch_size=8)[0], asked(language="Japanese")[0]}) == 4
    assert finish(lab.ask("ok:一", script=script))[0] == 0
    script.write_text(script.read_text("utf-8") + "\n# 更新過的程式\n", "utf-8")
    assert finish(lab.ask("ok:二", script=script))[0] == 0
    first, second = [pid for _, pid, _ in lab.runs()]
    assert first != second and wait_gone(first)


def test_cancelling_while_the_model_is_still_loading_does_not_wait_for_it(lab):  # noqa: F811
    class Cancelled(Exception):
        pass
    script = lab.script()
    script.write_text("import time\ntime.sleep(30)\n", "utf-8")
    begun = time.monotonic()
    def stop():
        if time.monotonic() - begun > .4:
            raise Cancelled
    with pytest.raises(Cancelled):
        lab.ask("ok:一", script=script, check=stop)
    assert time.monotonic() - begun < 6


def test_nothing_more_is_read_after_a_cancel(lab):  # noqa: F811
    """取消前已經送來、還沒讀的幾百行，不能在取消後又冒出來。"""
    script = lab.script()
    script.write_text(script.read_text("utf-8").replace('print("開始", flush=True)', '[print("行", number, flush=True) for number in range(100)]'), "utf-8")
    ticket = lab.ask("hang:長", script=script)
    assert ticket.stdout.readline().strip() == "行 0"
    time.sleep(.3)
    ticket.cancel_request()
    assert ticket.stdout.readline() == "" and list(ticket.stdout) == [] and ticket.poll() != 0


# ---------------------------------------------------------------- 等待時說的話

@pytest.mark.parametrize("seconds, said", [(-3, "0 秒"), (0, "0 秒"), (59.9, "59 秒"), (60, "1 分 00 秒"), (61, "1 分 01 秒"), (1805, "30 分 05 秒")])
def test_how_long_it_has_been_quiet(seconds, said):
    assert f"已 {said} 没有新进度" in queue_process.silence_notice(seconds, "") and "还没有收到任何进度" in queue_process.silence_notice(seconds, "")
    assert f"识别进程 {said} 没有任何进度" in queue_process.silence_error(seconds, "辨識第二段")


@pytest.mark.parametrize("kind, value, said", [("event", {"label": "辨識第二段"}, "辨識第二段"), ("event", {"label": None}, ""), ("event", "文字", ""), ("console", "  第一行\n  第二行 ", "第一行 第二行"), ("console", "長" * 90, "長" * 80), ("identity", {"label": "x"}, "")])
def test_the_last_step_is_named_in_a_few_words(kind, value, said):
    assert queue_process.activity_text(kind, value) == said


def test_a_quiet_wait_is_mentioned_now_and_then_not_all_the_time(tmp_path, monkeypatch):
    monkeypatch.setattr(task_journal, "task_root", lambda: tmp_path / "tasks")
    script = ("import json,sys,time;sys.stdin.readline();"
              "print(json.dumps(dict(kind='event',value=dict(kind='stage',timestamp='t',label='辨識第二段',stage_index=1,stage_total=2,payload={}))),flush=True);time.sleep(60)")
    monkeypatch.setattr(queue_process, "_command", lambda: [sys.executable, "-X", "utf8", "-c", script])
    for name, value in dict(SILENCE_NOTICE_SECONDS=.4, SILENCE_NOTICE_EVERY_SECONDS=1., SILENCE_LIMIT_SECONDS=2.6).items():
        monkeypatch.setattr(queue_process, name, value)
    lines = []
    with pytest.raises(RuntimeError, match="已停止"):
        queue_process.supervise(["a.wav"], RunOptions(job_id="quiet"), CancellationToken(), lambda _event: None, lambda text, *_level: lines.append(text))
    notices = [line for line in lines if "等待识别进程" in line]
    assert 1 <= len(notices) <= 3 and all("最后一步：辨識第二段" in line for line in notices)


def test_the_installed_program_starts_itself_as_the_worker(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert queue_process._command() == [sys.executable, "--recognition-queue-worker"]
    monkeypatch.setattr(sys, "frozen", False)
    command = queue_process._command()
    assert command[0] == sys.executable and command[-1] == "--recognition-queue-worker" and command[-2].endswith("quick_start.py")
