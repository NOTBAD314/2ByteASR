"""Timeline static picture after a ripple: slide the rest along, then redraw.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).

2026-12-07 (zero-lag plan, Phase 3-2): deleting a time range moves everything
behind it, so each ripple, undo and redo redrew the whole static picture. The
part of the picture behind the cut is now moved by whole device pixels (at
most half a pixel off) and only the place of the cut is drawn anew. Once
editing rests for ``RIPPLE_SETTLE_MS`` the timeline is drawn exactly again:
until then grid lines behind the cut may sit beside their place.

A media row only moves along when its clips moved exactly like the captions;
an independent audio track stays, and any other change draws that row anew.
Locked caption lanes, a dense overview or any layout change redraw everything.

Native receipts take a stricter path: only grid-aligned caption pixels move,
media rows repaint at their new clocks, and the first frame must be exact.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from itertools import zip_longest

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QWidget

# Exact full redraw once editing has rested this long after a ripple.
RIPPLE_SETTLE_MS = 160
# Above this share of the shown content a full redraw costs about the same.
RIPPLE_MAX_SHARE = 0.5
# Drawn anew behind the cut: the new clip's pinned name starts there.
RIPPLE_LABEL_PX = 160


def ripple_step(before, after):
    """(start, end, opened) of the single ripple between two caption trees, or None."""
    owners = [getattr(tree, '_transport_owner', None) for tree in (before, after)]
    old, new = (owner() if owner is not None else None for owner in owners)
    shift = getattr(new, 'native_translate', None)
    if shift and before is not None and getattr(new, 'native_previous_tree_id', None) == id(before):
        # Native roots keep the directional receipt, never a chain of parents.
        # Only intact captions wholly contained in the cut may come/go here.
        pivot, offset = shift
        if not offset or min(pivot, pivot + offset) < 0 or new.native_modified:
            return None
        opened = offset > 0
        start, end = sorted((pivot, pivot + offset))
        longer, shorter = (after, before) if opened else (before, after)
        removed = new.native_inserted if opened else new.native_removed
        if (len(removed) > 64 or len(longer) != len(shorter) + len(removed)
                or (new.native_removed if opened else new.native_inserted)
                or longer.starts_before(end) - longer.starts_before(start) != len(removed)
                or shorter.starts_before(start) != longer.starts_before(start)):
            return None
        previous_end = {}
        for row in longer.query_range(start, end):
            if row.id not in removed or row.start_ms < start or row.end_ms > end:
                return None
            if row.start_ms < previous_end.get(row.speaker_id, -1):
                return None
            previous_end[row.speaker_id] = row.end_ms
        return start, end, opened
    if old is None or new is None:
        return None
    if getattr(new, 'parent', None) is old:
        step, opened = new, False
    elif getattr(old, 'parent', None) is new:
        step, opened = old, True
    else:
        return None
    start, end = getattr(step, 'start', None), getattr(step, 'end', None)
    if start is None or end is None or end <= start or set(getattr(step, 'locked', ())) & set(before.lanes):
        return None
    return int(start), int(end), opened


def _row_followed(old, new, start, end, opened):
    """Did a row's clip edges move exactly as the ripple moves time?"""
    longer, shorter = (new, old) if opened else (old, new)
    closed = {edge if edge <= start else max(start, edge - (end - start)) for edge in longer}
    return closed - {start} == shorter - {start}    # a clip may be split at the cut


def _same_visible_shift(before, after, step, origin, stop):
    """Prove the complete visible suffix, not just its outermost edges."""
    start, end, opened = step
    longer, shorter = (after, before) if opened else (before, after)
    width = end - start
    left = max(origin, start)
    full = longer.query_range(left + width, stop + width)
    closed = shorter.query_range(left, stop)
    previous_end = {}
    for i, (a, b) in enumerate(zip_longest(full, closed)):
        if (i >= 400 or a is None or b is None or a.id != b.id or a.speaker_id != b.speaker_id
                or a.start_ms - width != b.start_ms or a.end_ms - width != b.end_ms
                or a.text != b.text or b.start_ms < previous_end.get(b.speaker_id, -1)):
            return False
        previous_end[b.speaker_id] = b.end_ms
    return True


