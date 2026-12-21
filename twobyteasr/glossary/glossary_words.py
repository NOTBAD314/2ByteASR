"""The words in anything a user types, pastes or drops into the term library's box (2026-12-21, draft 甲).

One box takes one word, a list, a guide, a table or a file. ``read_words`` says what it understood, one
``Word`` per correct spelling with the spellings recognition hears, and what it could not read:

* ``今夕 -> 今汐`` (also ``→ => =`` and a Tab), ``声骸（生还、声海）``, ``今汐：今夕、金夕``;
* lists: ``甲、乙，丙``, words apart by spaces, bullets and numbers in front; ``角色：甲、乙`` and headings
  name the category;
* tables with named columns, JSON the program saved, an AI's answer with headings
  (``main_ui_glossary.preview_term_import``);
* in running prose only the names in 「」《》【】“” are taken; the other sentences are counted (``prose``)
  so the box can offer the AI for them.

Each word is checked against the library: ``new``, ``known`` (already there), ``clash`` (what is heard
belongs to another word) or ``risky`` (one character, an everyday word: off until the user turns it on).
``remember`` writes the words that are on in one go and returns the undo. Nothing here draws.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache

from .glossary_input import clean_glossary_term, validate_term_records
from .term_batch import TermBatchEdit, add_terms, mark_risky, parse_term_paste_line, record_edit

OTHER = '其他'
_BULLET = re.compile(r'^\s*(?:[-*+]\s+|[•·●▪◦]\s*|\d{1,3}\s*[.、．)）]\s*|[（(]\d{1,3}[)）]\s*)')
_EXPLICIT = re.compile(r'→|->|=>|\t|(?<![=<>!])[=＝](?![=>])|["“”]')
_NAMED = re.compile(r'「([^」\n]{1,24})」|《([^》\n]{1,24})》|『([^』\n]{1,24})』|【([^】\n]{1,24})】|“([^”\n]{1,24})”')
_SENTENCE = re.compile(r'[。！？!?…]')
_BETWEEN = re.compile(r'[、，,；;|｜]')
_COLON = re.compile(r'\s*(?:：|:(?=\s))\s*')
_MARKDOWN = re.compile(r'(?m)^\s*#{1,6}\s+\S|\*\*[^*\n]+\*\*')
_CJK = re.compile(r'[㐀-鿿぀-ヿ가-힯]')
_SAID = re.compile(r'^[^：:、，,]{1,8}(?:：|:\s*)')
_PAREN = re.compile(r'^(?P<name>[^（()）]+?)\s*[（(](?P<inner>[^（()）]+)[）)]$')
#: The longest piece of a line that can still be a word (a longer one is a sentence without its full stop).
LONGEST_CJK, LONGEST = 16, 60


@dataclass
class Word:
    """One correct spelling and the spellings that are heard for it."""
    target: str
    heard: list[str] = field(default_factory=list)
    category: str = OTHER
    state: str = 'new'          # new | known | clash | risky
    on: bool = True
    note: str = ''              # why it is off, or what was left out of it

    @property
    def can_turn_on(self) -> bool:
        return self.state in ('new', 'risky')


@dataclass
class Unread:
    line: int
    text: str
    reason: str


@dataclass
class Found:
    words: list[Word] = field(default_factory=list)
    unread: list[Unread] = field(default_factory=list)
    prose: int = 0              # sentences without a name in quotes

    @property
    def chosen(self) -> list[Word]:
        return [word for word in self.words if word.on]


# ---- reading --------------------------------------------------------------------------
def _pieces(text: str) -> list[str]:
    """``text`` cut at its separators, the ones inside brackets left alone."""
    result, depth, start = [], 0, 0
    for index, letter in enumerate(text):
        if letter in '（(':
            depth += 1
        elif letter in '）)':
            depth = max(0, depth - 1)
        elif not depth and _BETWEEN.match(letter):
            result.append(text[start:index])
            start = index + 1
    result.append(text[start:])
    return [piece.strip() for piece in result if piece.strip()]


def _is_word(piece: str) -> bool:
    return len(piece) <= (LONGEST_CJK if _CJK.search(piece) else LONGEST)


def _is_prose(text: str) -> bool:
    """A sentence rather than a list of words."""
    if _SENTENCE.search(text) and (len(text) >= 12 or _BETWEEN.search(text)):
        return True
    return not all(_is_word(re.sub(r'[（(].*?[）)]', '', piece)) for piece in _pieces(text))


def _row(source, target, category=OTHER) -> dict:
    return {'from': clean_glossary_term(source), 'to': clean_glossary_term(target), 'category': category}


def _one(piece: str, category: str) -> list[dict]:
    """One word, with what is heard for it in brackets."""
    match = _PAREN.match(piece)
    if not match:
        return [_row(piece, piece, category)]
    name = match.group('name')
    inner = _SAID.sub('', match.group('inner'))     # （常听成：今夕、金夕）
    return [_row(name, name, category), *(_row(heard, name, category) for heard in _pieces(inner) if heard != name)]


def _line(text: str, category: str) -> list[dict]:
    """The rows of one line that is not prose."""
    if _EXPLICIT.search(text):
        return [dict(row, category=category if row.get('category') in (None, '', OTHER) else row['category'])
                for row in parse_term_paste_line(text)]
    pieces = _pieces(text)
    if len(pieces) > 1 and '、' not in text and _category(pieces[-1]) == pieces[-1]:
        return parse_term_paste_line(text)      # 今汐,今夕,角色: a table's line without its header
    match = _COLON.search(re.sub(r'[（(].*?[）)]', lambda inside: '·' * len(inside.group()), text))
    if match and not _CJK.search(text) and match.group().strip() == ':':
        match = None                            # The Lord of the Rings: The Return of the King
    if match and text[:match.start()].strip() and text[match.end():].strip():
        label, rest = text[:match.start()].strip(), text[match.end():].strip()
        named = _category(label)
        if named:
            return [row for piece in _pieces(rest) for row in _one(piece, named)]
        return [_row(label, label, category),
                *(_row(heard, label, category) for heard in _pieces(rest) if heard != label)]
    if len(pieces) == 1 and not re.search(r'[（(]', text):
        apart = text.split()
        if len(apart) > 1 and all(_CJK.search(part) and len(part) >= 2 for part in apart):
            pieces = apart          # 守岸人 折枝 漂泊者; "Black Myth Wukong" stays one name
    return [row for piece in pieces for row in _one(piece, category)]


@lru_cache(maxsize=1024)
def category_name(raw) -> str:
    """A stored category as it is shown: older files and the AI also wrote English keys."""
    from .glossary_hub_repo import category_label
    from .glossary_skill import CATEGORY_LABELS
    label = category_label(raw)
    return CATEGORY_LABELS.get(label.casefold(), label)


def _category(label: str) -> str:
    """The category a heading or the front of a list names, else ''."""
    from .ai_term_text import map_category
    from .term_batch import _category_words
    label = label.strip('#*【】[]「」 ：:').strip()
    if not label or len(label) > 8:
        return ''
    return label if label in _category_words() else (map_category(label) or '')


def _heading(text: str) -> str:
    match = re.match(r'^\s*(?:#{1,6}\s*(?P<a>.+?)|【(?P<b>[^】]+)】|\*\*(?P<c>[^*]+)\*\*|(?P<d>[^：:]+)[：:])\s*[：:]?\s*$', text)
    return _category(next((part for part in match.groups() if part), '')) if match else ''


def _is_table(raw: str) -> bool:
    """JSON, a table with named columns, a Markdown table: read as an import file always was."""
    if raw.startswith(('{', '[')):
        return True
    from .term_import_files import header_roles
    lines = [line for line in raw.splitlines() if line.strip()]
    return bool(lines) and ('\t' in lines[0] and header_roles(lines[0].split('\t')) is not None
                            or sum(line.lstrip().startswith('|') for line in lines) >= 2)


def _table_rows(raw: str) -> list[dict]:
    from .main_ui_glossary import preview_term_import
    kept = ('from', 'to', 'category', 'line', 'raw', 'parse_error')
    return [{key: row[key] for key in kept if row.get(key)} for row in preview_term_import(raw)]


def _answer_rows(raw: str) -> dict[int, list[dict]] | None:
    """The rows of a web AI's answer by line, or None for any other text: there 「艾琳娜：旅行者」 explains
    the name, while in a list a person writes the same line says how it is heard."""
    if not _MARKDOWN.search(raw):
        return None
    from .ai_term_text import parse_ai_term_text
    lines: dict[int, list[dict]] = {}
    for row in parse_ai_term_text(raw):
        lines.setdefault(int(row['line']), []).append(_row(row['from'], row['to'], row.get('category') or OTHER))
    return lines


def read_words(text: str, existing: Iterable[Mapping] = (), *, categories: Mapping[str, str] | None = None) -> Found:
    """What ``text`` holds, checked against the library's rows ``existing``. Nothing is written.

    ``categories``: categories known from elsewhere (a file whose words are shown as lines), by spelling."""
    raw = str(text or '').replace('\r\n', '\n').replace('\r', '\n').strip('\n ')
    found = Found()
    if not raw:
        return found
    rows: list[dict] = []
    if _is_table(raw):
        try:
            rows = _table_rows(raw)
        except (ValueError, TypeError) as exc:
            found.unread.append(Unread(1, raw.splitlines()[0][:80], str(exc)))
            return found
    else:
        category, answer = OTHER, _answer_rows(raw)
        for number, line in enumerate(raw.split('\n'), 1):
            line = line.strip()
            if not line or line.startswith('```'):
                continue
            named = _heading(line)
            if named or re.match(r'#{1,6}\s', line):       # a heading: its category, or none
                category = named or OTHER
                continue
            if answer is not None and number in answer:
                rows.extend(dict(row, line=number, raw=line) for row in answer[number])
                continue
            line = _BULLET.sub('', line, count=1).strip().replace('**', '')
            if not line:
                continue
            quoted = [next(part for part in match if part) for match in _NAMED.findall(line)]
            if answer is not None and (not quoted or line.endswith(('：', ':'))):
                found.prose += 1        # what the AI says around its list
                continue
            if _is_prose(line) and not (_EXPLICIT.search(line) and not quoted and len(line) <= LONGEST):
                if quoted:
                    rows.extend(dict(row, line=number) for name in quoted for row in _one(name.strip(), category))
                else:
                    found.prose += 1
                continue
            if quoted and not _EXPLICIT.search(_NAMED.sub('', line)):
                bare = _NAMED.sub(lambda match: next(part for part in match.groups() if part), line)
                rest = _NAMED.sub('', line)
                parts = _line(bare, category) if re.fullmatch(r'[\s、，,；;|｜（）()\w·]*', rest) and re.search(r'[（(]', rest) \
                    else [row for name in quoted for row in _one(name.strip(), category)]
            else:
                parts = _line(line, category)
            rows.extend(dict(row, line=number, raw=row.get('raw') or line) for row in parts)
    known = {str(key).casefold(): value for key, value in (categories or {}).items()}
    for row in rows:
        if row.get('category', OTHER) == OTHER and str(row.get('to', '')).casefold() in known:
            row['category'] = known[str(row['to']).casefold()]
    existing = list(existing)
    _collect(found, mark_risky(validate_term_records(rows, existing)), {str(row.get('to') or '').casefold() for row in existing})
    return found


def _collect(found: Found, rows: list[dict], cards: set[str]) -> None:
    """One ``Word`` per correct spelling, in the order they were written. ``cards``: words the library shows already."""
    from ..i18n import tr
    groups: dict[str, list[dict]] = {}
    for row in rows:
        if row['status'] == 'invalid':
            found.unread.append(Unread(int(row.get('line') or 0), str(row.get('raw') or row.get('to') or ''), str(row['reason'])))
        else:
            groups.setdefault(str(row['to']).casefold(), []).append(row)
    for members in groups.values():
        ready = [row for row in members if row['status'] == 'ready']
        if str(members[0]['to']).casefold() in cards and all(row['from'] == row['to'] for row in ready):
            ready = []          # nothing but the word itself, and that has a card
        clash = [row for row in members if row['status'] == 'conflict']
        heard = [row['from'] for row in (ready or members) if row['from'] != row['to']]
        category = next((row['category'] for row in members if row.get('category') not in (None, '', OTHER)), OTHER)
        word = Word(str(members[0]['to']), list(dict.fromkeys(heard)), category)
        notes = [str(row['reason']) for row in clash]
        if not ready:
            word.state, word.on = ('clash', False) if clash else ('known', False)
            if not clash:
                notes = [tr('这个词已经记住了')]
        elif any(row.get('risk') for row in ready):
            word.state, word.on = 'risky', False
            notes = [str(row['risk']) for row in ready if row.get('risk')] + notes
        word.note = '；'.join(dict.fromkeys(notes))
        found.words.append(word)


def keep_choices(before: Found | None, now: Found) -> Found:
    """The user's ticks stay while more is typed."""
    chosen = {word.target.casefold(): word for word in (before.words if before else ())}
    for word in now.words:
        old = chosen.get(word.target.casefold())
        if old is not None and old.state == word.state and word.can_turn_on:
            word.on = old.on
    return now


