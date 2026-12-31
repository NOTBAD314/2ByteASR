"""The amounts a subtitle line states, as values with a unit.

``read(text, language)`` lists dates, clock times, durations, shares, money, places in an order and
counts. A form that allows several meanings (3分, 3点, 3時) keeps all of them, so two texts agree when
one meaning is common to both. ``weight`` says how sure it is that an amount was meant at all:

* 2  written as an amount (12月, 三百个, half an hour);
* 1  probably one, but a translation may put it in other words (Sunday, twice, a run like 二十四 alone);
* 0  a word that holds or stands for a number (一个, one, 翻倍, 圣诞节). It can account for an amount on
  the other side and is never demanded or called new.

A numeral that is part of a word (一緒, 千早, 八重神子) is no amount. The structure decides: a numeral
counts with a unit or classifier after it, an ordinal mark before it, or when it stands alone.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction as F
from functools import lru_cache
import re
import unicodedata

CJK = frozenset({'zh', 'ja'})
READERS = frozenset({'zh', 'ja', 'en', 'ko'})      # languages whose number words are read
COMMA_DECIMAL = frozenset({'it', 'de', 'es', 'pt', 'fr', 'ru'})

# One written form per numeral and unit, one character for one character: the readers know only the right side.
_FORM = str.maketrans(
    '萬億兩両點負〜～個箇週歳歲時間鐘鍾號頁話層樓條張隻塊圓圆幣錢來幾餘數過後從開對対歩發発臺巻戰戦敗勝冊顆種雙單単獨獲連級歴'
    '圖場門間說説題輛頭雙邊辺無淩達車當節節選們満滿絶絕優増準違ヵヶ',
    '万亿两两点负~~个个周岁岁时间钟钟号页话层楼条张只块元元币钱来几余数过后从开对对步发发台卷战战败胜册颗种双单单独获连级历'
    '图场门间说说题辆头双边边无凌达车当节节选们满满绝绝优增准违カカ')
_CAPITAL = str.maketrans('壹壱弌贰貳弐叁參参肆伍陆陸柒漆捌玖拾佰陌仟阡', '一一一二二二三三三四五六六七七八九十百百千千')
_CAPITALS = re.compile(r'(?:[壹壱弌贰貳弐叁參参肆伍陆陸柒漆捌玖拾佰陌仟阡零一二三四五六七八九十百千万亿]{2,}|'
                       r'[壹壱弌贰貳弐叁參肆柒捌玖])(?=[万亿元円圆圓年月日个人]|整|$)')

DIGITS = dict(zip('零〇一二两三四五六七八九', (0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9)))
UNITS = {'十': 10, '百': 100, '千': 1000, '万': 10**4, '亿': 10**8, '兆': 10**12}
SCALE_WORDS = {'百': 100, '千': 1000, '万': 10**4, '亿': 10**8, '兆': 10**12, '万亿': 10**12}


_NUMERALS = frozenset((*DIGITS, *UNITS))
_ASCII_ONLY = {ord(char): None for char in '〇零一二三四五六七八九十百千'}


@dataclass(frozen=True)
class Amount:
    start: int
    end: int
    readings: frozenset            # {(kind, value)}: every meaning the words allow
    weight: int = 2
    face: tuple = ()               # the numbers as written
    cls: str = ''                  # person / times / age / floor / level, when the classifier says so
    bare: bool = False             # no unit was recognised
    parts: tuple = ()              # the same amount in pieces: 1時間 + 30分, 3 + 10 of "3 out of 10"
    group: int = 0                 # both ends of one range share a number
    text: str = ''

    @property
    def kinds(self) -> frozenset:
        return frozenset(kind for kind, _ in self.readings)

    @property
    def numbers(self) -> tuple:
        return tuple((kind, value) for kind, value in self.readings if isinstance(value, F))

    @property
    def in_words(self) -> bool:
        """A small number written in words: 三天 may be a figure of speech, 3天 is not."""
        return not any(char.isdecimal() for char in self.text.translate(_ASCII_ONLY)) and all(value <= 10 for value in self.face)

    @property
    def plain(self) -> bool:
        """A small whole count or place, which a translation may well leave out or put in words."""
        return (self.kinds <= {'n', 'ord', 'point', 'level', 'version'}
                and all(value.denominator == 1 and 0 <= value <= 10 for _, value in self.numbers))


@dataclass(frozen=True)
class Reading:
    amounts: tuple = ()
    unread: frozenset = frozenset()       # values of numerals that were taken for part of a word
    text: str = ''
    known: bool = True                    # the language has a reader for number words


def normalize(text: str) -> tuple[str, tuple | None]:
    """The text in one written form and, when the length changed, where each character came from."""
    raw = str(text or '')
    if unicodedata.is_normalized('NFKC', raw):
        value, origin = raw, None
    else:
        marks, value, origin = [], '', []
        for match in re.finditer(r'[\uff66-\uff9d][\uff9e\uff9f]?|[\s\S]', raw):
            # x² keeps its mark: it is no 2.
            piece = match.group() if match.group() in '²³¹' or '⁰' <= match.group() <= '₉' else unicodedata.normalize('NFKC', match.group())
            marks.append(piece)
            origin.extend([match.start()] * len(piece))
        value, origin = ''.join(marks), (*origin, len(raw))
    value = value.translate(_FORM)
    if _CAPITALS.search(value):
        value = _CAPITALS.sub(lambda hit: hit.group().translate(_CAPITAL), value)
    return value.replace('\u2212', '-').replace('\u2044', '/'), origin


def decimal_value(raw: str, language: str) -> F | None:
    """A digit string by the written language's own grouping and decimal marks; None for 1.2.3."""
    if sum(char.isdecimal() for char in raw) > 40:
        return None
    raw = raw.replace('\u2060', '')
    if ',' in raw and '.' in raw:
        decimal = ',' if raw.rfind(',') > raw.rfind('.') else '.'
        raw = raw.replace('.' if decimal == ',' else ',', '').replace(decimal, '.')
    elif re.fullmatch(r'[1-9]\d{0,2}(?:[.,]\d{3})+', raw):
        mark = '.' if '.' in raw else ','
        if raw.count(mark) > 1 or mark == ('.' if language in COMMA_DECIMAL else ','):
            raw = raw.replace(mark, '')
    raw = raw.replace(',', '.')
    return F(raw) if re.fullmatch(r'\d+(?:\.\d+)?', raw) else None


