"""譯文裡的數字、金額與百分比必須和原文是同一個量；寫法不同（萬／million／逗號小數）不算錯，數值或幣別不同就要抓出來。"""
from decimal import Decimal

import pytest

import subtitle_core  # noqa: F401  載入順序
from twobyteasr.subtitle_rules.translation_fidelity import decimal_value, equivalent_standalone, quantities, quantity_mismatch, source_quantities, standalone_quantity


def amounts(text, language, *, source=False):
    found = source_quantities(text, language) if source else quantities(text, language)
    return sorted((kind, str(value.normalize()) if value % 1 else str(int(value))) for (kind, value), count in found.items() for _ in range(count))


@pytest.mark.parametrize("text, language, value", [
    ("1.234", "en", "1.234"), ("1,234", "en", "1234"), ("1.234", "de", "1234"), ("1,234", "de", "1.234"), ("1,234.5", "en", "1234.5"), ("1.234,5", "de", "1234.5"), ("1,234,567", "de", "1234567"), ("1.234.567", "en", "1234567"),
    ("0,5", "it", "0.5"), ("-12", "zh", "-12"), ("+3.0", "zh", "3.0"), ("3万", "zh", "30000"), ("1.5亿", "zh", "150000000"), ("2万亿", "zh", "2000000000000"), ("9" * 65, "zh", None), ("一", "zh", None)])
def test_written_numbers_follow_the_habits_of_their_language(text, language, value):
    assert decimal_value(text, language) == (None if value is None else Decimal(value))


@pytest.mark.parametrize("text, language, expected", [
    ("共1億2500万人", "zh", [("number", "125000000")]), ("1億 2500万", "zh", [("number", "100000000"), ("number", "25000000")]), ("3万5千", "zh", [("number", "35000")]), ("5千3万", "zh", [("number", "30000"), ("number", "5000")]),
    ("花了三万五千元", "zh", [("currency:CNY", "35000")]), ("美元100", "zh", [("currency:USD", "100")]), ("US$1.2 million", "en", [("currency:USD", "1200000")]), ("$5k", "en", [("currency:USD", "5000")]), ("-$20", "en", [("currency:USD", "-20")]),
    ("¥300", "zh", [("currency:CNY", "300")]), ("¥300", "ja", [("currency:JPY", "300")]), ("¥300", "en", [("currency:JPY_OR_CNY", "300")]), ("$30元", "zh", [("currency:conflicting", "30")]), ("¥30円", "en", [("currency:JPY", "30")]),
    ("百分之三十", "zh", [("percent", "30")]), ("30%", "zh", [("percent", "30")]), ("30 percent", "en", [("percent", "30")]), ("百分百", "zh", [("percent", "100")]), ("负五度", "zh", [("number", "-5")]), ("minus 5", "en", [("number", "-5")]),
    ("三点一四", "zh", [("number", "3.14")]), ("三点五万", "zh", [("number", "35000")]), ("负三点五", "zh", [("number", "-3.5")]), ("十点十五分", "zh", [("number", "10"), ("number", "15")]), ("三分之一", "zh", [("number", "1")]),
    ("两分半", "zh", [("number", "2.5")]), ("3分半", "zh", [("number", "3.5")]), ("5 e mezzo", "it", [("number", "5.5")]), ("三四年", "zh", [("number", "3"), ("number", "34"), ("number", "4")]), ("负3分半", "zh", [("number", "-3.5")]),
    ("one hundred and twenty three", "en", [("number", "123")]), ("two million five hundred thousand", "en", [("number", "2500000")]), ("one two", "en", []), ("twenty one", "en", [("number", "21")]), ("twenty eleven", "en", []),
    ("hundred", "en", []), ("twelve hundred", "en", []), ("one thousand million", "en", []), ("v2.5 A100 1.2.3", "en", []), ("1\u202f234\u00a0567", "fr", [("number", "1234567")]), ("1 234", "fr", [("number", "1"), ("number", "234")]), ("第12345678901号", "zh", [("number", "12345678901")])])
