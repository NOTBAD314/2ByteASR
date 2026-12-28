"""某一步失敗時保住結果：文字一個不少、時間合理、順序正確、該確認的列得出來；失敗原因講得清楚。"""
import copy
import json
import math
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401  載入順序
from twobyteasr.recognition import last_good_result as kept
from twobyteasr.recognition import structured_failure
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue


class Log:
    """辨識流程交給這一步的東西：待確認清單、執行紀錄、比對文字有沒有少。"""

    def __init__(self, lost=()):
        self.items, self.events, self.lost = [], [], lost

    def add_review_item(self, start, category, detail, text="", **more):
        self.items.append(dict(start=start, category=category, detail=detail, text=text, **more))

    def record_run_event(self, name, **more):
        self.events.append(dict(event=name, **more))

    def final_text_conservation_differences(self, _cues, _segments):
        if isinstance(self.lost, Exception):
            raise self.lost
        return self.lost


def spoken(number, start, end, text, speaker="S01"):
    return SpeechSegment(number, start, end, text, .9, [], speaker=speaker)


def line(number, start, end, text, *times, speaker="S01"):
    cue = SubtitleCue(number, start, end, text, False, speaker)
    cue.source_spans = [dict(source_id=1, source_time=list(pair)) for pair in times]
    return cue


def broken():
    raise ValueError("這一步壞了")


def flat(cues):
    return [(cue.cue_id, cue.start, cue.end, cue.text) for cue in cues]


# ---------------------------------------------------------------- 退回辨識出的原句

def test_recognised_sentences_come_in_the_order_they_were_said():
    rows = [spoken(3, 4.0, 5.0, "第三句"), spoken(1, 0.0, 1.0, "第一句"), spoken(4, 6.0, 7.0, "，。…"), spoken(2, 2.0, 3.5, "第二句", speaker=""), spoken(5, 2.0, 2.5, "同時的短句")]
    cues = kept.recognized_lines(rows)
    assert flat(cues) == [(1, 0.0, 1.0, "第一句"), (2, 2.0, 2.5, "同時的短句"), (3, 2.0, 3.5, "第二句"), (4, 4.0, 5.0, "第三句")]
    assert cues[2].speaker == "S00" and cues[0].speaker == "S01"
    span = cues[2].source_spans[0]
    assert (span["source_id"], span["char_start"], span["char_end"], span["raw_text"], span["source_time"]) == (2, 0, 3, "第二句", [2.0, 3.5])


@pytest.mark.parametrize("text, words", [("你好", True), ("a", True), ("7", True), ("，。…", False), ("", False), (None, False), ("  ", False), ("…啊", True)])
def test_only_marks_are_not_words(text, words):
    assert kept.has_words(text) is words


# ---------------------------------------------------------------- 不合理的時間

@pytest.mark.parametrize("start, end, length, fine", [
    (0.0, 1.0, None, True), (1.0, 1.0, None, False), (2.0, 1.0, None, False), (-.1, 1.0, None, False), (math.nan, 1.0, None, False), (0.0, math.inf, None, False),
    (9.0, 9.5, 10.0, True), (10.0, 11.0, 10.0, False), (9.999, 11.0, 10.0, True)])
def test_a_caption_must_begin_before_it_ends_and_inside_the_file(start, end, length, fine):
    assert kept.legal_times(line(1, start, end, "字"), length) is fine


def test_impossible_times_are_replaced_by_the_sentences_own():
    good, over, slightly, turned, nowhere, late = (line(1, 0.0, 1.0, "好的"), line(2, 8.0, 12.0, "太長"), line(3, 9.0, 10.05, "多一點"), line(4, 5.0, 4.0, "顛倒", (3.0, 3.5), (3.6, 4.5)),
                                                   line(5, math.nan, math.nan, "沒有時間"), line(6, 30.0, 31.0, "在檔案後面"))
    changed = kept.repair_times([good, over, slightly, turned, nowhere, late], 10.0, 25)
    assert [cue.text for cue in changed] == ["太長", "顛倒", "沒有時間", "在檔案後面"]
    assert (good.start, good.end) == (0.0, 1.0) and (over.start, over.end) == (8.0, 10.0) and slightly.end == 10.0
    assert (turned.start, turned.end) == (3.0, 4.5) and (nowhere.start, nowhere.end) == (0.0, pytest.approx(.04))
    assert late.start == pytest.approx(9.96) and late.end == pytest.approx(10.0)
    odd = line(7, 2.0, 1.0, "只有一個時間", ("x", 5.0, math.inf))
    kept.repair_times([odd], None, 0)
    assert (odd.start, odd.end) == (5.0, pytest.approx(5 + 1 / 30))                              # 至少看得到一格


