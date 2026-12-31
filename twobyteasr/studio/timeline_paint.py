"""Timeline static picture contents: ruler, subtitle rows, cue blocks and overlays.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from .studio_track_header import CONTENT_LEFT, CONTROL_LEFT, paint_button, paint_track_tag, paint_track_title
from dataclasses import replace
from math import ceil
import math
from time import perf_counter
from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from ..design.typography import weighted_font
from ..projects.document_read import read_fields
from ..subtitle_rules.language_rules import project_language
from ..subtitle_rules.punctuation_style import (cue_end_mark, cue_verbatim, math_enabled, mode_from_state, protected_terms_of,
                                                style_text, style_translation, translation_verbatim)
from ..timeline.acoustic_span import acoustic_span, cache_key
from ..timeline.selection_scope import SelectionMode
from .studio_cue_table import _speaker_color, _speaker_name
from ..timeline.studio_edit_sequence import runtime_of, sequence_of
from .studio_helpers import _format_ms, format_timeline_timecode
from ..projects.studio_project import StudioCue
from ..timeline.studio_sequence_mapper import source_to_timeline
from .studio_video_track import paint_candidate_lane, paint_markers
from ..design.timeline_theme import TimelinePalette, mix, rgba_color
from ..i18n import tr
from .timeline_geometry import adaptive_timeline_ticks
from .timeline_geometry import format_timeline_ruler_label


def _blank_line_edge(metrics) -> float:
    """Empty pixels above and below the glyphs of a line (the smaller of the two)."""
    line, ink = metrics.boundingRect('国字gy'), metrics.tightBoundingRect('国字gy')
    return max(0, min(ink.top() - line.top(), line.bottom() - ink.bottom()))


class TimelinePaintMixin:
    def _paint_track_resize_grips(self, painter: QPainter, palette: TimelinePalette) -> None:
        """The ↕ handles at the right end of the lanes (2026-12-17): barely there while working,
        plain when the pointer is near that end, the one under it in the accent."""
        if self.project is None or self._content_right() - self.TRACK_HEADER_WIDTH < 4 * self.RESIZE_GRIP_NEAR:
            return
        drag = self._track_resize_drag
        active = str(drag.get("key", "")) if drag else self._track_resize_hover_target
        near = bool(active) or getattr(self, "_track_resize_near", False)
        painter.save()
        painter.setOpacity(1.0 if near else 0.45)
        for _kind, key, y, _divisor, header_only in self._track_resize_targets():
            if header_only or y > self.height():
                continue
            grip = self._track_resize_grip(y)
            if key == active:
                fill = QColor(palette.playhead)
                ink = QColor("#1a1a1a") if fill.lightnessF() > 0.55 else QColor("#ffffff")
                edge = fill
            else:
                fill, ink, edge = QColor(palette.background), QColor(palette.waveform_header_text), QColor(palette.grid_minor)
            painter.setBrush(fill)
            painter.setPen(QPen(edge, 1))
            painter.drawRoundedRect(grip.adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
            painter.setPen(QPen(ink, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            middle = grip.center()
            for side in (-1, 1):
                tip = middle.y() + side * 4.5
                painter.drawLine(QPointF(middle.x() - 3, tip - side * 2.6), QPointF(middle.x(), tip))
                painter.drawLine(QPointF(middle.x() + 3, tip - side * 2.6), QPointF(middle.x(), tip))
        painter.restore()

    def _paint_track_resize_feedback(self, painter: QPainter, palette: TimelinePalette) -> None:
        """The edge being dragged, or on which the pointer rests (2026-12-10).

        An accent line across the header and the lanes with a grip in the
        header, the other edges of the same kind faint (they move with it),
        and a label with the kind and its height; while dragging the label
        says that every track of that kind changes. Passing over an edge shows
        none of this (2026-12-17): only a short rest does."""
        from .timeline_track_height import edge_label
        drag = self._track_resize_drag
        if not drag and not getattr(self, "_track_resize_hint", False):
            return
        key = str(drag.get("key", "")) if drag else self._track_resize_hover_target
        targets = self._track_resize_targets() if key else []
        current = next((target for target in targets if target[1] == key), None)
        if current is None:
            return
        kind, _key, y, _divisor, _header_only = current
        right = float(self._content_right())
        accent = QColor(palette.playhead)
        ink = QColor("#1a1a1a") if accent.lightnessF() > 0.55 else QColor("#ffffff")
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        faint = QColor(accent)
        faint.setAlpha(90)
        for other in targets:
            if other[0] == kind and other[1] != key:
                painter.fillRect(QRectF(4, other[2] - 0.5, right - 4, 1), faint)
        painter.fillRect(QRectF(4, y - 1, right - 4, 2), accent)
        grip = QRectF(self.TRACK_HEADER_WIDTH * 0.32 - 15, y - 3, 30, 6)
        painter.setBrush(accent)
        painter.drawRoundedRect(grip, 3, 3)
        painter.setPen(QPen(ink, 1))
        for offset in (-1.5, 1.5):
            painter.drawLine(QPointF(grip.left() + 8, grip.center().y() + offset * 0.6),
                             QPointF(grip.right() - 8, grip.center().y() + offset * 0.6))
        text = str(edge_label(kind, self._track_resize_height(kind), dragging=bool(drag)))
        font = QFont(painter.font())
        font.setPointSize(10)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        width = metrics.horizontalAdvance(text) + 18
        # Beside the pointer, but never over the track names.
        anchor = float(drag.get("x", 0) if drag else getattr(self, "_track_resize_hover_x", 0))
        left = max(self.TRACK_HEADER_WIDTH + 8.0, min(anchor + 14, right - width - self.RESIZE_GRIP[0] - 12))
        top = y - 26 if y - 26 >= self.RULER_HEIGHT + 2 else y + 6
        badge = QRectF(left, top, width, 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawRoundedRect(badge, 5, 5)
        painter.setPen(ink)
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def _paint_header_cards(self, painter: QPainter, palette: TimelinePalette) -> None:
        """Rounded header cards under every row (2026-11-23, header draft B).

        Each subtitle track gets its own card (the user: separate subtitle
        tracks are not a group); an expanded secondary group shares one; a
        video lane shares a card with the audio lane linked to it and its
        further stream lanes. Painted right after the header background, so
        every partial repaint path gets them too.
        """
        from .studio_track_header import paint_header_card
        from .studio_video_track import video_track_accent

        if self.project is None:
            return
        _speakers, translation_rect, _waveform, row_rects = self._row_layout()
        viewport = self._track_viewport()
        # Only an expanded group has a group_header row; its members follow it.
        members = set(self._group_members)
        subtitle_cards = []
        for kind, key, rect in row_rects:
            if kind == "speaker":
                if key in members and subtitle_cards and subtitle_cards[-1][4]:
                    subtitle_cards[-1][3].append(rect.top())
                    subtitle_cards[-1][1] = rect.bottom()
                    continue
                subtitle_cards.append([rect.top(), rect.bottom(), _speaker_color(self.project, key, palette), [], False])
            else:
                subtitle_cards.append([rect.top(), rect.bottom(), QColor(palette.header_letter), [], kind == "group_header"])
        if translation_rect:
            subtitle_cards.append([translation_rect.top(), translation_rect.bottom(),
                                   QColor(palette.translation_dot), [], False])
        painter.save()
        painter.setClipRect(QRectF(0, viewport.top(), self.TRACK_HEADER_WIDTH, max(0.0, viewport.height())))
        for top, bottom, color, joins, _open in subtitle_cards:
            if bottom >= viewport.top() and top <= viewport.bottom():
                paint_header_card(painter, palette, top, bottom, color, joins)
        painter.restore()
        rows = ([(rect, "video", key) for key, rect in self._lanes_with_rows().items()]
                + [(rect, "audio", key) for key, rect in self._audio_track_rects().items()])
        rows.sort(key=lambda item: item[0].top())
        video_of = {group.audio_track_id: group.video_track_id
                    for group in self.project.av_track_groups if group.audio_track_id}
        audio_tracks = {track.id: track for track in self.project.audio_tracks}
        cards = []
        for rect, kind, key in rows:
            if kind == "audio" and cards and abs(cards[-1][1] - rect.top()) < 1.5:
                previous_kind, previous_key = cards[-1][4], cards[-1][5]
                follower = getattr(audio_tracks.get(key), "stream_ordinal", -1) >= 0
                if (previous_kind == "video" and video_of.get(key) == previous_key) or (follower and previous_kind == "audio"):
                    cards[-1][3].append(rect.top())
                    cards[-1][1], cards[-1][4], cards[-1][5] = rect.bottom(), "audio", key
                    continue
            accent_id = key if kind == "video" else "V" + key.lstrip("A")
            cards.append([rect.top(), rect.bottom(), video_track_accent(palette, accent_id), [], kind, key])
        for top, bottom, color, joins, _kind, _key in cards:
            paint_header_card(painter, palette, top, bottom, color, joins)

    def _active_cue_rect(self, cue_id: str) -> QRectF:
        cue = self._timeline_cue_by_id.get(cue_id)
        if cue is None or not self._subtitle_cue_visible(cue):
            return QRectF()
        tracks, _, _ = self._track_layout()
        track = tracks.get(cue.speaker_id)
        if track is None:
            return QRectF()
        track = self._cue_band(cue, track)
        left = max(self.TRACK_HEADER_WIDTH, self._time_to_x(cue.start_ms))
        right = min(self._content_right(), self._time_to_x(cue.end_ms))
        if right < left:
            return QRectF()
        return QRectF(left, track.top()+7, max(3., right-left), track.height()-14).intersected(self._track_viewport())

    @staticmethod
    def _timeline_text_font(row_height: int, block_width: float = 0) -> QFont:
        """Choose timeline UI text size from the available track and zoom."""
        height = max(1, int(row_height))
        if height < 58:
            size = 14
        elif height < 76:
            size = 15
        elif height < 90:
            size = 17
        else:
            size = 18
        if float(block_width) >= 260 and height >= 58:
            size = min(18, size + 1)
        font = QFont()
        font.setPointSize(size)
        return font

    def _paint_speaker_reorder(self, painter, palette) -> None:
        """While a subtitle track's header is dragged: its own row dimmed, the row it will take
        highlighted with an accent edge on the side it comes in from."""
        drag = self._speaker_reorder_drag
        rects = self._track_layout()[0]
        source = rects.get(str(drag["speaker_id"]))
        target = rects.get(str(drag.get("target_speaker_id") or ""))
        right = self._content_right()
        painter.save()
        if source is not None:
            veil = QColor(palette.header_hover)
            veil.setAlpha(110)
            painter.fillRect(QRectF(0, source.top(), right, source.height()), veil)
        if target is not None:
            painter.fillRect(QRectF(0, target.top(), right, target.height()), QColor(palette.header_hover))
            accent = QColor(palette.clip_selected_border)
            edge = target.bottom() - 2 if source is not None and source.top() < target.top() else target.top()
            painter.fillRect(QRectF(0, edge, right, 3), accent)
        painter.restore()

    def _paint_subtitle_header_buttons(self, painter, palette, kind, key, rect) -> None:
        """Eye / lock / third button of a speaker row or the secondary group.

        On the group's row the third button expands or collapses the group
        (deleting is per speaker, from the expanded rows)."""
        if kind == "speaker":
            hidden, locked = key in self.hidden_speakers, key in self.locked_speakers
            third = 'fa5s.trash-alt'
        else:
            hidden, locked = self._group_header_state()
            third = 'fa5s.chevron-down' if self._group_expanded else 'fa5s.chevron-right'
        visibility = "fa5s.eye-slash" if hidden else "fa5s.eye"
        lock = "fa5s.lock" if locked else "fa5s.unlock"
        for action, icon_name in (('visibility', visibility), ('lock', lock), ('more', third)):
            paint_button(painter, palette, 'subtitle', action, rect, icon_name,
                         active=self._hover_header_action == (key, action)
                             or action == 'visibility' and hidden
                             or action == 'lock' and locked,
                         disabled=kind == "speaker" and action == 'more' and locked)

    def _paint_group_header(self, painter, palette, kind, rect) -> None:
        """Header of the secondary group: stacked member colours, name, count."""
        from ..recognition.speaker_roles import GROUP_KEY
        members = self._group_members
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        middle = rect.center().y()
        shown = members[:3]
        for position, key in enumerate(shown):
            painter.setBrush(_speaker_color(self.project, key, palette))
            painter.drawEllipse(QRectF(CONTENT_LEFT + position * 6, middle - 5, 10, 10))
        title_left = CONTENT_LEFT + 6 * max(0, len(shown) - 1) + 16
        title = tr("次要角色 · {count}", count=len(members))
        names = "、".join(_speaker_name(self.project, key) for key in members) if kind == "group" else ""
        paint_track_title(painter, palette, title_left, CONTROL_LEFT - 6, rect, title, second_line=names)
        painter.restore()
        self._paint_subtitle_header_buttons(painter, palette, kind, GROUP_KEY, rect)

    def _paint_active_cues(self, painter, palette):
        painter.save()
        painter.setClipRect(self._track_viewport())
        painter.setPen(QPen(QColor(palette.playhead), 3))
        for cue_id in getattr(self, 'active_cue_ids', ()):
            rect = self._active_cue_rect(cue_id)
            if not rect.isEmpty():
                painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        painter.restore()

    def _paint_edge_feedback(self, painter, palette):
        speaker_rects, _translation, _waveform = self._track_layout()
        painter.save()
        painter.setClipRect(self._track_viewport())
        painter.setPen(QPen(QColor(palette.clip_selected_border), 3))
        def highlight(cue_id, edge):
            cue = self._timeline_cue_by_id.get(cue_id)
            if cue is None:
                return
            interval = self._timing_preview.get(cue_id)
            speaker = interval.speaker_id if interval else cue.speaker_id
            rect = speaker_rects.get(speaker)
            if rect is None:
                return
            rect = self._cue_band(replace(cue, speaker_id=speaker), rect)
            value = (interval.start_ms if edge == "left" else interval.end_ms) if interval else (cue.start_ms if edge == "left" else cue.end_ms)
            x = round(self._time_to_x(value))
            painter.drawLine(x, round(rect.top()+7), x, round(rect.bottom()-7))
        if self._resize_hover:
            highlight(*self._resize_hover)
        if self._drag and self._drag[1] in {"left", "right"}:
            highlight(self._drag[0], self._drag[1])
        if self._drag and self._drag[1] == 'roll':
            highlight(self._roll_pair[0], 'right')
            highlight(self._roll_pair[1], 'left')
        target = self._snap_target if self._drag or self._clip_drag or self._group_drag else None
        if target:
            highlight(target.get("cue_id", ""), target.get("edge", ""))
            x = round(self._time_to_x(target["time"]))
            painter.setPen(QPen(QColor(palette.clip_selected_border), 2))
            viewport = self._track_viewport()
            painter.drawLine(x, round(viewport.top()), x, round(viewport.bottom()))
            label = target['label'] if self._drag and self._drag[1]=='roll' else f"吸附：{target['label']} {_format_ms(target['time'])}  · Alt 临时关闭"
            font = painter.font(); font.setPointSize(10); painter.setFont(font)
            width = min(self._content_right()-self.TRACK_HEADER_WIDTH, QFontMetrics(font).horizontalAdvance(label)+20)
            left = max(self.TRACK_HEADER_WIDTH, min(x+8, self._content_right()-width))
            rect = QRectF(left, viewport.top()+30, width, 28)
            painter.fillRect(rect, QColor(palette.background))
            painter.setPen(QColor(palette.clip_text))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()

    def _grid_spans(self):
        """(top, bottom) of the canvas outside the video lanes, where the grid is drawn with the ruler."""
        spans, top, bottom = [], self.RULER_HEIGHT, self._canvas_bottom()
        for rect in sorted(self._video_track_rects().values(), key=lambda rect: rect.top()):
            spans.append((top, min(bottom, rect.top())))
            top = max(top, rect.bottom())
        return [(first, last) for first, last in (*spans, (top, bottom)) if last > first]

    def _paint_lane_grid(self, painter, palette):
        """The major grid lines of the video lanes, before their clips are painted over them."""
        rects = self._video_track_rects().values()
        left, right = self.TRACK_HEADER_WIDTH, self._content_right()
        major, _minor = adaptive_timeline_ticks(self.visible_duration_ms, max(1, right - left))
        tick = int(self.visible_start_ms // major) * major
        last = min(self._duration_ms(), self.visible_start_ms + self.visible_duration_ms)
        color = QColor(palette.grid_major)
        while tick <= last:
            x = round(self._time_to_x(tick))
            if left <= x <= right:
                for rect in rects:
                    top = max(self.RULER_HEIGHT, rect.top())
                    if rect.bottom() > top:
                        painter.fillRect(QRectF(x - 0.5, top, 1, rect.bottom() - top), color)
            tick += major

    def _count_paint_item(self, kind, count=1, *, bounds=None):
        if bounds is not None and (bounds.bottom() <= self.RULER_HEIGHT or bounds.top() >= self.height()):
            return False
        stats = getattr(self, '_paint_item_counts', None)
        if stats is not None:
            stats[kind] = stats.get(kind, 0) + count
            return True
        return False

    def _paint_timeline_contents(self, painter, event, palette, *, timing_only=False, media_partition=False):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(palette.background))
        painter.fillRect(
            QRectF(0, 0, self.TRACK_HEADER_WIDTH, self._canvas_bottom()),
            QColor(palette.header),
        )
        # A static patch (timeline_static_damage) skips what it cannot reach.
        patch = self._static_patch_rect
        hit = self._patch_intersects
        in_header = not timing_only and self._patch_needs_headers()
        if in_header:
            self._paint_header_cards(painter, palette)
        painter.fillRect(
            QRectF(self.TRACK_HEADER_WIDTH, 0, self._content_right() - self.TRACK_HEADER_WIDTH, self.RULER_HEIGHT),
            QColor(palette.ruler),
        )
        speaker_rects, translation_rect, waveform_rect, row_rects = self._row_layout()
        track_viewport = self._track_viewport()
        sequence = sequence_of(self.project) if self.project and not timing_only else None
        sequence_runtime = runtime_of(self.project) if self.project and not timing_only else None
        overscan = max(1_000, int(self.visible_duration_ms * 0.02))
        visible_start = max(0, int(self.visible_start_ms) - overscan)
        visible_end = int(self.visible_start_ms + self.visible_duration_ms) + overscan
        video_rect = self._video_tracks_rect()
        # Under the clips: a grid line over a picture would read as a cut in it.
        if not timing_only and hit(video_rect):
            self._paint_lane_grid(painter, palette)
        if sequence is not None and not timing_only and media_partition != "audio":
            if hit(video_rect):
                self._paint_video_lanes(
                    painter,
                    palette,
                    sequence=sequence,
                    visible_segments=sequence_runtime.visible_segments(visible_start, visible_end),
                )
            candidate_rect = self._candidate_lane_rect()
            if candidate_rect is not None and hit(candidate_rect):
                def map_candidate_source(source_ms: int):
                    segment = sequence_runtime.segment_for_source(source_ms)
                    if segment is None:
                        return None
                    return source_to_timeline(sequence, source_ms, segment=segment)

                paint_candidate_lane(
                    painter,
                    sequence,
                    palette,
                    candidate_rect,
                    self.TRACK_HEADER_WIDTH,
                    self._content_right(),
                    self._time_to_x,
                    map_candidate_source,
                    sequence_runtime.visible_candidates(visible_start, visible_end),
                )
            if hit(QRectF(0, 0, self.width(), self.RULER_HEIGHT)):
                paint_markers(
                    painter,
                    sequence,
                    palette,
                    self.RULER_HEIGHT,
                    self._time_to_x,
                    self.TRACK_HEADER_WIDTH,
                    self._content_right(),
                    sequence_runtime.visible_markers(visible_start, visible_end),
                )
            if self.sound_events_visible:
                from .studio_sound_events import paint

                paint(self, painter, visible_start, visible_end)

        dirty_rect = event.region().boundingRect()
        if (
            sequence is not None
            and self._static_patch_rect is None
            and not dirty_rect.isEmpty()
            and dirty_rect.top() >= round(video_rect.top())
            and dirty_rect.bottom() <= round(video_rect.bottom())
        ):
            # Razor/segment-selection invalidation is confined to the video
            # lanes. Avoid rebuilding cue text layouts and reading/drawing
            # waveform LODs — but the lanes themselves (clips + headers) must
            # be repainted, or the invalidated region erases them.
            # 四十八轮（用户实测"划过依旧消失"）：音频行 A2 夹在 V2/V1 视频泳道
            # 之间——联合矩形天然包含 A2，悬停 A2 的 solo/master 图标命中的正是
            # 本路径；此前只补画视频轨，A2 图标被背景清除后无人补画（用户截图
            # 实证：muted 在、solo+皇冠消失）。音频轨头必须一起补画。
            self._paint_linked_audio_tracks(painter, palette)
            if self._puppets_open and not timing_only:
                self.puppet_rows.paint(painter, palette)
            x = self._time_to_x(self.playhead_ms)
            painter.setClipRect(QRectF(self.TRACK_HEADER_WIDTH, video_rect.top(),
                                       max(1, self._content_right() - self.TRACK_HEADER_WIDTH),
                                       video_rect.height()))
            painter.setPen(QPen(QColor(palette.playhead), 1.5))
            painter.drawLine(round(x), round(video_rect.top()), round(x), round(video_rect.bottom()))
            return

        if (
            self._static_patch_rect is None
            and not dirty_rect.isEmpty()
            and dirty_rect.right() < self.TRACK_HEADER_WIDTH
            and dirty_rect.top() >= self.RULER_HEIGHT
        ):
            # Hover/focus invalidation in track controls must never traverse
            # thousands of visible cue blocks. The header background was
            # cleared above; repaint only the affected control icons.
            # Linked-audio controls share this custom-painted header. They
            # must be redrawn after the background clear or hover erases them.
            # 2026-09-06（四图反馈·图二）：视频轨头图标同在此列——此前 V1/V2
            # 轨道头图标在悬停/选中触发的局部重绘中被清空后无人补画，
            # 用户看到"划过图标就消失"。
            self._paint_linked_audio_tracks(painter, palette)
            self._paint_video_lane_headers(painter, palette, QRect(dirty_rect))
            for kind, key, rect in row_rects:
                if not rect.intersects(QRectF(dirty_rect)):
                    continue
                self._paint_subtitle_header_buttons(painter, palette, kind, key, rect)
            return

        for index, (kind, _key, rect) in enumerate(row_rects):
            visible_rect = rect.intersected(track_viewport)
            if visible_rect.isEmpty():
                continue
            background = QColor(palette.track_background if index % 2 == 0 else palette.track_alternate)
            if kind != "speaker":
                background = QColor(palette.background)
            painter.fillRect(
                QRectF(self.TRACK_HEADER_WIDTH, visible_rect.top(), self._content_right() - self.TRACK_HEADER_WIDTH, visible_rect.height()),
                background,
            )
        if translation_rect:
            visible_translation = translation_rect.intersected(track_viewport)
            painter.fillRect(
                QRectF(self.TRACK_HEADER_WIDTH, visible_translation.top(), self._content_right() - self.TRACK_HEADER_WIDTH, visible_translation.height()),
                mix(palette.track_background, palette.translation_clip, 0.3),
            )
        if self.audio_layers_visible and not timing_only:
            painter.fillRect(
                QRectF(self.TRACK_HEADER_WIDTH, waveform_rect.top(), self._content_right() - self.TRACK_HEADER_WIDTH, waveform_rect.height()),
                QColor(palette.background),
            )

        content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        major_ms, minor_ms = adaptive_timeline_ticks(self.visible_duration_ms, content_width)
        first_tick = max(0, (self.visible_start_ms // minor_ms) * minor_ms)
        last_tick = min(self._duration_ms(), self.visible_start_ms + self.visible_duration_ms)
        if patch is not None and not in_header and patch.top() >= self.RULER_HEIGHT:
            # Below the ruler only the major grid lines reach the patch.
            first_tick = max(first_tick, (self._x_to_time(patch.left() - 2) // minor_ms) * minor_ms)
            last_tick = min(last_tick, self._x_to_time(patch.right() + 2) + minor_ms)
        tick = first_tick
        last_label_right = -10_000
        # 2026-12-07: the first tick can sit left of the view; keep its grid
        # line out of the track headers (labels are clamped right of them).
        painter.save()
        painter.setClipRect(QRectF(self.TRACK_HEADER_WIDTH, 0, content_width, self._canvas_bottom() + 1),
                            Qt.ClipOperation.IntersectClip)
        # One set of pens for every tick: building them took 5 ms of a repaint.
        major_pen, minor_pen = QPen(QColor(palette.grid_major), 1), QPen(QColor(palette.grid_minor), 1)
        time_label, label_fill = QColor(palette.time_label), mix(palette.ruler, palette.header_hover, 0.32)
        ruler, tick_right = self.RULER_HEIGHT, self._content_right()
        spans = self._grid_spans()
        font = painter.font()
        font.setPointSize(9)
        painter.setFont(font)
        label_metrics = painter.fontMetrics()
        draw_ruler = not timing_only and (patch is None or patch.top() < ruler + 1)
        device = painter.device()
        dpi = device.logicalDpiX(), device.logicalDpiY(), device.devicePixelRatioF()
        label_key = font.key(), dpi
        if getattr(self, '_tick_label_key', None) != label_key:
            self._tick_label_key = label_key
            self._tick_label_widths = {}
        widths = self._tick_label_widths
        while tick <= last_tick:
            x = self.TRACK_HEADER_WIDTH + (tick - self.visible_start_ms) * content_width / max(1, self.visible_duration_ms)
            is_major = tick % major_ms == 0
            if is_major:
                if draw_ruler:
                    painter.setPen(major_pen)
                    painter.drawLine(round(x), ruler - 10, round(x), ruler)
                for top, bottom in spans:
                    painter.fillRect(QRectF(round(x) - 0.5, top, 1, bottom - top), major_pen.color())
                if not draw_ruler:
                    tick += minor_ms
                    continue
                label = format_timeline_ruler_label(tick, major_ms)
                label_width = widths.get(label)
                if label_width is None:
                    if len(widths) >= 512:
                        widths.clear()
                    label_width = widths[label] = label_metrics.horizontalAdvance(label) + 10
                label_left = round(x - label_width / 2)
                label_left = max(self.TRACK_HEADER_WIDTH + 2, min(tick_right - label_width - 2, label_left))
                if label_left >= last_label_right + 8:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(label_fill)
                    painter.drawRoundedRect(QRectF(label_left, 2, label_width, 21), 3, 3)
                    painter.setPen(time_label)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawText(
                        QRectF(label_left, 3, label_width, 20),
                        Qt.AlignmentFlag.AlignCenter,
                        label,
                    )
                    last_label_right = label_left + label_width
            elif draw_ruler:
                painter.setPen(minor_pen)
                painter.drawLine(round(x), ruler - 5, round(x), ruler)
            tick += minor_ms
        painter.restore()

        painter.setPen(QPen(mix(palette.grid_minor, palette.background, 0.4), 1))
        for rect in [*(row[2] for row in row_rects), *([translation_rect] if translation_rect else []), waveform_rect]:
            if 0 <= rect.bottom() <= self._canvas_bottom():
                painter.drawLine(0, round(rect.bottom()), self._content_right(), round(rect.bottom()))
        painter.drawLine(self.TRACK_HEADER_WIDTH, 0, self.TRACK_HEADER_WIDTH, self._canvas_bottom())
        if patch is not None and patch.bottom() <= ruler and not in_header:
            return  # keep the divider and any row edge sharing the ruler's first pixel
        if self._puppets_open and not timing_only and media_partition != "audio":
            self.puppet_rows.paint(painter, palette)        # over the grid: a line must not cut a key in two

        if media_partition == "pinned":
            self._paint_track_overlays(painter, palette, timing_only=False)
            return

        if patch is not None and not hit(track_viewport):
            self._paint_track_overlays(painter, palette, timing_only=timing_only)
            return

        painter.save()
        painter.setClipRect(track_viewport,Qt.ClipOperation.IntersectClip)
        if media_partition:
            painter.restore()
            self._paint_linked_audio_tracks(painter, palette)
            self._paint_media_boundaries(painter, palette)
            self._paint_selection_feedback(painter, palette, media=False)
            self._paint_transitions(painter,palette)
            return
        paint_rects = list(event.region())
        content_rects = [
            rect for rect in paint_rects
            if rect.right() >= self.TRACK_HEADER_WIDTH
            and rect.intersects(track_viewport.toAlignedRect())
        ]
        # The painter consumes immutable render rows directly. Only a live
        # timing draft needs the editable interval overlay used by hit testing.
        tree = None if self._timing_preview else getattr(self, '_caption_tree', None)
        if content_rects and all(rect.width() < self.width() * 0.6 for rect in content_rects):
            visible_cues = []
            seen_cues: set[str] = set()
            query = tree.query_range if tree is not None else self._cues_intersecting
            for rect in content_rects:
                start_ms = self._x_to_time(max(self.TRACK_HEADER_WIDTH, rect.left() - 4))
                end_ms = self._x_to_time(min(self._content_right(), rect.right() + 4)) + 1
                for cue in query(start_ms, end_ms):
                    if cue.id not in seen_cues:
                        seen_cues.add(cue.id)
                        visible_cues.append(cue)
        elif tree is not None:
            # Preserve the dense overview's overscan and the normal viewport's
            # half-open edges, including a fractional origin after a pan.
            start = int(self.visible_start_ms)
            end = int(self.visible_start_ms + self.visible_duration_ms)
            limit = max(1_200, content_width * 2)
            if len(tree) > limit:
                rows = list(tree.query_range(visible_start, visible_end))
                visible_cues = rows if len(rows) > limit else [
                    row for row in rows if row.start_ms < end and row.end_ms > start
                ]
            else:
                visible_cues = list(tree.query_range(start, end))
        else:
            visible_cues = self.visible_cues()
        # One coordinate transform per paint. Dense ranges and translations
        # must not cross the Python/Qt geometry boundary for every cue edge.
        header_width = self.TRACK_HEADER_WIDTH
        content_right = self._content_right()
        view_start = self.visible_start_ms
        view_duration = max(1, self.visible_duration_ms)
        to_x = lambda ms: header_width + (ms - view_start) * content_width / view_duration
        # At multi-hour overview scale thousands of cues collapse onto fewer
        # horizontal pixels.  Running font measurement and rounded-rect text
        # layout for every sub-pixel cue makes an otherwise harmless expose or
        # focus repaint block the GUI for close to a second.  Preserve the
        # ordinary editable rendering path, but coalesce dense overview cues
        # into pixel spans (selected cues are painted again below).
        dense_cue_overview = len(visible_cues) > max(1_200, content_width * 2)
        if self._static_patch_rect is None:
            self._paint_item_counts['dense_cue_overview'] = dense_cue_overview
        visible_by_speaker: dict[str, list[StudioCue]] = {}
        dense_spans_by_speaker: dict[str, tuple[tuple[int, int], ...]] = {}
        dense_selected_by_speaker: dict[str, list[StudioCue]] = {}
        dense_all_selected = self.selection_scope.mode == SelectionMode.ALL
        if dense_cue_overview:
            span_key = (
                int(self.visible_start_ms), int(self.visible_duration_ms),
                int(self._content_right()), tuple(self._speaker_ids),
            )
            dense_spans_by_speaker = self._dense_cue_span_cache.get(span_key, {})
            if not dense_spans_by_speaker:
                grouped: dict[str, list[StudioCue]] = {}
                for cue in visible_cues:
                    grouped.setdefault(cue.speaker_id, []).append(cue)
                built: dict[str, tuple[tuple[int, int], ...]] = {}
                for speaker_id, cues in grouped.items():
                    spans: list[tuple[int, int]] = []
                    for cue in cues:
                        left = max(header_width, round(to_x(cue.start_ms)))
                        right = min(content_right, round(to_x(cue.end_ms)))
                        if right < header_width or left > content_right:
                            continue
                        right = max(left + 1, right)
                        if spans and left <= spans[-1][1] + 1:
                            spans[-1] = (spans[-1][0], max(spans[-1][1], right))
                        else:
                            spans.append((left, right))
                    built[speaker_id] = tuple(spans)
                dense_spans_by_speaker = built
                self._dense_cue_span_cache[span_key] = built
                while len(self._dense_cue_span_cache) > 8:
                    self._dense_cue_span_cache.pop(next(iter(self._dense_cue_span_cache)))
            if self.selection_scope.mode in {
                SelectionMode.EMPTY,
                SelectionMode.EXPLICIT_IDS,
            }:
                selected_ids = set(self.selection_scope.explicit_ids)
                if self.selected_id:
                    selected_ids.add(self.selected_id)
                for cue_id in selected_ids:
                    cue = self._timeline_cue_by_id.get(cue_id)
                    if (
                        cue is not None
                        and cue.end_ms > visible_start
                        and cue.start_ms < visible_end
                    ):
                        dense_selected_by_speaker.setdefault(cue.speaker_id, []).append(cue)
            elif not dense_all_selected:
                for cue in visible_cues:
                    if self._cue_is_selected(cue):
                        dense_selected_by_speaker.setdefault(cue.speaker_id, []).append(cue)
        else:
            for cue in visible_cues:
                speaker_id = (
                    self._drag_speaker_preview
                    if self._drag and cue.id == self._drag[0] and self._drag_speaker_preview
                    else cue.speaker_id
                )
                visible_by_speaker.setdefault(speaker_id, []).append(cue)
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        # Per-paint constants for the cue loop. ``to_x`` is _time_to_x with
        # the same arithmetic (identical floats), minus two Qt size calls per
        # cue edge; fonts/metrics depend only on row height and a width bucket.
        multi_border = QColor(palette.clip_multi_border)
        selected_border = QColor(palette.clip_selected_border)
        selected_glow = rgba_color(palette.clip_selected_glow)
        clip_text = QColor(palette.clip_text)
        text_fonts = {}
        labels = self._text_layout_cache
        collapsed_members = set(self._group_members) if self._group_collapsed() else set()
        for kind, _key, rect in row_rects:
            if kind != "speaker" and in_header:
                self._paint_group_header(painter, palette, kind, rect)
        letter_index = {key: position for position, key in enumerate(self._speaker_ids)}
        for speaker_id, rect in speaker_rects.items():
            if not rect.intersects(track_viewport) or not hit(rect):
                continue
            index = letter_index.get(speaker_id, 0)
            color = _speaker_color(self.project, speaker_id, palette)
            name = _speaker_name(self.project, speaker_id)
            # Members of the collapsed secondary group share its row: no own
            # header; their lines keep the speaker colour, sit in sub-lanes
            # and carry the speaker name in the label.
            grouped = speaker_id in collapsed_members
            if not grouped and in_header:
                # 2026-11-23 (header draft B): the card's rail carries the
                # speaker colour; [A] tag + name at the shared header size.
                x = paint_track_tag(painter, palette, letters[index % len(letters)], CONTENT_LEFT, rect.center().y()) + 7
                imported = self.project.generation_metadata.get("subtitle_imports", {}).get("tracks", {}).get(speaker_id)
                if imported and " · " in name and rect.height() >= 34:
                    title, language = name.split(" · ", 1)
                    paint_track_title(painter, palette, x, CONTROL_LEFT - 6, rect, title, second_line=language)
                else:
                    paint_track_title(painter, palette, x, CONTROL_LEFT - 6, rect, name)
                # Later cue drawing inherits the painter font, as before.
                name_font = painter.font()
                name_font.setPointSize(14 if rect.height() < 84 else 16)
                weighted_font(name_font, 400)
                painter.setFont(name_font)
                self._paint_subtitle_header_buttons(painter, palette, "speaker", speaker_id, rect)
            if speaker_id in self.hidden_speakers or (self.project and not
                    self.project.studio_state.get('subtitle_track_visibility', {}).get('speaker:'+speaker_id, True)) or (self.project and
                    not self.project.studio_state.get('subtitle_track_visibility', {}).get('@secondary', True)
                    and speaker_id in self._group_members):
                continue
            if dense_cue_overview:
                painter.setPen(QPen(
                    QColor(palette.clip_selected_border) if dense_all_selected else palette.clip_border(color),
                    2.0 if dense_all_selected else 1.0,
                ))
                painter.setBrush(palette.clip_fill(color, dense_all_selected))
                for left, right in dense_spans_by_speaker.get(speaker_id, ()):
                    self._count_paint_item('dense_cue_spans', bounds=rect.adjusted(0, 7, 0, -7))
                    painter.drawRect(
                        QRectF(
                            left,
                            rect.top() + 7,
                            max(1, right - left),
                            rect.height() - 14,
                        )
                    )
                selected = dense_selected_by_speaker.get(speaker_id, ())
                painter.setPen(QPen(QColor(palette.clip_selected_border), 2.0))
                painter.setBrush(palette.clip_fill(color, True))
                for cue in selected:
                    self._count_paint_item('cue_items', bounds=rect.adjusted(0, 5, 0, -5))
                    left = max(header_width, to_x(cue.start_ms))
                    right = min(content_right, to_x(cue.end_ms))
                    painter.drawRect(
                        QRectF(
                            left,
                            rect.top() + 5,
                            max(3.0, right - left),
                            rect.height() - 10,
                        )
                    )
                continue
            border = palette.clip_border(color)
            fill_normal = palette.clip_fill(color, False)
            fill_selected = palette.clip_fill(color, True)
            stripe = color.darker(112)
            aliased = False  # narrow cues are drawn as crisp rects, in runs
            narrow_rects = []
            narrow_selected = None
            narrow_pens = {False: QPen(border, 1), True: QPen(multi_border, 1)}
            block_pens = {False: QPen(border, 1.2), True: QPen(multi_border, 1.6)}
            def flush_narrow():
                if narrow_rects:
                    painter.setPen(narrow_pens[narrow_selected])
                    painter.setBrush(fill_normal)
                    painter.drawRects(narrow_rects)
                    narrow_rects.clear()
            for cue in visible_by_speaker.get(speaker_id, ()):
                left = to_x(cue.start_ms)
                right = to_x(cue.end_ms)
                if right < header_width or left > content_right:
                    continue
                clipped_left = max(header_width, left)
                clipped_right = min(content_right, right)
                band = self._cue_band(cue, rect) if grouped else rect
                block = QRectF(clipped_left, band.top() + 7, max(4, clipped_right - clipped_left), band.height() - 14)
                self._count_paint_item('cue_items', bounds=block)
                selected = cue.id == self.selected_id
                multi_selected = self.selection_scope.contains(
                    cue.id,
                    row=self._timeline_row_by_id.get(cue.id) if self.selection_scope.mode == SelectionMode.ROW_RANGE else None,
                )
                # At a ten-minute scale most cues are only 4–12 pixels wide.
                # Text shaping, rounded corners and the inset stripe have no
                # visible information at that size; hit testing stays indexed.
                if block.width() < 24 and not selected:
                    if narrow_selected != multi_selected:
                        flush_narrow()
                        narrow_selected = multi_selected
                    if not aliased:
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                        aliased = True
                    narrow_rects.append(block)
                    continue
                flush_narrow()
                if aliased:
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    aliased = False
                fill = fill_selected if selected else fill_normal
                if selected:
                    painter.setPen(QPen(selected_border, 3.0))
                    painter.setBrush(selected_glow)
                    painter.drawRoundedRect(block.adjusted(-2, -2, 2, 2), 6, 6)
                    painter.setBrush(fill)
                else:
                    painter.setPen(block_pens[bool(multi_selected)])
                painter.setBrush(fill)
                painter.drawRoundedRect(block, 5, 5)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(stripe)
                painter.drawRoundedRect(QRectF(block.left() + 1, block.top() + 1, 3, block.height() - 2), 1.5, 1.5)
                painter.setPen(clip_text)
                available = max(8, int(block.width()) - 26)
                inner = block.adjusted(11, 4, -8, -4)
                row_height = band.height()
                body = self._caption_display_text(cue,cue.text)
                text = f"{name}｜{body}" if grouped else body
                font_key = (round(row_height), float(block.width()) >= 260)
                if font_key not in text_fonts:
                    font = self._timeline_text_font(round(row_height), block.width())
                    metrics = QFontMetrics(font, device)
                    text_fonts[font_key] = (font, metrics, font.key(), _blank_line_edge(metrics))
                font, metrics, font_name, blank = text_fonts[font_key]
                painter.setFont(font)
                if available < 36:
                    max_lines = 1
                elif available < 96 or row_height < 58:
                    max_lines = 1
                elif row_height < 100:
                    max_lines = 2
                else:
                    max_lines = 3
                # Centred, so a cue reads the same wherever it sits on screen
                # (2026-10-10 user feedback: left-aligned text drifted away).
                # Not clipped: ``fits`` below keeps every glyph inside the block. The clip cut
                # through the second line when only its blank edge did not fit (2026-12-31).
                flags = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignHCenter
                            | Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextDontClip)
                if available < 28:
                    label = ""
                else:
                    # Shaping/eliding the same text in the same box gives the
                    # same label; only edge cues change width while following.
                    inner_box = inner.toRect()
                    label_key = (cue.id, text, font_name, inner_box.width(), inner_box.height(),
                                 inner.height(), max_lines, available, dpi)
                    entry = labels.get(cue.id)
                    label = entry[1] if entry and entry[0] == label_key else None
                    if label is None:
                        self._text_layout_misses += 1
                        def fits(words):
                            box = metrics.boundingRect(inner_box, flags, words)
                            return box.height() - 2 * blank <= block.height() - 4 and box.width() <= inner.width()
                        label = text
                        if max_lines == 1 or not fits(text):
                            # Wrapping wastes the end of a line: what fills two lines by width may need three.
                            for lines in range(max_lines, 0, -1):
                                label = metrics.elidedText(
                                    text.replace("\n", " "),
                                    Qt.TextElideMode.ElideRight,
                                    available * lines,
                                )
                                if lines == 1 or fits(label):
                                    break
                        if entry is None and len(labels) >= 4096:
                            labels.pop(next(iter(labels)))
                        labels[cue.id] = (label_key, label)
                    else:
                        self._text_layout_hits += 1
                painter.drawText(inner, flags, label)
                self._paint_acoustic_span(painter, cue, block, color, to_x)
                if (self.word_times_visible or self.uncertain_edges_visible) and cue.id == self.selected_id:
                    self._paint_timing_markers(painter, cue, block, color, to_x)
                if selected and block.width() >= 32 and (self._resize_hover and self._resize_hover[0] == cue.id):
                    painter.setPen(QPen(QColor(palette.handle_dot_border), 1))
                    painter.setBrush(QColor(palette.handle_dot_fill))
                    for handle_x in (block.left(), block.right()):
                        painter.drawEllipse(QRectF(handle_x - 3, block.center().y() - 5, 6, 10))
            flush_narrow()
            if aliased:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if translation_rect and translation_rect.intersects(track_viewport) and hit(translation_rect):
            # Read only when the row is drawn: on a 10,000-line project the
            # first read after an undo decodes every translation (2026-12-06).
            from ..projects.document_read import read_value
            translations = read_value(self.project,'generation_metadata','translations',{})
            # 2026-12-07: this font used to be whatever the last cue block had
            # left on the painter, so it depended on which cues were drawn.
            row_heights = [rect.height() / (max(1, self._group_lane_count) if key in collapsed_members else 1)
                           for key, rect in speaker_rects.items() if rect.intersects(track_viewport)]
            translation_font = self._timeline_text_font(round(row_heights[-1] if row_heights else translation_rect.height()))
            weighted_font(translation_font, 400)
            painter.setFont(translation_font)
            if in_header:
                paint_track_title(painter, palette, CONTENT_LEFT, CONTROL_LEFT - 6, translation_rect, str(tr("翻译")))
                from ..caption_style.subtitle_visibility import translation_key
                key=translation_key(self.project)
                hidden=not self.project.studio_state.get('subtitle_track_visibility',{}).get(key,True)
                paint_button(painter,palette,'subtitle','visibility',translation_rect,
                             'fa5s.eye-slash' if hidden else 'fa5s.eye',active=hidden,pill_slots=1)
            if isinstance(translations, dict):
                # The translation eye depends on the speaker only: ask once
                # per speaker (2026-12-07: 10,000 asks took 0.5 s at full view).
                eyes = {}
                def translation_visible(cue):
                    eye = eyes.get(cue.speaker_id)
                    if eye is None:
                        eye = eyes[cue.speaker_id] = bool(self._subtitle_cue_visible(cue, 'translation'))
                    return eye
                translation_cues = [cue for cue in visible_cues if translation_visible(cue)]
                if dense_cue_overview:
                    # At six-hour scale text is subpixel. Union pixel spans;
                    # exact intervals and hit testing remain unchanged.
                    spans = {False: [], True: []}
                    for cue in translation_cues:
                        if not translations.get(cue.id) and cue.id != self.selected_id:
                            continue
                        selected = self.active_subtitle_layer == 'translation' and cue.id in self.translation_selected_ids
                        left = max(header_width, int(to_x(cue.start_ms)))
                        right = min(content_right, max(left+1, ceil(to_x(cue.end_ms))))
                        if right <= left:
                            continue
                        group = spans[selected]
                        if group and left <= group[-1][1]+1:
                            group[-1] = (group[-1][0], max(group[-1][1], right))
                        else:
                            group.append((left, right))
                    for selected, group in spans.items():
                        painter.setPen(QPen(QColor(palette.inline_editor_border if selected else palette.translation_clip_border), 2 if selected else 1))
                        painter.setBrush(QColor(palette.translation_clip))
                        for left, right in group:
                            block = QRectF(left, translation_rect.top()+6, right-left, translation_rect.height()-12)
                            self._count_paint_item('dense_translation_spans', bounds=block)
                            painter.drawRect(block)
                    translation_cues = ()
                translation_metrics = QFontMetrics(translation_font, device)
                elided, font_name = self.__dict__.setdefault('_translation_labels', {}), translation_font.key()
                narrow_translations = []
                translation_pen = QPen(QColor(palette.translation_clip_border), 1)
                translation_brush = QColor(palette.translation_clip)
                translation_text = QColor(palette.translation_clip_text)
                def flush_translations():
                    if narrow_translations:
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                        painter.setPen(translation_pen)
                        painter.setBrush(translation_brush)
                        painter.drawRects(narrow_translations)
                        narrow_translations.clear()
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                for cue in translation_cues:
                    text = str(translations.get(cue.id, "") or "")
                    selected = self.active_subtitle_layer == "translation" and cue.id in self.translation_selected_ids
                    left = max(header_width, to_x(cue.start_ms))
                    right = min(content_right, to_x(cue.end_ms))
                    # A narrow block shows no text. Punctuation styling never
                    # empties a line with a letter or digit in it, so do not
                    # ask for the display text (0.3 s for 4,000 cues).
                    if right - left >= 24 or selected or not any(map(str.isalnum, text)):
                        text = self._caption_display_text(cue, text, True)
                    placeholder = not text
                    if placeholder and cue.id != self.selected_id:
                        continue
                    if placeholder:
                        text = str(tr("＋ 添加译文"))
                    if right <= header_width or left >= content_right:
                        continue
                    block = QRectF(left, translation_rect.top() + 6, max(4, right - left), translation_rect.height() - 12)
                    self._count_paint_item('translation_items', bounds=block)
                    if block.width() < 24 and not selected and not placeholder:
                        narrow_translations.append(block)
                        continue
                    flush_translations()
                    if selected or placeholder:
                        border = QPen(QColor(palette.inline_editor_border if selected else palette.translation_clip_border), 2 if selected else 1)
                        if placeholder:
                            border.setStyle(Qt.PenStyle.DashLine)
                        painter.setPen(border)
                    else:
                        painter.setPen(translation_pen)
                    painter.setBrush(translation_brush)
                    painter.drawRoundedRect(block, 5, 5)
                    painter.setPen(translation_text)
                    if block.width() >= 32:
                        label_key = text, int(block.width()) - 16, font_name, dpi
                        label = elided.get(label_key)
                        if label is None:
                            if len(elided) >= 4096:
                                elided.clear()
                            label = elided[label_key] = translation_metrics.elidedText(text, Qt.TextElideMode.ElideRight, label_key[1])
                        painter.drawText(block.adjusted(8, 2, -6, -2), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextSingleLine, label)
                flush_translations()

        painter.restore()

        self._paint_track_overlays(painter, palette, timing_only=timing_only)

    def _paint_track_overlays(self, painter, palette, *, timing_only):
        media = None
        if self._static_patch_rect is not None:
            media = QRectF()
            for rect in (*self._video_track_rects().values(), *self._audio_track_rects().values()):
                media = rect if media.isEmpty() else media.united(rect)
        if not timing_only and (media is None or self._patch_intersects(media)):
            # The audio cut knots can extend above the lane. A patch on
            # a higher video track cannot reach them or any waveform.
            if media is None or any(self._patch_intersects(rect.adjusted(0, -12, 0, 12))
                                    for rect in self._audio_track_rects().values()):
                self._paint_linked_audio_tracks(painter, palette)
            self._paint_media_boundaries(painter, palette)
        self._paint_selection_feedback(painter, palette, media=False)
        if self._speaker_reorder_drag and self._speaker_reorder_drag.get("moved"):
            self._paint_speaker_reorder(painter, palette)
        if not timing_only and (media is None or self._patch_intersects(media)):
            self._paint_transitions(painter,palette)

    def _paint_marquee(self, painter, palette):
        painter.save()
        color = mix(QColor(palette.clip_selected_border), QColor("white"), .42)
        painter.setPen(QPen(color, 2.2, Qt.PenStyle.SolidLine))
        color.setAlpha(48)
        painter.setBrush(color)
        painter.drawRect(self._marquee_rect)
        painter.restore()

    def _paint_timing_guides(self,painter,palette):
        if self._drag and self._drag_preview:
            start, end = self._drag_preview
            painter.save()
            painter.setClipRect(QRect(self.TRACK_HEADER_WIDTH, 0,
                                     self._content_right()-self.TRACK_HEADER_WIDTH, self._canvas_bottom()))
            painter.setPen(QPen(QColor(palette.clip_selected_border), 1, Qt.PenStyle.DashLine))
            for time_ms in (start, end):
                x = round(self._time_to_x(time_ms))
                painter.drawLine(x, self.RULER_HEIGHT, x, self._canvas_bottom())
            label = f"{_format_ms(start)} → {_format_ms(end)}   {(end-start)/1000:.3f}s"
            font = painter.font(); font.setPointSize(10); painter.setFont(font)
            width = QFontMetrics(font).horizontalAdvance(label) + 20
            left = min(max(self.TRACK_HEADER_WIDTH, self._time_to_x(start)), self._content_right()-width)
            rect = QRectF(left, self.RULER_HEIGHT + 2, width, 26)
            painter.fillRect(rect, QColor(palette.background))
            painter.setPen(QColor(palette.clip_text))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
            painter.restore()

    def _paint_transport_cursor(self, painter, palette):
        # 2026-09-19：播放头竖线/标签必须裁剪在内容区（>= 轨头宽）。
        # 播放头在视口左侧之外（手动滚动、跟随关闭）时 _time_to_x 会给出
        # 落在轨头列内的 x，未裁剪的竖线会画到 S01/V1/A1 控制区之上。
        content_left = self.TRACK_HEADER_WIDTH
        content_width = max(1, self._content_right() - content_left)
        painter.save()
        painter.setClipRect(QRectF(content_left, 0, content_width, self._canvas_bottom()))
        x = self._time_to_x(self.playhead_ms)
        painter.setPen(QPen(QColor(palette.playhead), 1.5))
        # Keep subpixel coverage. At a 150 s viewport, rounding the logical x
        # held this line still for ~110 ms even though the overlay painted at
        # the clock cadence (and jumps were larger on scaled displays).
        painter.drawLine(QPointF(x, 0), QPointF(x, self._canvas_bottom()))
        playhead_label = format_timeline_timecode(self.playhead_ms)
        label_left, label_width = self._playhead_label_bounds(x, self.playhead_ms)
        label_rect = QRectF(label_left, 4, label_width, 23)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.playhead))
        painter.drawRoundedRect(label_rect, 4, 4)
        painter.setPen(QColor(palette.playhead_label_text))
        label_font = painter.font()
        weighted_font(label_font, 700)
        label_font.setPointSize(8)
        painter.setFont(label_font)
        painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, playhead_label)
        painter.restore()
        self._playhead_paint = dict(monotonic=perf_counter(), project_ms=int(self.playhead_ms),
            x=round(x, 3), dpr=self.devicePixelRatioF(), visible=self.isVisible(),
            updates_enabled=self.updatesEnabled(), count=getattr(self, '_playhead_paint_count', 0)+1)
        self._playhead_paint_count=self._playhead_paint['count']

    def _caption_display_text(self, cue, text, translation=False):
        p=self.project
        if p is None: return text
        # The document cannot change during a paint: read its display mode once per paint.
        frame=getattr(self,'_paint_geometry_cache',None)
        shared=frame.get('caption_text') if frame is not None else None
        if shared is None:
            state=read_fields(p,'studio_state')
            shared=(state,read_fields(p,'generation_metadata'),mode_from_state(state),math_enabled(p),
                    protected_terms_of(p),project_language(p) or '')
            if frame is not None:frame['caption_text']=shared
            context=id(p),shared[4],shared[5]
            if self.__dict__.get('_caption_display_context')!=context:
                # The strings below depend on nothing else: an edit elsewhere keeps them.
                self._caption_display_context=context
                self._caption_display_strings={}
        state,metadata,mode,math,terms,language=shared
        if mode=='original' and not math and not any(c in text for c in '?!？！‼⁇⁈⁉'):return text
        manual=(translation_verbatim(state,metadata,cue.id) if translation else cue_verbatim(state,cue))
        if manual and not math and mode!='add':return text
        end_mark=translation or cue_end_mark(cue)
        key=(text,mode,math,manual,translation,end_mark)
        cache=self.__dict__.setdefault('_caption_display_strings',{})
        if key not in cache:
            opts=dict(math=math,verbatim=manual,protected_terms=terms)
            value=(style_translation(text,mode,**opts) if translation else
                   style_text(text,mode,language=language,end_mark=end_mark,**opts).text)
            if len(cache)>2048:cache.clear()
            cache[key]=value
        return cache[key]

    def acoustic_span_of(self, cue):
        """The caption's measured speech span (``timeline.acoustic_span``), cached per caption state."""
        cache = self.__dict__.setdefault("_acoustic_spans", {})
        key = cache_key(self.project, cue)
        if key not in cache:
            if len(cache) >= 8192:
                cache.clear()
            try:
                cache[key] = acoustic_span(self.project, cue)
            except Exception:  # noqa: BLE001 - a display hint must never break painting
                cache[key] = None
        return cache[key]

    def _paint_acoustic_span(self, painter, cue, block: QRectF, color: QColor, to_x) -> None:
        """A thin line under the caption: where its words were measured (2026-10-22, MFA plan step 5).

        The caption block is display time; this line is the sound. Solid when a
        second aligner or a pause confirmed both edges, faint otherwise.
        """
        if self.project is None or block.width() < 24:
            return
        span = self.acoustic_span_of(cue)
        if span is None:
            return
        left = max(block.left() - 40, to_x(span.start_ms))
        right = min(block.right() + 40, to_x(span.end_ms))
        if right - left < 2:
            return
        line = QColor(color.lighter(160))
        line.setAlpha(235 if span.confirmed else 110)
        pen = QPen(line, 2.0)
        if not span.confirmed:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.save()
        painter.setPen(pen)
        y = block.bottom() + 5.0  # below the selection glow (2 px + 3 px pen), inside the 7 px band margin
        painter.drawLine(QPointF(left, y), QPointF(right, y))
        painter.restore()

    def _paint_timing_markers(self, painter, cue, block, color, to_x):
        from ..recognition.word_timing_provenance import (
            ESTIMATED_TIME, UNVERIFIED_TIME, WEBSITE_ONSET, caption_word_clocks,
        )
        from ..timeline.acoustic_span import cache_key
        if self.project is None:
            return
        key = (id(self.project), cache_key(self.project, cue))
        if self._selection_timing_markers[0] != key:
            try:
                words = caption_word_clocks(self.project, cue)
            except (KeyError, TypeError, ValueError):
                words = ()
            self._selection_timing_markers = key, words
        words = self._selection_timing_markers[1]
        painter.save()
        tint = QColor(color.lighter(175))
        tint.setAlpha(200)
        if self.word_times_visible:
            painter.setPen(QPen(tint, 1))
            for word, clock in words:
                x = to_x(word.start_ms)
                if not block.left() <= x <= block.right():
                    continue
                height = 4 if clock.start == WEBSITE_ONSET else 6
                painter.drawLine(QPointF(x, block.bottom() - height), QPointF(x, block.bottom()))
        if self.uncertain_edges_visible:
            uncertain = {ESTIMATED_TIME, UNVERIFIED_TIME}
            for left in (True, False):
                if words and (words[0][1].start if left else words[-1][1].end) not in uncertain:
                    continue
                x = block.left() + 2 if left else block.right() - 2
                painter.setPen(QPen(tint, 1, Qt.PenStyle.DotLine))
                painter.drawLine(QPointF(x, block.top()), QPointF(x, block.bottom()))
        painter.restore()
