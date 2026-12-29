"""The comma of a Japanese amount is no pause: 12,800円 was shown as 12 800円.

Invented lines only: no model, audio, account or network.
"""
import pytest

import subtitle_core as core  # first: the application's modules import each other
from twobyteasr.subtitle_rules.language_rules import japanese_display_source, language_scope


def shown(text, language="ja"):
    with language_scope(language):
        once = core.clean_subtitle_text(japanese_display_source(text) if language == "ja" else text)
        assert core.clean_subtitle_text(once) == once
        return once


@pytest.mark.parametrize("text", ["合計12,800円です", "1,234,567円", "合計1,234.5円です", "売上は1,234万円です"])
def test_an_amount_keeps_its_comma(text):
    assert shown(text) == text


@pytest.mark.parametrize("text,line", [
    ("はい、12,800円です。どうも", "はい 12,800円です どうも"), ("レベル5、100円です", "レベル5 100円です"),
    ("2,3回、12,3456番", "2 3回 12 3456番"), ("倍率は1.5倍です", "倍率は1.5倍です"), ("東京,大阪", "東京 大阪"),
])
def test_a_pause_is_still_a_space(text, line):
    assert shown(text) == line


def test_a_comma_that_came_from_a_pause_mark_does_not_become_a_separator():
    with language_scope("ja"):
        assert core.clean_subtitle_text(core.clean_subtitle_text("5、100円")) == "5，100円"


def test_chinese_lines_are_written_as_before():
    assert shown("一共2,000块", "zh") == "一共2，000块"
