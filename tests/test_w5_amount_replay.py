"""A sanitized model response and controls for a Chinese counter also used as money."""
import pytest

from twobyteasr.subtitle_rules.subtitle_translation import check_numbers
from twobyteasr.subtitle_rules.translation_fidelity import CHANGED, SAME, stated


SOURCE = '给蓝港送的那批电池还差278块。'
REPLY = 'We still need 278 batteries for Bluehaven.'


def test_real_reply_and_the_quantity_given_to_the_translator_agree():
    assert check_numbers(SOURCE, REPLY, 'en', 'zh').status == SAME
    assert stated(SOURCE, 'zh') == [{'kind': 'number', 'value': '278', 'count': 1}]


@pytest.mark.parametrize('source, output', [
    ('这箱饼干还剩 １５６ 塊。', 'There are 156 cookies left in this box.'),
    ('那批砖少了二十块。', 'The shipment is short 20 bricks.'),
    ('庫存還缺36塊。', 'We need 36 more in stock.'),
    ('把木板锯成18块。', 'Saw the board into 18 pieces.'),
    ('货款是600元，这批货还差278块。', 'The bill is 600 yuan. We are short 278 pieces.'),
    ('这批瓷砖还缺30块，每块45元。', 'We need 30 more tiles at 45 yuan apiece.'),
])
def test_count_requires_local_evidence_and_preserves_other_units(source, output):
    assert check_numbers(source, output, 'en', 'zh-Hant').status == SAME


@pytest.mark.parametrize('output', [
    REPLY.replace('278', '279'), 'We still need batteries.',
    'We still need 278 yuan.', 'We still need 278 people.',
    'We still need 278 kg.', 'We still need 278 days.', 'We still need 278%.', 'The 278th.',
])
def test_the_count_cannot_change_or_turn_into_a_unit(output):
    assert check_numbers(SOURCE, output, 'en', 'zh').status == CHANGED


@pytest.mark.parametrize('source', [
    '还差278块。', '买这批电池还差278块。', '这批货的货款还差278块。', '售价278块。',
    '这批货还差278块钱。', '这批货还差278块人民币。', '这批货还差¥278块。',
    '这批货还差278块才能买到。', '那批工资还差278块。', '那批货还差278块港币。',
    '这批货还差278元。', '这批货还差278块5。', '这批货还差278.50块。',
])
def test_currency_and_ambiguous_lines_cannot_lose_money(source):
    number = '278.5' if '278块5' in source or '278.50' in source else '278'
    assert check_numbers(source, f'We need {number} items.', 'en', 'zh').status == CHANGED
    assert stated(source, 'zh')[0]['kind'].startswith('currency:')


def test_one_count_cannot_excuse_another_changed_amount():
    source = '这批瓷砖还缺30块，每块45元。'
    assert check_numbers(source, 'We need 30 more tiles at 46 yuan apiece.', 'en', 'zh').status == CHANGED


@pytest.mark.parametrize('source', [
    '这批货的金额还差278块。', '這批貨的餘額還差278塊。', '这批货利润还差278块。',
    '這批貨的利潤還差278塊。', '这批货收入还差278块。', '这批货的应收款还差278块。',
    '這批貨的總額還差278塊。', '那批电池的余额还差278块。', '这批订单还差278块。',
])
def test_a_batch_does_not_turn_money_or_an_unknown_subject_into_items(source):
    assert stated(source, 'zh') == [{'kind': 'currency:CNY', 'value': '278', 'count': 1}]
    assert check_numbers(source, 'We are short 278 yuan.', 'en', 'zh').status == SAME
    assert check_numbers(source, 'We are short 278 items.', 'en', 'zh').status == CHANGED
    assert check_numbers(source, 'We are short 279 yuan.', 'en', 'zh').status == CHANGED


@pytest.mark.parametrize('source, value', [
    ('这批货的应收款还差8块。', '8'), ('那批貨的利潤還差８塊。', '8'),
    ('这批货的收入还差八块。', '8'), ('这批电池还差8块人民币。', '8'),
    ('那批貨的金額還差一塊。', '1'),
])
def test_small_explicit_prices_are_not_also_piece_counts(source, value):
    assert stated(source, 'zh') == [{'kind': 'currency:CNY', 'value': value, 'count': 1}]
    assert check_numbers(source, f'We are short {value} yuan.', 'en', 'zh').status == SAME
    assert check_numbers(source, f'We are short {value} pieces.', 'en', 'zh').status == CHANGED


@pytest.mark.parametrize('source, output', [
    ('這批貨的餘額還差278塊。那批電池還差8塊。', 'We need 278 yuan and 8 batteries.'),
    ('这批瓷砖还缺278块，收入还差8块。', 'We need 278 tiles and 8 yuan.'),
    ('这批货的总额还差278块；库存还差278块。', 'We need 278 yuan and 278 items.'),
])
def test_price_and_item_contexts_stop_at_the_clause_boundary(source, output):
    assert check_numbers(source, output, 'en', 'zh').status == SAME
    assert check_numbers(source, output.replace('yuan', 'pieces'), 'en', 'zh').status == CHANGED


@pytest.mark.parametrize('source, quantity', [
    ('我用工资买了8块蛋糕。', '8'), ('我用工資買了18塊蛋糕。', '18'),
])
def test_purchase_with_explicit_object_can_follow_a_finance_word(source, quantity):
    assert check_numbers(source, f'I bought {quantity} pieces of cake.', 'en', 'zh').status == SAME
    assert check_numbers(source, f'The cake cost {quantity} yuan.', 'en', 'zh').status == CHANGED
