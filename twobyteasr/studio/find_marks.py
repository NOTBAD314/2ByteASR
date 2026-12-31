"""Punctuation in find and replace (GitHub #27, 2026-12-23).

Every mark a caption shows can be typed into 查找 and replaced. Three things differ from words:

* a mark inside a number, time, version, range, address, name or glossary term
  (1,000  12:30  v1.3.3  1~3  -0.5) is not a punctuation mark and is left out;
* removing a mark never glues two numbers or two spaced words together (1、2 -> 1 2);
* some marks are only drawn by 添加标点 and are not in the manuscript (``automatic_marks``).
"""
from __future__ import annotations

import re

from ..subtitle_rules.punctuation_style import _NUMERAL, PLAIN_MARKS, SPACES, _is_cjk, _protected_mask

# One mark typed in either width. The dash and the ellipsis have several spellings.
_WIDTHS = ('，,', '、､', '。｡.．', '！!', '？?', '：:', '；;', '（(', '）)', '「｢', '」｣', '［[', '］]', '～~〜', '％%')
_SAME = {char: group for group in _WIDTHS for char in group}
_LONGER = {'…': r'(?:…+|\.{3,}|⋯+)', '—': r'(?:—+|―+|-{2,})'}
_HALF = {'，': ',', '。': '.', '．': '.', '！': '!', '？': '?', '：': ':', '；': ';', '（': '(', '）': ')', '～': '~', '〜': '~',
         '％': '%', '－': '-'}


def is_mark_text(text) -> bool:
    """Only symbols: nothing in it is a letter, a digit or a character of a word."""
    text = str(text or '').strip()
    return bool(text) and not any(char.isalnum() or char == '_' for char in text)


def width_pattern(needle) -> str:
    """The typed text in full and half width alike."""
    parts, index = [], 0
    while index < len(needle):
        char = needle[index]
        end = index + 1
        while end < len(needle) and needle[end] == char:
            end += 1
        run, index = needle[index:end], end
        if char in _LONGER and (char == '…' or len(run) > 1):
            parts.append(_LONGER[char])
            continue
        code = ord(char)
        twin = chr(code + 0xFEE0) if 0x21 <= code <= 0x7E else chr(code - 0xFEE0) if 0xFF01 <= code <= 0xFF5E else ''
        if char in '。｡.．' and len(run) == 1:
            parts.append(r'(?:[。｡．]|(?<!\.)\.(?!\.))')      # a dot of "..." is no full stop
            continue
        same = ''.join(dict.fromkeys(char + twin + _SAME.get(char, '')))
        parts.append((f'[{re.escape(same)}]' if len(same) > 1 else re.escape(char)) * len(run))
    return ''.join(parts)


def targets_numbers(pattern) -> bool:
    """A regular expression that names digits was written for numbers: 1~3 may be changed by it."""
    return bool(re.search(r'\\d|[0-9０-９]', re.sub(r'\{\d+(?:,\d*)?\}', '', str(pattern or ''))))


def only_width(original, replacement) -> bool:
    """12：30 -> 12:30 keeps the number."""
    return bool(replacement) and ''.join(_HALF.get(char, char) for char in original) == replacement


class LexicalGuard:
    """Which marks of one text belong to a number, an address or a name."""

    def __init__(self, terms=()):
        self.terms = tuple(terms or ())
        self.left_out = []           # target keys of the matches that were left out

    def covers(self, text, start, end, cache):
        if 'mask' not in cache:
            cache['mask'] = _protected_mask(text, self.terms)
        return any(cache['mask'][start:end])


def automatic_marks(stored, shown) -> frozenset[int]:
    """Indices of ``shown`` that 添加标点 drew and the manuscript ``stored`` does not have."""
    result, at = set(), 0
    for index, char in enumerate(shown):
        while at < len(stored) and stored[at] != char and stored[at] in SPACES and char not in '，、':
            at += 1
        if at < len(stored) and stored[at] == char:
            at += 1
            continue
        result.add(index)
        while at < len(stored) and stored[at] in SPACES:     # the pause this comma stands for
            at += 1
    return frozenset(result)