def han_values(run: str, *, short=False) -> tuple[F, ...]:
    """A Han numeral as one value, two values for a spoken range (两三, 二三十), or () when it is no numeral."""
    if not run:
        return ()
    if not any(char in UNITS for char in run):
        if len(run) == 2 and run[0] != '零' and DIGITS[run[1]] == DIGITS[run[0]] + 1 and '〇' not in run:
            return F(DIGITS[run[0]]), F(DIGITS[run[1]])
        return (F(int(''.join(str(DIGITS[char]) for char in run))),)
    match = re.fullmatch(r'(.*?)([一二两三四五六七八九])([二两三四五六七八九])([十百千万亿]*)', run)
    if match and DIGITS[match[3]] == DIGITS[match[2]] + 1 and (match[4] or match[1].endswith('十')):
        low, high = (han_values(match[1] + run[at] + match[4]) if match[1] else han_values(run[at] + match[4])
                     for at in (match.start(2), match.start(3)))
        return (*low, *high) if len(low) == len(high) == 1 else ()
    total = section = 0
    number, last, big, seen = None, 10**4, None, False
    for char in run:
        if char in DIGITS:
            if number not in (None, 0):
                return ()
            number = DIGITS[char]
            continue
        unit = UNITS[char]
        if unit < 10**4:
            if unit >= last:
                return ()
            section += (1 if number is None else number) * unit
            last = unit
        else:
            value = section + (number or 0)
            if not value and total and big and unit > big:
                total, big = total * unit, unit  # 一万亿
                number, last = None, 10**4
                continue
            if not value:
                if seen or section or total:
                    return ()
                value = 1                        # 万円, 亿万
            if big is not None and unit >= big:
                total = (total + value) * unit
            else:
                total += value * unit
            big, section, last = unit, 0, 10**4
        number, seen = None, True
    tail = number or 0
    if short and tail and len(run) > 2 and run[-2] in UNITS and UNITS[run[-2]] >= 100:
        tail *= UNITS[run[-2]] // 10             # 一万二 = 12000, 三百五 = 350
    return (F(total + section + tail),)


