"""送出辨識結果前的最後核對：前面的整理不管怎麼弄壞字幕（漏字、重複、改數字、換人、時間亂跑），送出的每個人說的話都和識別原文一字不差。"""
import copy
import random

import pytest

import subtitle_core as core
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.subtitle_rules.subtitle_fidelity import _restores_recorded_omissions, _shorten_rebuilt_times, recover_final_content
from twobyteasr.subtitle_rules.text_rules import content_exact

LINES = ["我们先去打这个怪物", "然后回来补给", "一共打了20把", "嗯", "你看一下那边有没有人", "赢了3把输了17把", "好的没问题", "这把枪特别好用不过子弹很贵"]


def talk(seed, count=10):
    """兩個人輪流說話，有長短停頓；回傳（識別原文, 整理好的字幕）。"""
    pick, now, segments, cues = random.Random(seed), 0.0, [], []
    for number in range(1, count + 1):
        text, who = pick.choice(LINES), pick.choice(["S00", "S01"])
        length = round(max(.5, len(text) * .2), 2)
        segments.append(core.SpeechSegment(number, now, now + length, text, .9, [], speaker=who))
        cues.append(core.SubtitleCue(number, now, now + length, text, speaker=who))
        now = round(now + length + pick.choice([.1, .4, 3.0]), 2)
    return pick, segments, cues


def said(rows, who):
    return "".join(content_exact(row.text) for row in sorted(rows, key=lambda row: (row.start, row.end)) if (row.speaker or "S00") == who)


def times(cues):
    return sorted((round(cue.start, 3), round(cue.end, 3), cue.text, cue.speaker) for cue in cues)


def finish(final, grouped, segments, **options):
    with activate_runtime_context(RuntimeContext()):
        return recover_final_content(final, grouped, segments, [], core, **options)


def lost(pick, cues):
    del cues[pick.randrange(len(cues))]


def doubled(pick, cues):
    cues.append(copy.deepcopy(pick.choice(cues)))


def renumbered(pick, cues):
    cue = next((cue for cue in cues if "2" in cue.text or "3" in cue.text), cues[0])
    cue.text = cue.text.replace("20", "40").replace("3把", "8把") if any(char.isdigit() for char in cue.text) else cue.text + "吧"


def swapped(pick, cues):
    first, second = pick.sample(range(len(cues)), 2)
    cues[first].text, cues[second].text = cues[second].text, cues[first].text + "啊"


def given_away(pick, cues):
    cue = pick.choice(cues)
    cue.speaker = "S01" if cue.speaker == "S00" else "S00"


@pytest.mark.parametrize("damage", [lost, doubled, renumbered, swapped, given_away])
@pytest.mark.parametrize("seed", range(6))
def test_whatever_went_wrong_every_word_comes_back(damage, seed):
    pick, segments, cues = talk(seed)
    broken = copy.deepcopy(cues)
    damage(pick, broken)
    result = finish(broken, copy.deepcopy(broken), segments)
    for who in ("S00", "S01"):
        assert said(result, who) == said(segments, who)
    assert all(0 <= cue.start < cue.end for cue in result) and max(cue.end for cue in result) <= segments[-1].end + .05
    for who in ("S00", "S01"):
        own = sorted((cue for cue in result if cue.speaker == who), key=lambda cue: cue.start)
        assert all(after.start >= before.end - .001 for before, after in zip(own, own[1:]))                       # 同一個人的話不會疊在一起


@pytest.mark.parametrize("seed", range(4))
def test_a_good_result_is_not_touched(seed):
    _pick, segments, cues = talk(seed)
    before = copy.deepcopy(cues)
    result = finish(cues, copy.deepcopy(cues), segments)
    assert result is cues and cues == before


def test_only_the_broken_turn_is_done_again():
    _pick, segments, cues = talk(2)
    segments = [core.SpeechSegment(1, 0, 2, "我们先去打这个怪物", .9, [], speaker="S00"), core.SpeechSegment(2, 10, 12, "一共打了20把", .9, [], speaker="S00"), core.SpeechSegment(3, 11, 13, "好的没问题", .9, [], speaker="S01")]
    cues = [core.SubtitleCue(1, 0.2, 1.7, "我们先去打这个怪物", speaker="S00"), core.SubtitleCue(2, 10, 12, "一共打了40把", speaker="S00"), core.SubtitleCue(3, 11.3, 12.8, "好的没问题", speaker="S01")]
    result = finish(cues, [], segments)
    assert [cue for cue in result if cue is cues[0] or cue is cues[2]] == [cues[0], cues[2]] and times(result)[0][:2] == (.2, 1.7)
    assert said(result, "S00") == "我们先去打这个怪物一共打了20把"


