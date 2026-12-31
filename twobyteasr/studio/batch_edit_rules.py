"""Ordered, local manuscript edits. No project, GUI object or history is read here."""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..subtitle_rules.punctuation_style import _protected_mask
from .studio_text_tools import _CN_PUNCT, _EN_PUNCT

KINDS = {
    'literal': '文字替换', 'name': '统一专名', 'regex': '正则替换',
    'half': '全角转半角', 'full': '半角转全角',
    'space': '合并空格', 'zh': '中文标点', 'en': '英文标点', 'digits': '数字半角',
    'quantity': '中文数量', 'units': '数字与单位', 'format': '时间与分辨率',
    'repeat': '合并重复语气词', 'lines': '整理行首行尾与空行',
}
MODES = {'parallel': '同一原文并行比对', 'sequential': '依次套用上一步结果'}
MAX_RULES = 500
_MAX_TEXT = 65536
_MAX_EDITS = 16384
_REGEX_SECONDS = .04


class RuleError(ValueError):
    def __init__(self, message, number=0):
        self.number = number
        super().__init__(f'第 {number} 条规则 · {message}' if number else message)


@dataclass(frozen=True, slots=True)
class Rule:
    kind: str
    find: str = ''
    replace: str = ''
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class Result:
    after: str
    hits: tuple = ()         # (1-based rule number, number of occurrences)
    conflicts: tuple = ()
    chains: tuple = ()
    reason: str = ''


def parse_lines(raw, kind='literal'):
    """Tab-separated input preserves spaces. Arrows allow optional surrounding spaces."""
    result = []
    for i, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        if '\t' in line:
            parts = line.split('\t', 1)
        else:
            parts = [s.strip() for s in re.split(r'→|=>|->', line, maxsplit=1)]
        if len(parts) != 2 or not parts[0]:
            raise RuleError(f'第 {i} 行需要查找文字和分隔符，例：原名 → 新名')
        result.append(Rule(kind, *parts))
        if len(result) > MAX_RULES:
            raise RuleError(f'第 {i} 行超出 {MAX_RULES} 条上限')
    if not result:
        raise RuleError('请粘贴两列文字或每行一组替换。')
    return result


# Preserve Kana, compatibility characters and emoji. NFKC would change all three.
_HALF = {n: n - 0xFEE0 for n in range(0xFF01, 0xFF5F)}
_HALF[0x3000] = 32
_FULL = {v: k for k, v in _HALF.items()}
_DIGITS = str.maketrans('０１２３４５６７８９％', '0123456789%')
_SPACES = re.compile(r'[ \t　]+')
_LINES = re.compile(r'[^\r\n]+')
_NUMBER = re.compile(r'[０-９％]|(?<=\d)[，．](?=\d)')
_DIMENSIONS = re.compile(r'(?<![0-9A-Za-z])([0-9０-９]{1,5})[ \t　]*([：:×xX])[ \t　]*([0-9０-９]{2,5})(?![0-9A-Za-z])')
_UNITS = {
    'kg': 'kg', '公斤': 'kg', '千克': 'kg', 'g': 'g', '克': 'g', 'mg': 'mg', '毫克': 'mg',
    'km': 'km', '公里': 'km', '千米': 'km', '米': 'm', 'm': 'm', '厘米': 'cm', 'cm': 'cm',
    'mm': 'mm', '毫米': 'mm', 'km/h': 'km/h', '千米/小时': 'km/h', '公里/小時': 'km/h',
    'ms': 'ms', '毫秒': 'ms', '秒': 's', 's': 's', 'hz': 'Hz', 'khz': 'kHz', 'mhz': 'MHz',
    'fps': 'fps', '帧/秒': 'fps', '幀/秒': 'fps', 'px': 'px', '像素': 'px',
    '℃': '°C', '°c': '°C', '％': '%', '%': '%',
}
_UNIT = re.compile(r'(?<![a-zA-Z0-9０-９.．])([0-9０-９]+(?:[.．][0-9０-９]+)?)[ \t　]*(' +
                   '|'.join(map(re.escape, sorted(_UNITS, key=len, reverse=True))) +
                   r')(?![a-zA-Z0-9/])', re.I | re.ASCII)


