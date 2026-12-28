"""智能校對的建議：沒打開的開關（標點、口吃）絕不能被改；沒有證據不能多字或少字；數字、專有名詞、正常語氣詞不動；有證據的真正修正才放行。"""
import random

import pytest

from twobyteasr.glossary.proofread_constraints import (PUNCTUATION, constrain_text, issue_allowed, local_reference_support, punctuation_change_only, quoted_evidence, repeated_deletion)
from twobyteasr.glossary.proofread_policy import issue_enabled, pending_issue, repetition_cleanup, whole_repetition
from twobyteasr.glossary.proposal_safety import numeric_expression_at, quantity_spans, review_change_reason, weak_proposal_reason

OFF, MARKS, CLEAN = dict(cleanup=False, punctuation=False), dict(cleanup=False, punctuation=True), dict(cleanup=True, punctuation=False)


def marks(text):
    return "".join(char for char in text if char in PUNCTUATION)


def words(text):
    return "".join(char for char in text if char not in PUNCTUATION and not char.isspace())


@pytest.mark.parametrize("seed", range(6))
def test_with_punctuation_off_no_mark_is_ever_touched(seed):
    pick = random.Random(seed)
    letters = list("我们先打这个怪物然后回来，。！？ ABab12ですー")
    for _ in range(400):
        before = "".join(pick.choice(letters) for _ in range(pick.randint(1, 14)))
        after = list(before)
        for _ in range(pick.randint(1, 4)):
            at = pick.randint(0, len(after))
            if pick.random() < .5 and at < len(after):
                after[at] = pick.choice(letters)
            elif pick.random() < .5 and at < len(after):
                del after[at]
            else:
                after.insert(at, pick.choice(letters))
        for evidence in (False, True):
            result = constrain_text(before, "".join(after), OFF, evidence=evidence)
            assert marks(result) == marks(before), (before, "".join(after), result)


@pytest.mark.parametrize("before, after, options, result", [
    ("我门先走", "我们先走", {}, "我们先走"),                                                                   # 一個字換一個字
    ("我们先走", "我们先走吧", {}, "我们先走"), ("我们先走吧", "我们先走", {}, "我们先走吧"), ("我们先走", "我们一起先走", {}, "我们先走"),
    ("我们先走", "我们一起先走", dict(evidence=True), "我们一起先走"), ("我们先走吧", "我们先走", dict(evidence=True), "我们先走"),        # 有證據才可以增減
    ("我门先走吧", "我们先走。", {}, "我们先走吧"),                                                             # 好的留下，不行的退回
    ("Mimecraft很好玩", "Minecraft很好玩", {}, "Minecraft很好玩"), ("Minecaft很好玩", "Minecraft很好玩", {}, "Minecraft很好玩"),
    ("すごーい", "すごい", {}, "すごーい"), ("すごーい", "すごい", dict(evidence=True), "すごい"), ("すごーい", "すごい", dict(lexical=True), "すごい"),
    ("我们先走", None, {}, "我们先走"), ("我们先走", "我们先走", {}, "我们先走"),
])
def test_only_what_is_supported_gets_through(before, after, options, result):
    assert constrain_text(before, after, OFF, **options) == result


def test_each_switch_opens_only_its_own_door():
    before, after = "我我们先走好吗", "我们先走，好吗？"
    assert constrain_text(before, after, OFF) == before
    assert constrain_text(before, after, MARKS) == "我我们先走，好吗？" and constrain_text(before, after, CLEAN) == "我们先走好吗"
    assert constrain_text(before, after, dict(cleanup=True, punctuation=True)) == after
    assert constrain_text("我们先走", "我们走", CLEAN) == "我们先走"                                               # 不是重複就不是口吃


@pytest.mark.parametrize("text, start, end, repeated", [("我我们", 0, 1, True), ("我我们", 1, 2, True), ("我们我们走", 0, 2, True), ("走走走走", 0, 3, True), ("我们 我们走", 0, 2, True), ("我们走", 0, 1, False), ("他们我们走", 0, 2, False)])
def test_a_repeated_piece_is_one_that_stands_next_to_its_copy(text, start, end, repeated):
    assert repeated_deletion(text, start, end) is repeated


@pytest.mark.parametrize("before, after, only", [("好的", "好的。", True), ("好的。", "好的", True), ("好,的", "好，的", True), ("好的 吧", "好的，吧", True), ("好的", "好 的", False), ("好的", "好得。", False), ("好的", "好的", False)])
def test_a_change_of_marks_is_told_from_a_change_of_words(before, after, only):
    assert punctuation_change_only(before, after) is only


# --- 證據 -------------------------------------------------------------------

@pytest.mark.parametrize("references, supported", [
    (["我们一起先走吧大家"], True), (["一起"], False), ([], False), ([None, ""], False), (["我们先走"], False), (["他说我们一起先走"], True), (["大家一起吃饭"], False)])
def test_a_quote_must_contain_the_changed_place_itself(references, supported):
    assert local_reference_support("我们先走", "我们一起先走", references) is supported


def test_every_changed_place_needs_its_own_quote():
    before, after = "我门今天下午要去打那个大怪物", "我们今天下午要去打那个大魔物"
    assert local_reference_support(before, after, ["我们今天下午", "打那个大魔物"]) and not local_reference_support(before, after, ["我们今天下午"])
    assert not local_reference_support(before, "  ", ["  "]) and not local_reference_support(before, before, [before + "吧"])


