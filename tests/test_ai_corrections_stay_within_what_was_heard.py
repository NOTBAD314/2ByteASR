"""AI 校對只能改「有根據的局部錯字」。

數字、英文、整句意思、沒聽到的刪字都不可以被它改掉；沒有採用的建議一定留下原因，使用者才查得到。
"""
import random

import pytest

import subtitle_core  # noqa: F401  產品的載入順序：先它，再校對模組
from twobyteasr.subtitle_rules import correction_safety as safety


def correct(text, *edits, heard=None, sources=("firered", "review"), **options):
    """``heard``：獨立辨識聽到的整句；預設兩套都這樣聽。"""
    evidence = [(family, heard) for family in sources] if heard else []
    decisions = []
    result, applied = safety.apply_correction_edits(text, [value for _, value in evidence], list(edits), independent_sources=evidence,
                                                    decisions=decisions, **options)
    return result, applied, [row["rule_id"] for row in decisions]


def edit(source, target, **fields):
    return {"from": source, "to": target, **fields}


FIX = edit("进曲", "禁区")
SENTENCE, FIXED = "今天去打进曲关卡", "今天去打禁区关卡"


def test_a_supported_local_fix_is_applied_and_described():
    result, applied, rejected = correct(SENTENCE, edit("进曲", "禁区", basis="读音相同", evidence="两套都是禁区"), heard=FIXED)
    assert result == FIXED and rejected == []
    row, = applied
    assert (row["from"], row["to"], row["basis"], row["evidence"], row["actual_independent_exact_support"]) == (
        "进曲", "禁区", "读音相同", "两套都是禁区", 2)


@pytest.mark.parametrize("sources, votes", [(("firered",), 1), (("firered", "firered"), 1), (("firered", "review"), 2)])
def test_copies_of_one_source_count_once(sources, votes):
    assert correct(SENTENCE, FIX, heard=FIXED, sources=sources)[1][0]["actual_independent_exact_support"] == votes


@pytest.mark.parametrize("text, change, heard", [
    ("这个角色抽了三十抽", edit("三十抽", "四十抽"), "这个角色抽了四十抽"),
    ("等级80级了", edit("80级", "90级"), "等级90级了"),
    ("用UP主的号", edit("UP主", "阿婆主"), "用阿婆主的号"),
    ("这个角色抽了三十抽", edit("抽了", "抽"), "这个角色抽三十抽"),
    ("他来了没有", edit("来", "莱"), "他莱了没有"),
    ("开始进攻把吧", edit("进攻把", "进攻吧"), "开始进攻吧吧"),
    ("他真的好帅啊我天", edit("好帅啊", "真的强"), "他真的真的强我天"),
    ("我觉得这个很好玩", edit("我觉得这个很好玩", "完全不同的一句话"), None),
    ("他说的对", edit("说的对", "说得对"), None),
], ids=["spoken number", "digits", "latin", "deleted word", "single character", "doubled at the edge", "sounds different", "whole sentence", "unheard"])
def test_what_must_never_be_changed_stays(text, change, heard):
    result, applied, rejected = correct(text, change, heard=heard)
    assert result == text and applied == [] and len(rejected) >= 1


def test_one_character_inside_a_phrase_needs_two_independent_sources():
    change = edit("说的对", "说得对")
    assert correct("他说的对", change, heard="他说得对")[0] == "他说得对"
    assert correct("他说的对", change, heard="他说得对", sources=("review",))[0] == "他说的对"


def test_the_streamers_words_are_kept_when_someone_talks_over_them():
    assert correct(SENTENCE, FIX, heard=FIXED, protect_primary_speaker=True) == (SENTENCE, [], ["overlapping_speaker_protection"])


def test_a_place_that_is_not_unique_needs_its_position():
    twice, both = "今天去打进曲关卡和进曲", "今天去打禁区关卡和禁区"
    assert correct(twice, FIX, heard=both)[::2] == (twice, ["source_not_unique_or_missing"])
    first, second = edit("进曲", "禁区", start=4, end=6), edit("进曲", "禁区", start=9, end=11)
    assert correct(twice, second, heard=both)[0] == "今天去打进曲关卡和禁区"
    assert correct(twice, first, second, heard=both)[0] == correct(twice, second, first, heard=both)[0] == both
    result, applied, rejected = correct(twice, second, second, heard=both)
    assert result == "今天去打进曲关卡和禁区" and len(applied) == 1 and rejected == ["already_applied"]


