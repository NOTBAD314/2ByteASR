"""Source-time evidence, independent uses of it and their exact edit clocks.

A displayed millisecond is a presentation choice, never the identity of a word.
All intervals here are half open. Terminal boundaries are legal clock queries.
The edit index is detached; a Studio command publishes the edited rows together.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from fractions import Fraction
from math import ceil, lcm
from typing import Iterable

from .retime_curve import Curve, Inverse


def _inverse(curve, source_ms):
    """Exact comparison of the integrated speed polynomial with a source tick.

    Bisection in normalized dyadic time needs only integer multiplies. Construct
    fractions once at the edges of the answer instead of on every iteration.
    As in Curve.inverse the result brackets the root to less than 1e-9 ms.
    """
    j = bisect_left(curve.sources, source_ms)
    if j == 0 or j == len(curve.sources) or curve.sources[j] == source_ms:
        return curve.inverse(source_ms)
    piece = curve.spans[j-1]
    if piece.initial == piece.final:
        return curve.inverse(source_ms)
    width = piece.end - piece.start
    size = 1 << (ceil(width * 10**9)).bit_length()
    goal = (source_ms - curve.sources[j-1]) / width
    rate, change = piece.initial, piece.final - piece.initial
    scale = lcm(rate.denominator, change.denominator, goal.denominator)
    linear = piece.shape == 'linear'
    power = size if linear else size ** 3
    a, b = int(rate * scale) * 2 * power, int(change * scale)
    target = int(goal * scale) * 2 * power * size
    lo, hi = 0, size
    while hi - lo > 1:
        mid = (lo + hi) // 2
        # With u=mid/size, integral weights are u²/2 or u³(2-u)/2.
        area = a * mid + b * (mid * mid if linear else mid**3 * (2 * size - mid))
        if area == target:
            lo = hi = mid
        elif area < target:
            lo = mid
        else:
            hi = mid
    left, right = piece.start + width * lo / size, piece.start + width * hi / size
    if left != right:
        # A rational PTS (e.g. exactly 1001 ms at frame 24) can lie inside
        # the bracket. Only take the candidate when its integral is exact.
        candidate = ((left + right) / 2).limit_denominator(10_000)
        if left <= candidate <= right and curve.source(candidate) == source_ms:
            return Inverse(candidate, candidate)
    return Inverse(left, right)


@dataclass(frozen=True, slots=True)
class SourceSpan:
    """A stable media asset and an interval. Relinking the file leaves its identity intact."""
    media_id: str
    start_ms: int
    end_ms: int
    path: str = field(default='', compare=False)

    def __post_init__(self):
        if (not self.media_id or type(self.start_ms) is not int or type(self.end_ms) is not int
                or not 0 <= self.start_ms < self.end_ms):
            raise ValueError('invalid source interval')

    @property
    def duration_ms(self):
        return self.end_ms - self.start_ms

    def intersection(self, other: SourceSpan) -> SourceSpan | None:
        a, b = max(self.start_ms, other.start_ms), min(self.end_ms, other.end_ms)
        if self.media_id == other.media_id and a < b:
            return SourceSpan(self.media_id, a, b, self.path)
        return None


@dataclass(frozen=True, slots=True)
class FrameGrid:
    """One CFR rational rate or an ordered VFR table of real presentation timestamps in ms."""
    rate: Fraction | None = None
    pts_ms: tuple = ()

    def __post_init__(self):
        if (self.rate is None) == (not self.pts_ms):
            raise ValueError('provide one frame clock')
        if self.rate is not None:
            if not isinstance(self.rate, (int, Fraction)) or self.rate <= 0:
                raise ValueError('use the rational media frame rate')
            object.__setattr__(self, 'rate', Fraction(self.rate))
        else:
            points = tuple(self.pts_ms)
            if any(not isinstance(p, (int, Fraction)) for p in points) or any(
                    a >= b for a, b in zip(points, points[1:])):
                raise ValueError('requires increasing presentation times')
            object.__setattr__(self, 'pts_ms', points)

    def first(self, time_ms):
        """Index of the first frame at or after this edge. Two adjacent spans share the same index."""
        if self.rate is not None:
            return ceil(time_ms * self.rate / 1000)
        return bisect_left(self.pts_ms, time_ms)

    def time(self, index):
        return index * 1000 / self.rate if self.rate is not None else self.pts_ms[index]


@dataclass(frozen=True, slots=True)
class EditMapping:
    """One use, with optional continuous speed knots on the local project clock."""
    instance_id: str
    source: SourceSpan
    start_ms: int
    duration_ms: int
    knots: tuple = ()
    _curve: Curve | None = field(default=None, init=False, compare=False, repr=False)

    def __post_init__(self):
        if (not self.instance_id or type(self.start_ms) is not int or type(self.duration_ms) is not int
                or self.start_ms < 0 or self.duration_ms <= 0):
            raise ValueError('invalid clip placement')
        if self.knots:
            knots = tuple(tuple(point) for point in self.knots)
            curve = Curve(knots, self.source.start_ms)
            if (curve.times[0] != 0 or curve.times[-1] != self.duration_ms or
                    curve.sources[-1] != self.source.end_ms or
                    any(a == b for a, b in zip(curve.sources, curve.sources[1:]))):
                raise ValueError('curve must cover the exact source once, without a hold')
            object.__setattr__(self, 'knots', knots)
            object.__setattr__(self, '_curve', curve)

    @property
    def end_ms(self):
        return self.start_ms + self.duration_ms

    def source_at(self, time_ms):
        offset = time_ms - self.start_ms
        if not 0 <= offset <= self.duration_ms:
            raise ValueError('outside clip')
        if self._curve:
            return self._curve.source(offset)
        width = self.source.duration_ms
        return self.source.start_ms + (offset if width == self.duration_ms else
                                       Fraction(offset * width, self.duration_ms))

    def project_at(self, source_ms):
        delta = source_ms - self.source.start_ms
        width = self.source.duration_ms
        if not 0 <= delta <= width:
            raise ValueError('outside source')
        if self._curve:
            return self.start_ms + _inverse(self._curve, source_ms).point()
        return self.start_ms + (delta if width == self.duration_ms else Fraction(delta * self.duration_ms, width))

    def frame_at(self, source_ms, grid: FrameGrid):
        """Compare with the exact integral if a speed ramp root brackets a frame boundary."""
        if not self._curve:
            return grid.first(self.project_at(source_ms))
        root = _inverse(self._curve, source_ms)
        lo, hi = grid.first(self.start_ms + root.lo), grid.first(self.start_ms + root.hi)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.source_at(grid.time(mid)) < source_ms:
                lo = mid + 1
            else:
                hi = mid
        return lo


class SourceIndex:
    """Read one Studio revision. A gap, a missing file identity or a discontinuity has no single source."""
    def __init__(self, project, *, sequence=None):
        from ..projects.document_read import read_value
        from ..projects.studio_project import _normalized_media_source
        from .retime_clock import ClipClock

        self._normalize = _normalized_media_source
        self._paths = {asset.asset_id: asset.canonical_source for asset in getattr(project, 'media_pool', ())}
        self._assets = {}
        for key, path in self._paths.items():
            self._assets.setdefault(self._normalize(path), []).append(key)
        self._main = str(getattr(getattr(project, 'media', None), 'path', '') or '')
        bank = read_value(project, 'studio_state', 'caption_timeline', {}) or {}
        self.receipts = bank.get('instances', {})
        self._task = read_value(project, 'generation_metadata', 'timeline_recognition', {}) or {}
        self._task_index = None
        stash = read_value(project, 'studio_state', 'generated_edit_caption_stash', {}) or {}
        self._pieces = {part: (entry.get('anchor') or {}, shown['source'])
                        for entry in stash.get('entries', ()) for part, shown in entry.get('shown', {}).items()
                        if isinstance(shown.get('source'), (list, tuple)) and len(shown['source']) == 2}
        self._legacy = getattr(project, 'render_settings', {}).get('_cue_domain') != 'timeline'
        self._clocks = {}
        placements = []
        if sequence is not None:
            for segment in sequence.segments:
                path = segment.source_path or sequence.source_path
                self._add(placements, segment, self.asset(path), path)
            self._legacy = False
        else:
            tracks = getattr(project, 'video_tracks', ())
            configured = read_value(project, 'studio_state', 'primary_video_track_id')
            primary = next((t for t in tracks if t.id == configured), None)
            if primary is None:
                primary = next((t for t in tracks if t.id == 'V1'), tracks[0] if tracks else None)
            for clip in getattr(primary, 'clips', ()):
                path = self._paths.get(clip.asset_id)
                if path and self._add(placements, clip, clip.asset_id, path):
                    if clip.source_out_ms - clip.source_in_ms != clip.timeline_out_ms - clip.timeline_in_ms:
                        self._clocks[clip.id] = ClipClock.read(project, clip)
        self.placements = tuple(sorted(placements, key=lambda m: m.start_ms))
        self._starts = tuple(m.start_ms for m in self.placements)
        self._overlap = any(l.end_ms > r.start_ms for l, r in zip(self.placements, self.placements[1:]))

    def asset(self, path):
        normalized = self._normalize(path)
        known = self._assets.get(normalized, ())
        if len(known) == 1:
            return known[0]
        return normalized if not known and normalized == self._normalize(self._main) else ''

    @staticmethod
    def _add(items, clip, key, path):
        if (not key or clip.source_in_ms >= clip.source_out_ms or clip.timeline_in_ms >= clip.timeline_out_ms):
            return False
        span = SourceSpan(key, clip.source_in_ms, clip.source_out_ms, path)
        items.append(EditMapping(clip.id, span, clip.timeline_in_ms, clip.timeline_out_ms - clip.timeline_in_ms))
        return True

    def placement(self, start_ms, end_ms):
        index = bisect_right(self._starts, start_ms) - 1
        if index >= 0 and not self._overlap and start_ms < end_ms <= self.placements[index].end_ms:
            return self.placements[index]
        return None

    def at_edge(self, value, *, end=False):
        pos = (bisect_left if end else bisect_right)(self._starts, value) - 1
        if pos >= 0 and not self._overlap:
            mapping = self.placements[pos]
            if value < mapping.end_ms or end and value == mapping.end_ms:
                return mapping
        return None

    def _at(self, mapping, ms):
        if mapping.instance_id in self._clocks and mapping.start_ms < ms < mapping.end_ms:
            return mapping.source.start_ms + self._clocks[mapping.instance_id].source(ms - mapping.start_ms)
        return mapping.source_at(ms)

    def _on_timeline(self, start, end):
        index = bisect_right(self._starts, start) - 1
        if index < 0 or self._overlap or start >= end:
            return None
        first = last = self.placements[index]
        if start >= first.end_ms:
            return None
        while last.end_ms < end:
            index += 1
            if index >= len(self.placements):
                return None
            nxt = self.placements[index]
            if (last.end_ms != nxt.start_ms or last.source.media_id != nxt.source.media_id
                    or last.source.end_ms != nxt.source.start_ms):
                return None
            last = nxt
        a, b = round(self._at(first, start)), round(self._at(last, end))
        if 0 <= a < b:
            return SourceSpan(first.source.media_id, a, b, first.source.path)
        return None

    def _task_span(self, row):
        """Time on an ASR job's extracted montage is neither media time nor today's timeline."""
        a, b = row.get('source_start_ms'), row.get('source_end_ms')
        if type(a) is not int or type(b) is not int or a >= b:
            return None
        if row.get('task_fingerprint') and row['task_fingerprint'] != self._task.get('fingerprint'):
            return None
        if self._task_index is None:
            from .studio_edit_sequence import TemporalIntervalIndex
            segments = (self._task.get('sequence') or {}).get('segments', ())
            self._task_index = TemporalIntervalIndex(
                (s['timeline_in_ms'], s['timeline_out_ms'], s) for s in segments
                if isinstance(s, dict) and type(s.get('timeline_in_ms')) is int
                and type(s.get('timeline_out_ms')) is int and s['timeline_in_ms'] < s['timeline_out_ms'])
        matches = [s for s in self._task_index.query(a, b)
                   if s['timeline_in_ms'] <= a and b <= s['timeline_out_ms']]
        if len(matches) != 1:
            return None
        item, = matches
        path = item.get('source_path', '')
        key = self.asset(path)
        lo, hi = item.get('source_in_ms'), item.get('source_out_ms')
        if key and type(lo) is int and type(hi) is int and 0 <= lo < hi:
            base = item['timeline_in_ms']
            rate = Fraction(hi - lo, item['timeline_out_ms'] - base)
            x, y = round(lo + (a - base) * rate), round(lo + (b - base) * rate)
            if x < y:
                return SourceSpan(key, x, y, path)
        return None

    def displayed_span(self, cue):
        from .retime_clock import exact

        row = self.receipts.get(cue.id) or {}
        owner = [cue.id, cue.text]
        return self._on_timeline(exact(row, 'start', cue.start_ms, owner), exact(row, 'end', cue.end_ms, owner))

    def _anchor(self, row, a, b):
        asset = row.get('asset_id', '')
        path = self._paths.get(asset, row.get('source_path') or self._main)
        if asset not in self._paths:
            asset = self.asset(path)
        if asset and type(a) is int and type(b) is int and 0 <= a < b:
            return SourceSpan(asset, a, b, path)
        return None

    def span_for(self, cue) -> SourceSpan | None:
        row = self.receipts.get(cue.id) or {}
        if row.get('evidence_clock_spliced'):
            return None
        spans = row.get('source_spans') or ()
        if self._task and (spans or row.get('task_fingerprint')):
            return self._task_span(spans[0] if spans else row) if len(spans) <= 1 else None
        path = row.get('source_path') or self._main
        if self._legacy:
            key = self.asset(path)
            if key and 0 <= cue.start_ms < cue.end_ms:
                return SourceSpan(key, cue.start_ms, cue.end_ms, path)
            return None
        # Display handles are independent from speech. Never audition a different
        # utterance just because the editor dragged a sentence onto another speaker.
        if cue.id in self._pieces:
            anchor, edges = self._pieces[cue.id]
            return self._anchor(anchor, *edges)
        if len(spans) > 1:
            return None
        anchor = spans[0] if spans else row
        if ('source_start_ms' in anchor and 'source_end_ms' in anchor
                and not row.get('needs_review') and not row.get('link_follow')):
            return self._anchor(anchor, anchor['source_start_ms'], anchor['source_end_ms'])
        placed = self.displayed_span(cue)
        if placed is not None and row.get('source_path') and self._normalize(placed.path) != self._normalize(path):
            if row.get('asset_id') != placed.media_id:
                return None
        return placed


def source_span_for(project, cue) -> SourceSpan | None:
    return SourceIndex(project).span_for(cue)


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    start_ms: int
    end_ms: int
    ref: str = ''


@dataclass(frozen=True, slots=True)
class SourceEvidence:
    cue_id: str
    span: SourceSpan
    speaker: str
    words: tuple[Word, ...] = ()
    refs: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.cue_id or any(w.start_ms < 0 or w.end_ms < w.start_ms for w in self.words):
            raise ValueError('invalid speech evidence')
        object.__setattr__(self, 'words', tuple(self.words))
        object.__setattr__(self, 'refs', tuple(self.refs))


@dataclass(frozen=True, slots=True)
class SemanticCue:
    """Editorial layer. Empty translation is an explicit clear, None means no record."""
    evidence: SourceEvidence
    text: str
    translation: str | None = None
    terms: tuple[str, ...] = ()
    speaker: str = ''
    style: str = ''
    key_times_ms: tuple[int, ...] = ()
    confirmed: bool = False

    def __post_init__(self):
        object.__setattr__(self, 'terms', tuple(self.terms))
        object.__setattr__(self, 'key_times_ms', tuple(self.key_times_ms))


@dataclass(frozen=True, slots=True)
class Projection:
    instance_id: str
    cue: SemanticCue
    retained: SourceSpan
    start_ms: int | Fraction
    end_ms: int | Fraction
    words: tuple[Word, ...]
    key_times_ms: tuple
    review: str = ''

    @property
    def identity(self):
        return self.instance_id, self.cue.evidence.cue_id


def project_cue(mapping: EditMapping, cue: SemanticCue) -> Projection | None:
    """Retain the author's whole text for review when the cut genuinely breaks correspondence."""
    source = cue.evidence.span
    kept = source.intersection(mapping.source)
    if kept is None:
        return None
    # Adjacent words and authored keyframes often share an exact edge.
    cache = {}
    def project(point):
        if point not in cache:
            cache[point] = mapping.project_at(point)
        return cache[point]
    start, end = project(kept.start_ms), project(kept.end_ms)
    words = tuple(Word(w.text, project(w.start_ms), project(w.end_ms), w.ref)
                  for w in cue.evidence.words
                  if mapping.source.start_ms <= w.start_ms <= w.end_ms <= mapping.source.end_ms)
    keys = tuple(project(t) for t in cue.key_times_ms if kept.start_ms <= t <= kept.end_ms)
    reason = ''
    if kept != source or len(words) != len(cue.evidence.words):
        reason = 'word_cut' if any(w.start_ms < edge < w.end_ms for w in cue.evidence.words
                                   for edge in (kept.start_ms, kept.end_ms)) else 'sentence_cut'
    return Projection(mapping.instance_id, cue, kept, start, end, words, keys, reason)