class Page:
    """The text being read: claimed characters and the amounts found so far."""

    def __init__(self, text: str, language: str):
        self.text, self.language = text, language
        self.taken = bytearray(len(text) + 1)
        self.found: list[Amount] = []
        self.unread: set[F] = set()
        self.groups = 0

    def free(self, start: int, end: int) -> bool:
        return not any(self.taken[start:end])

    def claim(self, start: int, end: int) -> None:
        self.taken[start:end] = b'\x01' * (end - start)

    def add(self, start, end, readings, *, face=(), claim=True, **rest) -> Amount:
        amount = Amount(start, end, frozenset(readings), face=tuple(face), text=self.text[start:end], **rest)
        self.found.append(amount)
        if claim:
            self.claim(start, end)
        return amount

    def words(self, table) -> None:
        """Set words with one meaning; ``None`` readings only keep the numeral inside from being read."""
        for pattern, readings, cls in table:
            for hit in pattern.finditer(self.text):
                before = self.text[hit.start() - 1:hit.start()]
                if hit.group()[:1] in _NUMERALS and before and before in _NUMERALS:
                    continue                         # 三十一个人, 七万一千, 十一时: the end of a longer numeral
                if self.free(*hit.span()):
                    self.claim(*hit.span())
                    if readings:
                        dates = tuple(piece(kind, value) for kind, value in readings if kind in ('month', 'day'))
                        self.add(*hit.span(), readings if len(dates) < 2 else {('date', dates)}, weight=0, cls=cls, claim=False,
                                 face=tuple(value for kind, value in readings if kind in ('n', 'ord')),
                                 parts=dates if len(dates) == 2 else ())


def version(text: str, start: int, end: int, raw: str) -> tuple:
    """1.10 is not 1.1 when it names a version: the digits as written, beside the value."""
    if '.' not in raw or not (re.compile(r'(?:バージョン|版本|version|ver\.?|patch|\bv)\s?$', re.I).search(text, max(0, start - 12), start)
                              or re.compile(r'\s?(?:版本|バージョン|版(?!权|面|图|块)|버전|version\b)', re.I).match(text, end)):
        return ()
    return ('version', re.sub(r'\.0$', '', raw)),


def piece(kind: str, value, *, weight=2, cls='') -> Amount:
    return Amount(0, 0, frozenset({(kind, F(value))}), weight, (F(value),), cls)


def loose(value) -> Amount:
    return Amount(0, 0, frozenset({('n', F(value))}), 2, (F(value),), bare=True)


def clock_values(hour: int, minute: int = 0, period: str = '') -> set:
    """Minutes after midnight the words allow: 3点 is both 3:00 and 15:00, 下午3点 only 15:00."""
    if hour >= 24:
        hours = {hour - 24}                       # 深夜25時
    elif hour > 12:
        hours = {hour}
    elif period == '24' or not hour and not period:
        hours = {hour}                            # 03:30 and 0点 name one time of day
    elif period == 'am':
        hours = {hour % 12}
    elif period == 'pm':
        hours = {hour % 12 + 12}
    elif period == 'noon':
        hours = {hour % 12 + 12} if hour < 10 or hour == 12 else {hour}
    elif period == 'night':
        hours = {hour % 12 + 12} if 5 <= hour <= 11 else {hour % 12}
    else:
        hours = {hour % 12, hour % 12 + 12}
    return {('clock', F(value * 60 + minute)) for value in hours}


def span(seconds) -> tuple:
    return 'dur', F(seconds)


