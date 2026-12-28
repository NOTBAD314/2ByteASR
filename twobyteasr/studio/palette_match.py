"""How 万能秒搜 matches what was typed: names, pinyin, the other script, and near misses (2026-12-16).

Text is compared folded: NFKC, lower case, 简体 and without blanks, so 「Ultra Key」, 「ultrakey」, 「超級鍵」
and 「超级键」 meet. Captions are not single hits but one text per project (``CaptionIndex``): 10,000 of
them are folded and searched in milliseconds, where a pinyin key per caption took two seconds to open.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
import re
import unicodedata

from .local_asset_vault import search_keys

_BLANK = re.compile(r'[\s·・_\-/]+')


@lru_cache(maxsize=1)
def _simplified():
    from ..subtitle_rules.chinese_script import _reverse_table
    return str.maketrans(_reverse_table()[0])


@lru_cache(maxsize=16384)
def fold(text):
    return _BLANK.sub('', unicodedata.normalize('NFKC', str(text)).casefold()).translate(_simplified())


def has_chinese(text):
    return any('㐀' <= char <= '鿿' for char in text)


@lru_cache(maxsize=16384)
def _keys(text):
    """(folded name, full pinyin, initials); the last two are '' for a name without Chinese."""
    name = fold(text)
    if not has_chinese(name):
        return name, '', ''
    return search_keys(name)


@dataclass
class Hit:
    kind: str
    title: str
    detail: str
    run: object
    aliases: tuple = ()
    media: dict | None = None
    ident: str = ''          # what it is: a command id, or 'effect:vhs', 'motion:entry:glitch_in', 'place:green_screen'
    note: str = ''           # second line under the title
    shortcut: str = ''       # key caps on the right (commands)
    hint: str = ''           # muted text on the right (time, source)
    icon: str = ''           # icon name; the kind's icon when empty
    loose: tuple = ()        # words that only say what family it belongs to (tags, its category): found after real names
    check: object = None     # () -> why it cannot run now, '' when it can; the search stays open with the reason
    marked: frozenset | None = None     # the characters of the title that were found, when the typed text does not say
    _names: str = field(init=False, repr=False, default='')
    _sounds: str = field(init=False, repr=False, default='')

    @property
    def texts(self):
        return (self.title, *self.aliases)

    def names(self):
        """Every folded name on its own line: one ``in`` answers most hits without scoring them."""
        if not self._names:
            self._names = '\n'.join(fold(text) for text in (*self.texts, *self.loose) if text)
        return self._names

    def sounds(self):
        if not self._sounds:
            self._sounds = '\n'.join(part for text in (*self.texts, *self.loose) if text for part in _keys(text)[1:])
        return self._sounds


def _score(query, text, title):
    name, roman, initials = _keys(text)
    bonus = 2 if title else 0
    if name == query:
        return 98 + bonus
    if roman == query or initials == query:
        return 90 + bonus
    if name.startswith(query):
        return 82 + bonus
    if initials.startswith(query):
        return 78 + bonus
    if roman.startswith(query):
        return 76 + bonus
    if any(fold(word).startswith(query) for word in re.split(r'[\s（(/·]+', str(text))[1:]):
        return 70 + bonus
    if len(query) > 1 or has_chinese(query):
        if query in name:
            return 60 + bonus
        if query in initials:
            return 56 + bonus
        if query in roman and _at_syllable(query, name, roman):
            return 54 + bonus
    return 0


@lru_cache(maxsize=16384)
def _syllables(name):
    """Where each character begins in the pinyin of ``name``."""
    from pypinyin import lazy_pinyin
    starts, at = [], 0
    for part in lazy_pinyin(name, errors=lambda chunk: list(chunk)):
        starts.append(at)
        at += len(part)
    return starts


def _at_syllable(query, name, roman):
    """``an`` is part of nearly every pinyin: a match inside has to begin where a character begins."""
    return any(roman.startswith(query, start) for start in _syllables(name))


def score(query, hit):
    """0 when ``hit`` is not what the folded ``query`` asks for, else up to 100."""
    if not query:
        return 0
    if query not in hit.names() and (has_chinese(query) or query not in hit.sounds()):
        return 0
    best = max(_score(query, text, index == 0) for index, text in enumerate(hit.texts) if text)
    if best < 52 and hit.loose:
        family = max(_score(query, text, False) for text in hit.loose)
        best = max(best, 52 if family >= 98 else 46 if family >= 76 else 0)
    return best


def _distance(first, second, most):
    """Edits between two short words (a swap of neighbours is one), or ``most`` + 1 when there are more."""
    if abs(len(first) - len(second)) > most:
        return most + 1
    before, row = None, list(range(len(second) + 1))
    for i, char in enumerate(first, 1):
        current = [i]
        for j, other in enumerate(second, 1):
            cost = min(row[j] + 1, current[j - 1] + 1, row[j - 1] + (char != other))
            if before and i > 1 and j > 1 and char == second[j - 2] and first[i - 2] == other:
                cost = min(cost, before[j - 2] + 1)
            current.append(cost)
        if min(current) > most:
            return most + 1
        before, row = row, current
    return row[-1]


def _slips(query):
    """How many typing slips a word of this length may hold."""
    size = len(query)
    if has_chinese(query):
        return 1 if size >= 3 else 0
    return 0 if size < 4 else 1 if size < 8 else 2


def near(query, hits, limit=5):
    """The few hits whose name is a typing slip or a same-sounding character away, best first."""
    sound = ''
    if has_chinese(query) and len(query) > 1:
        sound = search_keys(query)[1]
    most = _slips(query)
    letters = Counter(query)
    found = []
    for order, hit in enumerate(hits):
        best = 0
        for text in hit.texts:
            if not text:
                continue
            name, roman, _initials = _keys(text)
            if sound and (roman == sound or len(sound) > 5 and roman.startswith(sound)):
                best = max(best, 44)
                continue
            if not most:
                continue
            for word in {name, roman, name[:len(query)], roman[:len(query)]} - {''}:
                if abs(len(word) - len(query)) > most or sum((letters - Counter(word)).values()) > most:
                    continue
                slips = _distance(query, word, most)
                if slips <= most:
                    best = max(best, 42 - 4 * slips - (word not in (name, roman)))
        if best:
            found.append((-best, order, hit))
    return [(-value, hit) for value, _order, hit in sorted(found, key=lambda row: row[:2])[:limit]]


# ------------------------------------------------------------------ captions

def _readings(chars):
    """Two translation tables, pinyin of the most common and of the second reading of each character."""
    from pypinyin import pinyin_dict
    plain = {}
    first, second = {}, {}
    for char in chars:
        readings = []
        for reading in (pinyin_dict.pinyin_dict.get(ord(char)) or '').split(','):
            if reading not in plain:
                letters = unicodedata.normalize('NFD', reading.replace('ü', 'v').replace('ǚ', 'v').replace('ǜ', 'v')
                                                .replace('ǘ', 'v').replace('ǖ', 'v'))
                plain[reading] = ''.join(letter for letter in letters if not unicodedata.combining(letter))
            if plain[reading] and plain[reading] not in readings:
                readings.append(plain[reading])
        if readings:
            first[ord(char)] = readings[0]
            second[ord(char)] = readings[1] if len(readings) > 1 else readings[0]
    return first, second


class _Lines:
    """Many short texts in one string; a search gives the numbers of the lines that hold the query."""

    def __init__(self, text):
        self.text = text
        self.starts = [0]
        at = text.find('\n')
        while at >= 0:
            self.starts.append(at + 1)
            at = text.find('\n', at + 1)

    def find(self, query, limit):
        rows, at = [], self.text.find(query)
        while at >= 0 and len(rows) < limit:
            row = bisect_right(self.starts, at) - 1
            rows.append(row)
            if row + 1 >= len(self.starts):
                break
            at = self.text.find(query, self.starts[row + 1])
        return rows


class CaptionIndex:
    """``rows``: (caption id, start in ms, text). Pinyin is made at the first search that needs it."""

    def __init__(self, rows):
        self.rows = [row for row in rows if row[2]]
        joined = '\n'.join(' '.join(text.split()) for _id, _start, text in self.rows)
        folded = re.sub(r'[^\S\n]+', '', unicodedata.normalize('NFKC', joined).casefold()).translate(_simplified())
        self.names = _Lines(folded)
        self._sounds = None

    def _sound_lines(self):
        if self._sounds is None:
            text = self.names.text
            first, second = _readings({char for char in set(text) if '㐀' <= char <= '鿿'})
            tables = (first, second, {key: value[:1] for key, value in first.items()},
                      {key: value[:1] for key, value in second.items()})
            self._sounds = [_Lines(text.translate(table)) for table in tables]
        return self._sounds

    def search(self, query, limit=20):
        """Rows that hold the folded ``query``, in film order."""
        if not query or not self.rows:
            return []
        rows = self.names.find(query, limit)
        if len(rows) < limit and len(query) > 1 and query.isascii():
            for lines in self._sound_lines():
                rows.extend(lines.find(query, limit))
        return [self.rows[row] for row in sorted(set(rows))[:limit]]


def marks(text, query):
    """The character positions of ``text`` that ``query`` matched: as written, by initials or by pinyin."""
    query = fold(query)
    if not query or not text:
        return set()
    folded, origin = '', []
    for index, char in enumerate(text):
        part = fold(char)
        folded += part
        origin.extend([index] * len(part))
    at = folded.find(query)
    if at >= 0:
        return set(origin[at:at + len(query)])
    if not has_chinese(text):
        return set()
    from pypinyin import lazy_pinyin
    parts = [part.casefold() for part in lazy_pinyin(text, errors=lambda chunk: list(chunk))]
    if len(parts) != len(text):
        return set()
    initials = ''.join(part[:1] or ' ' for part in parts)
    at = initials.find(query)
    if at >= 0:
        return set(range(at, at + len(query)))
    roman, starts = '', []
    for part in parts:
        starts.append(len(roman))
        roman += part.strip()
    at = roman.find(query)
    if at < 0:
        return set()
    end = at + len(query)
    return {index for index, start in enumerate(starts) if start < end and start + len(parts[index]) > at}