def test_the_earlier_good_step_is_used_before_making_a_new_one():
    segments = [core.SpeechSegment(1, 0, 4, "我们先去打这个怪物然后回来补给", .9, [], speaker="S00")]
    grouped = [core.SubtitleCue(1, .1, 2.2, "我们先去打这个怪物", speaker="S00"), core.SubtitleCue(2, 2.2, 3.9, "然后回来补给", speaker="S00")]
    broken = [core.SubtitleCue(1, .1, 2.2, "我们先去打这个怪", speaker="S00"), core.SubtitleCue(2, 2.2, 3.9, "然后回来补给", speaker="S00")]
    assert finish(broken, grouped, segments) == grouped


# --- 有意略過的語氣詞 -------------------------------------------------------

def test_a_filler_left_out_on_purpose_is_not_brought_back_but_other_losses_are():
    segments = [core.SpeechSegment(1, 0, 6, "哦我们先去打这个怪物嗯然后回来补给", .9, [], speaker="S00")]
    kept = [core.SubtitleCue(1, .5, 3, "我们先去打这个怪物", speaker="S00"), core.SubtitleCue(2, 3.5, 6, "然后回来补给", speaker="S00")]
    dropped = [core.SubtitleCue(3, 0, .4, "哦", speaker="S00"), core.SubtitleCue(4, 3.05, 3.4, "嗯", speaker="S00")]
    assert finish(copy.deepcopy(kept), [], segments, omitted=dropped) == kept
    for wrong in (dropped[:1], [], [dropped[0], core.SubtitleCue(4, 3.05, 3.4, "啊", speaker="S00")]):
        assert said(finish(copy.deepcopy(kept), [], segments, omitted=wrong), "S00") == content_exact(segments[0].text)


@pytest.mark.parametrize("rows, omitted, source, fits", [
    ([(1, 2, "甲乙"), (3, 4, "丙丁")], [(2.2, 2.6, "哦")], "甲乙哦丙丁", True), ([(1, 2, "甲乙"), (3, 4, "丙丁")], [(4.2, 4.6, "哦")], "甲乙哦丙丁", False),                  # 時間不在那裡
    ([(1, 2, "甲乙"), (3, 4, "丙丁")], [(.2, .6, "哦"), (4.2, 4.6, "嗯")], "哦甲乙丙丁嗯", True), ([(1, 2, "甲乙"), (3, 4, "丙丁")], [(.2, .6, "嗯"), (4.2, 4.6, "哦")], "哦甲乙丙丁嗯", False),
    ([(1, 2, "哦哦"), (3, 4, "哦")], [(2.2, 2.6, "哦")], "哦哦哦哦", True), ([(1, 2, "甲乙"), (3, 4, "丙")], [(2.2, 2.6, "哦")], "甲乙哦丙丁", False), ([], [(0, 1, "哦"), (1, 2, "嗯")], "哦嗯", True), ([(1, 2, "甲")], [(2, 3, "，")], "甲", False),
])
def test_what_was_left_out_goes_back_exactly_once_in_its_place(rows, omitted, source, fits):
    make = lambda items: [core.SubtitleCue(number, start, end, text) for number, (start, end, text) in enumerate(items)]
    for order in (1, -1):
        assert _restores_recorded_omissions(make(rows)[::order], make(omitted)[::order], (source, ())) is fits


def test_only_ends_are_pulled_in_and_only_earlier():
    make = lambda *items: [core.SubtitleCue(number, start, end, "字") for number, (start, end) in enumerate(items)]
    span = lambda cues: [(cue.start, cue.end) for cue in cues]
    assert span(_shorten_rebuilt_times(make((0, 1.05), (1, 9), (9, 9.4), (12, 13)), 12.5, 5)) == [(0, 1), (1, 6), (9, 9.4), (12, 12.5)]
    assert span(_shorten_rebuilt_times(make((1, 9), (0, 1.05)), 20, 5)) == [(1, 6), (0, 1)]                                                                                                # 順序亂了也一樣
    assert span(_shorten_rebuilt_times(make((3, 4), (3, 5)), 3, 5)) == [(3, 4), (3, 5)]                                                                                                    # 不會變成零長度
