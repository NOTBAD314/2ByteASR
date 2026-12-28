"""另一套辨識聽到的整段文字，要依時間切給正確的字幕：不能少字、不能重複、不能拿隔壁句的話來比對。"""
import random
from types import SimpleNamespace

import pytest

from twobyteasr.recognition.cue_evidence_slice import join_pieces, slice_evidence


def at(start, end):
    return SimpleNamespace(start_ms=start, end_ms=end)


def segment(words, text=None, *, spaced=None, step=300, start=1000):
    """逐字時間來自主辨識；``text`` 是另一套辨識聽到的同一段。"""
    spaced = any(" " in value for value in [text or ""]) if spaced is None else spaced
    rows = [dict(text=word, start_ms=start + i * step, end_ms=start + (i + 1) * step) for i, word in enumerate(words)]
    return dict(start_ms=start, end_ms=start + len(words) * step, heard=text if text is not None else (" " if spaced else "").join(words), words=rows)


ENGLISH = "you can see that it's naturally blue in color".split()


def test_neighbouring_captions_share_a_segment_without_losing_or_repeating_a_word():
    pick = random.Random(4)
    for words, joint in ((list("今天我们来看这个游戏真的很好玩吧"), ""), (ENGLISH * 2, " ")):
        row = segment(words, joint.join(words))
        for _ in range(60):
            cuts = sorted(pick.sample(range(1, len(words)), pick.randint(1, 3)))
            edges = [0, *cuts, len(words)]
            pieces = [slice_evidence(row, at(1000 + a * 300, 1000 + b * 300), "heard") for a, b in zip(edges, edges[1:])]
            assert joint.join(pieces) == row["heard"] and pieces == [joint.join(words[a:b]) for a, b in zip(edges, edges[1:])]


@pytest.mark.parametrize("start, end, expected", [
    (1000, 1600, "you can"), (1149, 1600, "you can"), (1151, 1600, "can"), (1000, 1749, "you can"), (1000, 1751, "you can see"),
])
def test_a_word_belongs_to_the_caption_that_holds_its_middle(start, end, expected):
    assert slice_evidence(segment(ENGLISH, " ".join(ENGLISH)), at(start, end), "heard") == expected


def test_the_other_recognisers_own_words_and_spacing_are_kept():
    row = segment(ENGLISH, "You can sea  that it's NATURALLY glue, in color.")
    assert slice_evidence(row, at(1000, 1900), "heard") == "You can sea"
    assert slice_evidence(row, at(1900, 2800), "heard") == "that it's NATURALLY"
    assert slice_evidence(row, at(2800, 3700), "heard").rstrip(".") == "glue, in color"
    chinese = segment(list("今天去打进曲关卡"), "今天去打禁区关卡")
    assert slice_evidence(chinese, at(2200, 2800), "heard") == "禁区" and slice_evidence(chinese, at(1000, 2200), "heard") == "今天去打"


def test_words_only_the_other_recogniser_heard_go_with_the_words_around_them():
    row = segment(list("今天去关卡"), "今天去打关卡")
    assert slice_evidence(row, at(1000, 2500), "heard") == "今天去打关卡"
    assert slice_evidence(row, at(1600, 2200), "heard") == "去打关"
    missing = segment(list("今天去打关卡"), "今天去关卡")
    assert slice_evidence(missing, at(1000, 2800), "heard") == "今天去关卡"


def test_the_captions_own_words_fix_an_edge_word_that_drifted():
    """英文字幕的時間另外量過，和這段辨識可能差一個字；字幕自己的內容在原文只出現一次時，以它為準。"""
    row = segment("I want to talk to you today".split(), "I want to talk to you today")
    drifted = at(1000, 2700)
    assert slice_evidence(row, drifted, "heard") == "I want to talk to you"
    assert slice_evidence(row, drifted, "heard", caption="I want to talk to") == "I want to talk to"
    assert slice_evidence(row, drifted, "heard", caption="I want to talk to you today") == "I want to talk to you today"
    assert slice_evidence(row, drifted, "heard", caption="I went to talk to") == "I want to talk to you", "內容不同：保留真正的差異給使用者看"
    assert slice_evidence(row, at(1000, 1600), "heard", caption="you today") == "I want", "離得太遠的同一句話不是這一句"
    twice = segment("go go go now go go".split(), "go go go now go go")
    assert slice_evidence(twice, at(1000, 1600), "heard", caption="go go") == "go go"


def test_an_identifier_is_never_cut_in_the_middle():
    letters = segment(list("play") + list("S0pp") + list("now"), "play S0pp now", step=100)
    assert slice_evidence(letters, at(1500, 2100), "heard") == "S0pp now"
    assert slice_evidence(letters, at(1000, 1600), "heard") == "play S0pp"
    mixed = segment(list("找S0pp玩"), "找S0pp玩", step=100)
    assert slice_evidence(mixed, at(1000, 1300), "heard") == "找S0pp" and slice_evidence(mixed, at(1300, 1600), "heard") == "S0pp玩"


@pytest.mark.parametrize("start, end, found", [(1000, 1300, True), (0, 1300, False), (700, 1129, True), (700, 1127, False), (5000, 6000, False), (1400, 1800, False)])
def test_a_segment_that_barely_touches_the_caption_is_not_its_evidence(start, end, found):
    """重疊不到字幕三成的一段，不算這一句的證據。"""
    row = segment(list("今天我们看"), step=100)
    assert bool(slice_evidence(row, at(start, end), "heard")) is found


def test_without_word_times_only_a_whole_segment_counts():
    row = dict(start_ms=1000, end_ms=3000, heard="前半句后半句")
    assert [slice_evidence(row, at(*span), "heard") for span in ((1000, 3000), (900, 3100), (1001, 3000), (1000, 2999))] == ["前半句后半句"] * 2 + [""] * 2


def test_a_known_character_range_is_used_exactly():
    row = segment(list("今天去打进曲关卡"), "今天去打禁区关卡")
    assert slice_evidence(row, at(1000, 3400), "heard", text_range=(4, 6)) == "禁区"
    for wrong in ((-1, 2), (3, 3), (5, 4), (0, 9)):
        assert slice_evidence(row, at(1000, 3400), "heard", text_range=wrong) == ""
    assert slice_evidence(row, at(1000, 3400), "heard", text_range=(0, 8)) == "今天去打禁区关卡"


def test_very_long_segments_are_cut_only_when_the_letters_match():
    words = [f"word{n}" for n in range(200)]
    row = segment(words, " ".join(words), step=100)
    assert slice_evidence(row, at(11_000, 11_300), "heard") == "word100 word101 word102"
    row["heard"] = row["heard"].replace("word7 ", "ward7 ")
    assert slice_evidence(row, at(11_000, 11_300), "heard") == "", "太長又對不起來時不猜"


@pytest.mark.parametrize("parts, joined", [
    (["talk to", "you"], "talk to you"), (["talk to ", "you"], "talk to you"), (["talk to", " you"], "talk to you"), (["今天", "去打"], "今天去打"),
    (["玩", "game"], "玩game"), (["game", "玩"], "game玩"), (["", None, "only"], "only"), (["a", "", "b"], "a b"), ([], ""),
])
def test_pieces_are_joined_as_people_write_them(parts, joined):
    assert join_pieces(parts) == joined