class TimelineStaticRippleMixin:
    _ripple_shift = None        # (start, end, opened[, exact_native]) waiting for the next paint
    _ripple_settling = False
    _static_media_edges = None  # clip edges per media row as drawn

    def _media_row_edges(self):
        project = self.project
        if project is None:
            return {}
        # A linked plan already holds immutable, aligned coordinates. Keep
        # those two tuples, without copying either lane for every repaint.
        plan = self._current_linked_plan()
        if plan is not None:
            index = plan.tracks[0][1]
            if isinstance(index.starts, tuple) and isinstance(index.prefix_ends, tuple):
                edges = index.starts, index.prefix_ends
                return {project.video_tracks[0].id: edges, project.audio_tracks[0].id: edges}
        return {track.id: frozenset(edge for clip in track.clips
                                    for edge in (clip.timeline_in_ms, clip.timeline_out_ms))
                for track in (*project.video_tracks, *project.audio_tracks)}

    def _queue_ripple_shift(self, before, after) -> bool:
        """Keep the picture for a ripple; False = redraw it."""
        step = ripple_step(before, after)
        if (step is None or self._ripple_shift is not None or self._static_damage is not None
                or self._static_media_edges is None or getattr(self, '_static_dense_overview', False)):
            return False
        owner = getattr(after, '_transport_owner', None)
        if owner and getattr(owner(), 'native_previous_tree_id', None) == id(before):
            delta = self.project._studio_state_runtime.last_delta
            if (delta is None or delta.action_id != 'native_ripple' or delta.previous_tree_id != id(before)
                    or delta.caption_revision is not owner()
                    or not delta.affected_ranges or delta.affected_ranges[0] != step[:2]
                    or self.locked_speakers or self._group_members or self.bilingual
                    or self._puppets_open or self._candidate_lane_visible() or self.sound_events_visible
                    or self.selected_id or self.selection_scope.count() or self.vertical_scrollbar.value()
                    or self._static_timeline_cache[2].get('video_dense_lod')
                    or self._ripple_settling or self._partition_repaint or self._refinement_repaint
                    or len(self.project.audio_tracks) != 1 or len(self.project.video_tracks) != 1
                    or self.project.video_tracks[0].locked or self.project.audio_tracks[0].locked
                    or not isinstance(self._static_media_edges.get('V1'), tuple)
                    or not _same_visible_shift(before, after, step, self.visible_start_ms,
                                               self.visible_start_ms + self.visible_duration_ms)):
                return False
            step = (*step, True)
        self._ripple_shift = step
        QWidget.update(self)
        return True

    def _slide_ripple(self, cached, shift, palette, dpr) -> bool:
        """Move the picture behind the cut and redraw the cut; False = full redraw."""
        step, self._ripple_shift = self._ripple_shift, None
        view = cached[3]
        with self._in_picture(view):
            return self._slide_picture(cached[1], view, shift, palette, dpr, *step)

    def _slide_picture(self, image, view, shift, palette, dpr, start, end, opened, native=False) -> bool:
        if self._static_layout_signature() != self._static_layout_sig:
            return False
        if native:
            return self._slide_native(image, view, palette, dpr, start, end, opened)
        header, right = self.TRACK_HEADER_WIDTH, self._content_right()
        shown = view[2] - header
        if len(self.visible_cues()) > max(1_200, (right - header) * 2):
            return False
        cut, behind = self._time_to_x(start), self._time_to_x(end)
        move = round((behind - cut) * dpr)
        if move > shown * dpr * RIPPLE_MAX_SHARE:
            return False
        edges = self._media_row_edges()
        drawn = self._static_media_edges
        boxes, resting = [], []
        rows = {**self._lanes_with_rows(), **self._audio_track_rects()}
        window_end = self.visible_start_ms + self.visible_duration_ms
        for key, rect in rows.items():
            row = rect.toAlignedRect()
            if row.bottom() <= self.RULER_HEIGHT or row.top() >= self.height():
                continue
            old, new = drawn.get(key), edges.get(key)
            if old is None or new is None:
                return False
            if isinstance(old, tuple):
                old = frozenset(old[0]).union(old[1])
            if isinstance(new, tuple):
                new = frozenset(new[0]).union(new[1])
            if _row_followed(old, new, start, end, opened):
                continue
            resting.append((row.top(), row.bottom() + 1))
            if old != new:
                boxes.append(QRect(header, row.top(), right - header, row.height()))
        if self._puppets_open:
            boxes += self.puppet_rows.boxes()
        if cut < right and start < window_end:
            left = max(header, cut)
            column = [left - 8, left + RIPPLE_LABEL_PX]
            if opened:
                column[1] = max(column[1], left + move / dpr + 8)
            for cue in self._cues_intersecting(start - 1, (end if opened else start) + 1):
                column[0] = min(column[0], self._time_to_x(cue.start_ms) - 8)
                column[1] = max(column[1], self._time_to_x(cue.end_ms) + 8)
            # What comes in from behind the picture. While following, that is
            # in the overscan, which the exact redraw fills long before it shows.
            columns = [column]
            reached = shift / dpr + view[2] + 2
            if not opened and reached > right - move / dpr:
                incoming = [right - move / dpr - 2, right]
                for cue in self._cues_intersecting(int(self._x_to_time(incoming[0])), int(window_end) + 1):
                    incoming[0] = min(incoming[0], self._time_to_x(cue.start_ms) - 8)
                columns.append(incoming)
            columns = [(max(header - 4, a), min(right, b)) for a, b in columns if min(right, b) > max(header - 4, a)]
            if sum(b - a for a, b in columns) > shown * RIPPLE_MAX_SHARE:
                return False
            boxes += [QRect(math.floor(a), self.RULER_HEIGHT, math.ceil(b) - math.floor(a), self.height() - self.RULER_HEIGHT)
                      for a, b in columns]
            if move:
                first = round(max(header, cut) * dpr)
                last = round(right * dpr)
                top = self.RULER_HEIGHT
                for a, b in (*sorted(resting), (self.height(), self.height())):
                    if a > top:
                        y = round(top * dpr)
                        image.scroll(move if opened else -move, 0, QRect(first, y, last - first, round(a * dpr) - y))
                    top = max(top, b)
        if boxes and not self._paint_static_rects(image, palette, dpr, boxes, view[4]):
            return False
        self._wave_reveals = []  # fades of the old places
        self._static_media_edges = edges
        self._ripple_settling = True
        self._schedule_static_settle(RIPPLE_SETTLE_MS)
        return True

    def _slide_native(self, image, view, palette, dpr, start, end, opened):
        """Move only the caption viewport on an exact grid. Redraw pinned
        media in place: its names, filmstrip and waveforms use viewport anchors.
        """
        from .timeline_geometry import adaptive_timeline_ticks
        from ..playback.playback_plan import playback_plan

        origin, duration, right, extra, following = view
        header = self.TRACK_HEADER_WIDTH
        width = right - header
        delta = end - start
        stop = origin + duration
        if (extra or following or origin != self.visible_start_ms or self._following()
                or self._at_panned_picture(view) or duration <= 0 or width <= 0
                or self._duration_ms() < stop or self._static_media_duration < stop
                or start >= stop or self._static_damage is not None or self._refinement_repaint
                or self._partition_repaint or self._zoom_preview_wanted):
            return False
        major, _ = adaptive_timeline_ticks(duration, width)
        move, fraction = divmod(delta * width, duration)
        # The grid is fixed in timeline time. Both logical and physical
        # coordinates must agree with a new paint, with no settling correction.
        if (delta % major or fraction or move % 2 or move * dpr != round(move * dpr)
                or move > width * RIPPLE_MAX_SHARE):
            return False
        playback_plan(self.project)
        if self._current_linked_plan() is None:
            return False
        edges = self._media_row_edges()
        current = edges.get('V1')
        if not isinstance(current, tuple):
            return False
        old = self._static_media_edges['V1']
        longer, shorter = (current, old) if opened else (old, current)

        def suffix(pair, offset):
            starts, ends = pair
            lo = bisect_right(starts, max(origin, start) + offset)
            hi = bisect_right(starts, stop + offset)
            return [(starts[i] - offset, ends[i] - offset) for i in range(lo, hi)]

        if suffix(longer, delta) != suffix(shorter, 0):
            return False
        # A label is centred inside its clipped block. Redraw whole blocks
        # touching the join or either edge, including any acoustic overhang.
        left = max(header, self._time_to_x(start))
        spans = [[left - 48, left + 48 + (move if opened else 0)],
                 [right - 48 - (0 if opened else move), right]]
        previous_end = {}
        for row in self._caption_tree.query_range(origin, stop):
            if row.start_ms < previous_end.get(row.speaker_id, -1):
                return False
            previous_end[row.speaker_id] = row.end_ms
            # Integer layout decisions (elision, wrapping, narrow cards)
            # must also survive the translation without a rounding change.
            if ((row.start_ms - origin) * width % duration
                    or (row.end_ms - origin) * width % duration):
                return False
            x, y = self._time_to_x(row.start_ms), self._time_to_x(row.end_ms)
            for span in spans:
                if x < span[1] and y > span[0]:
                    span[0] = min(span[0], x - 8)
                    span[1] = max(span[1], y + 8)
        if spans[1][0] <= spans[0][1]:
            return False
        # No label or outline enters the first two pixels below the ruler.
        # Leave that divider and the stationary header cards undisturbed.
        top = self.RULER_HEIGHT + 2
        bottom = self._pinned_media_band().top()
        if bottom <= top:
            return False
        boxes = [QRect(max(header - 3, math.floor(a)), top,
                       min(right, math.ceil(b)) - max(header - 3, math.floor(a)), bottom - top)
                 for a, b in spans]
        boxes.append(self._pinned_media_band().adjusted(header - 1, 0, 0, 0))
        x, y = round(left * dpr), round(top * dpr)
        image.scroll(round(move * dpr) * (1 if opened else -1), 0,
                     QRect(x, y, round(right * dpr) - x, math.ceil(bottom * dpr) - y))
        self._display_wave_windows = {}
        self._display_wave_rects = {}
        self._wave_reveals = []
        if (not self._paint_static_rects(image, palette, dpr, boxes, False, scrolled=True)
                or self._paint_item_counts.get('video_dense_lod')):
            return False
        self._static_media_edges = edges
        self._static_media_duration = self._duration_ms()
        return True
