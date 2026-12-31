"""Regression slices from the 4198 s recording. No media, API or private cache required."""
from copy import deepcopy

import pytest
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.number_fidelity import format_numbers, numeric_event_values, format_segment


@pytest.mark.parametrize("source, expected", [
    ("三 十五 一百二十三 一千 九千九百九十九", "3 15 123 1000 9999"),
    ("一万 十万 一百万 一千万 一亿 十亿 一百亿", "1万 10万 100万 1000万 1亿 10亿 100亿"),
    ("1000000000 12500 360000000，-10001", "10亿 1.25万 3.6亿，-1.0001万"),
    # 2026-12-23 (user): 十亿 is written 10亿; a game name keeps its own spelling through the glossary.
    ("云朵记和10亿之境", None),
    ("云朵记和十亿之镜 打了十亿", "云朵记和十亿之镜 打了10亿"),
    ("10万亿 1000000000一", "10万亿 10亿一"),
    ("UID: 123456789 QQ号12345678 打给我 12345678 电话13812345678 账号1000000000", None),
    ("手机号是 1000000000 型号 RTX 12345 UID 1234 567890 12345678@qq.com 一万亿", None),
    ("编号12345 版本1.2.34567 型号RTX12345 10.0.0.1 23:59:59", None),
    ("19200×10800 12000fps 20000% 10000.01 10000+20000=30000 20261222", None),
    ("1.25万 3.6亿 十有八九 三心二意 三个臭皮匠", None),
    ("负一万 一万二 三万五 2026年 第三章", "-1万 1.2万 3.5万 2026年 第三章"),
])
def test_compact(source, expected):
    terms = ("三个臭皮匠", "十亿之镜")
    actual, records = format_numbers(source, protected_terms=terms)
    assert actual == (expected or source)
    assert format_numbers(actual, protected_terms=terms) == (actual, [])
    assert numeric_event_values(actual) == numeric_event_values(source)
    for e in records:
        assert source[e["start"]:e["end"]] == e["source"]
        assert actual[e["output_start"]:e["output_end"]] == e["value"]


@pytest.mark.parametrize("lang, expected", [("zh", "10亿"), ("ja", "10億"), ("en", "1 billion"), ("fr", "1000000000")])
def test_task_language(lang, expected):
    with language_scope(lang):
        result = format_numbers("1000000000")[0]
        assert result == expected
        assert format_numbers(result) == (result, [])
        assert numeric_event_values(result) == ("1000000000",)


def test_repeated_number_delivery(monkeypatch):
    from twobyteasr.glossary.source_review_policy import _deliver_numbers
    from twobyteasr.subtitle_rules import number_fidelity
    monkeypatch.setattr(number_fidelity, "preference", lambda: True)
    text = "然后十亿金币低概率出现十亿金币"
    row = SpeechSegment(1, 0, 4, text, .8, [WordUnit(i/5, (i+1)/5, ch, .8) for i,ch in enumerate(text)])
    assert len(_deliver_numbers(row)) == 2 and row.text == "然后10亿金币低概率出现10亿金币"
    assert [(w.start,w.end) for w in row.words if w.text=="10亿"] == [(.4,.8), (2.2,2.6)]
    assert not _deliver_numbers(row)                    # already written: nothing changes again
    assert "".join(w.text for w in row.words) == row.text


@pytest.mark.parametrize("owner,gap,music,blocked", [
    ("firered-gap-fill", .35, True, False), ("firered-gap-fill", .05, True, True),
    ("api-primary", .35, True, True), ("firered-gap-fill", .35, False, True)])
def test_separate_gap_candidate_from_main_clause(owner, gap, music, blocked):
    import subtitle_core
    from twobyteasr.subtitle_rules.grouping_quality import quality_for_segments
    from twobyteasr.subtitle_rules.ai_boundary_policy import select_model_boundary_domain, inspect
    rows = [SpeechSegment(514,2090.39,2092.47,"小报里面都有说过的",.78,[],speaker="S00",primary_source="api-primary"),
            SpeechSegment(515,2092.47+gap,2094.66,"一个浪漫结局 星星点",.8,[],speaker="S00",primary_source=owner)]
    if music:
        rows[1].caption_arbitration["background_music_evidence"] = True
    with language_scope("zh"):
        q = quality_for_segments(rows, acoustic_evidence=((),{}))
        select_model_boundary_domain(q)
        issues = inspect(q,[9,18])
        assert bool([x for x in issues if x.get("reason")=="boundary_not_allowed"]) == blocked
        if not blocked:
            assert not issues


def test_retry_budget_protects_late_batches_without_extra_calls():
    from twobyteasr.subtitle_rules.grouping_quality_request import QualityRetryBudget
    budget = QualityRetryBudget()
    budget.register_batches(range(1, 28))
    # The first 17 batches in the recording spent every slot, including
    # 11 second-round repairs. The last 10 got no opportunity to split.
    for batch in range(1, 28):
        grant = budget.take(1024, batch, windows=16)
        assert grant and grant[0] >= 256
        assert not budget.take(1024, batch, beyond_share=True)
    assert budget.summary()["requests_used"] == budget.requests == 27
    assert budget.tokens_reserved <= budget.tokens
    # A batch with a usable first answer releases its unused allowance.
    spare = QualityRetryBudget()
    spare.register_batches(range(1, 28))
    spare.finish_batch(1)
    assert spare.take(1024, 2)
    assert spare.take(1024, 2, beyond_share=True)
    assert not spare.take(1024, 2, beyond_share=True)


def test_article_is_not_always_a_quantity():
    source = "一次性补发 在一块 看下一张 每一位 第一个 一段时间"
    assert format_numbers(source)[0] == source
    assert format_numbers("一 三 五 七 九")[0] == "1 3 5 7 9"


def test_local_probability_qualifies_the_following_action():
    import subtitle_core
    text = "然后十亿之镜低概率出现十亿之镜"
    units = [WordUnit(i/5, (i+1)/5, ch, .8) for i, ch in enumerate(text)]
    with language_scope("zh"):
        rows = subtitle_core.build_local_source_cues([SpeechSegment(1, 0, 3., text, .8, units)])
    assert [r.text for r in rows] == ["然后十亿之镜", "低概率出现十亿之镜"]
