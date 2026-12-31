"""Timeline static picture panning: scroll the cached picture, redraw the edges.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).

2026-12-07 (zero-lag plan, Phase 3-2): a horizontal pan at the same zoom
(wheel, scrollbar, overview drag) used to redraw the whole static picture,
27-45 ms per step on a 10,000-cue bilingual project. The time-mapped content
area of the cached picture is now scrolled by whole device pixels and only
these parts are drawn again, at the scrolled position:

* the strip that came into view,
* a margin column at both content edges (labels pinned to an edge, the
  divider lines),
* every cue crossing the old or the new left or right edge, across all rows
  (cue text is centred in the visible part of its block),
* the ruler (tick labels are laid out greedily from the left edge),
* the video lanes (a clip's name sticks to the left edge).

The scrolled picture keeps the old view's phase: its start time is moved by
exactly the scrolled pixels (whole logical and device pixels, so at most 2 px
from the live view at 125 % / 175 %), and the redrawn parts line up with it. After the pan stops
for ``PAN_SETTLE_MS`` the picture is drawn once in full at the exact view.
"""

from __future__ import annotations

from time import perf_counter

from PySide6.QtCore import QRect, QTimer
from PySide6.QtWidgets import QWidget

# Above this share of the content width a pan costs about a full redraw.
PAN_MAX_SHARE = 0.55
# Columns at both content edges redrawn after a scroll (logical px).
PAN_EDGE_MARGIN = 128
# Exact full redraw once the view has rested this long after a pan.
PAN_SETTLE_MS = 180
# Columns closer than this are merged into one.
PAN_MERGE_GAP = 24
# Limit the extra memory used by a wheel burst on wide high-DPI windows.
WHEEL_EXTRA_BYTES = 8 * 1024 * 1024


def _without_view(signature):
    """The layout signature apart from the visible start and the end clamp."""
    return signature[:3] + signature[4:6] + signature[7:]