# ---------------------------------------------------------------- 最後整理時間失敗

def test_captions_from_the_step_before_are_delivered_in_order_and_flagged():
    before = [line(7, 4.0, 5.0, "後面"), line(8, 3.0, 2.0, "壞的", (1.0, 2.0)), line(9, 0.0, .5, "前面")]
    original, log = copy.deepcopy(before), Log()
    result = kept.finalized(broken, before, [spoken(1, 0.0, 5.0, "前面壞的後面")], log, audio_seconds=10.0)
    assert flat(result) == [(1, 0.0, .5, "前面"), (2, 1.0, 2.0, "壞的"), (3, 4.0, 5.0, "後面")]
    assert flat(before) == flat(original)                                                      # 交進來的那份沒有被動到
    flagged, whole = log.items
    assert (flagged["start"], flagged["text"], flagged["cue_id"], flagged["category"]) == (1.0, "壞的", 2, kept.CHECK)
    assert whole["start"] == 0.0 and "断句后的字幕" in whole["detail"] and not any(hasattr(cue, "kept_unchecked") for cue in result)
    assert log.events[0]["basis"] == "grouped" and log.events[0]["cues"] == 3 and log.events[0]["repaired_times"] == 1 and "這一步壞了" in log.events[0]["error"]


@pytest.mark.parametrize("lost", [["少了字"], RuntimeError("比不出來")], ids=["words are missing", "cannot be compared"])
def test_when_words_are_missing_the_recognised_sentences_are_used(lost):
    log = Log(lost)
    result = kept.finalized(broken, [line(1, 0.0, 1.0, "少")], [spoken(1, 0.0, 1.0, "少了字"), spoken(2, 2.0, 3.0, "第二句")], log)
    assert [cue.text for cue in result] == ["少了字", "第二句"] and "识别出的原句" in log.items[-1]["detail"] and log.events[0]["basis"] == "recognized_lines"


def test_a_step_that_works_is_used_and_nothing_to_keep_is_an_error():
    log = Log()
    done = [line(1, 0.0, 1.0, "完成")]
    assert kept.finalized(lambda: done, [line(1, 0.0, 9.0, "之前")], [], log) is done and not log.items and not log.events
    with pytest.raises(ValueError):
        kept.finalized(broken, [], [], log)
    assert [cue.text for cue in kept.finalized(broken, [line(1, 0.0, 1.0, "之前")], [], log)] == ["之前"]


# ---------------------------------------------------------------- 斷句整個失敗：可以重試的範圍

def test_every_sentence_can_be_asked_again_in_small_parts():
    rows = [spoken(number, float(number), number + .5, f"第{number}句") for number in range(1, 96)]
    context, log = SimpleNamespace(grouping_pending=[dict(batch_id="earlier")]), Log()

    def fail_after_noting():
        context.grouping_pending.append(dict(batch_id="half done"))
        raise ValueError("斷句壞了")
    result = kept.grouped(fail_after_noting, list(reversed(rows)), log, context, True)
    assert [cue.text for cue in result] == [row.text for row in rows]
    parts = context.grouping_pending[1:]
    assert context.grouping_pending[0] == dict(batch_id="earlier") and parts == result.pending_ranges
    assert [len(part["source_segment_ids"]) for part in parts] == [40, 40, 15] and [identity for part in parts for identity in part["source_segment_ids"]] == list(range(1, 96))
    assert [(part["start"], part["end"]) for part in parts] == [(1.0, 40.5), (41.0, 80.5), (81.0, 95.5)] and len({part["batch_id"] for part in parts}) == 3
    assert log.items[0]["category"] == kept.GROUPING

    context, log = SimpleNamespace(grouping_pending=[]), Log()
    result = kept.grouped(broken, rows, log, context, False)
    assert len(result) == 95 and context.grouping_pending == [] and not getattr(result, "pending_ranges", None)


def test_no_captions_for_real_words_counts_as_a_failure():
    context, log = SimpleNamespace(grouping_pending=[]), Log()
    assert [cue.text for cue in kept.grouped(lambda: [], [spoken(1, 0.0, 1.0, "有字")], log, context, False)] == ["有字"] and log.events
    log = Log()
    assert kept.grouped(lambda: [], [spoken(1, 0.0, 1.0, "…")], log, context, False) == [] and not log.events


# ---------------------------------------------------------------- 可有可無的改善失敗：完全回到之前

