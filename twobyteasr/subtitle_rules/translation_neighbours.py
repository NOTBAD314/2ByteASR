"""When does an edit of the caption before or after ask for a new translation of this one?

A request shows the model the lines around a caption, but a finished translation only depends on a neighbour
when both are pieces of one sentence. So a record notes just those neighbours and their text (``noted``), and
``changed`` asks whether that text says something else now. Moving, naming, deleting, splitting or merging a
neighbour, or a corrected letter in it, changes nothing about this caption's own words.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from difflib import SequenceMatcher
import re
from typing import Mapping

NEAR_MS = 2000                  # a longer pause is a new utterance
ALIKE = .6                      # a corrected word stays well above, another sentence well below
_CLOSED = re.compile(r'[。．.!！?？…」』）)♪]\s*$')
_NEGATION = re.compile(r"ない|なかっ|ません|まい|不|没|沒|别|別|勿|無|无|안\s|못|아니|없|\b(?:not|never|no|nicht|nie|kein\w*|pas|jamais|non|mai|nunca|jamás|não|не|нет|никогда)\b|n['’]t\b",
                       re.IGNORECASE)
_SAME_RUN = timedelta(seconds=10)      # one result is written record by record


def _joined(source, cue) -> list:
    """The captions directly before and after ``cue`` that belong to the same sentence as far as the text shows."""
    found = []
    if cue.index:
        before = source.cues[cue.index - 1]
        if cue.start_ms - before.end_ms <= NEAR_MS and not _CLOSED.search(before.text):
            found.append(before)
    if cue.index + 1 < len(source.cues):
        after = source.cues[cue.index + 1]
        if after.start_ms - cue.end_ms <= NEAR_MS and not _CLOSED.search(cue.text):
            found.append(after)
    return found


def noted(source, cue_id: str) -> dict[str, str]:
    """``{caption id: text hash}`` to keep with a translation; {} when it stands on its own."""
    from .subtitle_translation import source_sha
    cue = source.cue(cue_id)
    return {} if cue is None else {other.id: source_sha(other.text) for other in _joined(source, cue)}


def changed(source, cue_id: str, record: Mapping, records: Mapping) -> bool:
    """True when a neighbour that ``record`` depends on says something else than when it was translated."""
    from .subtitle_translation import _digest, context_texts, source_sha
    cue = source.cue(cue_id)
    if cue is None:
        return False
    kept = record.get('source_neighbours')
    if isinstance(kept, Mapping):
        for other_id, sha in kept.items():
            other = source.cue(str(other_id))
            if other is not None and source_sha(other.text) != sha:
                old = next((text for _at, text in _versions(records.get(other.id)) if source_sha(text) == sha), None)
                if old is None and _text_at(records.get(other.id), record.get('updated_at')) == other.text:
                    continue                         # 简 / 繁 conversion rewrites the text a record was made from
                if not _same_passage(source, other, records.get(other.id), old, sha):
                    return True
        return False
    # Records from before 2026-12-23 name no neighbour. The other records remember what those lines said then.
    if record.get('context_sha') and record['context_sha'] == _digest(context_texts(source, cue_id, _whole(record.get('source_context_cues'), 3))):
        return False
    for other in _joined(source, cue):
        old = _text_at(records.get(other.id), record.get('updated_at'))
        if old is not None and old != other.text and not _same_passage(source, other, records.get(other.id), old, source_sha(old)):
            return True
    return False


def _whole(value, default: int) -> int:
    return value if isinstance(value, int) and value > 0 else default


def _versions(record) -> list[tuple[str, str]]:
    """``(written at, source text)`` of a record and of what it replaced, newest first."""
    if not isinstance(record, Mapping):
        return []
    rows = []
    if record.get('status') != 'failed':             # a failed attempt moves the time but keeps the older text
        rows.append((str(record.get('updated_at') or ''), str(record.get('source_text') or '')))
    rows += [(str(row.get('updated_at') or ''), str(row.get('source_text') or ''))
             for row in record.get('previous') or () if isinstance(row, Mapping)]
    split = record.get('split_from')
    if isinstance(split, Mapping):
        rows.append(('', str(split.get('source_text') or '')))
    rows += [('', str(row.get('source_text') or '')) for row in record.get('merge_sources') or () if isinstance(row, Mapping)]
    return [row for row in rows if row[1]]


def _text_at(record, at) -> str | None:
    """The neighbour's text when the other record was written, None when nothing tells."""
    try:
        limit = datetime.fromisoformat(str(at)) + _SAME_RUN
        return next((text for when, text in _versions(record) if when and datetime.fromisoformat(when) <= limit), None)
    except (TypeError, ValueError):
        return None


def _same_passage(source, other, record, old: str | None, sha: str) -> bool:
    """``other`` still says what it said: punctuation, a corrected word, or the same words cut elsewhere."""
    from .subtitle_translation import source_sha
    from .translation_language import fold
    following = [cue.text for cue in source.cues[other.index:other.index + 4]]
    if old is None:                                  # never translated itself: only its hash is known
        return any(source_sha(mark.join(following[:count])) == sha for count in range(2, len(following) + 1) for mark in ('', ' '))
    before, now = fold(old), fold(other.text)
    if before == now or any(fold(''.join(following[:count])) == before for count in range(2, len(following) + 1)):
        return True
    if before in now and isinstance(record, Mapping) and record.get('merge_sources'):
        return True
    return (len(_NEGATION.findall(old)) == len(_NEGATION.findall(other.text))
            and SequenceMatcher(None, before, now, autojunk=False).ratio() >= ALIKE)
