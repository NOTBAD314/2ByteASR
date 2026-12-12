"""Text positions for the text layer's two editors (2026-12-11, motion workbench M2).

The document counts Unicode code points (``str`` indices); Qt's editors and input methods count UTF-16
units, and people move by what they see as one character. These helpers go between the three. No widgets.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from functools import lru_cache

from PySide6.QtCore import QTextBoundaryFinder


def to_units(text, position):
    """Code points → UTF-16 units."""
    return position + sum(1 for char in text[:position] if ord(char) > 0xffff)


def to_points(text, units):
    """UTF-16 units → code points (a unit inside a pair counts as its start)."""
    if text.isascii():
        return min(units, len(text))
    seen = 0
    for position, char in enumerate(text):
        step = 2 if ord(char) > 0xffff else 1
        if seen + step > units:
            return position
        seen += step
    return len(text)


@lru_cache(maxsize=16)
def _stops(text, kind):
    finder = QTextBoundaryFinder(QTextBoundaryFinder.BoundaryType[kind], text)
    found = [0]
    while (at := finder.toNextBoundary()) >= 0:
        found.append(to_points(text, at))
    if found[-1] != len(text):
        found.append(len(text))
    return found


def before(text, position, kind='Grapheme'):
    """The caret stop before ``position`` (``kind='Word'``: the start of the word before it)."""
    stops = _stops(text, kind)
    at = bisect_left(stops, position) - 1
    while kind == 'Word' and at > 0 and text[stops[at]:stops[at] + 1].isspace():
        at -= 1
    return stops[max(0, at)]


def after(text, position, kind='Grapheme'):
    stops = _stops(text, kind)
    at = bisect_right(stops, position)
    while kind == 'Word' and at < len(stops) - 1 and text[stops[at]:stops[at] + 1].isspace():
        at += 1
    return stops[min(at, len(stops) - 1)]


def word_at(text, position):
    """(start, end) of the word the character after ``position`` belongs to (the one before it at the end)."""
    if not text:
        return 0, 0
    position = min(max(0, position), len(text) - 1)
    stops = _stops(text, 'Word')
    at = bisect_right(stops, position) - 1
    return stops[at], stops[min(at + 1, len(stops) - 1)]


def edit_between(old, new, caret):
    """``(start, end, typed)``: the one replacement that turns ``old`` into ``new`` when the caret is at
    ``caret`` afterwards. Which of several equal characters was typed decides the style the new one takes."""
    tail = new[caret:]
    if tail and not old.endswith(tail):
        tail = ''
        while len(tail) < min(len(old), len(new)) and old[-len(tail) - 1] == new[-len(tail) - 1]:
            tail = new[-len(tail) - 1:]
    stop_old, stop_new = len(old) - len(tail), len(new) - len(tail)
    start = 0
    while start < min(stop_old, stop_new) and old[start] == new[start]:
        start += 1
    return start, stop_old, new[start:stop_new]