@pytest.mark.parametrize("start, end", [(3, 5), (4, 7), (-1, 2), (4, 4), (6, 4), (4, 99), ("4", "6"), (4, None), (4.0, 6.0), (True, 2)])
def test_a_wrong_position_changes_nothing(start, end):
    assert correct(SENTENCE, edit("进曲", "禁区", start=start, end=end), heard=FIXED) == (SENTENCE, [], ["invalid_original_span"])


def test_overlapping_positions_change_a_place_only_once():
    result, applied, rejected = correct(SENTENCE, edit("进曲", "禁区", start=4, end=6), edit("打进曲", "打禁曲", start=3, end=6), heard=FIXED)
    assert result == FIXED and len(applied) == 1 and rejected == ["invalid_original_span"]


def test_later_positions_follow_a_longer_replacement():
    """位置一律是原句的位置；前面改長了，後面的仍要改對地方。"""
    text, heard = "我喜玩进曲再玩进曲", "我喜欢玩禁区再玩禁区"
    longer, last = edit("喜玩", "喜欢玩", start=1, end=3), edit("进曲", "禁区", start=7, end=9)
    for order in ([longer, last], [last, longer]):
        result, applied, _ = correct(text, *order, heard=heard)
        assert len(applied) == 2 and result == "我喜欢玩进曲再玩禁区"


def test_pronouns_follow_the_story_but_a_reason_that_says_keep_it_wins():
    text = "他们在这里等他们"
    assert correct(text, edit("他们", "她们", start=6, end=8))[0] == "他们在这里等她们"
    result, applied, rejected = correct(text, edit("他们", "她们", start=6, end=8, evidence="主稿“他”已正确"))
    assert result == text and not applied and rejected == ["pronoun_proposal_contradicts_retain_reason"]


def test_a_whole_sentence_proposal_keeps_only_its_close_sounding_parts():
    result, applied, _ = correct("骑完了要迟到了", edit("骑完了要迟到了", "起晚了要迟到啦", basis="语境"))
    assert result == "起晚了要迟到了" and [(row["from"], row["to"]) for row in applied] == [("骑完", "起晚")]
    assert applied[0]["basis"].startswith("语境")


def test_broken_suggestions_do_not_stop_the_good_one():
    result, applied, rejected = correct(SENTENCE, None, "x", edit("", "禁区"), edit("进曲", ""), FIX, heard=FIXED)
    assert result == FIXED and len(applied) == 1 and rejected == ["invalid_or_no_effect"] * 2
    assert safety.apply_correction_edits(SENTENCE, [], {"from": "进曲", "to": "禁区"}, independent_sources=[]) == (SENTENCE, [])


def test_repeating_or_confirming_is_reported_as_done_not_as_refused():
    decisions = []
    result, applied = safety.apply_correction_edits(SENTENCE, [], [edit("关卡", "关卡"), FIX, FIX], independent_sources=[], decisions=decisions)
    assert result == FIXED and len(applied) == 1
    assert [row["state"] for row in decisions] == ["completed_no_change", "already_applied"] and not any(row["accepted"] for row in decisions)


def test_random_suggestions_never_touch_numbers_or_latin_and_are_all_accounted_for():
    """隨機的建議：數字與英文順序不變，沒被點名的字不變，每一條不是採用就是有原因。"""
    pick = random.Random(11)
    words = ["今天", "进曲", "禁区", "三十抽", "四十抽", "80级", "UP", "关卡", "抽了", "他们", "她们", "说的对", "说得对", "两个", "喜玩", "喜欢玩"]
    alike = [("进曲", "禁区"), ("他们", "她们"), ("说的对", "说得对"), ("喜玩", "喜欢玩"), ("三十抽", "四十抽"), ("UP", "阿婆")]

    def protected(text):
        from twobyteasr.subtitle_rules.number_fidelity import numeric_events
        return [event.value for event in numeric_events(text)], "".join(c for c in text if c.isascii() and c.isalpha())
    applied_total = 0
    for _ in range(250):
        text = "".join(pick.choices(words, k=pick.randint(2, 6)))
        edits = [edit(*(pick.choice(alike) if pick.random() < 0.6 else pick.choices(words, k=2))) for _ in range(pick.randint(1, 5))]
        heard = text
        for change in edits:
            heard = heard.replace(change["from"], change["to"])
        result, applied, rejected = correct(text, *edits, heard=pick.choice([None, heard, heard]))
        replayed = safety.clean_subtitle_text(text)
        for row in applied:
            assert replayed.count(row["from"]) == 1
            replayed = replayed.replace(row["from"], row["to"])
        assert result == replayed and protected(result) == protected(text), (text, edits, result)
        assert len(applied) + len(rejected) >= len(edits)
        applied_total += len(applied)
    assert applied_total > 30


