"""Timeline track geometry: lane heights, row rectangles and time/pixel mapping.

Part of ``WaveformTimeline`` (see ``studio_timeline.py``).
"""

from __future__ import annotations

from .studio_track_header import CONTROL_LEFT, button_rect
from functools import wraps
from PySide6.QtCore import QPoint, QRect, QRectF, QTimer
from PySide6.QtWidgets import QWidget
from ..timeline.studio_edit_sequence import sequence_of
from ..projects.studio_project import StudioCue
from .studio_video_track import CANDIDATE_LANE_HEIGHT, VIDEO_TRACK_HEIGHT


def _paint_geometry(method):
    """Reuse lane geometry within one paint or pointer sample.

    One paint can draw two widths: the layout is read for the widget first, then
    the picture is drawn wider (``_render_extra_px``). A subtitle viewport kept
    from the first clipped every caption at the widget's edge in the wider one,
    and that blank part scrolled into view (2026-12-31: half a caption).
    """
    @wraps(method)
    def cached(self):
        cache = getattr(self, '_paint_geometry_cache', None)
        if cache is None:
            cache = getattr(self, '_pointer_geometry_cache', None)
        if cache is None:
            return method(self)
        key = method.__name__, self._render_extra_px
        if key not in cache:
            cache[key] = method(self)
        return cache[key]
    return cached


