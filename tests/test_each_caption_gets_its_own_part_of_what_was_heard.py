"""一段很長的辨識文字分給好幾句字幕核對：每句只拿自己那一段，接起來剛好是整段，不漏、不重複、不把英文字或玩家 ID 切開。"""
import random
from types import SimpleNamespace

import pytest

from twobyteasr.recognition.caption_arbitration import content
from twobyteasr.recognition.cue_evidence_slice import cue_evidence, join_pieces, slice_evidence

JOINED = "所以感觉有点失去比赛感觉了他们从左边过来我们先退一步再打"
MIXED = "看S0pp往里走，uzi_99在右边！然后KeyPoint绕过去了"
SPACED = "so I was going to talk to you today about the sgamut3.cine/slog3 profile, and why it's better than the old one"


def heard(text, *, letters=True, field="moss_text", each=100, **changes):
    """每個字（或每個英文單字）100 毫秒。"""
    parts = [letter for letter in text if content(letter)] if letters else text.split()
    words = [dict(start_ms=at * each, end_ms=(at + 1) * each, text=part) for at, part in enumerate(parts)]
    return {**dict(start_ms=0, end_ms=len(parts) * each, words=words), field: text, **changes}


def caption(start, end, **more):
    return SimpleNamespace(start_ms=start, end_ms=end, **more)


def cuts(total, rng, smallest):
    edges, at = [0], 0
    while total - at > smallest * 2:
        at += rng.randrange(smallest, smallest * 3)
        edges.append(min(at, total))
    return [*sorted({*edges[:-1], total})]


@pytest.mark.parametrize("seed", range(15))
def test_neighbouring_captions_together_hold_the_whole_text(seed):
    rng = random.Random(seed)
    row = heard(JOINED)
    edges = cuts(len(JOINED), rng, 2)
    parts = [slice_evidence(row, caption(a * 100, b * 100), "moss_text") for a, b in zip(edges, edges[1:])]
    assert parts == [JOINED[a:b] for a, b in zip(edges, edges[1:])]
    row = heard(SPACED, letters=False)
    words = SPACED.split()
    edges = cuts(len(words), rng, 2)
    parts = [slice_evidence(row, caption(a * 100, b * 100), "moss_text") for a, b in zip(edges, edges[1:])]
    letters = lambda items: [content(item) for item in items]                             # 結尾的逗號不算字
    assert [letters(part.split()) for part in parts] == [letters(words[a:b]) for a, b in zip(edges, edges[1:])]


@pytest.mark.parametrize("inside", [1, 2, 3])
def test_a_name_is_never_cut_in_the_middle(inside):
    letters = [letter for letter in MIXED if content(letter)]
    row = heard(MIXED)
    for name in ("S0pp", "KeyPoint"):
        at = "".join(letters).index(content(name))
        before = slice_evidence(row, caption(0, (at + inside) * 100), "moss_text")
        after = slice_evidence(row, caption((at + inside) * 100, len(letters) * 100), "moss_text")
        assert before.endswith(name) and after.startswith(name), (name, before, after)


def test_what_another_program_heard_differently_stays_with_its_own_caption():
    row = heard("今天我们去打比赛然后回家吃饭", firered_text="今天我们去打笔塞，然后就回家去吃饭")
    first = slice_evidence(row, caption(0, 800), "firered_text")
    second = slice_evidence(row, caption(800, 1400), "firered_text")
    assert first == "今天我们去打笔塞" and second in ("然后就回家去吃饭",)
    assert slice_evidence(row, caption(0, 1400), "firered_text") == content(row["firered_text"])


@pytest.mark.parametrize("part, expected", [(0.29, ""), (0.31, "我")])
def test_a_caption_that_barely_touches_the_sound_gets_nothing(part, expected):
    row = heard("我们", each=1000)
    start = 1000 - round(1000 * part)                                     # 這句一秒長，只有一部分落在這段聲音的最後
    row = dict(row, start_ms=0, end_ms=1000, words=[dict(start_ms=start - 200, end_ms=start + 400, text="我")], moss_text="我")
    assert slice_evidence(row, caption(start, start + 1000), "moss_text") == expected


def test_without_word_times_only_a_caption_that_covers_it_all_may_use_it():
    row = dict(start_ms=1000, end_ms=3000, moss_text="前半句后半句")
    for a, b, whole in ((1000, 3000, True), (900, 3100, True), (1001, 3000, False), (1000, 2999, False)):
        assert slice_evidence(row, caption(a, b), "moss_text") == ("前半句后半句" if whole else "")
    assert slice_evidence({}, caption(0, 100), "moss_text") == slice_evidence(dict(row, moss_text=""), caption(0, 5000), "moss_text") == ""


def test_the_letters_that_belong_to_the_caption_win_over_times():
    row = heard(JOINED)
    assert slice_evidence(row, caption(0, 500), "moss_text", text_range=(3, 9)) == JOINED[3:9]
    assert slice_evidence(row, caption(0, 500), "moss_text", text_range=(0, len(JOINED))) == JOINED
    for wrong in ((5, 5), (6, 3), (-1, 4), (0, len(JOINED) + 1)):
        assert slice_evidence(row, caption(0, 500), "moss_text", text_range=wrong) == ""


# ---------------------------------------------------------------- 有空格的語言

WORDS = SPACED.split()


