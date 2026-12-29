"""A line that cannot be broken well does not take the line breaks of its neighbours with it.

Invented lines only: no AI, model, audio, account or network.
"""
import random

import pytest

import subtitle_core as core  # first: the application's modules import each other
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules.language_rules import language_scope

# Each of these is too long for one caption and has a good place for a break.
LONG = ["我想先去仓库搬两袋面粉把帽子摘下来他就认不出你", "他骑着一头蓝色的骆驼跑掉了这盏灯要用钥匙才能点亮",
        "钟楼敲完以后大门才会打开屋顶漏水记得拿桶去接", "这盏灯要用钥匙才能点亮我想先去仓库搬两袋面粉"]
# The amount fills a caption by itself, so 奖金 in front of it would stay alone for a third of a second.
AMOUNT = "奖金从二百九十六万九千零一十八涨到六十八万"
AMOUNT_AND_MORE = AMOUNT + "这盏灯要用钥匙才能点亮"


def said(*lines, gap=.8):
    rows, at = [], 10.
    for number, text in enumerate(lines, 1):
        rows.append(SpeechSegment(number, at, at + .17 * len(text), text, .9, [], speaker="S01"))
        at = rows[-1].end + gap
    return rows


def captions(*lines):
    """What is shown for each line. The pauses between them keep the lines apart."""
    from twobyteasr.subtitle_rules import grouping
    rows = said(*lines)
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core), core.capture_review_items():
        cues = grouping.group_subtitles(rows, [], [], use_ai=False)
    assert "".join(cue.text for cue in cues) == "".join(lines)
    shown = [[cue.text for cue in cues if row.start - .01 <= cue.start < row.end] for row in rows]
    assert ["".join(texts) for texts in shown] == list(lines)
    return shown


def test_the_neighbours_of_such_a_line_are_still_broken():
    before, _line, after = captions(LONG[0], AMOUNT, LONG[1])
    assert before == ["我想先去仓库搬两袋面粉", "把帽子摘下来他就认不出你"]
    assert after == ["他骑着一头蓝色的骆驼跑掉了", "这盏灯要用钥匙才能点亮"]


@pytest.mark.parametrize("place", [0, 7, 15])
def test_one_such_line_among_many_leaves_all_the_others_broken(place):
    lines = [LONG[number % len(LONG)] for number in range(16)]
    lines[place] = AMOUNT
    for number, shown in enumerate(captions(*lines)):
        if number != place:
            assert len(shown) == 2 and max(map(len, shown)) <= 14, shown


def test_several_such_lines_leave_the_others_broken():
    lines = [LONG[number % len(LONG)] for number in range(16)]
    for place in (2, 3, 9, 14):
        lines[place] = AMOUNT
    assert [len(shown) for number, shown in enumerate(captions(*lines)) if number not in (2, 3, 9, 14)] == [2] * 12


def test_a_long_line_with_such_an_amount_is_broken_around_it():
    (shown,) = captions(AMOUNT_AND_MORE)
    assert shown == ["奖金从二百九十六万九千零一十八涨到", "六十八万", "这盏灯要用钥匙才能点亮"]
    assert captions(LONG[0], AMOUNT_AND_MORE, LONG[1])[1] == shown


@pytest.mark.parametrize("pause", [.5, 1.])
def test_a_short_shout_and_a_pause_before_one_line_leave_all_lines_broken(pause):
    """快 is said in a tenth of a second and then there is a pause: too short to be shown by itself."""
    from twobyteasr.subtitle_rules import grouping
    rows, heard, at = [], [], 10.
    for number, text in enumerate((LONG[0], "快" + LONG[1], LONG[1]), 1):
        start = at
        for place, char in enumerate(text):
            shout = number == 2 and place == 0
            heard.append(dict(text=char, start=at, end=at + (.1 if shout else .17), confidence=.99))
            at = heard[-1]["end"] + (pause if shout else 0)
        rows.append(SpeechSegment(number, start, at, text, .9, [], speaker="S01"))
        at += .8
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core), core.capture_review_items():
        shown = [cue.text for cue in grouping.group_subtitles(rows, heard, [], use_ai=False)]
    assert shown == ["我想先去仓库搬两袋面粉", "把帽子摘下来他就认不出你", "快他骑着一头蓝色的骆驼跑掉了", "这盏灯要用钥匙才能点亮",
                     "他骑着一头蓝色的骆驼跑掉了", "这盏灯要用钥匙才能点亮"]


def test_the_record_tells_what_was_done_with_every_window():
    from twobyteasr.subtitle_rules.grouping_quality import quality_for_segments
    lines, moves = [LONG[0], AMOUNT, LONG[1], LONG[2]], []
    with language_scope("zh"):
        quality = quality_for_segments(said(*lines), ())
        ends = [sum(map(len, lines[:number])) for number in range(1, len(lines) + 1)]
        final, _issues = quality.repair(ends, record=lambda name, **data: moves.append(data))
    cuts = set(ends)
    for move in moves:
        if move["accepted"]:
            cuts = cuts - set(move["old_positions"]) | set(move["new_positions"])
    assert sorted(cuts) == final and len(final) == 7
    assert any(not move["accepted"] for move in moves)  # the line that stays as it is


@pytest.mark.parametrize("seed", range(6))
def test_a_window_is_judged_by_the_same_issues_as_the_whole(seed):
    from twobyteasr.subtitle_rules.grouping_quality import quality_for_segments
    chance = random.Random(seed)
    lines = [chance.choice([*LONG, AMOUNT, AMOUNT_AND_MORE, "好", "敲三下再敲三下"]) for _ in range(10)]
    with language_scope("zh"):
        quality = quality_for_segments(said(*lines), ())

        def differ(old, new, around=None):
            counts = [[tuple(sorted(issue.items())) for issue in quality.inspect(cuts, around)] for cuts in (old, new)]
            return sorted(set(counts[0]) - set(counts[1])), sorted(set(counts[1]) - set(counts[0]))

        for _ in range(20):
            cuts = sorted({*chance.sample(range(1, quality.total), 25), quality.total})
            left, right = sorted(chance.sample([0, *cuts], 2))
            inside = chance.sample(range(left + 1, right), min(3, right - left - 1))
            changed = sorted({cut for cut in cuts if not left < cut < right} | set(inside))
            assert differ(cuts, changed, (left, right)) == differ(cuts, changed)
