"""Timeline static picture zooming: stretch the last exact picture, then redraw.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).

2026-12-07 (zero-lag plan, Phase 3-2): every wheel or pinch zoom step redrew
the whole static picture. While the zoom moves, the time-mapped area of the
last exact picture is now stretched sideways to the new scale. Drawn exactly
on top of it are the ruler, the time that came into view and
the cues cut by the old view's edges. Once the view has rested for ``ZOOM_SETTLE_MS`` the
timeline is drawn in full again, so stretched text is only seen in motion.

A preview never becomes the cached picture: each step stretches the last exact
one, and blur does not add up. Timelines that redraw within ``ZOOM_PREVIEW_MIN_S``
keep drawing every step exactly.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

# A full redraw faster than this fits a 120 Hz frame: no preview needed.
ZOOM_PREVIEW_MIN_S = 0.008
# Exact full redraw once the zoom has rested this long.
ZOOM_SETTLE_MS = 100
# Beyond this stretch the picture is redrawn even while the zoom moves.
ZOOM_MAX_STRETCH = 2.5  # four consecutive 0.8 wheel steps
# Above this share of newly drawn content a full redraw costs about the same.
ZOOM_MAX_EXPOSED = 0.6


def _without_window(signature):
    """The layout signature apart from the visible window and its end clamp."""
    return signature[:3] + signature[5:6] + signature[7:]


class TimelineStaticZoomMixin:
    _zoom_step = False          # set by _zoom_at around one window change
    _zoom_preview = None        # ((source key, start, duration), stretched picture)
    _zoom_preview_wanted = False
    _static_full_seconds = 0.0
    _exact_zoom_view = None
    _using_fixed_headers = False
    _retained_headers = None

    def _edit_header_key(self, key):
        """A clip edit can move every card while leaving the fixed column intact.

        Keep an independent copy: selection/hover patches can modify the main
        picture between two full paints. Rich overlays that can cross the
        divider (transitions, track drags, puppets) still get a fresh column.
        """
        from ..i18n import current_language
        from ..timeline.studio_edit_sequence import sequence_of
        from ..timeline.studio_media_pool import primary_video_track_id
        from ..timeline.studio_transitions import KEY
        from .timeline_track_gain import shown_gain

        project = self.project
        if (project is None or self._puppets_open or self._clip_drag or self._group_members
                or self.sound_events_visible or self._candidate_lane_visible()
                or project.studio_state.get(KEY) or self._track_resize_drag
                or any(getattr(track, 'stream_ordinal', -1) >= 0 for track in project.audio_tracks)):
            return None
        layout = self._static_layout_signature(media_selection=True)
        if layout is None:
            return None
        sequence = sequence_of(project)
        imports = project.generation_metadata.get('subtitle_imports', {}).get('tracks', {})
        return (key, _without_window(layout), current_language(), self._hover_header_action,
                primary_video_track_id(project), sequence.video_track_locked if sequence else None,
                tuple((g.video_track_id, g.audio_track_id, g.linked) for g in project.av_track_groups),
                tuple((shown_gain(self, t.id), self._audio_lane_caption(t), bool(t.clips))
                      for t in project.audio_tracks),
                tuple(bool(imports.get(s)) for s in self._speaker_ids))

    def _request_exact_zoom(self):
        """A toolbar or command zoom draws time exactly. Keep its fixed column."""
        view = self._picture_view()
        if (self._static_damage is not None or self._ripple_shift is not None
                or getattr(self, '_partition_repaint', None) or getattr(self, '_refinement_repaint', None)):
            view = None
        self.update()
        # Any subsequent update (including a header hover) cancels this token.
        self._exact_zoom_view = view

    def _fixed_headers_for_zoom(self, cached, key, dpr):
        view, self._exact_zoom_view = self._exact_zoom_view, None
        if (view is None or cached is None or cached[3] is not view or cached[0] != key
                or self._static_layout_sig is None or self._puppets_open):
            return None
        signature = self._static_layout_signature()
        if signature is None or _without_window(signature) != _without_window(self._static_layout_sig):
            return None
        # Retain only the fixed controls. The four pixels next to the divider
        # can contain antialiasing from a clipped cue at the old scale.
        image = cached[1]
        header = image.copy(0, 0, round((self.TRACK_HEADER_WIDTH - 4) * dpr), image.height())
        return None if header.isNull() else header

    def _keep_picture_for_zoom(self) -> bool:
        """A zoom step may show the stretched picture: repaint without staling it."""
        if (not self._zoom_step or getattr(self, '_static_timeline_cache', None) is None
                or getattr(self, '_static_timeline_dirty', True) or self._static_damage is not None
                or self._static_full_seconds < ZOOM_PREVIEW_MIN_S):
            return False
        self._zoom_preview_wanted = True
        QWidget.update(self)
        return True

    def _end_zoom_preview(self) -> None:
        self._zoom_preview = None
        self._zoom_preview_wanted = False

    def _zoom_preview_picture(self, cached, palette, dpr):
        """The stretched picture for the current window, or None to draw it exactly."""
        if not self._zoom_preview_wanted or self._static_damage is not None or self._static_layout_sig is None:
            return None
        start, duration, right, extra, without = cached[3]
        header = self.TRACK_HEADER_WIDTH
        content = right - header
        if (content <= 1 or right != self._content_right() or without != self._clock_selection_is_dynamic()
                or self._static_media_duration != self._duration_ms()):
            return None
        stretch = duration / max(1, self.visible_duration_ms)
        if not 1 / ZOOM_MAX_STRETCH <= stretch <= ZOOM_MAX_STRETCH:
            return None
        window = (cached[1].cacheKey(), self.visible_start_ms, self.visible_duration_ms)
        if self._zoom_preview is not None and self._zoom_preview[0] == window:
            return self._zoom_preview[1]  # the cursor moved, not the window
        signature = self._static_layout_signature()
        if signature is None or _without_window(signature) != _without_window(self._static_layout_sig):
            return None
        # The exact picture covers start..covered (wider while following).
        covered = start + duration * (content + extra) / content
        left_x, right_x = self._time_to_x(start), self._time_to_x(covered)
        boxes = self._zoom_exposed_columns(start, covered, left_x, right_x)
        if boxes is None:
            return None
        # Keep the first step exact for a single wheel notch. During a burst
        # the existing filmstrip already covers the new window. Transform it
        # in Qt with the rest of the picture instead of requesting and drawing
        # every cell again. A newly exposed edge needs whole lanes to avoid
        # duplicating a left-pinned clip name at the join.
        moving = self._zoom_preview is not None and not boxes
        size = max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr))
        # Only the destination is reused. Always sample the last exact image.
        image = self._zoom_preview[1] if self._zoom_preview is not None else None
        if image is None or (image.width(), image.height()) != size or image.devicePixelRatioF() != dpr:
            image = QPixmap(*size)
            image.setDevicePixelRatio(dpr)
        if image.isNull():
            return None
        image.fill(Qt.GlobalColor.transparent)
        source = cached[1]
        with QPainter(image) as painter:
            painter.fillRect(self.rect(), QColor(palette.background))
            # The headers and the column right of the content stay as they are
            # (a picture with follow overscan has time there instead).
            fixed = QRegion(0, 0, header, self.height())
            if not extra:
                fixed |= QRegion(right, 0, self.width() - right, self.height())
            painter.setClipRegion(fixed)
            painter.drawPixmap(0, 0, source)
            boxes.append(QRect(header, 0, content, self.RULER_HEIGHT))
            if not moving:
                boxes.extend(self._video_lane_boxes())
            # The patch draws these interiors exactly. Keep two logical pixels
            # around each edge for fractional DPR and smooth sampling.
            sample = QRegion(header, 0, content, self.height())
            for box in boxes:
                if box.width() > 4 and box.height() > 4:
                    sample -= QRegion(box.adjusted(2, 2, -2, -2))
            painter.setClipRegion(sample)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, not moving)
            # Only the part on screen is sampled, so the cost does not grow with zoom.
            shown_left, shown_right = max(float(header), left_x), min(float(right), right_x)
            if shown_right > shown_left:
                to_source = lambda x: (header + (x - left_x) / stretch) * dpr
                painter.drawPixmap(
                    QRectF(shown_left, 0, shown_right - shown_left, self.height()), source,
                    QRectF(to_source(shown_left), 0, to_source(shown_right) - to_source(shown_left), source.height()))
        if not self._paint_static_rects(image, palette, dpr, boxes, without):
            return None
        self._wave_reveals = []  # fades of the old scale
        self._zoom_preview = (window, image)
        self._schedule_static_settle(ZOOM_SETTLE_MS)
        return image

    def _zoom_exposed_columns(self, start, covered, left_x, right_x):
        """Full-height columns the stretched picture cannot show, or None for too much."""
        header, right = self.TRACK_HEADER_WIDTH, self._content_right()
        spans = []
        for exposed, edge, span in ((left_x > header, start, [header, left_x + 1]),
                                    (right_x < right, covered, [right_x - 1, right])):
            if not exposed:
                continue
            # A cue cut by the old edge is drawn whole, not as two blocks.
            for cue in self._cues_intersecting(int(edge), int(edge) + 1):
                span[0] = min(span[0], self._time_to_x(cue.start_ms) - 8)
                span[1] = max(span[1], self._time_to_x(cue.end_ms) + 8)
            # From the header edge on: the copied headers are not drawn again.
            spans.append((max(header, span[0]), min(right, span[1])))
        if not spans:
            return []
        content = right - header
        # Merged spans of a dense overview are cached per window: a partial
        # draw must not fill that cache.
        if (sum(b - a for a, b in spans) > content * ZOOM_MAX_EXPOSED
                or getattr(self, '_static_dense_overview', False)
                or self._dense_picture_window(content)):
            return None
        return [QRect(math.floor(a), 0, math.ceil(b) - math.floor(a), self.height()) for a, b in spans]
