"""Keep evidence and all UTF-16 units through the actual Chinese delivery rules."""
from copy import deepcopy
import os

import pytest

import subtitle_core as legacy
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules.number_fidelity import NumericEvent, format_numbers, numeric_event_values
from twobyteasr.subtitle_rules.quantity_display import display_quantity


@pytest.mark.skipif(os.name != "nt", reason="Windows LCMapStringEx")
@pytest.mark.parametrize("source, expected", [
    ("𠮷野家", "𠮷野家"), ("😀繁體字", "😀繁体字"),
    ("𠮷野家😀體驗🚀！", "𠮷野家😀体验🚀！"), ("繁體字𠮷", "繁体字𠮷"),
    ("繁體😀\0結尾🥲", "繁体😀\0结尾🥲"), ("🎮🧑‍🚀遊戲⚡️", "🎮🧑‍🚀游戏⚡️"),
])
def test_windows_simplification_keeps_every_utf16_unit(source, expected):
    assert legacy.simplify_chinese(source) == expected


@pytest.mark.parametrize("source", [
    "我操 作失误", "我操作失误", "我操控角色", "接下来由我操作", "我操心的是你", "我操练了半天",
    "我草拟方案", "我草稿丢了", "我草率了", "握草绳", "我手握草药", "我操纵飞机",
])
def test_ambiguity_is_not_permission_to_delete(source):
    assert legacy.normalize_output_text(source) == source


@pytest.mark.parametrize("source,expected", [
    ("我操，这也行", "这也行"), ("卧槽好厉害", "好厉害"),
    ("我操，刚才我操作失误", "刚才我操作失误"), ("我操", ""),
])
def test_editorial_filter_leaves_the_recorded_segment_intact(source, expected):
    words = [WordUnit(i / 10, (i + 1) / 10, char, .95) for i, char in enumerate(source)]
    row = SpeechSegment(3, 0., len(source)/10, source, .95, words, moss_text=source, final_text=source)
    original = deepcopy(row)
    result = legacy.apply_editorial_segment_rules([row], preserve_source_ids=True)
    assert [item.text for item in result] == ([expected] if expected else [])
    assert row == original
    if expected:
        assert result[0].moss_text == source and result[0].words == words


@pytest.mark.parametrize("word, number, digits", [
    ("十二星宫", "十二", "12"), ("十二星宮", "十二", "12"),
    ("三十六天罡", "三十六", "36"), ("七十二地煞", "七十二", "72"),
    ("五条悟", "五", "5"), ("十分严重", "十", "10"), ("八门遁甲", "八", "8"),
    ("七圣召唤", "七", "7"), ("三十六计", "三十六", "36"),
])
def test_complete_expressions_precede_quantities_and_stale_receipts(word, number, digits):
    source = "说到" + word
    changed = source.replace(number, digits)
    assert numeric_event_values(source) == numeric_event_values(changed) == ()
    assert format_numbers(source) == (source, [])
    assert format_numbers(changed, source_text=source)[0] == source
    assert display_quantity(NumericEvent(2, 2 + len(number), number, digits), source, "zh") == number
    actual, events = format_numbers(source + "还有五条鱼打了十分")
    assert actual == source + "还有5条鱼打了10分"
    assert [e["source"] for e in events] == ["五", "十"]


def test_partial_name_is_a_count():
    assert format_numbers("升到十二星还剩三十六天")[0] == "升到12星还剩36天"