@pytest.mark.parametrize("a, b", [(0, 6), (6, 9), (3, 12), (9, len(WORDS)), (12, 14)])
@pytest.mark.parametrize("left, right", [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (2, 2)])
def test_a_word_on_the_edge_goes_where_the_caption_says(a, b, left, right):
    """字幕時間和逐字時間來自不同模型，邊緣的字可能差一兩個；字幕上的字對得起來就照字幕。"""
    row, low, high = heard(SPACED, letters=False), max(0, a + left), min(len(WORDS), b + right)
    if high <= low or low >= b or high <= a:                                              # 時間完全對不上就不拉
        return
    assert slice_evidence(row, caption(low * 100, high * 100), "moss_text", caption=" ".join(WORDS[a:b])).split() == WORDS[a:b]


def test_a_caption_with_different_words_keeps_the_difference_visible():
    row = heard(SPACED, letters=False)
    assert slice_evidence(row, caption(0, 600), "moss_text", caption="so I was going to walk").split() == WORDS[:6]
    assert slice_evidence(row, caption(0, 600), "moss_text", caption="").split() == slice_evidence(row, caption(0, 600), "moss_text").split() == WORDS[:6]


def test_words_said_twice_are_not_guessed():
    text = "go go now go go now stop"
    row = heard(text, letters=False)
    assert slice_evidence(row, caption(100, 500), "moss_text", caption="go go now").split() == text.split()[1:5]
    assert slice_evidence(row, caption(300, 600), "moss_text", caption="now stop").split() == ["now", "stop"]
    far = "please wait here one two three four five six seven eight stop now"
    assert slice_evidence(heard(far, letters=False), caption(0, 300), "moss_text", caption="stop now").split() == ["please", "wait", "here"]     # 太遠的不會被拉過來


def test_punctuation_and_case_do_not_matter_but_are_kept():
    text = "Well, that's it. - Now, WE go"
    row = heard(text, letters=False)
    assert slice_evidence(row, caption(0, 200), "moss_text", caption="well that's it") == "Well, that's it."
    assert slice_evidence(row, caption(400, 700), "moss_text", caption="now we go") == "Now, WE go"


def test_another_programs_words_keep_their_spaces():
    said = "we should go to the left side right now"
    row = heard(said, letters=False, firered_text="We should've gone to the left sight right now")
    whole = slice_evidence(row, caption(0, 900), "firered_text")
    assert whole == row["firered_text"]
    parts = [slice_evidence(row, caption(a, b), "firered_text") for a, b in ((0, 400), (400, 900))]
    assert " ".join(parts) == row["firered_text"] and parts[1].startswith("the left")
    assert slice_evidence(row, caption(500, 600), "firered_text") == "left"


def test_a_very_long_recording_is_still_divided():
    rng = random.Random(1)
    words = ["".join(rng.choice("abcdefghijklmnop") for _ in range(rng.randrange(2, 9))) for _ in range(900)]
    text = " ".join(words)
    row = heard(text, letters=False, firered_text=text.replace(words[3], "zzzz", 1))
    assert slice_evidence(row, caption(50_000, 51_000), "moss_text").split() == words[500:510]
    assert slice_evidence(row, caption(50_000, 51_000), "firered_text") == ""               # 兩邊不同又這麼長：不猜
    hundred = "字" * 600
    assert slice_evidence(heard(hundred), caption(0, 1000), "moss_text") == ""
    assert slice_evidence(heard("字" * 512), caption(0, 1000), "moss_text") == "字" * 10


def test_korean_is_divided_by_words_and_japanese_by_letters():
    korean = "오늘은 우리가 이길 것 같아요 그래서 기분이 좋아요"
    assert slice_evidence(heard(korean, letters=False), caption(200, 500), "moss_text").split() == korean.split()[2:5]
    japanese = "今日は みんなで 行きましょう"
    row = heard(japanese)
    assert slice_evidence(row, caption(300, 700), "moss_text") == "みんなで" and slice_evidence(row, caption(0, 700), "moss_text") == "今日はみんなで"


# ---------------------------------------------------------------- 接起來

@pytest.mark.parametrize("parts, expected", [
    (["talk to", "you today"], "talk to you today"), (["talk to ", "you"], "talk to you"), (["talk", " to"], "talk to"), (["今天", "去吃飯"], "今天去吃飯"), (["今天", "go"], "今天go"),
    (["go", "今天"], "go今天"), (["", "only", None, ""], "only"), ([], ""), (["오늘은", "우리가"], "오늘은 우리가")])
def test_pieces_join_the_way_the_language_is_written(parts, expected):
    assert join_pieces(parts) == expected


@pytest.mark.parametrize("field, source", [("moss_text", "moss"), ("firered_text", "firered"), ("qwen_asr_text", "qwen")])
def test_a_caption_made_from_two_recordings_gets_both(field, source):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    first, second = heard("我们先退一步"), heard("再从左边打", start_ms=600, end_ms=1100)
    for word in second["words"]:
        word["start_ms"], word["end_ms"] = word["start_ms"] + 600, word["end_ms"] + 600
    for row in (first, second):
        row.update({name: row["moss_text"] for name in ("firered_text", "qwen_asr_text")}, id=row["moss_text"], asr_backend="moss")
    cue = StudioCue("c", 200, 900, "先退一步再从左", evidence_refs=["a", "b"])
    project = SubtitleProject(StudioMedia("", duration_ms=5000), cues=[cue])
    project.asr_evidence = {"a": first, "b": second}
    assert cue_evidence(project, cue, field) == "先退一步再从左"
    assert cue_evidence(project, cue, "other_text") == ""
    for row in (first, second):
        row["other_text"] = row["moss_text"]
    assert cue_evidence(project, cue, "other_text") == "先退一步再从左"
