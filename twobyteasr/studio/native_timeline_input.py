"""Native viewport and spatial queries. Qt still owns gesture semantics."""

from __future__ import annotations

from time import perf_counter

from PySide6.QtCore import QRectF, Qt

from .native_timeline_projection import _caption_token, _fits, _media_token
from .timeline_scrub import TimelineScrub


class NativeScrub(TimelineScrub):
    """Give the cursor a turn between slow preview seeks.

    The latest sample, the sole in-flight request, the clock, final accurate
    seek and resume/cancel behaviour remain owned by TimelineScrub. Only
    re-arm its coarse timer after an expensive GUI-side preview request.
    """

    def _flush(self):
        previous = self.samples[-1] if self.samples else None
        super()._flush()
        sample = self.samples[-1] if self.samples else None
        if (
            sample is not None
            and sample is not previous
            and sample['event'] == 'coarse'
            and self.timer.isActive()
            and self.page.timeline.native_active
        ):
            elapsed = sample['gui_ms']
            # Qt would otherwise immediately issue another coarse decode
            # when processing the previous one already consumed the interval.
            # Give input, compositing and the decoder acknowledgement a
            # turn each before another request. The accurate seek on release
            # never goes through this timer.
            self.timer.start(min(50, max(16, round(elapsed * 3))))

    def finish(self, seconds):
        super().finish(seconds)
        self.timer.setInterval(16)

    def cancel(self):
        super().cancel()
        self.timer.setInterval(16)


