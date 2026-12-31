"""Map edited timeline time <-> source media time, and build mpv EDL.

Both sides are integer milliseconds: timeline (project) time on the edited
primary sequence, and source time inside each segment's media.  Per-clip
mapping for multi-track playback and export is clip_time_mapper.py; units and
coordinate systems are summarised in timeline/README.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .studio_edit_sequence import EditSequence, VideoSegment, segment_at


@dataclass(frozen=True)
class MappedTime:
    timeline_ms: int
    source_ms: int
    segment_id: str
    source_path: str


def open_preview_position(saved_ms, duration_ms, resolve_target):
    """Return a valid preview lookup distinct from an inclusive saved cursor."""
    logical = max(0, min(int(saved_ms), int(duration_ms)))
    preview = logical
    tail = None
    if logical == duration_ms and duration_ms > 0:
        # Resolve ownership just inside the half-open interval. This is a
        # lookup coordinate, not a frame prediction or assumed frame period.
        candidate = resolve_target(logical - 1)
        if candidate and int(candidate.get('timeline_out_ms', 0)) == logical:
            preview = logical - 1
            source_in = candidate.get('source_in_ms')
            source_out = candidate.get('source_out_ms')
            if source_in is not None and source_out is not None and source_in < source_out:
                candidate = dict(candidate, source_ms=min(int(source_out)-1, int(candidate['source_ms'])))
                tail = dict(source_range=(int(source_in), int(source_out)),
                            fallback_ms=int(candidate['timeline_in_ms']), clip_id=str(candidate['clip_id']))
            return logical, preview, candidate, tail
    return logical, preview, resolve_target(preview), tail


def timeline_to_source(sequence: EditSequence, timeline_ms: int) -> MappedTime | None:
    time = max(0, int(timeline_ms))
    segment = segment_at(sequence, time if time < sequence.timeline_duration_ms else max(0, sequence.timeline_duration_ms - 1))
    if segment is None:
        return None
    offset = min(segment.duration_ms, max(0, time - segment.timeline_in_ms))
    return MappedTime(
        timeline_ms=time,
        source_ms=segment.source_in_ms + round(offset * segment.source_duration_ms / max(1, segment.duration_ms)),
        segment_id=segment.id,
        source_path=segment.source_path or sequence.source_path,
    )


def source_to_timeline(sequence: EditSequence, source_ms: int, *, segment: VideoSegment | None = None) -> MappedTime | None:
    time = int(source_ms)
    candidates: Iterable[VideoSegment] = (segment,) if segment is not None else sequence.segments
    for item in candidates:
        if item.source_in_ms <= time < item.source_out_ms or (
            time == item.source_out_ms and item.timeline_out_ms == sequence.timeline_duration_ms
        ):
            offset = min(item.source_duration_ms, max(0, time - item.source_in_ms))
            return MappedTime(
                timeline_ms=item.timeline_in_ms + round(offset * item.duration_ms / max(1, item.source_duration_ms)),
                source_ms=time,
                segment_id=item.id,
                source_path=item.source_path or sequence.source_path,
            )
    return None


def contiguous_successor(sequence: EditSequence, segment: VideoSegment) -> VideoSegment | None:
    """The next timeline segment when the decoder can simply keep playing into it.

    A razor split leaves two segments where the second starts at the very
    source frame and timeline time where the first ends, in the same file and
    at the same speed. Crossing that cut needs no seek: an exact seek to the
    frame mpv is already decoding froze the picture at every such cut (user
    report 2026-11-27, about a second on long-GOP recordings).
    """
    rows = sorted(sequence.segments, key=lambda item: (item.timeline_in_ms, item.source_in_ms))
    index = next((i for i, row in enumerate(rows) if row.id == segment.id), None)
    if index is None or index + 1 >= len(rows):
        return None
    following = rows[index + 1]
    same_file = (following.source_path or sequence.source_path) == (segment.source_path or sequence.source_path)
    if (not same_file or following.timeline_in_ms != segment.timeline_out_ms
            or following.source_in_ms != segment.source_out_ms
            or following.duration_ms <= 0 or segment.duration_ms <= 0):
        return None
    # Same speed: equal timeline/source ratios (exact integer cross-multiplication).
    if (following.source_duration_ms * segment.duration_ms
            != segment.source_duration_ms * following.duration_ms):
        return None
    return following


def next_segment_after_source(sequence: EditSequence, source_ms: int) -> VideoSegment | None:
    time = int(source_ms)
    later = [item for item in sequence.segments if item.source_in_ms >= time]
    if later:
        return min(later, key=lambda item: (item.timeline_in_ms, item.source_in_ms))
    return None


def map_playhead_between_sequences(
    before: EditSequence,
    after: EditSequence,
    timeline_ms: int,
) -> MappedTime | None:
    """Keep the same source frame across a non-destructive sequence edit.

    A split maps exactly.  When the source frame was removed by a ripple edit,
    the playhead lands on the first surviving frame to its right; if there is
    no such frame it lands at the edited sequence end.  This is also symmetric
    enough for Undo/Redo because the command supplies the actual before/after
    sequence for each direction.
    """
    source = timeline_to_source(before, timeline_ms)
    if source is None:
        return None
    candidates = [s for s in after.segments
                  if (s.source_path or after.source_path) == source.source_path
                  and (s.id == source.segment_id
                       or source.segment_id in after.segment_lineage.get(s.id, [])
                       or s.id in before.segment_lineage.get(source.segment_id, []))]
    for segment in candidates:
        mapped = source_to_timeline(after, source.source_ms, segment=segment)
        if mapped is not None:
            return mapped
    following = next((s for s in candidates if s.source_in_ms >= source.source_ms), None)
    if following is not None:
        return MappedTime(
            timeline_ms=following.timeline_in_ms,
            source_ms=following.source_in_ms,
            segment_id=following.id,
            source_path=following.source_path or after.source_path,
        )
    if not after.segments:
        return None
    tail = after.segments[-1]
    return MappedTime(
        timeline_ms=after.timeline_duration_ms,
        source_ms=tail.source_out_ms,
        segment_id=tail.id,
        source_path=tail.source_path or after.source_path,
    )


def restore_source_seconds(sequence: EditSequence, timeline_ms: int) -> float | None:
    """Source seconds for loading mpv at a saved timeline playhead.

    Identity (linear) sequences fall back to the raw playhead so probe-less
    projects keep their legacy restore behaviour.
    """

    time = max(0, int(timeline_ms))
    if not time and sequence.is_linear_source():
        return None
    if sequence.is_linear_source():
        return time / 1000.0
    mapped = timeline_to_source(sequence, time)
    if mapped is not None:
        return mapped.source_ms / 1000.0
    nxt = next_segment_after_source(sequence, time)
    if nxt is not None:
        return nxt.source_in_ms / 1000.0
    if sequence.segments:
        return sequence.segments[-1].source_in_ms / 1000.0
    return time / 1000.0


def export_source_slices(
    sequence: EditSequence,
    start_ms: int | None = None,
    duration_ms: int | None = None,
) -> list[tuple[float, float]]:
    """Source (in, out) seconds for the export window, in timeline order."""
    start = 0 if start_ms is None else max(0, int(start_ms))
    end = sequence.timeline_duration_ms if duration_ms is None else start + max(0, int(duration_ms))
    slices: list[tuple[float, float]] = []
    for segment in sequence.segments:
        overlap_in = max(start, segment.timeline_in_ms)
        overlap_out = min(end, segment.timeline_out_ms)
        if overlap_out <= overlap_in:
            continue
        rate = segment.source_duration_ms / max(1, segment.duration_ms)
        source_in = segment.source_in_ms + (overlap_in - segment.timeline_in_ms) * rate
        source_out = segment.source_in_ms + (overlap_out - segment.timeline_in_ms) * rate
        slices.append((source_in / 1000.0, source_out / 1000.0))
    return slices


# Millisecond edits round a source PTS by up to 0.5 ms. The measured mpv
# EDL boundary tolerance is 0.05 ms. Leave one more tolerance for rounding.
EDL_EDGE_MS = .05
EARLY_MS = .5 + 2 * EDL_EDGE_MS


def write_mpv_edl(sequence: EditSequence, dest: str | Path) -> Path:
    """Write mpv EDL v0. The length escape counts UTF-8 bytes, even on Windows.

    Move both read boundaries together, preserving the exact duration even at
    source zero. Clipping a negative preroll to zero would extend the other
    edge into the next frame. This affects the video list only."""
    target = Path(dest)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# mpv EDL v0"]
    for segment in sequence.segments:
        length = max(0.001, segment.duration_ms / 1000.0)
        start = (segment.source_in_ms - EARLY_MS) / 1000.0
        path = Path(segment.source_path or sequence.source_path).resolve().as_posix()
        lines.append(f"%{len(path.encode('utf-8'))}%{path},{start:.6f},{length:.6f}")
    # CRLF in the signature makes the Windows mpv demuxer reject the file.
    target.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return target
