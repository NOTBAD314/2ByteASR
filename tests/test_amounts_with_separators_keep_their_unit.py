"""An amount written with separators and a unit (2,000万) stays as it was recognized.

The number rules read its last group as an amount of its own, so 2,000万 became 2,0
and 1,234万 became 1,2340000. Invented lines only: no model, audio, account or network.
"""
import pytest

import subtitle_core as core  # first: the application's modules import each other
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules.number_fidelity import format_numbers, format_segment, numeric_unsafe_cut_offsets


@pytest.mark.parametrize("text", [
    "播放量2,000万", "一共1,234万", "1，500万金币", "12,800亿", "1,234.5万", "1,234,567万", "第1,500万次", "100到2,000万",
    "2,000万5", "2,000万5千", "1,234万5678", "1亿2,000万", "1亿2,000万5千", "1,234万,2,345万",
])
def test_an_amount_with_separators_and_a_unit_is_not_rewritten(text):
    assert format_numbers(text) == (text, [])


@pytest.mark.parametrize("text,shown", [
    ("2000万", "20000000"), ("1.5万", "15000"), ("12万5千", "125000"), ("3万5", "35000"), ("三千五百块", "3500块"),
    ("一共2,000块", "一共2,000块"),
    # Here the comma is a pause between two amounts.
    ("涨到3万5，200个人", "涨到35000，200个人"), ("百分之5，100个人", "5%，100个人"), ("三千，五百万", "3000，5000000"),
])
def test_other_amounts_are_written_as_before(text, shown):
    assert format_numbers(text)[0] == shown


def test_the_rest_of_the_line_is_still_written_in_digits():
    assert format_numbers("播放量2,000万，还剩三百五十个")[0] == "播放量2,000万，还剩350个"


@pytest.mark.parametrize("amount", ["2,000万", "12,800亿", "1，500万", "1亿2,000万"])
def test_a_caption_does_not_end_inside_such_an_amount(amount):
    before, digits = "播放量", core.content_exact(amount)
    assert not [cut for cut in range(1, len(digits))
                if len(before) + cut not in numeric_unsafe_cut_offsets(before + amount + "次啊")]


def test_a_recognized_line_keeps_the_amount():
    segment = SpeechSegment(1, 10., 13., "这一期播放量2,000万一共三千五百条评论", .8, [], speaker="S01")
    format_segment(segment, protected_terms=())
    assert segment.text == "这一期播放量2,000万一共3500条评论"
