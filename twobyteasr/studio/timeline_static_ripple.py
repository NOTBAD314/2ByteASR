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
"""

from __future__ import annotations

import math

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


class TimelineStaticRippleMixin:
    _ripple_shift = None        # (start, end, opened) waiting for the next paint
    _ripple_settling = False
    _static_media_edges = None  # clip edges per media row as drawn

    def _media_row_edges(self):
        project = self.project
        if project is None:
            return {}
        return {track.id: frozenset(edge for clip in track.clips
                                    for edge in (clip.timeline_in_ms, clip.timeline_out_ms))
                for track in (*project.video_tracks, *project.audio_tracks)}

    def _queue_ripple_shift(self, before, after) -> bool:
        """Keep the picture for a ripple; False = redraw it."""
        step = ripple_step(before, after)
        if (step is None or self._ripple_shift is not None or self._static_damage is not None
                or self._static_media_edges is None or getattr(self, '_static_dense_overview', False)):
            return False
        self._ripple_shift = step
        QWidget.update(self)
        return True

    def _slide_ripple(self, cached, shift, palette, dpr) -> bool:
        """Move the picture behind the cut and redraw the cut; False = full redraw."""
        step, self._ripple_shift = self._ripple_shift, None
        view = cached[3]
        with self._in_picture(view):
            return self._slide_picture(cached[1], view, shift, palette, dpr, *step)

    def _slide_picture(self, image, view, shift, palette, dpr, start, end, opened) -> bool:
        if self._static_layout_signature() != self._static_layout_sig:
            return False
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