def adaptive_timeline_ticks(
    visible_duration_ms: int,
    content_width: int,
    *,
    target_label_px: int = 92,
) -> tuple[int, int]:
    """Return readable major/minor tick intervals for any timeline scale."""
    candidates = (
        100, 200, 500, 1_000, 2_000, 5_000, 10_000, 15_000, 30_000,
        60_000, 120_000, 300_000, 600_000, 900_000, 1_800_000,
        3_600_000, 7_200_000,
    )
    width = max(1, int(content_width))
    minimum = max(1, int(visible_duration_ms)) * target_label_px / width
    major = next((item for item in candidates if item >= minimum), candidates[-1])
    minor = max(20, major // (5 if major / max(minimum, 1) >= 1.8 else 2))
    return major, minor


def format_timeline_ruler_label(milliseconds: int, major_ms: int) -> str:
    value = max(0, int(milliseconds))
    total_seconds, millis = divmod(value, 1000)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    if major_ms < 1000:
        return f"{minutes:02d}:{seconds:02d}.{millis:03d}"
    return f"{minutes:02d}:{seconds:02d}"


class TimelineGeometryMixin:
    # Puppet clips whose parts show as rows under their lane, {track id: clip
    # id}. ``timeline_puppet_rows`` puts itself and its own dict on the
    # timeline when the first puppet clip is drawn; with nothing open the
    # lanes ask nothing but whether this is empty.
    puppet_rows = None
    _puppets_open: dict = {}

    @_paint_geometry
    def _puppet_room(self) -> dict[str, int]:
        """Px of open puppet rows under each video lane."""
        return self.puppet_rows.room() if self._puppets_open else {}

    def _lanes_with_rows(self) -> dict[str, QRectF]:
        """``_video_track_rects`` down to the last puppet row of each lane."""
        rects = self._video_track_rects()
        if not self._puppets_open:
            return rects
        room = self._puppet_room()
        return {key: rect.adjusted(0, 0, 0, room.get(key, 0)) for key, rect in rects.items()}

    # ---------------------------------------------------- track heights (VIII)
    def _video_track_height(self) -> int:
        override = self._track_height_overrides.get("video")
        return int(override) if override else VIDEO_TRACK_HEIGHT

    def _audio_track_height(self) -> int:
        override = self._track_height_overrides.get("audio")
        return int(override) if override else self._auto_track_heights()[1]

    @_paint_geometry
    def _auto_track_heights(self) -> tuple[int, int]:
        """(subtitle, audio) lane heights when the user has not set one.

        2026-10-09 (M16, user): tracks sit right under the ruler instead of
        at the bottom of a tall empty area. Spare height first grows the
        waveform rows (36 → 72) so the waveform reads better, then steps the
        subtitle lanes up (52/68/84/96); the rest stays below the last lane.
        Explicit heights (drag / reset) always win and stay independent.
        """
        speakers, group_fixed = self._row_units()
        audio_rows = 0
        if self.audio_layers_visible:
            audio_rows = self._visible_audio_lane_count()
        video_rows = len(self.project.video_tracks) if self.project else 1
        fixed = video_rows * self._video_track_height() + group_fixed
        if self._candidate_lane_visible():
            fixed += CANDIDATE_LANE_HEIGHT
        if self._puppets_open:
            fixed += sum(self._puppet_room().values())
        translation = 44 if self.bilingual else 0
        audio_override = self._track_height_overrides.get("audio")
        subtitle_override = self._track_height_overrides.get("subtitle")
        audio = int(audio_override) if audio_override else self.AUDIO_TRACK_HEIGHT
        subtitle_base = int(subtitle_override) if subtitle_override else 52
        available = max(0, self._canvas_bottom() - self.RULER_HEIGHT)
        spare = available - fixed - translation - audio_rows * audio - speakers * subtitle_base
        if not audio_override and audio_rows and spare > 0:
            grow = min(self.AUDIO_TRACK_AUTO_MAX - self.AUDIO_TRACK_HEIGHT, int(spare * 0.5) // audio_rows)
            audio += grow
            spare -= grow * audio_rows
        if subtitle_override:
            return int(subtitle_override), audio
        per_track = subtitle_base + max(0, spare) // speakers
        if per_track >= 96:
            return 96, audio
        if per_track >= 84:
            return 84, audio
        if per_track >= 68:
            return 68, audio
        return 52, audio

    def track_heights(self) -> dict[str, int]:
        return dict(self._track_height_overrides)

    def set_track_heights(self, heights: dict) -> None:
        for kind in self.TRACK_HEIGHT_BOUNDS:
            value = heights.get(kind) if isinstance(heights, dict) else None
            if value:
                self._track_height_overrides[kind] = self._clamp_track_height(kind, int(value))
            else:
                self._track_height_overrides.pop(kind, None)
        self._apply_track_heights_changed()

    def set_track_height(self, kind: str, height: int) -> None:
        if kind not in self.TRACK_HEIGHT_BOUNDS:
            return
        clamped = self._clamp_track_height(kind, int(height))
        if self._track_height_overrides.get(kind) == clamped:
            return
        self._track_height_overrides[kind] = clamped
        self._apply_track_heights_changed()

    def _clamp_track_height(self, kind: str, height: int) -> int:
        minimum, maximum = self.TRACK_HEIGHT_BOUNDS[kind]
        return max(minimum, min(maximum, int(height)))

    def _reset_track_height_kind(self, kind: str = "") -> None:
        for key in ([kind] if kind else list(self.TRACK_HEIGHT_BOUNDS)):
            self._track_height_overrides.pop(key, None)
        self._apply_track_heights_changed()

    def _apply_track_heights_changed(self) -> None:
        # 波形包络缓存键含 rect.height()，轨高变化自动换键，无需手动失效；
        # 缩略图 LOD 只在跨档时换 key，绘制端有粗格兜底缩放显示，不重抽帧。
        self._sync_track_minimum_height()
        self._sync_scrollbars()
        self.update()

    # ---------------------------------------------------- 轨高：拖轨道下边缘
    # 2026-12-10 (user: the grips in the right-hand column "make no sense, even
    # once you know them"): the grips are gone. A lane's lower edge is the
    # handle, in the track header and on the lanes alike (the Premiere /
    # Resolve gesture): the resize cursor, the edge drawn in the accent, the
    # other edges of the same kind faintly (heights stay per kind: every video
    # lane shares one, every audio lane, every subtitle row), the height while
    # dragging; a double click restores the default. The 轨道高度 button above
    # the track names (timeline_track_height.py) sets the same heights.
    # 2026-12-17 (user: the hint came up all the time while merely passing, and
    # the place on the right was gone): the edges on the lanes are no handles
    # any more. Each lane has a small ↕ handle at its right end instead, faint
    # until the pointer comes near; the header edge stays. The words come only
    # when the pointer rests on one (RESIZE_HINT_MS) or drags it.
    RESIZE_GRIP = (30, 14)    # the handle at the right end of a lane's edge
    RESIZE_GRIP_REACH = 8     # px either side of the edge there
    RESIZE_GRIP_NEAR = 130    # px from the right end at which the handles light up
    RESIZE_EDGE_HEADER = 4    # px either side in the track header
    RESIZE_HINT_MS = 350

    @_paint_geometry
    def _track_resize_targets(self) -> list[tuple[str, str, float, int, bool]]:
        """Lower edges that resize a kind: (kind, key, y, divisor, header_only).

        The edge resizes the lane above it. Dragging it by d px changes the
        kind's height by d / divisor, so the edge stays under the pointer:
        divisor counts the rows of that height at or above it (1 for a video
        or audio lane). A subtitle row's own edge is reached in the header
        only; on the lanes that gap belongs to the captions."""
        targets: list[tuple[str, str, float, int, bool]] = []
        for key, rect in self._video_track_rects().items():
            targets.append(("video", "video:" + key, rect.bottom(), 1, False))
        for key, rect in self._audio_track_rects().items():
            targets.append(("audio", "audio:" + key, rect.bottom(), 1, False))
        viewport = self._track_viewport()
        if viewport.height() > 0:
            rows = 0
            for kind, key, rect in self._row_layout()[3]:
                if kind != "speaker":
                    continue
                rows += 1
                if viewport.top() + 2 < rect.bottom() < viewport.bottom() - 2:
                    targets.append(("subtitle", "subtitle:" + key, rect.bottom(), rows, True))
            targets.append(("subtitle", "subtitle:", viewport.bottom(), max(1, rows), False))
        return targets

    def _track_resize_grip(self, y: float) -> QRectF:
        """Where the ↕ handle of the edge at ``y`` sits: at the right end of the lanes."""
        width, height = self.RESIZE_GRIP
        return QRectF(self._content_right() - width - 4, y - height / 2, width, height)

    def _approach_resize_grips(self, point) -> None:
        """Light the handles up while the pointer is near that end of the lanes."""
        right = self._content_right()
        near = (point is not None and right - self.RESIZE_GRIP_NEAR <= point.x() <= right
                and self.RULER_HEIGHT <= point.y() < self.height())
        if near != getattr(self, "_track_resize_near", False):
            self._track_resize_near = near
            # They lie over the kept picture of the lanes: only their column is shown again.
            width = self.RESIZE_GRIP[0] + 10
            QWidget.update(self, int(right - width), 0, width, self.height())

    def _rest_on_track_edge(self, key: str) -> None:
        def rested():
            if self._track_resize_hover_target == key and not getattr(self, "_track_resize_hint", False):
                self._track_resize_hint = True
                QWidget.update(self)
        QTimer.singleShot(self.RESIZE_HINT_MS, self, rested)

    def _track_resize_target_at(self, point: QPoint) -> tuple[str, str, float, int, bool] | None:
        """The edge a press at ``point`` would drag, nearest first; header buttons win."""
        x, y = point.x(), point.y()
        if y < self.RULER_HEIGHT or x < 0 or self._puppets_open and self.puppet_rows.over(point):
            return None
        in_header = x < self.TRACK_HEADER_WIDTH
        if not in_header:
            grip = self._track_resize_grip(y)
            if not grip.left() - 3 <= x <= self._content_right():
                return None
        reach = self.RESIZE_EDGE_HEADER if in_header else self.RESIZE_GRIP_REACH
        # A press inside the translation row selects there (mousePressEvent
        # asks it first), so its part of the band is not offered either.
        translation = self._track_layout()[1] if self.bilingual else None
        on_translation = translation is not None and translation.contains(x, y)
        near = [target for target in self._track_resize_targets()
                if abs(y - target[2]) <= reach and (in_header or not target[4])
                and not (on_translation and target[0] == "subtitle")]
        if not near or (in_header and self._header_control_at(point)):
            return None
        return min(near, key=lambda target: abs(y - target[2]))

    def _header_control_at(self, point: QPoint) -> bool:
        """A track-header button (or an A lane's stream fold) under ``point``."""
        from .studio_track_header import action_at
        x, y = point.x(), point.y()
        for kind, rects in (("video", self._video_track_rects()), ("audio", self._audio_track_rects())):
            for key, rect in rects.items():
                if rect.top() <= y < rect.bottom() and (
                        action_at(kind, x, y, rect)
                        or kind == "audio" and self._stream_toggle_rect(key, rect).contains(x, y)):
                    return True
        return any(rect.top() <= y < rect.bottom() and action_at("subtitle", x, y, rect)
                   for _kind, _key, rect in self._row_layout()[3])

    def _track_resize_boundary_at(self, point: QPoint) -> tuple[str, float] | None:
        """(kind, y) of the edge under ``point`` (see ``_track_resize_target_at``)."""
        target = self._track_resize_target_at(point)
        return (target[0], target[2]) if target else None

    def _track_resize_height(self, kind: str) -> int:
        return {"video": self._video_track_height, "audio": self._audio_track_height,
                "subtitle": self._speaker_track_height}[kind]()

    def _duration_ms(self) -> int:
        drag = getattr(self, '_clip_drag', None)
        return max(self._project_duration_ms, int(drag.get('extent_ms', 0)) if drag else 0)

    def _bounded_time_ms(self, milliseconds: float | int) -> int:
        """所有指针→时间定位的唯一边界：0 ≤ t ≤ 工程时长。

        2026-09-18 P1：拖拽/点击把 x 线性外推到视口右缘之外（一次宽甩即
        +N 小时），playhead_ms 无上界 → 1.5h 工程被拖到 3h+。工程时长 =
        max(序列/视频片段/cue)——合法的更晚内容（片段超出主轨）仍可延长；
        无工程（duration=0）保持原行为不设上界。
        """
        value = max(0, int(milliseconds))
        duration = self._duration_ms()
        if duration > 0:
            value = min(value, duration)
        return value

    GROUP_HEADER_HEIGHT = 24
    GROUP_LANE_MAX = 4

    def _group_collapsed(self) -> bool:
        return bool(self._group_members) and not self._group_expanded

    def _group_row_height(self, speaker_height: int) -> int:
        lanes = self._group_lane_count
        return speaker_height if lanes <= 1 else lanes * max(36, round(speaker_height * 0.7))

    @_paint_geometry
    def _display_rows(self) -> list[tuple[str, str, int]]:
        """Subtitle rows top-down as (kind, key, height).

        kind is 'speaker' (one speaker), 'group' (the collapsed secondary
        row, key GROUP_KEY) or 'group_header' (the expanded group's title).
        The group sits on top, farthest from the waveform; main speakers
        keep their order and own rows.
        """
        from ..recognition.speaker_roles import GROUP_KEY
        height = self._speaker_track_height()
        members = set(self._group_members)
        rows: list[tuple[str, str, int]] = []
        if members:
            if self._group_expanded:
                rows.append(("group_header", GROUP_KEY, self.GROUP_HEADER_HEIGHT))
                rows += [("speaker", key, height) for key in self._group_members]
            else:
                rows.append(("group_header", GROUP_KEY, self.GROUP_HEADER_HEIGHT))
        rows += [("speaker", key, height) for key in self._speaker_ids if key not in members]
        return rows

    @_paint_geometry
    def _row_units(self) -> tuple[int, int]:
        """(rows that take the shared subtitle height, extra fixed px) without
        asking for the height itself (used by the automatic height)."""
        if not self._group_members:
            return max(1, len(self._speaker_ids)), 0
        others = len(self._speaker_ids) - len(self._group_members)
        if self._group_expanded:
            return max(1, len(self._speaker_ids)), self.GROUP_HEADER_HEIGHT
        return max(1, others), self.GROUP_HEADER_HEIGHT

    def _cue_band(self, cue, track: QRectF) -> QRectF:
        """The part of ``track`` a line is drawn in: the whole row, or its
        sub-lane inside the collapsed secondary row."""
        lanes = self._group_lane_count
        if lanes <= 1 or not self._group_collapsed() or cue.speaker_id not in self._group_members:
            return track
        band = track.height() / lanes
        lane = self._group_lane_by_cue.get(cue.id, 0)
        return QRectF(track.left(), track.top() + lane * band, track.width(), band)

    def _content_right(self) -> int:
        # _render_extra_px is non-zero only while the static picture is drawn
        # wider than the view for playback follow (_paint_timeline).
        return max(self.TRACK_HEADER_WIDTH + 1, self.width() - self.vertical_scrollbar.width()) + self._render_extra_px

    def _canvas_bottom(self) -> int:
        return max(self.RULER_HEIGHT + 1, self.height() - (self.horizontal_scrollbar.height() if self.horizontal_scrollbar.isVisible() else 0))

    def _candidate_lane_visible(self) -> bool:
        sequence = sequence_of(self.project) if self.project else None
        return bool(sequence is not None and sequence.clip_candidates)

    def _pinned_bottom_height(self, *, minimum: bool = False) -> int:
        track_count = len(self.project.video_tracks) if self.project else 1
        height = track_count * self._video_track_height()
        if self.audio_layers_visible:
            # The widget minimum uses the base audio height: auto growth
            # must never ratchet the minimum up with the current size.
            override = self._track_height_overrides.get("audio")
            audio = (int(override) if override else self.AUDIO_TRACK_HEIGHT) if minimum else self._audio_track_height()
            height += self._visible_audio_lane_count() * audio
        if self._candidate_lane_visible():
            height += CANDIDATE_LANE_HEIGHT
        if self._puppets_open:
            height += self.puppet_rows.least() if minimum else sum(self._puppet_room().values())
        return height

    def _subtitle_content_height(self) -> int:
        speaker_height = self._speaker_track_height()
        height = sum(row[2] for row in self._display_rows())
        if self.bilingual:
            height += max(self.TRANSLATION_TRACK_HEIGHT, min(74, speaker_height))
        return height

    def _stack_bottom(self) -> int:
        """Bottom edge of the track stack (M16): lanes start under the ruler
        and spare canvas height stays below the last lane. When the lanes
        overflow, the media group is pinned to the canvas bottom as before
        and the subtitle lanes scroll."""
        content = self._subtitle_content_height() + self._pinned_bottom_height()
        return min(self._canvas_bottom(), self.RULER_HEIGHT + content)

    def _subtitle_minimum_height(self) -> int:
        return max(56, 52 + (44 if self.bilingual else 0))

    def _sync_track_minimum_height(self) -> None:
        # Keep every pinned video lane below the scrollable subtitle viewport.
        # Clamping each lane to the ruler made V2/V3 paint over S01/S02.
        # 字幕区自带纵向滚动，其最小高度不随用户调高的说话人行高增长
        # （否则大轨高会把整个时间轴 widget 的最小高度撑爆）。
        # 2026-10-12: at most four rows count toward the minimum; with
        # 20 speakers the old 20 x 52 px minimum pushed the preview out.
        # 2026-10-22 (user, 1080p at 125%): one row. The rows scroll, and
        # three speakers' 156 px left the workspace divider 54 px of travel.
        subtitle_minimum = self._subtitle_minimum_height()
        minimum = (
            self.RULER_HEIGHT
            + self._pinned_bottom_height(minimum=True)
            + subtitle_minimum
        )
        self.setMinimumHeight(max(180, minimum))

    def preferred_height(self) -> int:
        """Height that shows every subtitle row and the pinned media rows
        without scrolling (base row heights; the default layout caps it)."""
        scrollbar = self.horizontal_scrollbar.sizeHint().height()
        return (self.RULER_HEIGHT + self._subtitle_content_height()
                + self._pinned_bottom_height(minimum=True) + scrollbar)

    @_paint_geometry
    def _video_track_rects(self) -> dict[str, QRectF]:
        bottom = self._stack_bottom()
        if self._candidate_lane_visible():
            bottom -= CANDIDATE_LANE_HEIGHT
        video_height = self._video_track_height()
        tracks = list(self.project.video_tracks) if self.project and self.project.video_tracks else []
        track_ids = [track.id for track in tracks] if self.project else ["V1"]
        audio_height = self._audio_track_height() if self.audio_layers_visible else 0
        linked_audio = {g.audio_track_id for g in self.project.av_track_groups if g.video_track_id} if self.project else set()
        standalone = sum(t.id not in linked_audio and getattr(t, 'stream_ordinal', -1) < 0
                         for t in self.project.audio_tracks) if self.project and self.audio_layers_visible else 0
        # 2026-10-24: a video track's further audio streams sit under its A
        # lane, so each group is V + A + its visible stream lanes.
        # 2026-11-18: a picture-only track (GIF / image) owns no A lane. It
        # used to get an empty row here that the height budget did not count,
        # so lanes overlapped and the top track covered the subtitle rows.
        paired = self._paired_audio_lanes()
        heights = {track_id: video_height + audio_height * (
                       (1 if not self.project or track_id in paired else 0)
                       + len(self._shown_stream_lanes(track_id)))
                   for track_id in track_ids}
        if self._puppets_open:
            for track_id, room in self._puppet_room().items():
                heights[track_id] += room
        y = bottom - sum(heights.values()) - standalone*self._audio_track_height()
        if y < self.RULER_HEIGHT:
            # Never collapse extra lanes onto V1. Grow downward from the ruler
            # when the widget is still catching up to setMinimumHeight.
            y = self.RULER_HEIGHT
        # 四十五轮：泳道顺序与渲染层级一致（Premiere 语义）——z 序越高的
        # 轨道（列表越靠后）画在越上面的泳道，V1 永远是最底泳道。此前
        # V1 顶/V2 底与"V2 盖在 V1 上"的合成顺序相反，跨轨拖拽的方向
        # 直觉全反（用户实录"想把 V2 的视频移到 V1 上方却没反应"）。
        ordered_ids = list(reversed(track_ids))
        rects = {}
        for track_id in ordered_ids:
            rects[track_id] = QRectF(0, y, self.width(), video_height)
            y += heights[track_id]
        return rects

    @_paint_geometry
    def _audio_track_rects(self) -> dict[str, QRectF]:
        if not self.audio_layers_visible:
            return {}
        audio_height = self._audio_track_height()
        video_rects = self._video_track_rects()
        if not self.project:
            primary = video_rects.get("V1", QRectF())
            return {"A1": QRectF(0, primary.bottom(), self.width(), audio_height)}
        audio_by_video = self._paired_audio_lanes()
        result = {}
        for video_id, rect in self._lanes_with_rows().items():
            # Only a real A lane gets a row (see _video_track_rects).
            offset = 0
            if video_id in audio_by_video:
                result[audio_by_video[video_id]] = QRectF(0, rect.bottom(), self.width(), audio_height)
                offset = 1
            for lane_index, lane in enumerate(self._shown_stream_lanes(video_id), offset):
                result[lane.id] = QRectF(0, rect.bottom() + lane_index * audio_height, self.width(), audio_height)
        standalone = [t for t in self.project.audio_tracks if t.id not in audio_by_video.values()
                      and getattr(t, 'stream_ordinal', -1) < 0]
        bottom = self._stack_bottom() - (CANDIDATE_LANE_HEIGHT if self._candidate_lane_visible() else 0)
        for index,track in enumerate(standalone):
            result[track.id] = QRectF(0,bottom-(len(standalone)-index)*audio_height,self.width(),audio_height)
        return result

    def _paired_audio_lanes(self) -> dict[str, str]:
        """Video track id -> the A lane drawn under it (existing lanes only)."""
        if not self.project:
            return {}
        lanes = {track.id for track in self.project.audio_tracks}
        return {group.video_track_id: group.audio_track_id for group in self.project.av_track_groups
                if group.video_track_id and group.audio_track_id in lanes}

    def _stream_lanes(self, video_track_id: str) -> list:
        if not self.project:
            return []
        return [t for t in self.project.audio_tracks
                if getattr(t, 'stream_ordinal', -1) >= 0 and t.linked_video_track_id == video_track_id]

    def stream_lanes_collapsed(self, video_track_id: str) -> bool:
        state = self.project.studio_state if self.project else {}
        return str(video_track_id) in set(state.get('audio_stream_lanes_collapsed') or ())

    def _shown_stream_lanes(self, video_track_id: str) -> list:
        """Further-stream lanes of a video track, unless the user folded them."""
        return [] if self.stream_lanes_collapsed(video_track_id) else self._stream_lanes(video_track_id)

    def _visible_audio_lane_count(self) -> int:
        if not self.project:
            return 1
        hidden = sum(len(self._stream_lanes(t.id)) for t in self.project.video_tracks
                     if self.stream_lanes_collapsed(t.id))
        return max(0, len(self.project.audio_tracks) - hidden)

    AUDIO_TWO_LINES = 34        # a sound row of this height has room for a second line under its name

    def _stream_toggle_rect(self, audio_id: str, row: QRectF) -> QRectF:
        """Fold button of an A lane whose video track has further streams."""
        if not self.project:
            return QRectF()
        video_id = next((g.video_track_id for g in self.project.av_track_groups
                         if g.audio_track_id == audio_id and g.video_track_id), '')
        if not video_id or not self._stream_lanes(video_id):
            return QRectF()
        left = button_rect('audio', 'muted', row).left() - 61
        if row.height() >= self.AUDIO_TWO_LINES:
            return QRectF(left, row.center().y(), 42, min(20., row.height() / 2 - 2))
        return QRectF(left, row.center().y() - 11, 42, 22)

    def _video_track_rect(self, track_id: str = "") -> QRectF:
        rects = self._video_track_rects()
        if track_id and track_id in rects:
            return rects[track_id]
        if self.project:
            from ..timeline.studio_media_pool import primary_video_track_id

            primary_id = primary_video_track_id(self.project)
            if primary_id in rects:
                return rects[primary_id]
        return next(iter(rects.values()), QRectF())

    def _video_tracks_rect(self) -> QRectF:
        rects = list(self._lanes_with_rows().values())
        if not rects:
            return QRectF()
        return QRectF(
            rects[0].left(),
            rects[0].top(),
            rects[0].width(),
            rects[-1].bottom() - rects[0].top(),
        )

    def _candidate_lane_rect(self) -> QRectF | None:
        if not self._candidate_lane_visible():
            return None
        bottom = self._stack_bottom()
        y = bottom - CANDIDATE_LANE_HEIGHT
        return QRectF(0, max(self.RULER_HEIGHT, y), self.width(), CANDIDATE_LANE_HEIGHT)

    @_paint_geometry
    def _track_viewport(self) -> QRectF:
        pinned = self._pinned_bottom_height()
        return QRectF(
            0,
            self.RULER_HEIGHT,
            self._content_right(),
            max(0, self._stack_bottom() - self.RULER_HEIGHT - pinned),
        )

    def speaker_ids(self) -> list[str]:
        return list(self._speaker_ids)

    def _track_layout(self) -> tuple[dict[str, QRectF], QRectF | None, QRectF]:
        """Row rect per speaker (members of the collapsed secondary group all
        map to the shared group row), the translation row, the waveform."""
        speaker_rects, translation, waveform, _rows = self._row_layout()
        return speaker_rects, translation, waveform

    @_paint_geometry
    def _row_layout(self):
        rows = self._display_rows()
        speaker_height = self._speaker_track_height()
        translation_height = 0
        if self.bilingual:
            translation_height = max(self.TRANSLATION_TRACK_HEIGHT, min(74, speaker_height))
        content_height = sum(row[2] for row in rows) + translation_height
        viewport = self._track_viewport()
        if content_height < viewport.height():
            # Sit subtitle tracks immediately above V1/waveform (scheme A).
            top = viewport.bottom() - content_height
        else:
            top = viewport.top() - self.vertical_scrollbar.value()
        speaker_rects: dict[str, QRectF] = {}
        row_rects: list[tuple[str, str, QRectF]] = []
        for kind, key, height in rows:
            rect = QRectF(0, top, self.width(), height)
            row_rects.append((kind, key, rect))
            if kind == "speaker":
                speaker_rects[key] = rect
            elif kind == "group":
                for member in self._group_members:
                    speaker_rects[member] = rect
            top += height
        translation = None
        if self.bilingual:
            translation = QRectF(0, top, self.width(), translation_height)
            top += translation_height
        # Audio rows are paired with V1/V2/... in the pinned media groups.
        waveform = QRectF()
        return speaker_rects, translation, waveform, row_rects

    def _waveform_track_height(self) -> int:
        return 0

    def _speaker_track_height(self) -> int:
        override = self._track_height_overrides.get("subtitle")
        if override:
            return int(override)
        return self._auto_track_heights()[0]

    def _time_to_x(self, milliseconds: int) -> float:
        content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        return self.TRACK_HEADER_WIDTH + (milliseconds - self.visible_start_ms) * content_width / max(1, self.visible_duration_ms)

    def _x_to_time(self, x: float) -> int:
        content_width = max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        return round(self.visible_start_ms + (x - self.TRACK_HEADER_WIDTH) * self.visible_duration_ms / content_width)

    def _speaker_rows(self) -> list[str]:
        """Speakers that have a row of their own, top to bottom (not the collapsed group's)."""
        return [key for kind, key, _rect in self._row_layout()[3] if kind == "speaker"]

    def _cue_interval_rect(
        self,
        cue: StudioCue,
        start_ms: int,
        end_ms: int,
        speaker_id: str = "",
    ) -> QRect:
        track = self._track_layout()[0].get(speaker_id or cue.speaker_id)
        if track is None:
            return QRect()
        left = self._time_to_x(int(start_ms)) - 10
        right = self._time_to_x(int(end_ms)) + 10
        return QRectF(
            left,
            track.top(),
            max(20.0, right - left),
            track.height(),
        ).intersected(QRectF(self.rect())).toAlignedRect()

    def _header_hover_rect(self, hover: tuple[str, str] | None) -> QRect:
        if hover is None:
            return QRect()
        owner, action = hover
        if owner == "video":
            track = self._video_track_rect()
        elif owner.startswith("video:"):
            track = self._video_track_rect(owner.partition(":")[2])
        elif owner.startswith("audio:"):
            track = self._audio_track_rects().get(owner.partition(":")[2], QRectF())
        else:
            # Speaker rows and the secondary group's own row (key GROUP_KEY).
            track = next((rect for _kind, key, rect in self._row_layout()[3] if key == owner), QRectF())
        if track.isEmpty():
            return QRect()
        if action == 'streams':
            return self._stream_toggle_rect(owner.partition(":")[2], track).adjusted(-2, -2, 2, 2).toAlignedRect()
        kind = 'audio' if owner.startswith('audio:') else 'video' if owner.startswith('video') else 'subtitle'
        return button_rect(kind, action, track).adjusted(-2, -2, 2, 2).toAlignedRect()

    def _transition_rects(self):
        from ..timeline.studio_transitions import KEY, transition_records
        if not self.project or not self.project.studio_state.get(KEY):
            return []
        video=self._video_track_rects();audio=self._audio_track_rects()
        result=[]
        for item in transition_records(self.project):
            row=(video if item['media']=='video' else audio).get(item['track_id'])
            if row is None:continue
            start=item.get('start_ms',0);end=item.get('end_ms',start)
            if self._transition_drag is not None and self._transition_drag['id'] == item['id']:
                from .transition_length import span
                start, end = span(item, self._transition_drag['value'])
            if end<self.visible_start_ms or start>self.visible_start_ms+self.visible_duration_ms:continue
            height = min(24, row.height() - 6)
            if height <= 0:
                continue
            x1, x2 = self._time_to_x(start), self._time_to_x(end)
            width = max(24, x2 - x1)
            x = (x1 + x2 - width) / 2
            if item['edge'] == 'in':
                x = x1
            elif item['edge'] == 'out':
                x = x2 - width
            result.append((item, QRectF(x, row.center().y() - height / 2, width, height)))
        return result