@pytest.mark.parametrize("change, fine", [
    (dict(evidence_source="asr2", evidence_quote="一起先走", reason="漏字"), True), (dict(evidence_source="asr2", evidence_quote="沒說過", reason="漏字"), False), (dict(evidence_source="別的", evidence_quote="一起先走", reason="漏字"), False),
    (dict(evidence_source="asr2", evidence_quote=" ", reason="漏字"), False), (dict(evidence_source="asr2", evidence_quote="一起先走", reason=" "), False), (dict(evidence_source="asr2", evidence_quote=3, reason="漏字"), False), ({}, False)])
def test_a_quote_must_really_be_in_the_source(change, fine):
    assert quoted_evidence(change, {"asr2": "我们一起先走"}) is fine


# --- 數字、專名、語氣詞 -----------------------------------------------------

@pytest.mark.parametrize("text, piece, inside", [("打了三次怪", "三次", True), ("打了三次怪", "次", True), ("打了三次怪", "怪", False), ("打了三次怪", "了", False), ("伤害提高20%了", "20", True), ("伤害提高20%了", "伤害", False), ("第二关", "二", True), ("他减少了", "减少", False)])
def test_amounts_are_left_to_the_person(text, piece, inside):
    start = text.index(piece)
    assert numeric_expression_at(text, start, start + len(piece)) is inside
    if inside:
        assert review_change_reason(text, (start, start + len(piece)), "别的") == "quantity_in_context"
    assert all(text[a:b] for a, b in quantity_spans(text))


@pytest.mark.parametrize("text, piece, new, reason", [
    ("我们去打胡桃吧", "胡桃", "核桃", "already_correct_term"), ("我们去打胡桃吧", "桃", "逃", "already_correct_term"), ("我们去打胡逃吧", "胡逃", "胡桃", ""),
    ("我们去打胡桃吧", "吧", "", "normal_outer_particle"), ("好啊我们走", "好啊", "好", "normal_outer_particle"), ("berlin很远", "berlin", "BerLIN", ""), ("我们走", "我们", "我们", "no_change"),
])
def test_known_names_and_normal_particles_are_not_corrected(text, piece, new, reason):
    start = text.index(piece)
    assert review_change_reason(text, (start, start + len(piece)), new, names=("胡桃", "钟离"), inferred=False) == reason


@pytest.mark.parametrize("span", [None, (1,), (0, 9), (2, 1), (-1, 1), ("0", "1"), (True, 2), [0, 1, 2]])
def test_a_place_outside_the_line_is_refused(span):
    assert review_change_reason("我们走", span, "他") == "invalid_span"


@pytest.mark.parametrize("text, piece, new, options, refused", [
    ("我们去打胡逃", "胡逃", "胡桃", {}, False), ("我们去打胡逃", "胡逃", "天空", {}, True), ("我们去打胡逃", "胡逃", "天空", dict(evidence=True), False), ("我们去打胡逃", "胡逃", "天空", dict(confirmed_alias=True), False),
    ("我们去打那个胡逃", "那个胡逃", "那位很强的胡桃", {}, True), ("是吗，我们走", "吗，我", "妈，我", {}, True), ("是吗，我们走", "吗，我", "妈，我", dict(confirmed_alias=True), True), ("好但是不行", "但是", "蛋是", {}, False)])
def test_a_guess_must_at_least_sound_alike(text, piece, new, options, refused):
    start = text.index(piece)
    assert bool(weak_proposal_reason(text, (start, start + len(piece)), new, **options)) is refused


# --- 清單上顯示哪些 ---------------------------------------------------------

def issue(text, piece, new, **extra):
    start = text.index(piece)
    return dict(kind="typo", span=[start, start + len(piece)], original=piece, replacement=new, **extra)


def test_repetition_is_only_offered_with_its_switch_on():
    text = "然后然后我们先走"
    row = issue(text, "然后然后", "然后")
    assert repetition_cleanup(row, text) and issue_enabled(row, True, text) and not issue_enabled(row, False, text)
    assert issue_enabled({**row, "checked": True}, False, text)                                               # 已經套用的不會消失
    assert not repetition_cleanup(issue("我们先走", "先走", "走"), "我们先走") and not repetition_cleanup(issue("我我门走", "我我门", "我们"), "我我门走")
    assert not repetition_cleanup({**row, "kind": "term"}, text) and repetition_cleanup({**row, "kind": "stutter"}, "")
    assert whole_repetition("我我我", "我") and whole_repetition("好的，好的", "好的") and not whole_repetition("我我们", "我") and not whole_repetition("我", "我") and not whole_repetition("我我", "")


def test_you_and_i_are_never_removed_by_a_suggestion():
    for text, piece, new in (("我我们先走", "我我", "我"), ("他他他说", "他他他", "他"), ("我们先走", "我们", "")):
        assert not issue_enabled(issue(text, piece, new, cleanup=True), True, text)


def test_a_suggestion_for_text_that_has_changed_is_not_offered():
    text = "我门先走"
    row = issue(text, "门", "们")
    assert issue_allowed(row, text, OFF) and pending_issue(row, True, text)
    assert not issue_allowed(row, "他门先走呀"[1:], OFF) and not issue_allowed(row, "我", OFF)
    for state in ("checked", "stale", "reviewed"):
        assert not pending_issue({**row, state: True}, True, text)
    assert issue_allowed({**row, "checked": True}, "完全不同", OFF)
    for broken in ({**row, "span": [1]}, {**row, "span": ["1", 2]}, {**row, "span": [2, 1]}, {**row, "original": "们"}):
        assert not issue_allowed(broken, text, OFF)
    comma = issue("好的走", "好的", "好的，")
    assert not issue_enabled(comma, True, "好的走") and issue_enabled({**comma, "_allow_punctuation": True}, True, "好的走")
