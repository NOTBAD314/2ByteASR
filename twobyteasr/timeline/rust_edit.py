"""Command-local Rust geometry. Only touched rows cross the ABI.

QUndoStack owns ordering, branching and disposal. The native handle travels
with its command, so abandoning a preflight or a redo branch never mutates the
live project. Rich rows, validation, lineage and journal records stay in Python.
"""
from __future__ import annotations

import os

from .rust_bridge import RustHistory


def _open():
    if os.environ.get('TWOBYTE_TIMELINE_EDITS') != '0':
        return RustHistory.from_env()


def _row(track, clip):
    return (track.id, clip.id), track.id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms


def travel(command, forward):
    """Align a private native delta with the requested side, including retries."""
    history = getattr(command, '_rust_edit', None)
    if history is None:
        return None
    # Preflight has already evaluated the initial redo.
    if getattr(command, '_rust_forward', True) != forward:
        if not (history.redo() if forward else history.undo()):
            history.close()
            command._rust_edit = None
            return None
        command._rust_forward = forward
    return history


def split(track, clip, point, child):
    history = _open()
    key, other = (track.id, clip.id), (track.id, child)
    if history and history.seed([_row(track, clip)]) and history.split(key, point, other):
        right = history.get(other)
        if right and right[2:] == (point, clip.timeline_out_ms, clip.source_in_ms + point - clip.timeline_in_ms):
            return history, right[4]
    return None, None


def _shift(rows, delta):
    history = _open() if delta else None
    if not history:
        return None, None
    rows = list(rows)
    if not rows or not history.seed(rows) or not history.shift((r[0] for r in rows), delta):
        return None, None
    moved = {}
    for key, lane, start, end, source in rows:
        row = history.get(key)
        if (not row or row[1] != lane or row[4] != source or row[3] - row[2] != end - start
                or row[2] - start != delta):
            return None, None
        moved[key] = row[2:4]
    return history, moved


def move(items, delta):
    history, moved = _shift((_row(t, c) for t, c in items), delta)
    for track, clip in items:
        if moved is None:
            clip.timeline_in_ms += delta
            clip.timeline_out_ms += delta
        else:
            clip.timeline_in_ms, clip.timeline_out_ms = moved[track.id, clip.id]
    return history


def caption_shift(cues, delta):
    return _shift(((c.id, c.speaker_id, c.start_ms, c.end_ms, 0) for c in cues), delta)


def delete(items):
    """Remove selected stable IDs as one reversible delta, after link expansion."""
    history = _open()
    if not history:
        return None, None
    rows = [_row(t, c) for t, c in items]
    keys = {r[0] for r in rows}
    if rows and history.seed(rows) and history.apply((), keys):
        removed = {key for key in keys if history.get(key) is None}
        if not history.error and removed == keys:
            return history, removed
    return None, None


def cut(tracks, a, b, trim):
    """Evaluate boundary geometry and one rigid-suffix displacement per lane.

    The right child receives its Studio ID from _split (including AV links).
    Only a temporary key is needed for a two-sided boundary inside the ABI.
    A retimed sibling can change the affine map, so defer that whole operation.
    """
    fallback = None, {}, {}
    history = _open()
    if not history:
        return fallback
    rows, pairs, suffix, lanes = [], {}, {}, set()
    for track in tracks:
        for c in track.clips:
            if c.playback_rate != 1 or c.source_out_ms - c.source_in_ms != c.timeline_out_ms - c.timeline_in_ms:
                return fallback
            if c.timeline_out_ms <= a:
                continue
            key = track.id, c.id
            if c.timeline_in_ms >= b:
                if track.id in suffix:
                    continue
                suffix[track.id] = key, c.timeline_in_ms
            elif c.timeline_in_ms < a and c.timeline_out_ms > b:
                pairs[key] = ('right', *key)
            lanes.add(track.id)
            rows.append(_row(track, c))
    if not rows or not history.seed(rows):
        return fallback
    if trim:
        lane, key, point, before = trim
        ok = history.trim((lane, key), point, before, lanes, pairs.items())
    else:
        ok = history.ripple(a, b, lanes, pairs.items())
    if not ok:
        return fallback
    sources, offsets = {}, {}
    for key, lane, start, end, origin in rows:
        row = history.get(key)
        if start >= b:
            if not row or row[2] - start != a - b:
                return fallback
            offsets[lane] = row[2] - start
            continue
        if start < a:
            if not row or row[2:5] != (start, a, origin):
                return fallback
            sources[key, a] = row[4] + row[3] - row[2]
        if end > b:
            right = history.get(pairs[key]) if key in pairs else row
            if not right or right[2:5] != (a, end + a - b, origin + b - start):
                return fallback
            sources[key, b] = right[4]
    return (history, sources, offsets) if not history.error else fallback
