"""Does a translation state the same amounts as its source line? Compared by meaning, never by rewriting a subtitle.

``compare`` answers one of three things:

* ``same``     every stated amount is there with its unit;
* ``changed``  a clear amount differs, is missing, is new, or belongs to another subject;
* ``unsure``   the texts do not settle it: a small plain number was left out or put in words this module
               cannot read, or one of the languages has no reader for number words.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from fractions import Fraction as F
import re

from .amounts import CJK, Amount, Reading, piece, read

RULE_VERSION = 'translation-quantity-meaning-v3'
SAME, CHANGED, UNSURE = 'same', 'changed', 'unsure'
DIFFERS, MISSING, ADDED, UNIT, MOVED = 'differs', 'missing', 'added', 'unit', 'moved'
# Kinds that measure one thing: two different values of one family contradict each other.
_FAMILY = {'dur': 'time', 'months': 'time', 'dur+': 'time', 'months+': 'time', 'month': 'month', 'day': 'day', 'year': 'year', 'decade': 'year',
           'clock': 'clock', 'weekday': 'weekday', 'ratio': 'share', 'pay': 'share', 'n': 'count', 'n+': 'count', 'ord': 'count',
           'point': 'count', 'level': 'count', 'version': 'count', 'grade': 'count', 'some': 'some', 'code': 'code', 'always': 'always', 'm': 'length', 'kg': 'weight', 'm~': 'length', 'kg~': 'weight', 'best of': 'count'}
_MOST = 160             # a caption never states so many; a table of numbers is only compared as a whole


@dataclass(frozen=True)
class Difference:
    """One amount that does not agree: what the source says and what the translation says ('' = nothing)."""
    source: str = ''
    output: str = ''
    why: str = DIFFERS

    def as_dict(self) -> dict:
        return {'source': self.source.strip(), 'output': self.output.strip(), 'why': self.why}


@dataclass(frozen=True)
class Verdict:
    status: str = SAME
    differences: tuple[Difference, ...] = ()

    @property
    def detail(self) -> dict:
        return self.differences[0].as_dict() if self.differences else {}


def _language(value) -> str:
    return str(value or '').casefold().replace('_', '-').split('-', 1)[0]


# Require a physical subject or a cut into pieces. A batch/container alone is
# insufficient: 这批货的金额 and 这批订单 can both be followed by 还差278块.
_PHYSICAL = (r'(?:[电電]池|[饼餅][干乾]|蛋糕|巧克力|[瓷地红紅]?[砖磚]|[木石铁鐵钢鋼]板|'
             r'[积積]木|拼图|肥皂|[面麵]包|[矿礦]石)')
_PIECES = re.compile(
    rf'(?:(?:[这這那每整一][批箱筐盒堆](?:[货貨]物?|{_PHYSICAL})'
    r'|[库庫]存|存[货貨]|[件块]数)[还還仍又只尚]?(?:缺少?|短缺|差|少|剩下?)了?'
    r'|(?:切|割|拆|砸|锯|鋸)成)\s*$')
_PRICE = re.compile(r'[钱币款价價额額费費付赚賺赔賠薪债債租税]|[预預]算|成本|[现現]金|工[资資]|'
                    r'[资資]金|收入|支出|利[润潤]|[盈净淨毛]利|[应應]收')
_PIECE_BOUNDARY = re.compile(r'[,，。.!！?？、;；:：\n]')


def _quantities(text: str, language: str) -> Reading:
    page = read(text, language)
    if language not in ('', 'zh') or '块' not in page.text:
        return page
    amounts = list(page.amounts)
    for i, item in enumerate(amounts):
        if 'money:?' not in item.kinds or item.group or len(item.face) != 1:
            continue
        raw = page.text[item.start:item.end]
        if not re.fullmatch(r'[\d,零〇一二两三四五六七八九十百千万亿]+\s?块', raw):
            continue
        before = _PIECE_BOUNDARY.split(page.text[max(0, item.start - 24):item.start])[-1]
        tail = page.text[item.end:].lstrip()
        # 工资 names the source of funds in 用工资买了8块蛋糕. Here the
        # explicit object, not an earlier finance word, belongs to the count.
        bought = re.search(r'[买買]了?\s*$', before) and re.fullmatch(_PHYSICAL, _PIECE_BOUNDARY.split(tail, 1)[0])
        if not bought:
            # The generic reader gives small numbers both readings. An explicit
            # balance or price rules out 'n' even for 一块, usually a weak reading.
            if re.match(r'人民币|[美港日]元|港币|钱', tail) or _PRICE.search(before):
                if 'n' in item.kinds:
                    money = frozenset((k, v) for k, v in item.readings if k.startswith('money:'))
                    amounts[i] = replace(item, readings=money, weight=2)
                continue
            if tail and not _PIECE_BOUNDARY.match(tail):
                continue
            if not _PIECES.search(before) or re.search('[买買卖賣]', before):
                continue
        amounts[i] = replace(item, readings=frozenset({('n', item.face[0])}), cls='piece')
    return replace(page, amounts=tuple(amounts))


def _families(amount: Amount) -> frozenset:
    return frozenset('money' if kind.startswith('money') else _FAMILY.get(kind, kind) for kind, _ in amount.readings)


def _unit_conflict(left: Amount, right: Amount) -> bool:
    """3人 is not 3回: both classifiers are specific and name different things."""
    classes = {left.cls, right.cls}
    if classes & {'win', 'loss'}:                       # 3勝 -> 赢了三次 is fine, 2敗 -> 两胜 is not
        return classes == {'win', 'loss'}
    if 'star' in classes:                               # 星5 is no 五张
        other = right if left.cls == 'star' else left
        return other.cls != 'star' and bool(re.search('[枚张抽连次回人名个個体]$', other.text))
    return bool(left.cls and right.cls and left.cls != right.cls)


def _grade(left: Amount, right: Amount) -> int:
    """3 the same amount, 2 the same number with a unit only one side names, 1 the same number but in doubt, 0 no."""
    if 'piece' in (left.cls, right.cls) and 'n' not in left.kinds & right.kinds:
        return 0                                                       # A piece count is not an ordinal or price.
    versions = [{value for kind, value in side.readings if kind == 'version'} for side in (left, right)]
    if all(versions) and not versions[0] & versions[1]:                 # 1.10 -> 1.1
        return 0
    common = left.readings & right.readings
    if common:
        if _unit_conflict(left, right):
            return 0
        return 3
    if {'m~', 'kg~'} & (left.kinds | right.kinds):                     # 5 miles -> 8公里
        for kind, value in left.numbers:
            for other, amount in right.numbers:
                if kind.rstrip('~') == other.rstrip('~') and abs(value - amount) <= amount * F(3, 100):
                    return 3
    shares = [{value for kind, value in side.numbers if kind == 'ratio'} for side in (left, right)]
    if any(abs(one - two) <= F(1, 200) and ((100 * one).denominator == 1) != ((100 * two).denominator == 1) for one in shares[0] for two in shares[1]):
        return 2                                                        # 三分之一 -> 33%
    money = {left.kinds, right.kinds}
    left_values = {value for kind, value in left.numbers if kind.startswith('money')}
    right_values = {value for kind, value in right.numbers if kind.startswith('money')}
    if left_values and right_values:
        loose = 'money:?' in left.kinds | right.kinds and left_values & right_values and not any('money:conflict' in kinds for kinds in money)
        return 1 if loose else 0
    if ('code' in left.kinds or 'code' in right.kinds) and set(left.face) & set(right.face):
        return 2
    counts = {'n', 'ord', 'point', 'level', 'n+', 'version', 'grade'}
    if left.kinds <= counts and right.kinds <= counts and {v for _, v in left.readings} & {v for _, v in right.readings}:
        if _unit_conflict(left, right):
            return 0
        # 2回目 is the second time, 两次 is twice.
        return 1 if left.cls == right.cls == 'times' else 2
    if left_values or right_values:
        bare, value = (left, right_values) if right_values else (right, left_values)
        return 1 if right_values and bare.bare and set(bare.face) & value else 0      # 100 -> 100元 adds a currency
    if (left.bare or right.bare) and left.face and right.face and left.face[0] == right.face[0]:
        if 'ratio' in left.kinds and not left.kinds & counts:
            return 0                                                                # 100% -> 100 loses the percent
        return 1 if left.kinds & {'month', 'clock', 'dur', 'months'} and right.bare else 2
    for some, other in ((left, right), (right, left)):                  # 十几个 is 11 to 19
        base = next((value for kind, value in some.readings if kind == 'n+'), None)
        if base and any(kind == 'n' and base < value < base + _step(base) for kind, value in other.numbers) and not _unit_conflict(left, right):
            return 2
    if 'some' in left.kinds | right.kinds:
        some, other = (left, right) if 'some' in left.kinds else (right, left)
        size = next(value for kind, value in some.readings if kind == 'some')
        if any(size <= value < size * 10 for _, value in other.numbers):
            return 1
    if {'dur', 'months'} <= left.kinds | right.kinds:
        seconds = [{value * (30 * 86400 if kind == 'months' else 1) for kind, value in side.numbers if kind in ('dur', 'months')} for side in (left, right)]
        if any(abs(one - two) <= two / 20 for one in seconds[0] for two in seconds[1] if two):
            return 1
    return 0


def _step(value: F) -> int:
    step = 1
    while value.denominator == 1 and value % (step * 10) == 0:
        step *= 10
    return step


def _pair_up(left: list[Amount], right: list[Amount]) -> list[tuple[int, int, int]]:
    """(source index, output index, grade): the best agreement first, equal amounts in the order they are stated."""
    pairs, used_left, used_right = [], set(), set()
    for wanted in (3, 2, 1):
        for i, amount in enumerate(left):
            if i in used_left:
                continue
            options = [j for j, other in enumerate(right) if j not in used_right and _grade(amount, other) == wanted]
            if options:
                j = min(options, key=lambda index: (-(right[index].weight > 0) if amount.weight else 0, abs(index - i), index))
                pairs.append((i, j, wanted))
                used_left.add(i)
                used_right.add(j)
    return pairs


def _split_up(rest: list[int], amounts: list[Amount], others: list[int], pool: list[Amount]) -> tuple[set, set]:
    """Amounts whose pieces are all stated separately on the other side (1時間30分 / 三,二,一 / 3 and 10)."""
    done, spent = set(), set()
    for i in rest:
        parts = amounts[i].parts
        if not parts:
            continue
        found = []
        for part in parts:
            j = next((j for j in others if j not in spent and j not in found and _grade(part, pool[j]) >= 2), None)
            if j is None:
                break
            found.append(j)
        else:
            done.add(i)
            spent.update(found)
    return done, spent


def _comparable(left: Amount, right: Amount) -> str:
    """Why two unmatched amounts contradict each other, or ''."""
    if 'version' in left.kinds & right.kinds or {left.cls, right.cls} == {'star', ''}:
        return DIFFERS
    if set(left.face) & set(right.face) and not left.bare and not right.bare:
        return DIFFERS if 'clock' in left.kinds & right.kinds else UNIT          # 午後3時 -> 凌晨3点; 12月 -> 12日
    first, second = _families(left), _families(right)
    if first & second:
        if 'count' in first & second and _unit_conflict(left, right):
            return ''
        return DIFFERS
    if left.bare or right.bare:
        return DIFFERS if not first & {'code'} and not second & {'code'} else ''
    if 'some' in first | second and 'count' in first | second:
        return DIFFERS
    return ''


_FIGURES = (      # what is said, the amount it may stand for
    (re.compile(r'无数|數不清|数不清|不知道?多少|多少[次遍回]|countless|数え切れない|셀 수 없'), lambda item: item.cls == 'times' and max(item.face, default=0) >= 100),
    (re.compile(r'一点|一丝|丝毫|毫厘|分毫|差点|a bit|a little|slightest'), lambda item: ('m', F(1, 1000)) in item.readings and item.face == (F(1),)),
)
_BELOW = (r'less than|fewer than|lower than|smaller than|under|below|at most|up to|不足|不到|低于|少于|小于|跌破|未满|不满|最多|至多|顶多',
          r'以下|未满|未満|以内|之内|切っ|切る|切り|を切|を割|미만|이하|or less|or fewer')
_ABOVE = (r'more than|greater than|higher than|over|above|at least|超过|多于|高于|大于|至少|最少|起码|不止|突破',
          r'以上|超え|を超|を越|を突破|オーバー|이상|초과|넘|or more')
_BOUND = tuple(re.compile(rf"(?P<no>\bno |\bnot |n't |不|没有?|未)?(?:(?P<low>{low})|(?P<high>{high})){end}", re.I) for low, high, end in
               ((_BELOW[0], _ABOVE[0], r'(?: the| a|了|有)?\s?$'), (_BELOW[1], _ABOVE[1], '')))


# 5人以上じゃないと入れない -> 不到五个人进不去: a second negation turns the bound around.
_TURNED = re.compile(r"ない|ません|ダメ|だめ|禁止|のみ|だけ|不|没|未|无|別|别|才|\b(?:not|never|only|unless|cannot)\b|n't", re.I)


def _opposite(first: Reading, left: Amount, second: Reading, right: Amount) -> Difference | None:
    """less than 10 -> 超过十个."""
    (one, said), (two, written) = _bound(first, left), _bound(second, right)
    if one * two >= 0 or _TURNED.search(first.text.replace(said, ' ')) or _TURNED.search(second.text.replace(written, ' ')):
        return None
    return Difference(said, written, DIFFERS)


def _bound(reading: Reading, amount: Amount) -> tuple[int, str]:
    """-1 for less than 10, 1 for 超过十个, 0 for the bare number, with the words that say so."""
    hit = _BOUND[0].search(reading.text, max(0, amount.start - 16), amount.start)
    if hit:
        return (-1 if bool(hit['low']) != bool(hit['no']) else 1), reading.text[hit.start():amount.end]
    hit = _BOUND[1].match(reading.text, amount.end) or _BOUND[1].match(reading.text, amount.end + 1)
    return (0, '') if hit is None else ((-1 if hit['low'] else 1), reading.text[amount.start:hit.end()])


def _numerals(amount: Amount) -> set:
    return {*amount.face, *(value for part in amount.parts for value in part.face)}


def _tokens(text: str) -> set[str]:
    from .chinese_script import fold
    found = {word.casefold() for word in re.findall(r'[A-Za-z][A-Za-z]*|[\u30a1-\u30fc]{2,}', text)}
    found.update(fold(char) for char in text if '\u3400' <= char <= '\u9fff' and char not in '个人有了的在是和与跟')
    return found


_CLAUSE = re.compile(r'[,、。.!！?？;；()\s]|と|和|跟|而')
_WESTERN_CLAUSE = re.compile(r'[,.!?;()]|\b(?:and|but|e|y|und|et|и)\b', re.I)


def _anchors(reading: Reading, amounts: list[Amount]) -> list[tuple[set, int]]:
    """The words that go with each amount: its clause, or from the previous amount up to it."""
    text, found = reading.text, []
    marks = _CLAUSE if re.search('[\u3041-\u9fff]', text) else _WESTERN_CLAUSE
    cuts = [0, *(hit.end() for hit in marks.finditer(text)
                 if not any(item.start <= hit.start() < item.end for item in amounts)), len(text) + 1]
    for amount in amounts:
        clause = next(index for index, cut in enumerate(cuts[1:]) if amount.start < cut)
        start, end = cuts[clause], cuts[clause + 1]
        inside = [other for other in amounts if start <= other.start < end]
        if len(inside) > 1:
            start = max([start, *(other.end for other in inside if other.end <= amount.start)])
            end = amount.start if start > cuts[clause] or inside[0] is amount and text[start:amount.start].strip() else end
        found.append((_tokens(text[start:amount.start] + ' ' + text[amount.end:max(end, amount.end)]), clause))
    return found


def _moved(source: Reading, output: Reading, left: list[Amount], right: list[Amount], pairs, languages) -> tuple[str, Difference] | None:
    """Every number is there, but it may belong to another subject (A 3 个, B 5 个 -> A 5 个, B 3 个)."""
    firm = sorted((i, j) for i, j, _ in pairs if left[i].weight and right[j].weight and not left[i].kinds & {'code'})
    if len(firm) < 2:
        return None
    first, second = _anchors(source, left), _anchors(output, right)
    doubt = None
    for at, (i, j) in enumerate(firm):
        for k, l in firm[at + 1:]:
            if left[i].readings & left[k].readings or not _families(left[i]) & _families(left[k]) or left[i].cls != left[k].cls:
                continue
            difference = Difference(f'{left[i].text} … {left[k].text}', f'{right[min(j, l)].text} … {right[max(j, l)].text}', MOVED)
            turned = right[l].start < right[j].start
            if left[i].group and left[i].group == left[k].group:
                if turned:
                    return CHANGED, difference
                continue
            mine, theirs = first[i][0] - first[k][0], first[k][0] - first[i][0]
            here, there = second[j][0] - second[l][0], second[l][0] - second[j][0]
            own = len(mine & here) + len(theirs & there)
            cross = len(mine & there) + len(theirs & here)
            if cross > own and (turned or not own and cross > 1):
                return CHANGED, difference
            if turned and cross == own:
                apart = first[i][1] != first[k][1] and second[j][1] != second[l][1]
                if apart and languages <= CJK | {'ko'} and left[i].kinds == left[k].kinds:
                    return CHANGED, difference
                if 'share' not in _families(left[i]) and (apart or not languages & {'en'}):
                    doubt = doubt or (UNSURE, difference)
    return doubt


def compare(source: str, output: str, source_language='', target_language='zh') -> Verdict:
    """The verdict on one line, with the amounts that do not agree."""
    source, output = _strip(source), _strip(output)
    source_language, target_language = _language(source_language), _language(target_language)
    if not source_language and re.search(r'[\u3041-\u30ff]', source):
        source_language = 'ja'
    first, second = _quantities(source, source_language), _quantities(output, target_language)
    left, right = list(first.amounts), list(second.amounts)
    if not any(item.weight for item in left) and not any(item.weight for item in right):
        return Verdict()
    if len(left) + len(right) > _MOST:
        same = Counter(item.readings for item in left) == Counter(item.readings for item in right)
        return Verdict() if same else Verdict(UNSURE, (Difference(left[0].text if left else '', right[0].text if right else ''),))
    pairs = _pair_up(left, right)
    doubts = [Difference(left[i].text, right[j].text, UNIT) for i, j, grade in pairs if grade == 1 and left[i].weight]
    for i, j, grade in pairs:
        if grade > 1 and left[i].weight and (turned := _opposite(first, left[i], second, right[j])):
            doubts.append(turned)
    rest = [i for i in range(len(left)) if i not in {pair[0] for pair in pairs}]
    extra = [j for j in range(len(right)) if j not in {pair[1] for pair in pairs}]
    if rest or extra:
        # The pieces may have been paired with something else already, so they may look at every amount.
        done, spent = _split_up(rest, left, extra, right)
        rest, extra = [i for i in rest if i not in done], [j for j in extra if j not in spent]
        done, spent = _split_up(extra, right, rest, left)
        rest, extra = [i for i in rest if i not in spent], [j for j in extra if j not in done]
    # 中午十二点 for 正午: a sentence may name one amount twice.
    rest = [i for i in rest if not any(_grade(left[i], right[j]) == 3 and not left[k].weight for k, j, _ in pairs)]
    extra = [j for j in extra if not any(_grade(left[i], right[j]) == 3 for i in range(len(left)))]
    changed: list[Difference] = []
    answered = set()
    for i in rest:
        amount = left[i]
        if not amount.weight:
            continue
        rivals = [(j, why) for j in extra if j not in answered and (why := _comparable(amount, right[j]))
                  and (right[j].weight or amount.cls and amount.cls == right[j].cls or 'ord' in amount.kinds & right[j].kinds)]
        if rivals:
            j, why = min(rivals, key=lambda row: (-right[row[0]].weight, abs(row[0] - i)))
            answered.add(j)
            weak = (min(amount.weight, right[j].weight) < 2 and not _families(amount) & {'weekday', 'code', 'some'}
                    and 'ord' not in amount.kinds & right[j].kinds)
            (doubts if weak and amount.plain else changed).append(Difference(amount.text, right[j].text, why))
            continue
        unread = _numerals(amount) & second.unread
        if amount.plain and not amount.group and (unread or amount.face == (F(0),) or not amount.bare and amount.readings == {('n', F(1))}):
            continue                                                  # 2択 -> 二选一, 1人2個 -> 限两个
        vague = (amount.weight < 2 or not second.known or amount.plain and not amount.group or amount.in_words and not amount.group
                 or unread or amount.readings == {('ratio', F(1))}
                 or any(_grade(amount, other) == 3 for other in right)
                 or any(said.search(second.text) and stands(amount) for said, stands in _FIGURES)
                 or amount.group and any('couple' in right[k].text and left[h].group == amount.group for h, k, _ in pairs))     # 两三天
        (doubts if vague else changed).append(Difference(amount.text, '', MISSING))
    for j in extra:
        amount = right[j]
        if j in answered or not amount.weight:
            continue
        alone = next((left[i] for i in rest if not left[i].weight and amount.cls and left[i].cls == amount.cls), None)
        if alone and amount.plain and amount.weight > 1:                 # 一人 -> 两个人
            changed.append(Difference(alone.text, amount.text, DIFFERS))
            continue
        if amount.plain and all(value <= 1 for _, value in amount.numbers) or amount.kinds & {'code', 'weekday', 'some'} and amount.weight < 2:
            continue
        unread = _numerals(amount) & first.unread
        if unread and (amount.plain or amount.parts):
            continue
        new = Difference('', amount.text, ADDED)
        if amount.weight < 2 or not first.known or amount.plain or amount.in_words or unread or amount.readings == {('ratio', F(1))}:
            doubts.append(new)
        else:
            changed.append(new)
    if changed:
        return Verdict(CHANGED, (*changed, *doubts))
    moved = _moved(first, second, left, right, pairs, frozenset({source_language or 'zh', target_language}))
    if moved:
        return Verdict(moved[0], (moved[1], *doubts))
    return Verdict(UNSURE, tuple(doubts)) if doubts else Verdict()


def _strip(text) -> str:
    return re.sub('\u27e6[^\u27e7]*\u27e7', ' ', str(text or ''))


def only_amounts(text: str, language='') -> bool:
    """The whole line is dates, numbers and units: nothing in it needs translating into another script."""
    reading = read(_strip(text), _language(language))
    if not any(item.weight for item in reading.amounts):
        return False
    left = bytearray(b'\x01' * len(reading.text))
    for item in reading.amounts:
        left[item.start:item.end] = bytes(item.end - item.start)
    return not any(flag and char.isalnum() for flag, char in zip(left, reading.text))


def quantity_mismatch(source, output, source_language='', target_language='zh') -> bool:
    return compare(source, output, source_language, target_language).status == CHANGED


_NAMES = {'n': 'number', 'ratio': 'percent', 'ord': 'ordinal', 'dur': 'duration_seconds', 'months': 'duration_months', 'clock': 'time_of_day',
          'pay': 'price_share', 'n+': 'at_least', 'some': 'tens_or_more', 'm': 'metres', 'point': 'points'}


def stated(text, language='') -> list[dict]:
    """The amounts of one source line for a request: kind, exact value and how often."""
    found: Counter = Counter()
    for amount in _quantities(_strip(text), _language(language)).amounts:
        if not amount.weight:
            continue
        kinds = dict(sorted(amount.readings, key=lambda row: (str(row[0]), str(row[1])), reverse=True))
        kind = next((name for name in ('n', 'ord') if name in kinds and len(kinds) > 1 and 'clock' not in kinds), None) or next(iter(
            [name for name in kinds if name != 'money:?'] or kinds))
        value = kinds[kind]
        if kind == 'clock':
            hours = sorted(v for k, v in amount.readings if k == 'clock')
            value = ' / '.join(f'{int(v) // 60:02d}:{int(v) % 60:02d}' for v in hours)
        elif kind == 'ratio':
            value *= 100
        if kind.startswith('money:'):
            kind = 'currency:' + kind[6:]
        found[_NAMES.get(kind, kind), _written(value)] += 1
    return [{'kind': kind, 'value': value, 'count': count} for (kind, value), count in found.items()]


def _written(value) -> str:
    if not isinstance(value, F):
        return str(value)
    if value.denominator == 1:
        return str(value.numerator)
    rest = value.denominator
    for prime in (2, 5):
        while rest % prime == 0:
            rest //= prime
    return format(value.numerator / value.denominator, '.10g') if rest == 1 else f'{value.numerator}/{value.denominator}'


__all__ = ['SAME', 'CHANGED', 'UNSURE', 'Difference', 'Verdict', 'compare', 'only_amounts', 'quantity_mismatch', 'stated', 'piece']
