"""Compare understood quantities without rewriting a subtitle or merging cue IDs."""
from __future__ import annotations

from collections import Counter
from decimal import Decimal, InvalidOperation, localcontext
import re
import unicodedata


RULE_VERSION = 'translation-quantity-value-v2'
HAN_FORM = str.maketrans('萬億兩點負−壹貳參拾佰仟弐参', '万亿两点负-一二三十百千二三')
DIGIT_CHARS = '零〇一二两三四五六七八九'
HAN_CHARS = DIGIT_CHARS + '十百千万亿兆'
SCALES = {'百': 100, '千': 1000, '万': 10**4, '亿': 10**8, '兆': 10**12, '万亿': 10**12,
          'k': 1000, 'M': 10**6, 'B': 10**9, 'T': 10**12,
          '十万': 10**5, '百万': 10**6, '千万': 10**7, '十亿': 10**9, '百亿': 10**10, '千亿': 10**11,
          'hundred': 100, 'thousand': 1000, 'million': 10**6, 'billion': 10**9, 'trillion': 10**12}
COMMA_DECIMAL = frozenset({'it', 'de', 'es', 'pt', 'fr', 'ru'})
CJK = frozenset({'zh', 'ja'})
WIDE_SCALE = r'万亿|[十百千][万亿]|[百千万亿兆]|[kKMBT]|(?i:hundred|thousand|million|billion|trillion)'
ARABIC = re.compile(r'(?<![A-Za-z0-9_.])(?P<number>[+-]?\d+(?:[.,]\d+|⁠\d{3})*)(?:[ \t]*(?P<scale>'
                    + WIDE_SCALE + r'))?(?![A-Za-z_]|[.,]\d)(?:(?<=[百千万亿兆])|(?!\d))')
HAN = re.compile(rf'[{HAN_CHARS}]+(?:点[{HAN_CHARS}]+)?')
EN_ONES = dict(zip('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen'
                   ' fifteen sixteen seventeen eighteen nineteen'.split(), range(20)))
EN_TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))
EN_NUM = {**EN_ONES, **EN_TENS}
EN_SCALE = {name: value for name, value in SCALES.items() if name.isascii() and len(name) > 1}
EN_NUMBER = re.compile(r'\b(?:' + '|'.join((*EN_NUM, *EN_SCALE))
                       + r')(?:[ -]+(?:(?:and[ -]+)?(?:' + '|'.join((*EN_NUM, *EN_SCALE)) + r')))*\b', re.I)
CURRENCY_RE = (r'US\$|HK\$|NT\$|CA\$|AU\$|\$|€|£|¥|₩|USD|CNY|RMB|JPY|EUR|GBP|HKD|TWD|CAD|AUD|KRW'
               r'|美[元金]|人民币|人民幣|日[元圆圓]|日幣|日币|欧元|歐元|英镑|英鎊|港[元币幣]'
               r'|新台币|新臺幣|台[币幣]|韩元|韓元|円|元(?![气氣素化件旦老首帅帥])'
               r'|British pounds?|dollars?|euros?|yuan|yen|won')