def words_as_lines(words: Iterable[Word]) -> str:
    """Words as the lines a user would write, which ``read_words`` reads back the same."""
    lines = []
    for word in words:
        line = f"{word.target}（{'、'.join(word.heard)}）" if word.heard else word.target
        again = read_words(line).words
        if len(again) == 1 and (again[0].target, again[0].heard) == (word.target, word.heard):
            lines.append(line)
        elif word.heard:
            lines.extend(f'"{heard}" -> "{word.target}"' for heard in word.heard)
        else:
            lines.append(f'"{word.target}"')
    return '\n'.join(lines)


def readable(text: str) -> tuple[str, dict[str, str]]:
    """A table or a saved word file as the lines a person would write, and the categories it named.

    What could not be read keeps its own line at the end, so it is still said. Other text stays as it is."""
    raw = str(text or '').replace('\r\n', '\n').replace('\r', '\n').strip('\n ')
    if not _is_table(raw):
        return raw, {}
    found = read_words(raw)
    if not found.words:
        return raw, {}
    lines = [words_as_lines(found.words), *(item.text for item in found.unread if item.text)]
    return '\n'.join(lines), {word.target: word.category for word in found.words if word.category != OTHER}


# ---- writing --------------------------------------------------------------------------
def _rows(word: Word) -> list[dict]:
    return [_row(word.target, word.target, word.category),
            *(_row(heard, word.target, word.category) for heard in word.heard)]