def _regex(rule, number):
    # Validate the Python replacement dialect without matching the user's expression.
    # Never fall back to an unbounded re.search on caption text.
    try:
        import regex
    except ImportError:
        raise RuleError('缺少有超时保护的 regex 组件，不能执行正则替换。', number) from None
    if len(rule.find) > 1024:
        raise RuleError('正则表达式最多 1024 个字符', number)
    expansion = 1
    for repeat in re.finditer(r'\{([0-9]*)(?:,([0-9]*))?\}', rule.find):
        bound = int(repeat[2] or repeat[1] or 1)
        expansion *= max(1, bound)
        if bound > 10000 or expansion > 65536:
            raise RuleError('正则重复次数太大', number)
    try:
        standard = re.compile(rule.find)
        standard.sub(rule.replace, '', count=-1)  # validates backreferences, performs no search
        return regex.compile(rule.find, regex.VERSION0)
    except (ValueError, IndexError, OverflowError, RecursionError, re.error, regex.error) as exc:
        raise RuleError(f'正则或替换分组无效 · {exc}', number) from None


def _compile(rule, number):
    if rule.kind not in KINDS:
        raise RuleError('未知规则类型', number)
    if any('\0' in s or len(s) > 4096 or re.search(r'[\ud800-\udfff]', s) for s in (rule.find, rule.replace)):
        raise RuleError('文字含无效字符或超过 4096 个字符', number)
    if rule.kind in ('literal', 'name', 'regex', 'repeat') and not rule.find:
        raise RuleError('请填写要查找的文字', number)
    if rule.kind == 'literal' and rule.find == rule.replace:
        raise RuleError('替换前后相同', number)
    if rule.kind == 'name':
        if not rule.find.strip() or not rule.replace.strip():
            raise RuleError('请填写别名和统一后的名称', number)
        # Han names can appear next to Han words. A Latin name is not part of
        # another identifier, even beside a Han character or punctuation.
        left = r'(?<![A-Za-z0-9_])' if rule.find[0].isascii() else ''
        right = r'(?![A-Za-z0-9_])' if rule.find[-1].isascii() else ''
        return re.compile(left + re.escape(rule.find) + right, re.I | re.ASCII)
    if rule.kind == 'regex':
        return _regex(rule, number)
    if rule.kind == 'repeat':
        if not rule.find.strip() or len(rule.find) > 64 or '\n' in rule.find:
            raise RuleError('请输入一个不超过 64 个字符的语气词', number)
        if rule.find.strip(' \t　,，、') != rule.find:
            raise RuleError('语气词首尾不能包含分隔符', number)
        word = re.escape(rule.find)
        if re.fullmatch(r'[A-Za-z0-9]+', rule.find):
            word = r'(?<![A-Za-z0-9])' + word + r'(?![A-Za-z0-9])'
        return re.compile(word)
    return None


def _line_edits(text):
    """Only edit the whitespace gaps. Independent words on either side stay eligible."""
    previous = 0
    for m in _LINES.finditer(text):
        body = m[0].strip(' \t　')
        if not body:
            continue
        first = m.start() + len(m[0]) - len(m[0].lstrip(' \t　'))
        yield previous, first, '\n' if previous else ''
        previous = first + len(body)
    yield previous, len(text), ''


def _punctuation_mask(text, table, terms):
    # The legacy lexical patterns include open-ended mail and URL tokens.
    # On transcripts with no spaces keep the work per shared regex search bounded.
    if len(text) <= 512:
        return _protected_mask(text, terms)
    mask = [False] * len(text)
    for start in range(0, len(text), 256):
        stop = min(start + 256, len(text))
        if not any(ord(c) in table for c in text[start:stop]):
            continue
        left = max(0, start - 128)
        window = _protected_mask(text[left:stop + 128], terms)
        mask[start:stop] = window[start - left:stop - left]
    # A URL, mail token or glossary spelling may itself be longer than the lookaround.
    for word in re.finditer(r'\S{128,}', text):
        token = word[0]
        if ('@' in token or '://' in token or 'www.' in token.lower()
                or re.search(r'\.[A-Za-z]{2,}(?::[0-9]+)?/', token)):
            size = len(token.rstrip('.,;:!?'))
            mask[word.start():word.start()+size] = [True] * size
    for term in terms:
        if len(term) > 128:
            start = text.find(term)
            while start >= 0:
                mask[start:start + len(term)] = [True] * len(term)
                start = text.find(term, start + len(term))
    return mask


