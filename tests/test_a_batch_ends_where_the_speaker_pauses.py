"""A request for line breaks never ends in the middle of what somebody is saying when a pause is near.

No request can join two captions across the edge of its batch, so an edge between 对对 and 对就是这个意思
stays a break whatever the AI answers.
"""
import json
import random
from types import SimpleNamespace

import pytest

import subtitle_core as core
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules import grouping
from twobyteasr.subtitle_rules.correction import split_items_for_api
from twobyteasr.subtitle_rules.language_rules import language_scope

LINES = ["把这条绳子系到木桩上面", "刚才翻墙的那个家伙又回来了", "我想先去仓库搬两袋面粉", "屋顶漏水记得拿桶去接", "他骑着一头蓝色的骆驼跑掉了",
         "你们谁动过抽屉里面那封信", "这盏灯要用钥匙才能点亮", "往北边游过去就能看见沙滩", "别踩那块石板底下全是尖刺"]


def rows_of(phrase, pause=.06, lead=9, after=5, speakers=("S01", "S01")):
    """``lead`` lines with long pauses, the pieces of the phrase with short ones, more lines."""
    rows, clock = [], 1.
    for number, text in enumerate([*LINES[:lead], *phrase, *LINES[:after]]):
        piece = number - lead
        speaker = speakers[piece % 2] if 0 <= piece < len(phrase) else "S01"
        rows.append(SpeechSegment(number + 1, clock, clock + .4 + .17 * len(text), text, 1., [], speaker=speaker))
        clock = rows[-1].end + (pause if 0 <= piece < len(phrase) - 1 else 7.)
    return rows


def captions(rows, monkeypatch, language="zh"):
    """Captions when the AI breaks at the long pauses only, and what every request held."""
    asked = []
    wanted = ["".join(row.text for row in rows[start:end]) for start, end in spoken_turns(rows)]

    def complete(messages, **_):
        body = json.loads(messages[1]["content"])
        if "segments" not in body:
            return json.dumps(dict(boundaries=body.get("current_boundaries") or []))
        asked.append([row["text"] for row in body["segments"]])
        text, ends, at = "".join(asked[-1]), set(), 0
        for turn in wanted:
            found = text.find(turn, at)
            if found >= 0:
                at = found + len(turn)
                ends.update({found, at} - {0})
        return json.dumps(dict(boundaries=sorted(ends | {len(text)})))

    snapshot = resolve_provider_snapshot({"models": {"ai_service": "custom", "provider_profiles": {
        "custom": {"base_url": "http://127.0.0.1:1/v1", "model": "offline"}}}})
    monkeypatch.setattr(grouping, "provider_for_stage", lambda *a, **k: SimpleNamespace(complete=complete))
    monkeypatch.setattr(grouping, "PARALLEL_CLOUD_BATCHES", False)
    context = RuntimeContext(task_language=language, requested_language=language, provider_snapshot=snapshot)
    with language_scope(language), activate_runtime_context(context, legacy=core):
        cues = grouping.group_subtitles(rows, use_ai=True, provider_snapshot=snapshot, max_workers=1)
    assert "".join(cue.text for cue in cues) == "".join(row.text for row in rows)
    return [cue.text for cue in cues], asked


def spoken_turns(rows):
    start = 0
    for number, row in enumerate(rows, 1):
        if number == len(rows) or rows[number].start - row.end > 1:
            yield start, number
            start = number


@pytest.mark.parametrize("language, phrase", [
    ("zh", ["那个", "那个我刚才想说什么"]), ("zh", ["不是不是", "不是你听我说完"]), ("zh", ["这个bug我昨天", "已经fix掉了"]),
    ("zh", ["他一口气买了24", "瓶水"]), ("zh", ["水温已经到72度", "了"]), ("ja", ["残り15", "分で着くよ"]), ("ja", ["あの", "あのちょっと待って"])])
def test_a_phrase_on_the_edge_of_a_batch_can_stay_one_caption(language, phrase, monkeypatch):
    shown, asked = captions(rows_of(phrase), monkeypatch, language)
    assert "".join(phrase) in shown
    assert len(asked) == 2


def test_an_edge_at_a_pause_stays_where_it_was(monkeypatch):
    _, asked = captions(rows_of(["那个", "那个我刚才想说什么"], pause=.6), monkeypatch)
    assert [len(batch) for batch in asked] == [10, 6]


def batch_sizes(rows, **limits):
    return [len(batch) for batch in split_items_for_api(rows, **{"max_cues": 10, "max_chars": 1800, **limits}, spoken_on=grouping._spoken_on)]


def test_another_speaker_or_the_end_of_a_sentence_is_a_place_to_end_too():
    assert batch_sizes(rows_of(["那个", "那个我刚才想说什么"], speakers=("S01", "S02"))) == [10, 6]
    assert batch_sizes(rows_of(["那个。", "那个我刚才想说什么"])) == [10, 6]
    assert batch_sizes(rows_of(["那个", "那个我刚才想说什么"])) == [9, 7]


def test_two_copies_of_one_line_do_not_move_the_edge_but_a_short_row_that_was_padded_does():
    rows = rows_of(["这个话题", "这个话题"])
    rows[10].start, rows[10].end = rows[9].start, rows[9].end
    assert batch_sizes(rows) == [10, 6]
    assert batch_sizes(rows_of(["あ", "のあのちょっと待って"], pause=-.15)) == [9, 7]


def test_it_looks_back_over_three_rows_and_no_further():
    assert batch_sizes(rows_of(list("甲乙丙丁"), lead=7)) == [7, 9]
    assert batch_sizes(rows_of(list("甲乙丙丁戊"), lead=6)) == [10, 6]
    assert batch_sizes(rows_of(list("甲乙丙丁戊己庚辛壬癸子丑"), lead=0, after=0)) == [10, 2]


def test_nothing_is_lost_repeated_or_over_the_limits():
    for seed in range(60):
        rng, clock, rows = random.Random(seed), 0., []
        for number in range(70):
            clock += rng.choice((.02, .06, .1, .5, 2.5))
            rows.append(SpeechSegment(number, clock, clock + 1, "字" * rng.randrange(1, 60), 1., [], speaker=rng.choice(("S01", "S01", "S01", "S02"))))
            clock += 1
        batches = split_items_for_api(rows, max_cues=8, max_chars=400, spoken_on=grouping._spoken_on)
        assert [row for batch in batches for row in batch] == rows
        assert all(0 < len(batch) <= 8 and (len(batch) == 1 or sum(len(row.text) + 32 for row in batch) <= 400) for batch in batches)
        assert [len(b) for b in split_items_for_api(rows, max_cues=8, max_chars=400, spoken_on=lambda *_: True)] == [
            len(b) for b in split_items_for_api(rows, max_cues=8, max_chars=400)]