def remember(legacy, library_id: str, words: Iterable[Word]) -> TermBatchEdit:
    """Write the words that are on, in one write, and return its undo; ``count`` is the number of words.

    They are checked once more against the library as it is now. Words get the language the user set
    for the library (⋯ → 这本的词是)."""
    from .multilingual_terms import default_language
    chosen = [word for word in words if word.on]
    if not chosen:
        return TermBatchEdit('add')
    existing = legacy.learned_mappings_for_game(library_id)
    rows = [row for row in validate_term_records([row for word in chosen for row in _rows(word)], existing)
            if row['status'] == 'ready']
    names = list(dict.fromkeys(row['to'] for row in rows))
    if not rows:
        return TermBatchEdit('add')
    language = default_language(legacy, library_id)
    if language and language != 'und':
        _result, edit = record_edit(legacy, [library_id], lambda: _write_in(legacy, library_id, rows, language),
                                    action='add', names=names)
    else:
        edit = add_terms(legacy, library_id, rows, include_risky=True)
    if edit:
        edit.count = len(names)
    return edit


def _write_in(legacy, library_id, rows, language) -> None:
    from .multilingual_terms import concept, mutate, words as unique
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row['to'], []).append(row)

    def apply(concepts, entry):
        by_name = {str(record.get('name', '')).casefold(): record for item in concepts for record in item['names'].values()}
        for target, members in grouped.items():
            heard = [row['from'] for row in members if row['from'] != target]
            record = by_name.get(target.casefold())
            if record is None:
                item = concept(target, language, category=members[0]['category'])
                record = next(iter(item['names'].values()))
                record.update(user_modified=True, sources=['手动'])
                concepts.append(item)
            record['mishearings'] = unique([*record.get('mishearings', ()), *heard])
        entry['last_input_language'] = language
    mutate(legacy, library_id, apply)


__all__ = ['Found', 'Unread', 'Word', 'keep_choices', 'read_words', 'readable', 'remember', 'words_as_lines']