class NativeTimelineInput:
    scrub_controller = NativeScrub

    def _zoom_at(self, x, factor):
        self._coast.stop()
        if not self.native_active:
            return super()._zoom_at(x, factor)
        from .timeline_zoom_slider import overview_span

        self.hold_manual_view()
        self._thumbnails.note_activity()
        span = self._duration_ms()
        ratio = (x - self.TRACK_HEADER_WIDTH) / max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        start, length = self.canvas.zoom(
            int(self.visible_start_ms),
            int(self.visible_duration_ms),
            ratio,
            factor,
            overview_span(span) if span else 18_000_000,
        )
        self.set_visible_window(start, length)

    def wheelEvent(self, event):
        # Real touchpads end a pixel gesture with ScrollEnd. Do not drift
        # after a discrete wheel notch, or double-apply OS momentum.
        before = self.visible_start_ms
        now = perf_counter()
        phase = event.phase()
        if phase != Qt.ScrollPhase.ScrollEnd:
            self._coast.stop()
        super().wheelEvent(event)
        if not self.native_active:
            return
        if phase in (Qt.ScrollPhase.ScrollMomentum, Qt.ScrollPhase.ScrollBegin) or event.modifiers():
            self._velocity = self._remainder = 0.0
        elif phase == Qt.ScrollPhase.ScrollEnd:
            if now - self._last_pan < 0.1 and abs(self._velocity) >= 6:
                self._motion_time = now
                self._coast.start()
        elif not event.pixelDelta().isNull() and self.visible_start_ms != before:
            delta = now - self._last_pan
            self._velocity = (self.visible_start_ms - before) / max(0.008, delta) if delta < 0.1 else 0.0
            self._last_pan = now

    def _inertia(self):
        now = perf_counter()
        if not self.isVisible() or self._pointer_owns_view() or not self.native_active:
            self._coast.stop()
            return
        step, self._velocity = self.canvas.coast(self._velocity, now - self._motion_time)
        self._motion_time = now
        step += self._remainder
        self._remainder = step - round(step)
        before = self.visible_start_ms
        if round(step):
            self.set_visible_window(before + round(step), self.visible_duration_ms)
        if not self._velocity or (round(step) and self.visible_start_ms == before):
            self._coast.stop()

    def mousePressEvent(self, event):
        self._just_presented = None
        self._coast.stop()
        self._native_marquee = self._count_only = False
        return super().mousePressEvent(event)

    def _can_query(self):
        p = self.projection
        return (
            self.native_active
            and self.project is not None
            and self._native_view == self._view_key()
            and p.current(self)
            and not p.media_dirty
            and p.media_token == _media_token(self)
            and _fits(p.media_bounds, self)
            and self._same_rows()
        )

    def _same_rows(self):
        # A visibility or height change can arrive between press and release
        # without a resize. Never commit the previous row's IDs on that frame.
        from .native_timeline_paint import _rows

        if self._native_rows is None or not self._supports_frame():
            return False
        prior, _ = self._native_rows
        with self._timeline_paint_pass():
            return [r[:6] for r in _rows(self, self._timeline_palette())] == [r[:6] for r in prior]

    def _cue_at(self, point):
        if (
            not self.native_active
            or self._native_view != self._view_key()
            or not self.projection.current(self)
            or not self._track_viewport().contains(point)
            or point.x() < self.TRACK_HEADER_WIDTH
        ):
            return super()._cue_at(point)
        speaker = self._speaker_at(point)
        track = self._track_layout()[0].get(speaker)
        if track is None:
            return super()._cue_at(point)  # translation can require an explicit disambiguation
        step = self.visible_duration_ms / max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        pos = self.visible_start_ms + (point.x() - self.TRACK_HEADER_WIDTH) * step
        radius = 10 * step if track.top() + 7 <= point.y() <= track.bottom() - 7 else -1.0
        hit = self.canvas.pick(
            's:' + speaker,
            pos,
            radius,
            self.selected_id,
            int(self.visible_start_ms),
            int(self.visible_start_ms + self.visible_duration_ms),
        )
        if hit is not None:
            cue = self._timeline_cue_by_id.get(hit[0])
            if cue is not None and self._subtitle_cue_visible(cue):
                return cue, hit[1]
        return None, ''

    def _snap_cues(self, value, threshold, moving_id, held):
        # The two nearest times in each lane suffice unless a constraint
        # rejects a candidate. In that case consult the full published view.
        # Preserve sticky release, same-lane priority and minimum durations.
        fallback = super()._snap_cues
        p = self.projection
        if (
            not self.native_active
            or self._native_view != self._view_key()
            or p.dirty
            or p.caption_token != _caption_token(self)
            or not _fits(p.caption_bounds, self)
            or len(self._drag_originals) > 64
        ):
            return fallback(value, threshold, moving_id, held)
        left = self.visible_start_ms
        right = left + self.visible_duration_ms
        if not left <= value <= right:
            return fallback(value, threshold, moving_id, held)
        skip = list(self._drag_originals.keys() | {moving_id})
        ids = set()
        for speaker in self._speaker_ids:
            ids.update(self.canvas.nearest('s:' + speaker, int(value), int(threshold * 1.75), skip))
        if held and held.get('cue_id'):
            ids.add(held['cue_id'])
        candidates = []
        for key in ids:
            row = self._timeline_cue_by_id.get(key)
            if row is None or key in skip:
                return fallback(value, threshold, moving_id, held)
            for edge in (row.start_ms, row.end_ms):
                if abs(edge - value) <= threshold * 1.75 and (
                    not left <= edge <= right or not self._valid_snap(edge, moving_id)
                ):
                    return fallback(value, threshold, moving_id, held)
            candidates.append(row)
        return sorted(candidates, key=lambda c: (c.start_ms, c.end_ms, c.id))

    def _video_clip_at(self, track_id, timeline_ms):
        p = self.projection
        if (
            self.native_active
            and not self._clip_drag
            and not p.media_dirty
            and p.media_token == _media_token(self)
            and p.media_bounds[0] <= timeline_ms < p.media_bounds[1]
        ):
            key = 'v:' + track_id
            ids = self.canvas.window(key, int(timeline_ms), int(timeline_ms) + 1)
            if len(ids) == 1:
                return p.media[key][ids[0]][3]
        return super()._video_clip_at(track_id, timeline_ms)

    def _selection_items(self, selection=None, *, joins=None):
        if selection is None and self._marquee_origin is not None and self._can_query():
            self._native_marquee = True
            return []
        return super()._selection_items(selection, joins=joins)

    def _restore_marquee(self):
        if self._native_marquee:
            self._native_marquee = False
            self._marquee_candidates = super()._selection_items() if self.project else []

    def cancel_selection_gesture(self, *args, **kwargs):
        self._native_marquee = self._count_only = False
        return super().cancel_selection_gesture(*args, **kwargs)

    def mouseMoveEvent(self, event):
        self._just_presented = None
        if self._native_marquee and self._marquee_origin is not None and event.buttons() & Qt.LeftButton:
            if not self._can_query():
                self._restore_marquee()
            elif not self._marquee_modifiers:
                box = QRectF(self._marquee_origin, event.position().toPoint()).normalized()
                counts = self.canvas.marquee_counts(
                    (box.x() - self.TRACK_HEADER_WIDTH, box.y(), box.width(), box.height())
                )
                if counts and all(lane.startswith('s:') for lane, _ in counts):
                    count = sum(n for lane, n in counts if lane[2:] not in self.locked_speakers)
                    if count > 256:
                        # Preview only. Materialize a potentially huge selection
                        # exactly once on release through the regular command.
                        self._marquee_rect = box
                        self._count_only = True
                        self.selection_count_changed.emit(count)
                        self.update()
                        event.accept()
                        return
        if self._count_only:
            self._count_only = False
            # Force one ordinary preview even if the small selection is
            # identical to the last one shown before the count-only pass.
            self._marquee_rect = None
        result = super().mouseMoveEvent(event)
        if self._native_marquee:
            self.update()
        return result

    def _selection_at_rect(self, rect):
        if self._native_marquee and not self._can_query():
            self._restore_marquee()
        if not self._native_marquee:
            return super()._selection_at_rect(rect)
        from ..timeline.studio_clip_edit import video_track_locked
        from ..timeline.studio_selection import ClipSelection, expand_linked_selection

        hit = ClipSelection()
        blocked = {'s:' + k for k in self.locked_speakers}
        blocked.update(
            'v:' + t.id for t in self.project.video_tracks if t.locked or video_track_locked(self.project, t)
        )
        blocked.update('a:' + t.id for t in self.project.audio_tracks if t.locked)
        groups = {'s': hit.cue_ids, 'v': hit.video_ids, 'a': hit.audio_ids}
        area = (rect.x() - self.TRACK_HEADER_WIDTH, rect.y(), rect.width(), rect.height())
        for lane, key in self.canvas.marquee(area):
            if lane not in blocked:
                groups[lane[0]].add(key)
        if self._marquee_base is not None:
            for name in ('cue_ids', 'video_ids', 'audio_ids'):
                values, base = getattr(hit, name), getattr(self._marquee_base, name)
                if self._marquee_modifiers & Qt.KeyboardModifier.ControlModifier:
                    values.symmetric_difference_update(base)
                elif self._marquee_modifiers & Qt.KeyboardModifier.ShiftModifier:
                    values.update(base)
        return expand_linked_selection(self.project, hit)

    def mouseReleaseEvent(self, event):
        try:
            return super().mouseReleaseEvent(event)
        finally:
            if self._marquee_origin is None:
                self._native_marquee = self._count_only = False
