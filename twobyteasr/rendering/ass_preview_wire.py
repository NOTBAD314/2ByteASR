"""Transport for one ordered ASS worker.

Only the actor thread and its child own a base. Acknowledging a compiled
generation commits its detached inputs and output together. Queued edits can
be skipped freely: all patches are relative to the last acknowledgement.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, replace

from ..projects.studio_revisions import (
    CaptionField, FrozenBlob, FrozenMap, RenderCueDTO, SubtitleRenderRevision,
    freeze_json, thaw_json,
)


# compile_ass_revision and its materialized visibility/layout view. As before,
# use precomputed word plans, not the source archive or the edit timeline.
_STATE = frozenset({
    "bilingual", "bilingual_mode", "caption_group_transform", "show_speaker_names",
    "speaker_labels", "speaker_roles", "subtitle_track_visibility", "auto_subtitle_stacking",
    "punctuation", "math_formulas", "_cues_display_styled", "manual_caption_text",
    "term_word_overrides",
})
_METADATA = frozenset({
    "translations", "_render_translation_target", "speaker_names", "language", "manual_translation_epochs",
    "canonical_terms", "glossary_terms", "terminology_snapshot",
})
_HEADER = tuple(field.name for field in fields(SubtitleRenderRevision)
                if field.name not in ("cues", "timeline_cues"))
_ROW = tuple(field.name for field in fields(RenderCueDTO))


def _select(source, names):
    if not isinstance(source, FrozenMap):
        source = freeze_json(thaw_json(source) or {})
    result = []
    for key, value in source.items:
        if key not in names:
            continue
        # CaptionField.__reduce__ follows a root back to the complete evidence
        # bank. Use its translation index, not root.field('generation_metadata').
        if isinstance(value, CaptionField) and key == "translations":
            root = value.revision
            value = freeze_json({cid: text for cid in root.translation_keys()
                                 if (text := root.translation_at(cid)) is not None})
        elif isinstance(value, FrozenBlob) and key in ("translations", "manual_caption_text",
                                                      "term_word_overrides"):
            value = freeze_json(thaw_json(value))
        elif not isinstance(value, (FrozenMap, FrozenBlob, tuple, str, int, float, type(None))):
            value = freeze_json(thaw_json(value))
        result.append((key, value))
    return FrozenMap(tuple(result))


def _detached_rows(rows):
    # CaptionTree.__reduce__ sends a root as well. Translate lazy boundary
    # wrappers into DTOs without retaining their TranslationChange ancestry.
    return tuple(row if type(row) is RenderCueDTO else
                 RenderCueDTO(*(getattr(row, name) for name in _ROW)) for row in rows)


def inputs(revision):
    """Actor-side baseline. A source-clock header has no event dependencies."""
    if not revision.cues:
        empty = FrozenMap()
        return replace(revision, cues=(), timeline_cues=None, word_sources=(), speakers=(), effects=empty,
                       style_recipes=empty, generation_metadata=empty, studio_state=empty,
                       word_animations=None, glossary_ids=())
    return replace(revision, cues=_detached_rows(revision.cues), timeline_cues=None, word_sources=(),
                   studio_state=_select(revision.studio_state, _STATE),
                   generation_metadata=_select(revision.generation_metadata, _METADATA))


def _wire_cue(row):
    # This receipt records acoustic words for export remapping. The displayed
    # intervals and word animation plans are already in the render revision.
    transform = row.transform
    if isinstance(transform, FrozenMap) and any(k == "display_timing_receipt" for k, _ in transform.items):
        transform = FrozenMap(tuple(pair for pair in transform.items if pair[0] != "display_timing_receipt"))
        row = replace(row, transform=transform)
    return row


def snapshot(current):
    return replace(current, cues=tuple(map(_wire_cue, current.cues)))


@dataclass(frozen=True, slots=True)
class _MapPatch:
    removed: tuple
    changed: dict
    order: tuple | None

    def apply(self, previous):
        values = dict(previous.items)
        for key in self.removed:
            del values[key]
        for key, item in self.changed.items():
            values[key] = item.apply(values[key]) if isinstance(item, _MapPatch) else item
        keys = self.order if self.order is not None else sorted(values)
        return FrozenMap(tuple((key, values[key]) for key in keys))


def _change(old, new, depth=2):
    if depth and isinstance(old, FrozenMap) and isinstance(new, FrozenMap):
        previous = dict(old.items)
        changed = {}
        for key, item in new.items:
            if key not in previous:
                changed[key] = item
            else:
                before = previous.pop(key)
                if before is not item and before != item:
                    changed[key] = _change(before, item, depth - 1)
        # Most directories use canonical sorted keys. Render metadata uses
        # capture order instead, which must survive undo and reconstruction.
        keys = tuple(k for k, _ in new.items)
        return _MapPatch(tuple(previous), changed, None if keys == tuple(sorted(keys)) else keys)
    return new


def _cue_patch(before, after):
    """Emit changed DTOs and runs (old index, end, uniform clock offset).

    Runs preserve document order even across reorders, split/merge and ripple.
    A deletion before a long untouched suffix sends no IDs or rows for it.
    """
    by_id = {cue.id: i for i, cue in enumerate(before)}
    chunks = []
    start = stop = shift = 0
    for cue in after:
        index = by_id.get(cue.id)
        if index is not None:
            old = before[index]
            delta = cue.start_ms - old.start_ms
            match = old is cue or (old.end_ms + delta == cue.end_ms and
                                    (old if not delta else old.with_interval(cue.start_ms, cue.end_ms)) == cue)
            if match:
                if stop != index or shift != delta:
                    if start < stop:
                        chunks.append((start, stop, shift))
                    start, shift = index, delta
                stop = index + 1
                continue
        if start < stop:
            chunks.append((start, stop, shift))
            start = stop
        chunks.append(_wire_cue(cue))
    if start < stop:
        chunks.append((start, stop, shift))
    return tuple(chunks)


def _apply_cues(before, chunks):
    for chunk in chunks:
        if isinstance(chunk, RenderCueDTO):
            yield chunk
            continue
        start, stop, shift = chunk
        if shift:
            for old in before[start:stop]:
                yield old.with_interval(old.start_ms + shift, old.end_ms + shift)
        else:
            yield from before[start:stop]


@dataclass(frozen=True, slots=True)
class Delta:
    project_id: str
    base_generation: int
    header: dict
    chunks: tuple

    def apply(self, generation, previous):
        if generation != self.base_generation or previous is None or previous.project_id != self.project_id:
            raise ValueError("ASS baseline mismatch")
        changed = {key: value.apply(getattr(previous, key)) if isinstance(value, _MapPatch) else value
                   for key, value in self.header.items()}
        return replace(previous, cues=tuple(_apply_cues(previous.cues, self.chunks)), **changed)


def delta(generation, previous, current):
    changes = {}
    for key in _HEADER:
        old, new = getattr(previous, key), getattr(current, key)
        if old is not new and old != new:
            changes[key] = _change(old, new)
    return Delta(current.project_id, generation, changes, _cue_patch(previous.cues, current.cues))


def output_patch(before: str, after: str) -> tuple[int, int, str]:
    """Only return the edited ASS span. Compare blocks in C, not glyph by glyph."""
    start, tail = 0, 0
    size = min(len(before), len(after))
    for step in (16384, 256, 1):
        while start + step <= size and after.startswith(before[start:start+step], start):
            start += step
        while start + tail + step <= size and after.endswith(
                before[len(before)-tail-step:len(before)-tail], 0, len(after)-tail):
            tail += step
    return start, len(before) - tail, after[start:len(after)-tail]