def test_an_improvement_that_fails_leaves_no_trace():
    cues = [line(1, 0.0, 1.0, "一"), line(2, 1.0, 2.0, "二")]
    first, before, log = cues[0], [copy.deepcopy(vars(cue)) for cue in cues], Log()

    def half_way():
        cues[0].text, cues[0].added = "改了一半", True
        del cues[1].text
        cues.pop()
        cues.append(line(9, 5.0, 6.0, "多出來"))
        raise ValueError("壞了")
    assert kept.optional(half_way, cues, log, step="polish", category="字幕待确认", detail="請檢查", default="沒有") == "沒有"
    assert [vars(cue) for cue in cues] == before and cues[0] is first
    assert log.items[0]["detail"] == "請檢查" and log.events[0]["step"] == "polish" and log.events[0]["cues"] == 2
    log = Log()
    assert kept.optional(broken, None, log, step="x") is None and not log.items and log.events[0]["cues"] == 0
    assert kept.optional(lambda: 5, cues, log, step="y") == 5


# ---------------------------------------------------------------- AI 回覆格式錯誤：說得出錯在哪裡，只補一個漏掉的括號

SHAPE = {"type": "object", "required": ["cues"], "additionalProperties": False,
         "properties": {"cues": {"type": "array", "maxItems": 2, "items": {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}, "text": {"type": "string", "maxLength": 3}}}}}}


def test_a_broken_reply_says_where_it_broke():
    text = '{"cues": [\n{"id": 1, "text": "字幕" oops}]}'
    found = structured_failure.diagnose(text, SHAPE)
    at = text.index("oops")
    assert found["character_offset"] == at and found["utf8_byte_offset"] == len(text[:at].encode()) == at + 4 and (found["line"], found["column"]) == (2, at - text.index("\n"))
    assert found["characters"] == len(text) and found["utf8_bytes"] == len(text.encode()) and "第 2 行" in found["summary"]


def test_a_reply_of_the_wrong_shape_names_each_place():
    found = structured_failure.diagnose(json.dumps({"cues": [{"id": 1, "text": "太長的字"}, {"text": "x"}, {"id": "2"}]}, ensure_ascii=False), SHAPE)
    issues = {(issue["path"], issue["validator"]): issue for issue in found["issues"]}
    assert set(issues) == {("$.cues", "maxItems"), ("$.cues[0].text", "maxLength"), ("$.cues[1]", "required"), ("$.cues[2].id", "type")}
    assert (issues["$.cues[0].text", "maxLength"]["actual"], issues["$.cues[0].text", "maxLength"]["limit"]) == (4, 3) and (issues["$.cues", "maxItems"]["actual"], issues["$.cues", "maxItems"]["limit"]) == (3, 2)
    assert "实际 4 / 限值 3" in found["summary"]
    many = structured_failure.diagnose(json.dumps({"cues": [{"id": "x"}] * 9}), SHAPE)
    assert len(many["issues"]) == 5
    fine = structured_failure.diagnose('{"cues": []}', SHAPE, errors="<html>secret</html> model output was not valid JSON: trailing comma\nmore")
    assert fine["issues"] == [] and fine["summary"] and fine["provider_error"] == "model output was not valid JSON: trailing comma" and "secret" not in json.dumps(fine)


@pytest.mark.parametrize("text, value", [
    ('{"cues": [{"id": 1}, {"id": 2}]', {"cues": [{"id": 1}, {"id": 2}]}), ('{"cues": [{"id": 1}, {"id": 2]}', {"cues": [{"id": 1}, {"id": 2}]}), ('{"cues": [{"id": 1}}', {"cues": [{"id": 1}]})],
    ids=["last brace", "inner brace", "bracket"])
def test_one_missing_bracket_is_put_back(text, value):
    recovered = structured_failure.recover_terminal_closure(text, SHAPE)
    assert value in (list(recovered) if isinstance(recovered, tuple) else [recovered])


@pytest.mark.parametrize("text", ['{"cues": [{"id": 1}', '{"cues": [{"id": 1, "text": "未完', '{"cues": [{"id": 1},', '{"cues": [{"id": "x"}]', '{"cues": []}', ""],
                         ids=["two missing", "cut inside a word", "more to come", "wrong shape", "nothing wrong", "empty"])
def test_anything_more_than_one_bracket_is_not_guessed(text):
    with pytest.raises(ValueError):
        structured_failure.recover_terminal_closure(text, SHAPE)
    with pytest.raises(ValueError):
        structured_failure.recover_terminal_closure(" " * (1024 * 1024 + 1), SHAPE)