CURRENCY_LEFT = re.compile(r'(?P<sign>[-+])?(?P<currency>' + CURRENCY_RE + r')[ \t]*$', re.I)
CURRENCY_RIGHT = re.compile(r'^[ \t]*(?P<currency>' + CURRENCY_RE + r')(?![A-Za-z])', re.I)
CURRENCIES = {
    **dict.fromkeys(('us$', '$', 'usd', '美元', '美金', 'dollar', 'dollars'), 'USD'),
    **dict.fromkeys(('cny', 'rmb', '人民币', '人民幣', '元', 'yuan'), 'CNY'),
    **dict.fromkeys(('jpy', '日元', '日圆', '日圓', '日幣', '日币', '円', 'yen'), 'JPY'),
    **dict.fromkeys(('eur', '€', '欧元', '歐元', 'euro', 'euros'), 'EUR'),
    **dict.fromkeys(('gbp', '£', '英镑', '英鎊', 'british pound', 'british pounds'), 'GBP'),
    **dict.fromkeys(('hkd', 'hk$', '港元', '港币', '港幣'), 'HKD'),
    **dict.fromkeys(('twd', 'nt$', '新台币', '新臺幣', '台币', '台幣'), 'TWD'),
    **dict.fromkeys(('krw', '₩', '韩元', '韓元', 'won'), 'KRW'),
    **dict.fromkeys(('cad', 'ca$'), 'CAD'), **dict.fromkeys(('aud', 'au$'), 'AUD'),
}
PERCENT = re.compile(r'^[ \t]*(?:%|percent\b|per cent\b|パーセント)', re.I)
QUANTITY_CLASSIFIER = re.compile(r'^[ \t]*(?:個|个|張|张|枚|回|件|人|歳|岁|年|日|点|分(?!之)|秒|倍|次|份)')
EDGES = ' \t\n。，、．.!?！？；;「」『』()（）[]【】…“”"'


def _language(value):
    return str(value or '').casefold().replace('_', '-').split('-', 1)[0]


def _normalized(text):
    # Keep narrow/no-break-space grouping distinguishable from two spoken numbers.
    raw = str(text).replace('\u00a0', '\u2009').replace('\u202f', '\u2009')
    return unicodedata.normalize('NFKC', raw.replace('\u2009', '\u2060')).translate(HAN_FORM)


def decimal_value(text, language, scale=''):
    """An exact coefficient, using the written language's decimal convention."""
    if not scale:
        suffix = re.search(r'(?:万亿|[万亿兆千百])$', text)
        if suffix:
            scale, text = suffix.group(), text[:suffix.start()]
    if len(text) > 100 or sum(ch.isdigit() for ch in text) > 64:
        return None
    multiplier = SCALES.get(scale, SCALES.get(scale.lower(), 1))
    if ',' in text and '.' in text:
        decimal = ',' if text.rfind(',') > text.rfind('.') else '.'
        text = text.replace('.' if decimal == ',' else ',', '').replace(decimal, '.')
    elif re.fullmatch(r'[+-]?[1-9]\d{0,2}(?:[.,]\d{3})+', text):
        separator = '.' if '.' in text else ','
        expected_group = '.' if language in COMMA_DECIMAL else ','
        if text.count(separator) > 1 or separator == expected_group:
            text = text.replace(separator, '')
    text = text.replace(',', '.').replace('\u2060', '')
    try:
        with localcontext() as ctx:
            ctx.prec = 96
            return Decimal(text) * multiplier
    except InvalidOperation:
        return None


def _western_number(raw):
    words = re.split(r'[ -]+', raw.lower())
    if words[0] in EN_SCALE or len(words) > 14:
        return None
    total = current = last_big = 0
    seen_tens = False
    prior = ''
    for word in words:
        if word == 'and':
            continue
        if word in EN_NUM:
            n = EN_NUM[word]
            if prior in EN_NUM and not (seen_tens and 0 < n < 10):
                return None  # "one two" lists two numbers, never 3
            current += n
            seen_tens = n >= 20
        elif word == 'hundred':
            if not 1 <= current <= 9:
                return None
            current *= 100
        else:
            unit = EN_SCALE[word]
            if not current or last_big and unit >= last_big:
                return None
            total += current * unit
            current, last_big = 0, unit
        prior = word
    return Decimal(total + current)


def _currency_code(surface, language):
    if surface == '¥':
        return {'zh': 'CNY', 'ja': 'JPY'}.get(language, 'JPY_OR_CNY')
    return CURRENCIES[surface.casefold()]