class TimelineStaticPanMixin:
    _static_pan_settle = None
    _static_media_duration = None
    _panned_picture = None
    _wheel_pan_pending = False
    _wheel_picture = None

    def _note_wheel_pan(self, before):
        """A continuous wheel gesture can reuse the playback raster in both directions."""
        now = perf_counter()
        previous = getattr(self, '_previous_wheel_pan', None)
        self._previous_wheel_pan = (now, self.visible_start_ms, self.visible_duration_ms)
        if (previous is None or previous[1:] != (before, self.visible_duration_ms)
                or now - previous[0] > PAN_SETTLE_MS / 1000 or before == self.visible_start_ms
                or getattr(self._thumbnails, 'paused', False)):
            return
        self._wheel_pan_pending = True

    def _wheel_overscan(self, cached, dpr):
        """Consume one wheel request. Never extend the cache for edits, jumps or live drafts."""
        if not self._wheel_pan_pending:
            return 0
        self._wheel_pan_pending = False
        if (cached is None or self._static_timeline_dirty or self._static_layout_sig is None
                or self._static_damage is not None or self._ripple_shift is not None
                or getattr(self, '_partition_repaint', False) or getattr(self, '_refinement_repaint', None)
                or self._zoom_preview_wanted or self._static_dense_overview or self._puppets_open
                or getattr(self._thumbnails, 'paused', False) or self._pointer_owns_view()
                or cached[3][1] != self.visible_duration_ms):
            return 0
        if self._wheel_picture is cached[3]:
            self._schedule_static_settle(PAN_SETTLE_MS)
        elif max(self._static_full_seconds, getattr(self, '_static_patch_seconds', 0)) < .005:
            return 0
        content = self._content_right() - self.TRACK_HEADER_WIDTH
        extra = round(content * self.FOLLOW_OVERSCAN)
        if content <= 1 or extra * self.height() * dpr**2 * 4 > WHEEL_EXTRA_BYTES:
            return 0
        return extra

    def _at_panned_picture(self, view):
        """The last pan rounded to device pixels, with no newer view change."""
        anchor = self._panned_picture
        return (anchor is not None and anchor[0] is view and anchor[1] == self.visible_start_ms
                and view[1] == self.visible_duration_ms and view[2] == self._content_right()
                and not self._following() and not self._clock_selection_is_dynamic())

    def _update_view_moved(self, zoomed: bool) -> None:
        """Repaint after the visible window moved; a pan keeps the picture."""
        now = perf_counter()
        self._view_motion = now - getattr(self, '_last_view_input', float('-inf')) < .20
        self._last_view_input = now
        if (not zoomed and getattr(self, '_static_timeline_cache', None) is not None
                and not getattr(self, '_static_timeline_dirty', True)):
            QWidget.update(self)
            return
        if zoomed:
            if not self._keep_picture_for_zoom():
                self._request_exact_zoom()
        else:
            self.update()

    def _pan_static_picture(self, cached, palette, dpr) -> bool:
        """Scroll ``cached`` to the current view and redraw its edges; False = full redraw."""
        view = cached[3] if len(cached) > 3 else None
        if view is None or view[3] or view[4] or self._following() or self._clock_selection_is_dynamic():
            return False
        start, duration, right = view[0], view[1], view[2]
        if duration != self.visible_duration_ms or right != self._content_right():
            return False
        if (getattr(self, '_wave_reveals', None) or getattr(self, '_static_dense_overview', False)
                or self._static_layout_sig is None or self._static_media_duration != self._duration_ms()):
            return False
        header = self.TRACK_HEADER_WIDTH
        content = right - header
        if content <= 1:
            return False
        # The painter rounds some positions in logical pixels, so the scroll
        # has to be whole logical and whole device pixels: steps of 4 px at
        # 125 % and 175 %, 2 px at 150 %.
        step = next((n for n in range(1, 9) if abs(n * dpr - round(n * dpr)) < 1e-6), None)
        if step is None:
            return False
        per_ms = content / max(1, duration)
        current = self.visible_start_ms
        shift = round((current - start) * per_ms / step) * step
        shift_dev = round(shift * dpr)
        if abs(shift) > content * PAN_MAX_SHARE:
            return False
        # The picture keeps its phase: its start moves by the scrolled pixels.
        effective = start + shift / per_ms
        # Dense overview (merged spans) is not patched; count at the live view,
        # which hit testing reads next anyway.
        if self._dense_picture_window(content):
            return False
        damage, self._static_damage = self._static_damage, None
        self.visible_start_ms = effective
        try:
            signature = self._static_layout_signature()
            if signature is None or _without_view(signature) != _without_view(self._static_layout_sig):
                return False
            rects = self._pan_patch_rects(start, shift, damage) if shift_dev or damage is not None else []
            if rects is None:
                return False
            image = cached[1]
            if shift_dev:
                left, end = round(header * dpr), round(right * dpr)
                image.scroll(-shift_dev, 0, QRect(left, 0, end - left, image.height()))
            if rects and not self._paint_static_rects(image, palette, dpr, rects, False, scrolled=True):
                return False
        finally:
            self.visible_start_ms = current
        picture_view = (effective, duration, right, 0, False)
        self._static_timeline_cache = (cached[0], image, cached[2], picture_view)
        self._panned_picture = picture_view, current
        self._static_layout_sig = signature
        self._schedule_static_settle(PAN_SETTLE_MS)
        return True

    def _pan_patch_rects(self, old_start, shift, damage):
        """Logical rectangles to redraw after scrolling by ``shift`` px, or None."""
        header, right = self.TRACK_HEADER_WIDTH, self._content_right()
        height = self.height()
        columns = []
        if shift:
            columns.append((header - 4, header + PAN_EDGE_MARGIN + max(0.0, -shift)))
            columns.append((right - PAN_EDGE_MARGIN - max(0.0, shift), right))
            # At an exact half pixel, accumulating a fractional start time
            # can change which side a major grid line rounds to. Repaint that
            # line across the tracks, including the shared caption/video edge.
            from .timeline_geometry import adaptive_timeline_ticks
            duration = self.visible_duration_ms
            major, _minor = adaptive_timeline_ticks(duration, right - header)
            tick = int(self.visible_start_ms // major) * major
            while tick <= self.visible_start_ms + duration:
                old_x = round(header + (tick - old_start) * (right - header) / duration) - shift
                new_x = round(self._time_to_x(tick))
                if old_x != new_x:
                    columns.append((min(old_x, new_x) - 2, max(old_x, new_x) + 2))
                tick += major
            edges = (old_start, old_start + self.visible_duration_ms,
                     self.visible_start_ms, self.visible_start_ms + self.visible_duration_ms)
            for edge in edges:
                for cue in self._cues_intersecting(int(edge), int(edge) + 1):
                    columns.append((self._time_to_x(cue.start_ms) - 8, self._time_to_x(cue.end_ms) + 8))
        # Blocks clipped at the left edge spill antialiasing into the last
        # header columns; the patch starts a few pixels inside the headers.
        columns = sorted((max(header - 4, a), min(right, b)) for a, b in columns)
        merged = []
        for a, b in columns:
            if b <= a:
                continue
            if merged and a <= merged[-1][1] + PAN_MERGE_GAP:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        if sum(b - a for a, b in merged) > (right - header) * 0.6:
            return None
        rects = [QRect(int(a), 0, int(b - a) + 2, height) for a, b in merged]
        if shift:
            rects.append(QRect(header, 0, right - header, self.RULER_HEIGHT + 2))
            rects.extend(self._video_lane_boxes())
        if damage is not None:
            rects.extend(damage)
        return rects

    def _schedule_static_settle(self, delay_ms: int) -> None:
        """Draw the exact view once it has rested (after a pan or a zoom preview)."""
        timer = self._static_pan_settle
        if timer is None:
            timer = self._static_pan_settle = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._settle_static_pan)
        timer.start(delay_ms)

    def _settle_static_pan(self) -> None:
        self._moving_patch_surface = None
        cached = getattr(self, '_static_timeline_cache', None)
        if cached is None or getattr(self, '_static_timeline_dirty', True):
            return
        view = cached[3] if len(cached) > 3 else None
        if (self._zoom_preview_wanted or self._ripple_settling
                or view is not None and (view is self._wheel_picture or not view[3] and not view[4])):
            # Draw the exact view once (sub-pixel phase, edge-dependent parts).
            self.update()