# ---- 兩套辨識互相對照 --------------------------------------------------------------

@pytest.mark.parametrize("primary, other, confidence, allowed", [
    (SENTENCE, FIXED, 0.95, True),
    (SENTENCE, "明天去打进曲关卡", 0.95, False), (SENTENCE, "明天去打进曲关卡", 0.60, True), (SENTENCE, "明天去打进曲关卡", 0.61, False),
    (SENTENCE, "今天去打进曲关口", 0.60, True), (SENTENCE, "明天去打进曲关口", 0.10, False),
    (SENTENCE, "今天去打进曲", 0.10, False), ("", "今天", 0.10, False), ("今天", "", 0.10, False),
    ("小保底歪了吧", "小保敌歪了吧", 0.10, False), ("我抽三十抽呢", "我抽四十抽呢", 0.10, False),
    ("我真的服了", "我真真服了", 0.10, False), ("我真真服了", "我真真福了", 0.10, True), ("他哈的笑", "他哈哈笑", 0.10, True),
])
def test_when_another_recogniser_may_overrule_the_transcript(primary, other, confidence, allowed):
    assert safety.consensus_candidate_is_safe(primary, other, confidence) is allowed


@pytest.mark.parametrize("left, right, same", [
    (SENTENCE, FIXED, True), ("一样", "一样", True), (SENTENCE, "今天去打牛肉关卡", False), (SENTENCE, "今天去打关卡", False),
    (SENTENCE + "牛", FIXED + "马", False), ("牛" + SENTENCE, "马" + FIXED, False), ("", "今天", False), ("今天", "", False),
])
def test_two_transcripts_agree_only_if_every_difference_sounds_alike(left, right, same):
    assert safety.reference_differences_are_compatible(left, right) is same


@pytest.mark.parametrize("corrected, alternates, allowed", [
    ("今天，去打进曲关卡", (), True), ("", (), False), (FIXED, (), True),
    ("今天", (), False), (SENTENCE + "然后我们再去打一次别的东西吧", (), False),
    ("今今天去打进曲关卡", ("今今天去打进曲关卡",), False), ("今今天去打进曲关卡", ("今今天去打进曲关卡", "今今天去打禁区关卡"), True),
    ("明早回家吃饭睡觉", (), False),
])
def test_the_whole_line_check(corrected, alternates, allowed):
    assert safety.correction_is_safe(SENTENCE, corrected, alternates)[0] is allowed


def test_differences_are_listed_one_by_one():
    assert safety.build_asr_difference_hints("今天去打进曲关卡吧", "今天去打禁区关口吧") == [
        {"primary": "进曲", "alternate": "禁区"}, {"primary": "卡", "alternate": "口"}]
    assert safety.build_asr_difference_hints(SENTENCE, "，" + SENTENCE) == safety.build_asr_difference_hints(SENTENCE, "") == []
    assert len(safety.build_asr_difference_hints("一a二b三c四d五e六f七g八h九i十j", "一k二k三k四k五k六k七k八k九k十k")) == 8


@pytest.mark.parametrize("text, context, expected", [
    ("我抽了三十冲", "", [("三十冲", "三十抽")]), ("我花了三十冲", "", []), ("我花了三十冲", "卡池", [("三十冲", "三十抽")]),
    ("五叔出了", "抽卡", [("五叔出了", "50抽出了")]), ("一冲两冲三冲", "抽卡", [("一冲", "一抽"), ("两冲", "两抽")]),
])
def test_number_hints_appear_only_when_talking_about_pulls(text, context, expected):
    assert [(row["heard"], row["candidate"]) for row in safety.build_gacha_quantity_hints(text, context)] == expected


@pytest.mark.parametrize("text, context, expected", [
    ("出了双方", "卡池", [("双方", "双黄")]), ("出了双方", "", []), ("今天的出版会非常欧", "保底", [("出版", "抽卡")]),
    ("今天的出版会非常欧", "", []), ("今天的出版社", "保底", []),
])
def test_term_hints_appear_only_when_talking_about_pulls(text, context, expected):
    assert [(row["heard"], row["candidate"]) for row in safety.build_gacha_term_hints(text, context)] == expected