@dataclass(frozen=True, slots=True)
class Use:
    """One local override table travels with its clip. New uses share immutable source observations."""
    mapping: EditMapping
    overrides: tuple[SemanticCue, ...] = ()

    def __post_init__(self):
        overrides = tuple(self.overrides)
        if (len({cue.evidence.cue_id for cue in overrides}) != len(overrides)
                or any(cue.evidence.span.media_id != self.mapping.source.media_id for cue in overrides)):
            raise ValueError('ambiguous instance override')
        object.__setattr__(self, 'overrides', overrides)

    def revise(self, cue):
        others = tuple(c for c in self.overrides if c.evidence.cue_id != cue.evidence.cue_id)
        return Use(self.mapping, (*others, cue))


class SemanticTimeline:
    """Immutable per-media interval index. Edits replace uses, never the 100k source rows.

    The owner retains the previous tuple of uses in its existing undo step.
    A preview only projects the requested use. Whole-document exports can iterate all of them.
    """
    def __init__(self, captions: Iterable[SemanticCue]):
        from .studio_edit_sequence import TemporalIntervalIndex

        media, self._by_key = {}, {}
        for cue in captions:
            span = cue.evidence.span
            key = span.media_id, cue.evidence.cue_id
            if key in self._by_key:
                raise ValueError('duplicate source caption')
            self._by_key[key] = cue
            media.setdefault(span.media_id, []).append((span.start_ms, span.end_ms, cue))
        self._index = {asset: TemporalIntervalIndex(rows) for asset, rows in media.items()}

    def project(self, use: Use):
        source = use.mapping.source
        local = {}
        for override in use.overrides:
            evidence = override.evidence
            original = self._by_key.get((source.media_id, evidence.cue_id))
            if original is None or original.evidence != evidence:
                raise ValueError('stale source evidence')
            local[evidence.cue_id] = override
        index = self._index.get(source.media_id)
        if not index:
            return ()
        return tuple(project_cue(use.mapping, local.get(cue.evidence.cue_id, cue))
                     for cue in index.query(source.start_ms, source.end_ms))

    def project_all(self, uses):
        seen = set()
        for use in uses:
            key = use.mapping.instance_id
            if key in seen:
                raise ValueError('duplicate clip use')
            seen.add(key)
            yield from self.project(use)