def _quantities(text, terms, language):
    from ..subtitle_rules.language_rules import language_scope
    from ..subtitle_rules.number_fidelity import format_numbers

    if language and language.split('-')[0] != 'zh' or re.search('[ぁ-ヿ]', text):
        return
    with language_scope('zh'):
        formatted, events = format_numbers(text, protected_terms=terms)
    # Keep the number formatter's exact input offsets, including spaces
    # needed to avoid concatenating two distinct spoken quantities.
    source_at = output_at = 0
    for i, event in enumerate(events):
        start, end = event['start'], event['end']
        gap = start - source_at
        next_at = event['output_end']
        if i == len(events) - 1:
            next_at = len(formatted) - (len(text) - end)
        yield start, end, formatted[output_at + gap:next_at]
        output_at, source_at = next_at, end


def _edits(rule, pat, text, terms, language):
    kind = rule.kind
    if kind == 'literal':
        start = 0
        while (at := text.find(rule.find, start)) >= 0:
            start = at + len(rule.find)
            yield at, start, rule.replace
    elif kind == 'name':
        for match in pat.finditer(text):
            yield match.start(), match.end(), rule.replace
    elif kind == 'regex':
        for match in pat.finditer(text, timeout=_REGEX_SECONDS):
            yield match.start(), match.end(), match.expand(rule.replace)
    elif kind == 'repeat':
        first = last = None
        for match in pat.finditer(text):
            if last is None or text[last.end():match.start()].strip(' \t　,，、'):
                if last is not first:
                    yield first.start(), last.end(), rule.find
                first = match
            last = match
        if last is not first:
            yield first.start(), last.end(), rule.find
    elif kind == 'lines':
        yield from _line_edits(text)
    elif kind == 'space':
        for match in _SPACES.finditer(text):
            yield match.start(), match.end(), ' '
    elif kind in ('half', 'full', 'zh', 'en'):
        table = {'half': _HALF, 'full': _FULL, 'zh': _CN_PUNCT, 'en': _EN_PUNCT}[kind]
        mask = None
        for i, c in enumerate(text):
            if ord(c) not in table:
                continue
            if kind in ('zh', 'en'):
                if mask is None:
                    mask = _punctuation_mask(text, table, terms)
                if mask[i]:
                    continue
            yield i, i + 1, c.translate(table)
    elif kind == 'digits':
        for m in _NUMBER.finditer(text):
            yield m.start(), m.end(), m[0].translate(_HALF)
    elif kind == 'quantity':
        yield from _quantities(text, terms, language)
    elif kind == 'units':
        for m in _UNIT.finditer(text):
            unit = _UNITS[m[2].lower()]
            yield m.start(), m.end(), m[1].translate(_HALF) + ('' if unit == '%' else ' ') + unit
    elif kind == 'format':
        for m in _DIMENSIONS.finditer(text):
            sign = ':' if m[2] in '：:' else '×'
            yield m.start(), m.end(), m[1].translate(_DIGITS) + sign + m[3].translate(_DIGITS)


def _splice(text, edits, owners=None, chains=None):
    parts, next_owners, cursor = [], [], 0
    for start, end, replacement, number in edits:
        parts.extend((text[cursor:start], replacement))
        if owners is not None:
            next_owners.extend(owners[cursor:start])
            chains.update((old, number) for old in set(owners[start:end]) if old)
            next_owners.extend([number] * len(replacement))
        cursor = end
    parts.append(text[cursor:])
    if owners is not None:
        next_owners.extend(owners[cursor:])
    return ''.join(parts), next_owners


def _combine(edits):
    """Never decide by rule order in parallel mode. Collapse identical writes only."""
    merged, conflicts = [], set()
    previous = None
    for edit in sorted(edits):
        if previous and previous[:3] == edit[:3]:
            continue
        if previous and (edit[0] < previous[1] or edit[0] == previous[0] == previous[1]):
            conflicts.add(tuple(sorted((previous[3], edit[3]))))
        if previous is None or edit[1] >= previous[1]:
            previous = edit
        merged.append(edit)
    return merged, tuple(sorted(conflicts))


