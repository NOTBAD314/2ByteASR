"""Timeline static picture damage: repaint only the part an edit or selection touched.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).

2026-12-06 (zero-lag plan, Phase 3-2): the timeline keeps one static picture
of everything that does not move with the transport cursor. Before this, every
``update(rect)`` from a selection switch, a text edit, a ripple or a header
hover still redrew that whole picture (27-60 ms on a 10,000-cue bilingual
project, several times that at 175 %). A partial ``update`` now records damage
instead; the next paint redraws just those rectangles into the cached picture,
on the same device-pixel grid, so the result is the picture a full redraw
would give. Anything that changes the layout (rows, heights, zoom, scroll,
visibility, media selection, live gestures) still redraws everything: the
layout signature taken at each full redraw has to match first.

2026-12-07: while playback is followed the picture is wider than the widget and
starts earlier than the view. Damage is kept in the picture's own coordinates
(``_in_picture``), so an edit during playback is patched too.
"""

from __future__ import annotations

import math
from contextlib import contextmanager

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion

from ..playback.audio_playback_graph import tracks_with_solo

# A patch bigger than this share of the widget costs about a full redraw.
PATCH_AREA_SHARE = 0.6
# More separate rectangles than this are merged into their bounding box.
PATCH_MAX_RECTS = 12
# Drawn around a patch but not copied back (logical px): Qt picks other corner
# pixels for a narrow block's outline when the canvas edge cuts through it.
PATCH_BLEED = 32
# A selection or caption delta touching more cues than this redraws everything.
PATCH_MAX_CUES = 400
# Retain one scratch surface only during a moving viewport. Larger surfaces
# still render at full resolution but do not stay resident between frames.
PATCH_REUSE_BYTES = 16 * 1024 * 1024


def _region_from_update_args(args):
    """The region of a ``QWidget.update(...)`` call, or None for the whole widget."""
    if not args:
        return None
    if len(args) == 1:
        value = args[0]
        if isinstance(value, QRegion):
            return QRegion(value)
        if isinstance(value, QRect):
            return QRegion(value)
        if isinstance(value, QRectF):
            return QRegion(value.toAlignedRect())
        return None
    if len(args) == 4 and all(isinstance(v, (int, float)) for v in args):
        return QRegion(QRect(*(int(v) for v in args)))
    return None


