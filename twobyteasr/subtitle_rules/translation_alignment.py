"""Whose translation is it? Each answer carries the beginning of the line it translates.

2026-12-21 (user report): a model merged two or three short, garbled lines into one and went
on counting the IDs, so every later translation in the batch stood one or two lines too early
and only the batch's last ID was missing. Each translation was fine by itself, so all of them
were kept as finished. The model now copies the beginning of the line (``source_head``) before
translating it. That keeps it in step, and a copy of another line shows that it was not.
"""
from __future__ import annotations

import unicodedata
from difflib import SequenceMatcher
from typing import Any, Mapping, Sequence

HEAD_KEY = "source_head"
MISALIGNED = "misaligned"
OWN, OTHER, UNKNOWN = "own", "other", "unknown"
HEAD_RULE = (
    '\nFor every output ID first copy the beginning of that line\'s own "text" into "source_head" (up to 6 characters, '
    'or 3 words in languages written with spaces; a shorter line in full; never translated or corrected), then '
    'translate that same line into "translation". source_head only shows which line a translation belongs to; it is '
    'checked and never displayed. An unclear or unfinished line still gets its own item: never merge it into the line '
    'before it, and never give an ID the translation of the next line.')


def _letters(text: Any) -> str:
    return "".join(char for char in unicodedata.normalize("NFKC", str(text)).casefold() if char.isalnum())


def _likeness(head: str, text: str) -> float:
    part = text[:len(head)]
    return 1.0 if part == head else SequenceMatcher(None, head, part, autojunk=False).ratio()


def head_states(lines: Sequence[tuple[str, str]], heads: Mapping[str, Any]) -> dict[str, str]:
    """{id: own / other / unknown} for the answered ids; ``lines`` = (id, text as it was sent).

    ``other`` needs a clearly better match elsewhere in the request. A sloppy, translated or
    absent copy proves nothing and is ``unknown``.
    """
    texts = {cue_id: _letters(text) for cue_id, text in lines}
    states = {}
    for cue_id, value in heads.items():
        head = _letters(value) if isinstance(value, str) else ""
        own = _likeness(head, texts.get(cue_id, "")) if head else 0.0
        if own == 1.0:
            states[cue_id] = OWN
            continue
        best = max((_likeness(head, text) for other, text in texts.items() if other != cue_id and text),
                   default=0.0) if len(head) > 1 else 0.0
        states[cue_id] = OTHER if best >= 0.8 and best - own >= 0.2 else OWN if own >= 0.5 else UNKNOWN
    return states


def out_of_place(expected: Sequence[str], states: Mapping[str, str], *, merged: bool = False,
                 doubt: bool = False) -> set[str]:
    """Answered ids whose translation belongs, or may belong, to other lines too.

    Always: a line answered with another line's beginning, and its neighbours (the line before
    took in the merged one, the line after may hold only the rest of a split one).
    The batch's last line never came, the mark every shifted batch of the report had:
    ``merged`` adds the last answered line, which may hold both; ``doubt`` adds every line
    without a usable copy, because nothing vouches for it. A gap in the middle moves nothing.
    """
    result = set()
    for index, cue_id in enumerate(expected):
        if states.get(cue_id) == OTHER:
            result.update(expected[max(0, index - 1):index + 2])
    answered = [cue_id for cue_id in expected if cue_id in states]
    if answered and expected[-1] not in states:
        if merged:
            result.add(answered[-1])
        if doubt:
            result.update(cue_id for cue_id in answered if states[cue_id] == UNKNOWN)
    return result.intersection(answered)