class _Candidates:
    """Use the glossary trie only as a prefilter, never its longest-name selection.

    Keep every possible overlap. Each candidate still uses its own exact/case
    and word-boundary rules in its original slot.
    """

    @classmethod
    def build(cls, steps):
        literals = [(i, rule.find) for i, (_, rule, _) in enumerate(steps)
                    if rule.kind in ('literal', 'name')]
        if len(literals) < 32 or sum(len(word) for _, word in literals) > 65536:
            return None
        return cls(steps, literals)

    def __init__(self, steps, literals):
        from ..glossary.literal_automaton import LiteralAutomaton, _ASCII_LOWER

        self.fold = _ASCII_LOWER
        self.words = {}
        for i, word in literals:
            self.words.setdefault(word.translate(self.fold), []).append(i)
        self.other = set(range(len(steps))) - {i for i, _ in literals}
        self.trie = LiteralAutomaton(self.words, native=False).machine

    def select(self, steps, text):
        positions = self.other.copy()
        folded = text.translate(self.fold)
        for i, (end, width) in enumerate(self.trie.iter(folded)):
            if i >= 1024:  # dense repeated prefixes: stop enumerating and check each rule normally
                return steps
            positions.update(self.words[folded[end + 1 - width:end + 1]])
        return (steps[i] for i in sorted(positions))


class Program:
    """Compile once per preview. One failed or timed-out rule invalidates the preview."""

    def __init__(self, rules, mode='parallel', *, solo=None, terms=()):
        if mode not in MODES:
            raise RuleError('请选择处理顺序')
        if len(rules) > MAX_RULES:
            raise RuleError(f'每套方案最多 {MAX_RULES} 条规则')
        self.mode, self.terms, self.steps, self.warnings = mode, tuple(terms), [], []
        seen, sources = {}, {}
        for number, rule in enumerate(rules, 1):
            if (solo is None and not rule.enabled) or (solo is not None and solo != number):
                continue
            pat = _compile(rule, number)
            if rule in seen:
                self.warnings.append(f'第 {number} 条与第 {seen[rule]} 条重复')
                # In sequential mode, intentionally repeating an action is meaningful.
                if mode == 'parallel':
                    continue
            if rule.kind in ('literal', 'regex', 'name'):
                key = rule.kind, rule.find.lower() if rule.kind == 'name' else rule.find
                if key in sources and rule not in seen:
                    self.warnings.append(f'第 {sources[key]}、{number} 条查找相同，替换内容冲突')
                sources[key] = number
            seen[rule] = number
            self.steps.append((number, rule, pat))
        if not self.steps:
            raise RuleError('请先启用至少一条规则')
        self.candidates = _Candidates.build(self.steps) if mode == 'parallel' and len(self.steps) >= 32 else None

    def apply(self, original, cancelled=None, *, language=''):
        if len(original) > _MAX_TEXT:
            return Result(original, reason='单句过长，请手动处理')
        text, hits, chains = original, [], set()
        edits, inserted, owners = [], 0, None
        steps = self.candidates.select(self.steps, original) if self.candidates else self.steps
        for number, rule, pat in steps:
            if cancelled is not None and cancelled():
                raise InterruptedError
            count = 0
            try:
                for a, b, replacement in _edits(rule, pat, text, self.terms, language):
                    if text[a:b] == replacement:
                        continue
                    inserted += len(replacement)
                    if inserted > 2 * _MAX_TEXT or len(edits) >= _MAX_EDITS:
                        raise RuleError('替换结果太大，请缩小范围或简化规则', number)
                    if '\0' in replacement or re.search(r'[\ud800-\udfff]', replacement):
                        raise RuleError('替换结果含无效字符', number)
                    edits.append((a, b, replacement, number))
                    count += 1
            except TimeoutError:
                raise RuleError('正则匹配超时，请简化表达式', number) from None
            except (IndexError, OverflowError) as exc:
                raise RuleError(f'替换失败 · {exc}', number) from None
            if count:
                hits.append((number, count))
                if self.mode == 'sequential':
                    if owners is None and len(self.steps) > 1:
                        owners = [0] * len(text)
                    text, owners = _splice(text, edits, owners, chains)
                    edits = []
                    if len(text) > _MAX_TEXT:
                        raise RuleError('替换结果太长', number)
        if edits:
            merged, blocked = _combine(edits)
            if blocked:
                return Result(original, tuple(hits), conflicts=blocked, reason='同一位置有多种改法')
            text, _ = _splice(text, merged)
        if len(text) > _MAX_TEXT:
            raise RuleError('替换结果太长', number)
        reason = ''
        if hits and not text.strip():
            reason, text = '会清空整句，已保护', original
        elif hits and text == original:
            reason = '多条规则相互抵消'
        return Result(text, tuple(hits), chains=tuple(sorted(chains)), reason=reason)