class TimelineStaticDamageMixin:
    _static_damage = None
    _static_layout_sig = None
    _static_patch_rect = None
    _static_patch_region = None
    _moving_patch_surface = None

    # -------------------------------------------------- picture coordinates
    def _picture_view(self):
        """View of the cached picture while it can still be patched."""
        cached = getattr(self, '_static_timeline_cache', None)
        if cached is None or getattr(self, '_static_timeline_dirty', True) or len(cached) < 4:
            return None
        return cached[3]

    @contextmanager
    def _in_picture(self, view):
        """Use the pixel-aligned pan origin or the followed picture's overscan.

        A caption publication between a pan and its settling redraw must compare
        its layout and patch the same grid that was actually drawn. Keep the
        input clock in milliseconds and restore it even if painting fails.
        """
        # Publications and damage computation can run outside paintEvent.
        # Resolve each track geometry once for that read, then discard it.
        switch = (view is not None and not self._render_extra_px
                  and (view[3] or self._at_panned_picture(view)))
        before = self.visible_start_ms, self.visible_duration_ms, self.__dict__.get('_paint_geometry_cache')
        if switch or before[2] is None:
            self._paint_geometry_cache = {}
        try:
            if switch:
                start, duration, _right, extra, _without = view
                self.visible_start_ms = start
                if extra:
                    content = self._content_right() - self.TRACK_HEADER_WIDTH
                    self.visible_duration_ms = round(duration * (content + extra) / content)
                    self._render_extra_px = extra
            yield
        finally:
            if switch:
                self._render_extra_px = 0
                self.visible_start_ms, self.visible_duration_ms = before[:2]
            self._paint_geometry_cache = before[2]

    def _picture_rect(self):
        return QRect(0, 0, self.width() + self._render_extra_px, self.height())

    def _to_picture(self, region, view):
        """A widget region in the coordinates of a followed picture."""
        header = QRect(0, 0, self.TRACK_HEADER_WIDTH, self.height())
        content = self._content_right() - self.TRACK_HEADER_WIDTH
        moved = (self.visible_start_ms - view[0]) * content / max(1, view[1])
        rest = region - QRegion(header)
        return ((region & QRegion(header)) | rest.translated(math.floor(moved), 0)
                | rest.translated(math.ceil(moved), 0))

    # ------------------------------------------------------------ recording
    def _record_static_damage(self, args) -> bool:
        """Keep the cached static picture for a partial update; False = redraw all."""
        region = _region_from_update_args(args)
        if region is None or region.isEmpty():
            return False
        cached = getattr(self, '_static_timeline_cache', None)
        if (cached is None or getattr(self, '_static_timeline_dirty', True)
                or self._static_layout_sig is None):
            return False
        view = cached[3] if len(cached) > 3 else None
        extra = view[3] if view is not None else 0
        if not extra and (getattr(self, '_partition_repaint', False) or getattr(self, '_refinement_repaint', None)):
            return False
        if extra and not self._render_extra_px:
            region = self._to_picture(region, view)
        region &= QRegion(QRect(0, 0, self.width() + extra, self.height()))
        if region.isEmpty():
            return True
        damage = self._static_damage
        damage = region if damage is None else damage | region
        bounds = damage.boundingRect()
        if bounds.width() * bounds.height() > PATCH_AREA_SHARE * max(1, (self.width() + extra) * self.height()):
            return False
        self._static_damage = damage
        return True

    def _clear_static_damage(self) -> None:
        self._static_damage = None

    def _damage_cue_ranges(self, ranges, cue_ids=()) -> None:
        """invalidate_ranges() for a set of cues, or a full update if too many."""
        ranges = list(ranges)
        if len(ranges) > PATCH_MAX_CUES:
            self.update()
            return
        if 1 < len(ranges) <= PATCH_MAX_RECTS:
            # Old and new selections can be far apart. Keep the intervening
            # captions out of both the query and blit.
            with self._in_picture(self._picture_view()):
                self._invalidate_picture_ranges(ranges, cue_ids, separate=True)
        elif ranges:
            self.invalidate_ranges(ranges, cue_ids)

    # ------------------------------------------------------------- signature
    def _static_layout_signature(self, *, media_selection=None):
        """Everything besides cue content that the static picture depends on.

        None while a live gesture previews intervals (those paints are never
        patched). Cheap: a handful of rectangles and flags, no cue traversal.
        """
        if (self._drag or self._timing_preview or self.waveform_timing.gesture
                or self._clip_drag is not None and not self._clip_drag.get('local_selection')
                or self._group_drag is not None
                or self._range_drag is not None or self._speaker_reorder_drag
                or self._track_reorder_drag or self._segment_drag or self._marquee_rect is not None):
            return None
        project = self.project
        speaker_rects, translation, waveform, row_rects = self._row_layout()
        state = project.studio_state if project is not None else {}
        visibility = state.get('subtitle_track_visibility', {}) if isinstance(state, dict) else {}
        try:
            visibility = tuple(sorted((str(k), bool(v)) for k, v in dict(visibility).items()))
        except (TypeError, ValueError):
            visibility = repr(visibility)
        from .studio_cue_table import _speaker_color, _speaker_name
        palette = self._timeline_palette()
        speakers = tuple(
            (key, _speaker_name(project, key), _speaker_color(project, key, palette).name())
            for key in self._speaker_ids
        ) if project is not None else ()
        end = self.visible_start_ms + self.visible_duration_ms
        rect = lambda r: (round(r.left(), 2), round(r.top(), 2), round(r.width(), 2), round(r.height(), 2)) if r is not None else None
        selection = media_selection or self._drawn_media_selection()
        return (
            id(project), self.width(), self.height(),
            self.visible_start_ms, self.visible_duration_ms, self._content_right(),
            min(self._duration_ms(), end), self.vertical_scrollbar.value(),
            tuple((kind, key, rect(r)) for kind, key, r in row_rects), rect(translation), rect(waveform),
            tuple((key, rect(r)) for key, r in self._video_track_rects().items()),
            tuple((key, rect(r)) for key, r in self._audio_track_rects().items()),
            speakers, frozenset(self.hidden_speakers), frozenset(self.locked_speakers),
            self._group_members, self._group_expanded, self._group_lane_count,
            self.bilingual, self.waveform_visible, self.spectrogram_visible, self.word_times_visible,
            self.uncertain_edges_visible, self.sound_events_visible, self.filmstrip_visible,
            self.subtitle_target_language, self.tool_mode, visibility,
            selection, self.selected_audio_track_id,
            self.selected_track_header, self.selected_transition_id,
            bool(getattr(self, '_highlight_preview_range', None)),
            tracks_with_solo(project) if project is not None else (),
            tuple((t.id, t.name, t.enabled, t.muted, t.locked)
                  for t in (*project.video_tracks, *project.audio_tracks)) if project is not None else (),
            tuple(self._puppet_room().items()) if self._puppets_open else (),
        )

    # ----------------------------------------------------------------- patch
    def _patch_static_damage(self, image, palette, dpr, view) -> bool:
        """Redraw the recorded damage into ``image``; False = needs a full redraw."""
        damage, self._static_damage = self._static_damage, None
        if damage is None or damage.isEmpty():
            return True
        if view is None:
            return False
        with self._in_picture(view):
            changed = self._translation_selection() ^ self._drawn_translation_selection
            if len(changed) > PATCH_MAX_CUES:
                return False
            damage |= self._translation_region(changed)
            self._drawn_translation_selection = self._translation_selection()
            return self._patch_damaged_region(image, palette, dpr, view, damage)

    def _patch_damaged_region(self, image, palette, dpr, view, damage) -> bool:
        if self._static_layout_signature() != self._static_layout_sig:
            return False
        # A dense overview draws merged spans of every visible cue; a patch
        # would have to recompute them all. Same rule as the full painter.
        content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        if getattr(self, '_static_dense_overview', False) or self._dense_picture_window(content_width):
            return False
        return self._paint_static_rects(image, palette, dpr, list(damage), view[4])

    def _dense_picture_window(self, content_width):
        """Count without thawing every visible caption just to test the LOD."""
        limit = max(1_200, content_width * 2)
        if len(self._cues_by_start) <= limit:
            return False
        tree = getattr(self, '_caption_tree', None)
        if tree is not None and not self._timing_preview:
            from itertools import islice
            rows = tree.query_range(int(self.visible_start_ms), int(self.visible_start_ms + self.visible_duration_ms))
            return next(islice(rows, int(limit), None), None) is not None
        return len(self.visible_cues()) > limit

    def _patch_needs_headers(self):
        # A pan deliberately redraws the 4 px before the content divider for
        # antialiasing. The header cards and button trays end 5 px before it.
        # Keep the background and divider there, without rebuilding all labels.
        patch = self._static_patch_rect
        return not self._using_fixed_headers and (patch is None or patch.left() < self.TRACK_HEADER_WIDTH - 4)

    def _paint_static_rects(self, image, palette, dpr, rects, without, *, scrolled=False) -> bool:
        """Redraw logical ``rects`` of ``image`` at the current view.

        One painter pass over their bounding box, culled by the rectangles
        (``_patch_intersects``); only the rectangles are copied back.
        """
        width, height = image.width(), image.height()
        boxes = []
        captions_end = self._track_viewport().bottom() + (0 if scrolled else 1)
        for rect in rects:
            # Whole device pixels: the patch must sit on the full picture's grid.
            left = max(0, math.floor(rect.left() * dpr))
            top = max(0, math.floor(rect.top() * dpr))
            # Only an integer-pixel scroll already has the correct clipped
            # caption edge. Leave that shared device pixel in place instead
            # of expanding the full-width video patch into the last text row.
            if scrolled and rect.top() == captions_end:
                top = math.ceil(captions_end * dpr)
            right = min(width, math.ceil((rect.right() + 1) * dpr))
            bottom = min(height, math.ceil((rect.bottom() + 1) * dpr))
            if right > left and bottom > top:
                boxes.append(QRect(left, top, right - left, bottom - top))
        if not boxes:
            return True
        bounds = QRect()
        for box in boxes:
            bounds = bounds.united(box)
        if len(boxes) > PATCH_MAX_RECTS:
            boxes = [bounds]
        bleed = math.ceil(PATCH_BLEED * dpr)
        canvas = bounds.adjusted(-bleed, -bleed, bleed, bleed).intersected(QRect(0, 0, width, height))
        # Left and right edge patches span almost the full widget. Allocating
        # and first-touching a multi-MB pixmap every step is costlier than
        # clearing a warm surface. A small caption patch keeps its own size.
        moving = scrolled or self._zoom_preview_wanted
        scratch = self._moving_patch_surface if moving else None
        if scratch is None or scratch.paintingActive() or scratch.size() != canvas.size() or scratch.devicePixelRatioF() != dpr:
            scratch = QPixmap(canvas.size())
            scratch.setDevicePixelRatio(dpr)
            if moving:
                self._moving_patch_surface = (scratch if canvas.width() * canvas.height() * 4 <= PATCH_REUSE_BYTES
                                              else None)
        if scratch.isNull():
            return False
        # The painter clears the widget's own width; the overscan is cleared here.
        scratch.fill(QColor(palette.background) if self._render_extra_px else Qt.GlobalColor.transparent)
        to_logical = lambda box: QRectF(box.left() / dpr, box.top() / dpr, box.width() / dpr, box.height() / dpr)
        logical = to_logical(bounds)
        region = QRegion()
        rows = QRegion()
        for box in boxes:
            area = to_logical(box).toAlignedRect()
            region |= QRegion(area.adjusted(-1, -1, 1, 1))
            # The paint event's region narrows the cues that are laid out:
            # a ruler or media lane box must not bring in every visible cue.
            if area.bottom() > self.RULER_HEIGHT + 4 and area.top() < captions_end:
                rows |= QRegion(area)
        if rows.isEmpty():
            # No caption row: do not look up the whole window's cues.
            rows = QRegion(self.TRACK_HEADER_WIDTH, self.RULER_HEIGHT, 1, 1)
        # Outward rounding to whole device pixels can extend a caption-only
        # patch into the pinned filmstrip at fractional DPI. Cull against the
        # original logical edge, retaining the pixel-aligned blit below.
        viewport = self._track_viewport()
        if not scrolled and all(viewport.contains(QRectF(rect)) for rect in rects):
            logical = logical.intersected(viewport)
        painter = QPainter(scratch)
        self._static_patch_rect = logical
        self._static_patch_region = region
        previous_window = getattr(self, '_partition_time_window', None)
        try:
            # Keep the whole visible set for LOD, joins and thumbnail requests,
            # but skip shaping and rasterising cards outside this device.
            if previous_window is None and logical.width() < self._content_right() * 0.8:
                self._partition_time_window = (self._x_to_time(logical.left() - PATCH_BLEED) - 1,
                                               self._x_to_time(logical.right() + PATCH_BLEED) + 1)
            painter.setFont(self.font())
            painter.translate(-canvas.left() / dpr, -canvas.top() / dpr)
            self._render_static(painter, palette, 0, without,
                                patch=rows)
        finally:
            self._partition_time_window = previous_window
            self._static_patch_rect = None
            self._static_patch_region = None
            if painter.isActive():
                painter.end()
        painter = QPainter(image)
        try:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            for box in boxes:
                source = QRectF(box.translated(-canvas.left(), -canvas.top()))
                painter.drawPixmap(to_logical(box), scratch, source)
        finally:
            painter.end()
        return True

    def _video_lane_boxes(self):
        """Content of the video lanes: their name labels stick to the left edge.

        A scrolled or stretched lane would show a second, displaced label.
        """
        header, right = self.TRACK_HEADER_WIDTH, self._content_right()
        boxes = []
        for rect in self._video_track_rects().values():
            if rect.bottom() > self.RULER_HEIGHT and rect.top() < self.height():
                row = rect.toAlignedRect()
                boxes.append(QRect(header, row.top(), right - header, row.height()))
        return boxes

    def _patch_intersects(self, rect) -> bool:
        """During a patch: does ``rect`` (QRectF/QRect) reach the patched area?"""
        patch = self._static_patch_rect
        if patch is None:
            return True
        if isinstance(rect, QRect):
            rect = QRectF(rect)
        if self._render_extra_px and rect.right() >= self.width() - 1:
            rect = rect.adjusted(0, 0, self._render_extra_px, 0)  # rows are as wide as the widget
        if not rect.intersects(patch):
            return False
        region = self._static_patch_region
        return region is None or region.intersects(rect.toAlignedRect())

    def _damage_media_span(self, view, span) -> bool:
        """Damage the media rows of a razor cut in a picture drawn for playback."""
        with self._in_picture(view):
            left, right = math.floor(self._time_to_x(span[0])) - 32, math.ceil(self._time_to_x(span[1])) + 32
            columns = QRegion(QRect(0, 0, self.TRACK_HEADER_WIDTH, self.height())) | QRegion(QRect(left, 0, right - left + 1, self.height()))
            rows = QRegion()
            for rect in (*self._lanes_with_rows().values(), *self._audio_track_rects().values()):
                rows |= QRegion(rect.toAlignedRect().adjusted(0, 0, self._render_extra_px, 0))
            rows &= columns & QRegion(self._picture_rect())
        if rows.isEmpty():
            return False
        self._static_damage = rows if self._static_damage is None else self._static_damage | rows
        return True

    # ------------------------------------------------------------- selection
    def _selected_state(self):
        return (self.selected_id, frozenset(self.selected_ids), self.selection_scope)

    def _damage_selection_change(self, before) -> None:
        """Redraw cues whose selected look changed between ``before`` and now."""
        from ..timeline.selection_scope import SelectionMode
        if getattr(self, '_outlined_media', None) != self._media_selection_key():
            self._present_media_selection()     # choosing a caption lets go of the clips
        old_id, old_ids, old_scope = before
        scope = self.selection_scope
        explicit = (SelectionMode.EMPTY, SelectionMode.EXPLICIT_IDS)
        if old_scope.mode not in explicit or scope.mode not in explicit:
            if old_scope == scope and old_id == self.selected_id and old_ids == frozenset(self.selected_ids):
                return
            self.update()
            return
        old = set(old_ids) | set(old_scope.explicit_ids) | ({old_id} if old_id else set())
        new = set(self.selected_ids) | set(scope.explicit_ids) | ({self.selected_id} if self.selected_id else set())
        changed = old ^ new
        if old_id != self.selected_id:
            changed |= {old_id, self.selected_id} - {""}
        if not changed:
            return
        if len(changed) > PATCH_MAX_CUES:
            self.update()
            return
        by_id = self._timeline_cue_by_id
        ranges = [(cue.start_ms, cue.end_ms) for key in changed if (cue := by_id.get(key)) is not None]
        self._damage_cue_ranges(ranges, changed)

    # --------------------------------------------------------- caption trees
    def _caption_tree_damage(self, before, after):
        """Time ranges whose rows differ between two caption trees, or None.

        Only the visible window (with the painter's overscan) is compared: a
        ripple far to the left shifts every visible row and yields the whole
        window, an edit outside the window yields nothing to redraw.
        """
        if before is None or after is None:
            return None
        if before is after:
            return []
        overscan = max(1_000, int(self.visible_duration_ms * 0.02))
        start = max(0, int(self.visible_start_ms) - overscan)
        end = int(self.visible_start_ms + self.visible_duration_ms) + overscan
        old = {row.id: row for row in before.query_range(start, end)}
        new = {row.id: row for row in after.query_range(start, end)}
        if len(old) + len(new) > 2 * max(1_200, PATCH_MAX_CUES * 4):
            return None
        ranges = []
        for key in old.keys() | new.keys():
            a, b = old.get(key), new.get(key)
            if a is not None and b is not None and (a is b or a == b):
                continue
            for row in (a, b):
                if row is not None:
                    ranges.append((row.start_ms, row.end_ms))
        return ranges

    def _publish_static_caption_damage(self, before_tree, before_sig, before_token, ids=None):
        """After a caption tree was adopted: patch what changed, else redraw all."""
        cached = getattr(self, '_static_timeline_cache', None)
        token = getattr(self, '_indexed_caption_token', None)
        ranges = None
        if (ids is None and cached is not None and before_sig is not None and before_sig == self._static_layout_sig
                and not getattr(self, '_static_timeline_dirty', True)
                and self._queue_ripple_shift(before_tree, getattr(self, '_caption_tree', None))):
            return
        if (cached is not None and not getattr(self, '_static_timeline_dirty', True)
                and before_sig is not None and before_sig == self._static_layout_sig and ids is not None):
            # The edit names its captions: a translation changes no row of the tree.
            after = getattr(self, '_caption_tree', None)
            ranges = [(row.start_ms, row.end_ms) for tree in (before_tree, after) if tree is not None
                      for key in ids if (row := tree.get_by_id(key)) is not None] if len(ids) <= PATCH_MAX_CUES else None
        elif (cached is not None and not getattr(self, '_static_timeline_dirty', True)
                and before_sig is not None and before_sig == self._static_layout_sig
                and before_token is not None and token is not None and before_token[1] == token[1]):
            with self._in_picture(self._picture_view()):
                ranges = self._caption_tree_damage(before_tree, getattr(self, '_caption_tree', None))
        if ranges is None or len(ranges) > 2 * PATCH_MAX_CUES:
            self.update()
            return
        if ranges:
            # Rows may change speaker: damage every subtitle row in the span.
            self._damage_time_span(min(a for a, _ in ranges), max(b for _, b in ranges))
        # The layout signature is checked again at paint time (duration, rows).

    # ---------------------------------------------------------- translations
    _drawn_translation_selection = frozenset()
    _seen_translations = None       # (project, language, {caption id: text}) at the last check

    def _translation_selection(self):
        """Captions whose translation is drawn selected."""
        return frozenset(self.translation_selected_ids) if self.active_subtitle_layer == 'translation' else frozenset()

    def _translation_region(self, ids):
        """Translation row area of ``ids`` in the current geometry."""
        row = self._row_layout()[1] if ids else None
        region = QRegion()
        if row is not None:
            for key in ids:
                if (cue := self._timeline_cue_by_id.get(key)) is not None:
                    left, right = self._time_to_x(cue.start_ms) - 8, self._time_to_x(cue.end_ms) + 8
                    region |= QRegion(QRectF(left, row.top(), right - left, row.height()).toAlignedRect())
            region &= QRegion(self._track_viewport().toAlignedRect()) & QRegion(self._picture_rect())
        return region

    def _damage_changed_translations(self) -> None:
        """Redraw the translations that differ from the last time this ran."""
        row = self._row_layout()[1]
        if row is None or self.project is None or self._static_damage is None and getattr(self, '_static_timeline_dirty', True):
            return      # nothing on screen, or everything is drawn anew anyway
        from ..projects.document_read import read_value
        translations = read_value(self.project, 'generation_metadata', 'translations', {}) or {}
        with self._in_picture(self._picture_view()):
            cues = self.visible_cues()
            if len(cues) > PATCH_MAX_CUES * 2:
                self.update(row.toAlignedRect().intersected(self._picture_rect()))
                return
            now = {cue.id: translations.get(cue.id) for cue in cues}
            seen = self._seen_translations
            known = seen[2] if seen is not None and seen[:2] == (id(self.project), self.subtitle_target_language) else {}
            self._seen_translations = (id(self.project), self.subtitle_target_language, now)
            region = self._translation_region([key for key, text in now.items() if known.get(key, now) != text])
            if not region.isEmpty():
                self.update(region)

    def repaint_published_captions(self) -> None:
        """Show a local edit immediately, without blitting unrelated media.

        Only a stationary, unshifted picture shares widget coordinates.
        During follow, zoom, relayout or a full invalidation paint as usual.
        """
        view = self._picture_view()
        if (view and not view[3] and self._static_damage is not None
                and not self._static_damage.isEmpty()):
            with self._in_picture(view):
                same_layout = self._static_layout_sig == self._static_layout_signature()
            if same_layout:
                self.repaint(self._static_damage)
                return
        self.repaint()

    def _damage_time_span(self, start_ms, end_ms) -> None:
        """Damage all subtitle rows (and the translation row) between two times."""
        with self._in_picture(self._picture_view()):
            viewport = self._track_viewport()
            left = self._time_to_x(start_ms) - 8
            right = self._time_to_x(end_ms) + 8
            dirty = QRectF(left, viewport.top(), right - left, viewport.height())
            clipped = dirty.intersected(QRectF(self._picture_rect())).toAlignedRect()
            if not clipped.isEmpty():
                self.update(clipped)