def test_every_way_of_writing_an_amount(text, language, expected):
    assert amounts(text, language) == sorted(expected)


@pytest.mark.parametrize("text, language, expected", [
    ("これは十分です", "ja", []), ("一般来说", "zh", []), ("二十个人", "zh", [("number", "20")]), ("十个人", "zh", []), ("两个人", "zh", []), ("二十", "zh", [("number", "20")]), ("三万观众", "zh", [("number", "30000")]),
    ("only one of them", "en", []), ("One.", "en", [("number", "1")]), ("twenty five people", "en", [("number", "25")]), ("五十ドル 100ドル", "ja", [("number", "100")]), ("今天三十度", "zh", [])])
def test_words_of_the_source_that_only_might_be_amounts_are_not_demanded(text, language, expected):
    assert amounts(text, language, source=True) == sorted(expected)


@pytest.mark.parametrize("source, output, languages, wrong", [
    ("He paid $300 for it", "他花了300美元", ("en", "zh"), False), ("He paid $300 for it", "他花了300元", ("en", "zh"), True), ("He paid $300 for it", "他花了三百美元", ("en", "zh"), False), ("He paid $300", "他花了钱", ("en", "zh"), True),
    ("1.2 million views", "120万次观看", ("en", "zh"), False), ("1.2 million views", "12万次观看", ("en", "zh"), True), ("3万人が来た", "30,000 people came", ("ja", "en"), False), ("3万人が来た", "3,000 people came", ("ja", "en"), True),
    ("It is 100% safe", "这完全安全", ("en", "zh"), False), ("It is 100% safe", "这很安全", ("en", "zh"), True), ("It is 90% safe", "这完全安全", ("en", "zh"), True), ("It is 100% safe", "这50%完全安全", ("en", "zh"), True),
    ("5 cats and 5 dogs", "5只猫和5只狗", ("en", "zh"), False), ("5 cats and 5 dogs", "5只猫和狗", ("en", "zh"), True), ("$300", "300美元，也就是2000元", ("en", "zh"), True), ("$300 now", "300美元，300美元", ("en", "zh"), True),
    ("¥500", "500日元", ("en", "zh"), False), ("¥500", "500美元", ("en", "zh"), True), ("300", "300和500", ("en", "zh"), True), ("300", "三百", ("en", "zh"), False), ("no numbers here", "这里有5个", ("en", "zh"), False),
    ("300 people", "400 personas", ("en", "es"), False), ("1.500 euro", "1500欧元", ("it", "zh"), False), ("1.500 euro", "1.5欧元", ("it", "zh"), True), ("50%", "50", ("en", "zh"), True)])
def test_a_changed_amount_is_caught_and_a_changed_spelling_is_not(source, output, languages, wrong):
    assert quantity_mismatch(source, output, *languages) is wrong


@pytest.mark.parametrize("text, language, value", [
    ("300万。", "zh", ("number", Decimal(3000000))), ("「三百」", "zh", ("number", Decimal(300))), ("300 people", "en", None), ("Three hundred!", "en", ("number", Decimal(300))), ("三百", "en", None), ("three million", "zh", None), ("3 5", "zh", None), ("$5.", "en", ("currency:USD", Decimal(5))),
    ("", "zh", None), ("三百", "", ("number", Decimal(300))), ("300 million", "ja", None)])
def test_a_caption_that_is_only_an_amount(text, language, value):
    assert standalone_quantity(text, language) == value


def test_two_captions_that_are_the_same_amount():
    assert equivalent_standalone("Three million", "300万", "en", "zh") and equivalent_standalone("¥5", "5日元", "en", "zh")
    assert not equivalent_standalone("Three million", "30万", "en", "zh") and not equivalent_standalone("$5", "5元", "en", "zh") and not equivalent_standalone("hello", "你好", "en", "zh") and not equivalent_standalone("5", "五个人", "en", "zh")