def _word(char, numerals):
    return char.isalnum() and (not _is_cjk(char) or numerals and char in _NUMERAL)


def glues(before, after, *, numerals=True) -> bool:
    """Whether the two characters read as one number or one word without a mark between them."""
    return bool(before and after) and _word(before, numerals) and _word(after, numerals)


def spliced(text, changes, *, numerals=True) -> str:
    """``text`` with ``(start, end, replacement)`` applied; a removed mark leaves a space where it kept
    two numbers or two words apart."""
    out, cursor, removed = '', 0, False
    for start, end, replacement in sorted(changes, key=lambda item: item[:2]):
        for piece in (text[cursor:start], replacement):
            if piece:
                if removed and glues(out[-1:], piece[0], numerals=numerals):
                    out += ' '
                out, removed = out + piece, False
        removed = removed or not replacement and is_mark_text(text[start:end])
        cursor = end
    rest = text[cursor:]
    if removed and glues(out[-1:], rest[:1], numerals=numerals):
        out += ' '
    return out + rest


def typed_marks(hits) -> bool:
    """The replacement brings a mark that was not in the replaced text."""
    from collections import Counter
    return any(Counter(c for c in hit.replacement if c in PLAIN_MARKS) - Counter(hit.original) for hit in hits)


def on_picture(text, hits, mode, *, language='', protected_terms=(), math=False):
    """``(text, changes)`` of ``hits`` moved from the manuscript onto the text this style shows."""
    from ..subtitle_rules.punctuation_style import style_text
    styled = style_text(text, mode, language=language, protected_terms=protected_terms, math=math, convert_math=False)
    places = styled.index_map
    changes = []
    for hit in hits:
        start, end = hit.span
        before = next((places[i] + 1 for i in range(start - 1, -1, -1) if places[i] is not None), 0)
        after = next((places[i] for i in range(end, len(text)) if places[i] is not None), len(styled.text))
        kept = [places[i] for i in range(start, end) if places[i] is not None]
        changes.append((kept[0], kept[-1] + 1, hit.replacement) if kept else (before, max(before, after), hit.replacement))
    return styled.text, changes


def picture_values(project, hits, entries, values):
    """(values, {target key: verbatim}) of a replacement in a style that hides marks.

    A replaced word leaves the caption to its style: the marks the style hides stay hidden. A
    typed mark must be seen, so that caption becomes what the picture showed plus the typed
    text, exactly as when it is typed into an editor."""
    from ..projects.document_read import read_cues, read_fields
    from ..subtitle_rules.punctuation_style import (MODE_ADD, cue_verbatim, display_options, mode_from_state,
                                                    translation_verbatim)
    state = read_fields(project, 'studio_state')
    mode = mode_from_state(state)
    if mode == MODE_ADD:
        return values, None
    metadata = read_fields(project, 'generation_metadata')
    grouped = {}
    for hit in hits:
        if hit.target_key in values:
            grouped.setdefault(hit.target_key, []).append(hit)
    wanted = {entries[key].target.cue_id for key in grouped if entries[key].target.storage == 'cue'}
    cues = {cue.id: cue for cue in read_cues(project) if cue.id in wanted}
    values, verbatim, options = dict(values), {}, None
    for key, items in grouped.items():
        target = entries[key].target
        before = (cue_verbatim(state, cues[target.cue_id]) if target.storage == 'cue'
                  else translation_verbatim(state, metadata, target.cue_id))
        verbatim[key] = before or typed_marks(items)
        if verbatim[key] and not before:
            options = options or display_options(project)
            text, changes = on_picture(entries[key].text, items, mode, **options)
            values[key] = spliced(text, changes)
    return values, verbatim


__all__ = ['LexicalGuard', 'automatic_marks', 'glues', 'is_mark_text', 'on_picture', 'only_width', 'picture_values', 'spliced',
           'targets_numbers', 'typed_marks', 'width_pattern']
