"""Keep the numeric value and the Studio unit on subsequent passes."""
from decimal import Decimal
import pytest
import subtitle_core as core
from twobyteasr.subtitle_rules.number_fidelity import format_numbers


@pytest.mark.parametrize("text,value", [("一万二", 12000), ("十万五", 105000), ("一亿二", 120000000)])
def test_scale(text, value):
    result = format_numbers(text)[0]
    assert result[-1] in "万亿"
    assert Decimal(result[:-1]) * {"万": 10000, "亿": 100000000}[result[-1]] == value
    assert format_numbers(result)[0] == result


@pytest.mark.parametrize("text,shown", [("二百五", "二百五"), ("一共二百五", "一共250"),
                                       ("一百五级", "150级"), ("一百一个", "一百一个")])
def test_spoken_context(text, shown):
    assert format_numbers(text)[0] == shown
    assert format_numbers(shown)[0] == shown


def test_thousands_separator():
    for source in ("一共2,000块", "一共2,000.5块"):
        assert core.clean_subtitle_text(source) == source