def _decorate(text, start, end, value, language):
    before, after = text[:start], text[end:]
    if sign := re.search(r'(?:负|マイナス|(?i:\bminus)[ \t]+)$', before):
        value = -abs(value)
        start = sign.start()
    if re.match(r'[ \t]+e[ \t]+mezz[oa]\b', after, re.I) or after.startswith('分半'):
        value += Decimal('.5') if value >= 0 else Decimal('-.5')
    left = CURRENCY_LEFT.search(before)
    right = CURRENCY_RIGHT.match(after)
    if left:
        left_code = _currency_code(left['currency'], language)
        if left['sign'] == '-':
            value = -abs(value)
        start = left.start()
    if right:
        right_code = _currency_code(right['currency'], language)
        end += right.end()
        if left and left_code != right_code and 'JPY_OR_CNY' not in {left_code, right_code}:
            return start, end, 'currency:conflicting', value
    if left or right:
        return start, end, 'currency:' + (right_code if right else left_code), value
    percent = PERCENT.match(after)
    if percent:
        return start, end + percent.end(), 'percent', value
    if before.endswith('百分之'):
        return start - 3, end, 'percent', value
    return start, end, 'number', value


def _tokens(text, language, *, han, conservative_han):
    from .number_fidelity import DIGITS, integer_value
    occupied = set()
    hits = iter(ARABIC.finditer(text))
    hit = next(hits, None)
    while hit:
        start, end = hit.span()
        scale = hit['scale'] or ''
        value = decimal_value(hit['number'], language, scale)
        hit = next(hits, None)
        if value is None:
            continue
        # Only unbroken, descending East Asian place values may be combined
        # (1億2500万). Two amounts split by spaces/punctuation remain two.
        unit = SCALES.get(scale, 0) if not scale.isascii() else 0
        while hit and hit.start() == end and unit >= 10**4:
            next_scale = hit['scale'] or ''
            next_unit = SCALES.get(next_scale, 0) if not next_scale.isascii() else 0
            remainder = decimal_value(hit['number'], language, next_scale)
            if not (0 < next_unit < unit and remainder is not None and 0 <= remainder < unit):
                break
            with localcontext() as ctx:
                ctx.prec = 96
                value += remainder if value >= 0 else -remainder
            end, unit = hit.end(), next_unit
            hit = next(hits, None)
        occupied.update(range(start, end))
        yield _decorate(text, start, end, value, language)
    for hit in HAN.finditer(text) if han else ():
        a, b = hit.span()
        if any(index in occupied for index in range(a, b)):
            # A scale consumed by an Arabic token is not a second amount.
            continue
        raw, after = hit.group(), text[b:]
        if after.startswith('分之'):
            continue
        whole, _, fractional = raw.partition('点')
        whole = whole.replace('兆', '万亿')
        amount = integer_value(whole) or str(SCALES.get(whole, ''))
        if not amount:
            continue
        if fractional and after.startswith('分') and not conservative_han:
            # 十点十五分 is usually a spoken clock time.
            minute = integer_value(fractional)
            if minute is not None:
                yield a, b, 'number', Decimal(amount)
                yield a, b, 'number', Decimal(minute)
                continue
        value = Decimal(amount)
        if fractional:
            tail = re.search(r'(?:万亿|[万亿兆百千])$', fractional)
            fraction = fractional[:tail.start()] if tail else fractional
            if not fraction or any(mark not in DIGITS for mark in fraction):
                continue
            scale = SCALES[tail.group()] if tail else 1
            value = (value + Decimal('0.'+''.join(str(DIGITS[x]) for x in fraction))) * scale
        if text[a-1:a] == '负':
            value = -value
            a -= 1
        start, end, kind, value = _decorate(text, a, b, value, language)
        if conservative_han:
            standalone = not text[:start].strip(EDGES) and not text[end:].strip(EDGES)
            classifier = QUANTITY_CLASSIFIER.match(after)
            if (kind == 'number' and not standalone
                    and not re.search(r'[万亿兆]', raw)
                    and not (classifier and raw != '十' and raw != '一' and len(raw) >= 2)):
                continue  # don't read e.g. Japanese 十分 or Chinese 一般 as amounts
        yield start, end, kind, value
        if (not conservative_han and len(raw) == 2 and all(c in DIGITS for c in raw)
                and after.startswith(('年','个','次','圈','天'))):
            # Spoken ranges as in 三四年 carry two separate possible bounds.
            for c in raw:
                yield start, end, kind, Decimal(DIGITS[c])
    if language == 'en':
        for hit in EN_NUMBER.finditer(text):
            value = _western_number(hit.group())
            if value is None:
                continue
            start, end, kind, value = _decorate(text, *hit.span(), value, language)
            if len(hit.group().split()) == 1 and kind == 'number' and conservative_han:
                if text[:start].strip(EDGES) or text[end:].strip(EDGES):
                    continue  # English indefinite "one" etc. aren't always quantities
            yield start, end, kind, value