def shared_formats(page: Page) -> None:
    """Dates, clock readings, scores, versions and model names written with digits, alike in every language."""
    text = page.text
    for hit in re.finditer(r'\u27e6[^\u27e7]*\u27e7', text):          # formula placeholders
        page.claim(*hit.span())
    for hit in re.finditer(r'(?<![\d/.-])((?:1[89]|2[01])\d\d)([/.-])(1[0-2]|0?[1-9])\2(3[01]|[12]\d|0?[1-9])(?![\d/-])', text):
        if page.free(*hit.span()):
            page.claim(*hit.span())
            for kind, at in (('year', 1), ('month', 3), ('day', 4)):
                page.add(hit.start(at), hit.end(at), {(kind, F(int(hit[at])))}, face=(F(int(hit[at])),), claim=False)
    for hit in re.finditer(r'(?<![\d:.])(\d{1,2}):([0-5]\d)(?::([0-5]\d))?(?![\d:])', text):
        if not page.free(*hit.span()):
            continue
        hour, minute, second = int(hit[1]), int(hit[2]), int(hit[3] or 0)
        period, start, end = page_period(page, *hit.span())
        readings = clock_values(hour, minute, period or '24' * hit[1].startswith('0')) if hour <= 29 else set()
        if not period:
            readings |= {span(hour * 60 + minute), span(hour * 3600 + minute * 60 + second)}
        page.add(start, end, readings, face=(F(hour), F(minute)), parts=(piece('n', hour), piece('n', minute)))
    for hit in re.finditer(r'(?<![\d/.:-])(?<!\d,)(\d{1,3})\s?/\s?(\d{1,3})(?![\d/-]|[.,]\d)', text):
        first, second = F(int(hit[1])), F(int(hit[2]))
        if not page.free(*hit.span()) or not second:
            continue
        # 24/7, 50/50, a share (1/3) or a date (12/23): the two numbers themselves always agree.
        special = {('always', F(1))} if (first, second) == (24, 7) else {('ratio', F(1, 2))} if first == second == 50 else {('ratio', first / second)}
        page.add(*hit.span(), special, face=(first, second), parts=(loose(first), loose(second)), weight=1 if first == second else 2)
    for hit in re.finditer(r'(?<![A-Za-z0-9])S(\d{1,2})\s?(?:E|EP|Ep)\.?(\d{1,3})(?![A-Za-z0-9])', text):
        for at in (1, 2):
            page.add(hit.start(at), hit.end(at), {('ord', F(int(hit[at]))), ('n', F(int(hit[at])))}, face=(F(int(hit[at])),), claim=False)
        page.claim(*hit.span())
    # A name with digits in it: FP3, RTX4090, v1.3, GPT-4o, 1080p. Units and scales are read by the languages.
    for hit in re.finditer(r'(?<![A-Za-z0-9.])[A-Za-z][A-Za-z]*[-.]?\d[A-Za-z0-9]*(?:[.-][A-Za-z0-9]+)*', text):
        head = re.match(r'[A-Za-z]+', hit.group()).group().casefold()
        if head in {'x', 'no', 'lv', 'lvl', 'level', 'ep', 'vol', 'top', 'day', 'part', 'ch', 'jpy', 'usd', 'cny',
                    'rmb', 'eur', 'gbp', 'krw', 'hkd', 'twd', 'us', 'hk', 'nt'} or not page.free(*hit.span()):
            continue
        named = version('version ', 8, 8, hit.group()[len(head):].lstrip('.')) if head in ('v', 'ver', 'version') else ()
        page.add(*hit.span(), {('code', hit.group().casefold()), *named}, weight=1,
                 face=tuple(F(run) for run in re.findall(r'\d+(?:\.\d+)?', hit.group()) if len(run) < 20))
    for hit in re.finditer(r'(?<![A-Za-z0-9.])(?<!\d,)\d+(?:\.\d+){2,}(?![\d%])', text):
        if page.free(*hit.span()) and decimal_value(hit.group(), page.language) is None:
            numbers = tuple(F(part) for part in hit.group().split('.') if len(part) < 20)
            page.add(*hit.span(), {('code', hit.group())}, face=numbers, parts=tuple(piece('n', n) for n in numbers))


def page_period(page: Page, start: int, end: int) -> tuple[str, int, int]:
    """The part of the day named beside a clock reading, and the span including it."""
    if page.language in CJK:
        from .amounts_cjk import PERIOD_BEFORE, PERIODS
    elif page.language == 'ko':
        from .amounts_words import KO_PERIOD_BEFORE as PERIOD_BEFORE, KO_PERIODS as PERIODS
    else:
        PERIOD_BEFORE = PERIODS = None
    if PERIODS:
        hit = PERIOD_BEFORE.search(page.text, max(0, start - 24), start)
        if hit:
            return PERIODS[hit['p']], hit.start('p'), end
    hit = re.compile(r'\s*(?:([ap])\.?m\b\.?|in the (morning|afternoon|evening)|(at night|tonight))', re.I).match(page.text, end)
    if hit:
        word = (hit[1] or hit[2] or hit[3]).casefold()
        return {'a': 'am', 'morning': 'am', 'at night': 'night', 'tonight': 'night'}.get(word, 'pm'), start, hit.end()
    return '', start, end


@lru_cache(maxsize=16384)
def read(text: str, language: str = '') -> Reading:
    """Every amount stated in ``text``, in the order it is stated."""
    language = str(language or '').casefold().replace('_', '-').split('-', 1)[0]
    value, origin = normalize(text)
    if language in COMMA_DECIMAL:                    # 1 250 € groups its digits with a space
        value = re.sub(r'(?<![\d.,])\d{1,3}(?: \d{3})+(?!\d)', lambda hit: hit.group().replace(' ', '\u2060'), value)
    if not language:
        language = 'zh' if re.search(r'[\u3400-\u9fff]', value) else 'en'
    page = Page(value, language)
    if language in CJK:
        from .amounts_cjk import read_page
    else:
        from .amounts_words import read_page
    read_page(page)
    found = sorted(page.found, key=lambda amount: (amount.start, amount.end))
    if origin is not None:
        found = [replace(amount, text=text[origin[amount.start]:origin[max(amount.start, amount.end - 1)] + 1])
                 for amount in found]
    else:
        found = [replace(amount, text=text[amount.start:amount.end]) for amount in found]
    return Reading(tuple(found), frozenset(page.unread), value, language in READERS)
