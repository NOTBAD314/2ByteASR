"""被切在外面的孤字接回自己的那句：只接同一個人、前後緊鄰的兩句；字一個都不少，時間取兩句的頭尾。識別器吐出的占位符號不會變成字幕。"""
import copy
import random

import pytest

import subtitle_core as core
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.subtitle_rules.cue_cleanup import merge_same_speaker_dangling_cues as tidy
from twobyteasr.subtitle_rules.cue_cleanup import prepare_effective_sources


def line(start, end, text, who="S00", locked=False):
    line.count = getattr(line, "count", 0) + 1
    return core.SubtitleCue(line.count, start, end, text, timing_locked=locked, speaker=who)


def shown(cues):
    return [(cue.start, cue.end, cue.text, cue.speaker) for cue in sorted(cues, key=lambda cue: (cue.start, cue.end))]


@pytest.mark.parametrize("rows, expected", [
    ([(0, 1, "我们先去打这个"), (1.1, 1.4, "怪")], [(0, 1.4, "我们先去打这个怪")]),
    ([(0, .3, "这"), (.4, 1.4, "把枪特别好用")], [(0, 1.4, "这把枪特别好用")]),
    ([(0, 1, "我们没有过去因为"), (1.9, 3, "前面全是人")], [(0, 3, "我们没有过去因为前面全是人")]),           # 沒說完的話可以隔久一點
    ([(0, 1, "我们先去打这个"), (1.36, 1.6, "怪")], None),                                                    # 隔超過 0.35 秒
    ([(0, 1, "我们没有过去因为"), (2.21, 3, "前面全是人")], None),                                            # 隔超過 1.2 秒
    ([(0, 1, "我们先去打这个"), (.75, 1.6, "怪")], None),                                                     # 重疊超過 0.2 秒
    ([(0, 1, "前面这句话已经写得很长了"), (1.1, 1.4, "怪"), (1.5, 2, "完整的一句")], [(0, 1.4, "前面这句话已经写得很长了怪"), (1.5, 2, "完整的一句")]),
    ([(0, 1, "前面这句话写得非常非常长已经满了"), (1.1, 1.4, "怪")], None),                                   # 接起來就超過一行
    ([(0, 1, "这边没有东西了"), (1.1, 1.4, "好")], None),                                                     # 單獨的回應不是孤字
    ([(0, 1, "我们先出发"), (1.1, 2, "等一下再说")], None),
])
def test_only_a_leftover_character_or_an_unfinished_phrase_joins(rows, expected):
    cues = [line(*row) for row in rows]
    result = shown(tidy(copy.deepcopy(cues)))
    assert result == [(*row, "S00") for row in (expected or rows)]


def test_another_persons_words_in_between_keep_them_apart():
    rows = [line(0, 1, "我们先去打这个", "S00"), line(1.02, 1.08, "什么情况", "S01"), line(1.1, 1.4, "怪", "S00")]
    assert shown(tidy(copy.deepcopy(rows))) == shown(rows)
    rows = [line(0, 1, "我们先去打这个", "S00"), line(1.1, 1.4, "怪", "S01")]
    assert shown(tidy(copy.deepcopy(rows))) == shown(rows)


@pytest.mark.parametrize("order", [[2, 0, 1], [1, 2, 0], [0, 1, 2]])
def test_the_order_they_arrive_in_does_not_matter(order):
    rows = [line(0, 1, "我们先去打这个"), line(1.1, 1.4, "怪"), line(3, 4, "然后回来")]
    assert shown(tidy([copy.deepcopy(rows[index]) for index in order])) == [(0, 1.4, "我们先去打这个怪", "S00"), (3, 4, "然后回来", "S00")]


@pytest.mark.parametrize("first, second, locked", [(True, True, True), (True, False, False), (False, True, False), (False, False, False)])
def test_a_joined_line_is_only_locked_when_both_were(first, second, locked):
    cue, = tidy([line(0, 1, "我们先去打这个", locked=first), line(1.1, 1.4, "怪", locked=second)])
    assert cue.timing_locked is locked


@pytest.mark.parametrize("seed", range(5))
def test_no_character_is_ever_lost_or_given_to_somebody_else(seed):
    pick = random.Random(seed)
    words = ["怪", "这", "我们先去打这个", "因为", "前面全是人", "好", "然后", "你看一下那边", "把", "枪", "对", "还是"]
    now, rows = 0.0, []
    for _ in range(60):
        length = pick.choice([.2, .6, 1.2])
        rows.append(line(round(now, 3), round(now + length, 3), pick.choice(words), pick.choice(["S00", "S00", "S01"])))
        now += length + pick.choice([-.1, 0, .1, .3, .6, 2.0])
    result = tidy(copy.deepcopy(rows))
    for who in ("S00", "S01"):
        said = lambda cues: "".join(cue.text for cue in sorted(cues, key=lambda cue: (cue.start, cue.end, cue.cue_id)) if cue.speaker == who)
        assert said(result) == said(rows)
    assert len(result) < len(rows) and all(core.display_length(cue.text) <= 16 and cue.end > cue.start for cue in result)
    assert min(cue.start for cue in result) == min(cue.start for cue in rows) and max(cue.end for cue in result) == max(cue.end for cue in rows)


# --- 占位符號 ---------------------------------------------------------------

def said(number, start, end, text, who="S00"):
    return core.SpeechSegment(number, start, end, text, .8, [], speaker=who)


def test_unknown_parts_are_left_out_but_marked_for_checking():
    rows = [said(1, 0, 2, "正常的一句"), said(2, 3.5, 5, "<unk>"), said(3, 6, 7, "<sil>"), said(4, 8, 9, "又一句")]
    before, context = copy.deepcopy(rows), RuntimeContext()
    with activate_runtime_context(context):
        kept = prepare_effective_sources(rows)
        items = [item for item in context.review_items if "占位" in str(item)]
    assert [row.text for row in kept] == ["正常的一句", "又一句"] and [row.segment_id for row in kept] == [1, 4]
    assert rows == before and len(items) == 1 and "3.5" in str(items[0])                                       # 原始資料不動；靜音不用檢查，聽不懂的要


def test_only_placeholders_is_never_taken_for_an_empty_film():
    from twobyteasr.recognition.transcript_delivery import NoSpeechDetected
    silence, unknown = [said(1, 0, 2, "<sil>")], [said(1, 0, 2, "<sil>"), said(2, 3, 4, "<unk>")]
    with activate_runtime_context(RuntimeContext()):
        with pytest.raises(NoSpeechDetected):
            prepare_effective_sources(silence, speech_regions=[])                                                # 真的沒有人說話
        for rows, regions in ((silence, [(0.0, 1.0)]), (silence, None), (unknown, []), (unknown, None)):
            with pytest.raises(RuntimeError) as failure:
                prepare_effective_sources(rows, speech_regions=regions)
            assert not isinstance(failure.value, NoSpeechDetected)