def quantities(text, language='', *, include_han=True):
    normalized = _normalized(text).replace('百分百', '百分之百')
    return Counter((kind, value) for _, _, kind, value
                   in _tokens(normalized, _language(language), han=include_han, conservative_han=False))


def source_quantities(text, language=''):
    """Strict on explicit values, conservative about ambiguous source words."""
    language = _language(language)
    normalized = _normalized(text).replace('百分百', '百分之百')
    return Counter((kind, value) for _, _, kind, value
                   in _tokens(normalized, language, han=(language in CJK or not language), conservative_han=True))


def standalone_quantity(text, language=''):
    """A single recognized expression occupying the entire cue, not a sentence."""
    normalized = _normalized(text).replace('百分百', '百分之百')
    language = _language(language)
    if language == 'en' and re.search(r'[\u3400-\u9fff]', normalized):
        return None
    if language in CJK and re.search(r'\b(?:hundred|thousand|million|billion|trillion)\b', normalized, re.I):
        return None
    full = {(kind, value) for a, b, kind, value
            in _tokens(normalized, language, han=(language in CJK or not language), conservative_han=False)
            if not normalized[:a].strip(EDGES) and not normalized[b:].strip(EDGES)}
    return next(iter(full)) if len(full) == 1 else None


def _same_kind(left, right):
    return (left == right or 'currency:JPY_OR_CNY' in (left, right)
            and any(value in (left, right) for value in ('currency:JPY', 'currency:CNY')))


def quantity_mismatch(source, output, source_language='', target_language='zh'):
    target_language = _language(target_language)
    if target_language not in {'zh', 'ja', 'en'}:
        return False  # no new assumptions about word numerals in other targets
    expected = source_quantities(source, source_language)
    if not expected:
        return False
    actual = quantities(output, target_language, include_han=target_language in CJK)
    for (kind, value), count in expected.items():
        if (kind == 'percent' and value == 100 and count == 1 and target_language == 'zh'
                and not any(k == 'percent' for k, _ in actual)
                and re.search(r'完全|全部|彻底|全然', output)):
            continue
        matched = sum(n for (k, v), n in actual.items() if _same_kind(k, kind) and v == value)
        if matched < count:
            return True
    # An added contradictory amount does not become correct by quoting the
    # original amount as well, or by switching currency at the same number.
    money_expected = {(k, v) for k, v in expected if k.startswith('currency:')}
    if money_expected:
        for (kind, value), count in actual.items():
            if kind.startswith('currency:') and count > sum(
                expected[k, v] for k, v in money_expected if _same_kind(k, kind) and v == value):
                return True
    source_only = standalone_quantity(source, source_language)
    if source_only:
        if any(not _same_kind(kind, source_only[0]) or value != source_only[1]
               for kind, value in actual):
            return True
        result_only = standalone_quantity(output, target_language)
        if result_only and (not _same_kind(result_only[0], source_only[0]) or result_only[1] != source_only[1]):
            return True
    return False


def equivalent_standalone(source, output, source_language, target_language):
    first = standalone_quantity(source, source_language)
    second = standalone_quantity(output, target_language)
    return bool(first and second and _same_kind(first[0], second[0]) and first[1] == second[1])
