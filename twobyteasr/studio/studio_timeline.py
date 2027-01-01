"""Waveform timeline widget, ruler tick helpers, and inline cue editor."""

from __future__ import annotations

from .studio_track_header import (
    ACTIONS, CONTENT_LEFT, CONTROL_LEFT, action_at, button_rect, paint_button, paint_track_tag, paint_track_title,
)
from .timeline_feedback import TimelineFeedbackMixin
from ..diagnostics.playback_probe import ENABLED as PLAYBACK_PROBE_ENABLED, measured, mark as playback_mark
from ..timeline.interval_end_index import IntervalEndIndex

from bisect import bisect_left, bisect_right
from collections import OrderedDict
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import replace
from functools import wraps
from math import ceil
import os
import math
import sys
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPixmap,
    QRegion,
    QPolygonF,
    QTransform,
    QPen,
    QTextOption,
    QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QScrollBar, QToolTip, QWidget
from ..design.typography import weighted_font

# Media refinements (progressive waveform, tiles, filmstrip cells) redraw the
# static timeline at most this often, or this many times its last cost.
REFINEMENT_MIN_INTERVAL_S = 0.4
REFINEMENT_COST_FACTOR = 4.0

from ..timeline.selection_scope import SelectionMode, SelectionScope
from ..timeline.studio_commands import cue_by_id
from .studio_cue_table import _speaker_color, _speaker_name
from ..timeline.studio_edit_sequence import runtime_of, sequence_of, timeline_duration_ms
from .studio_helpers import _format_ms
from ..projects.studio_project import StudioCue, SubtitleProject
from ..timeline.studio_sequence_mapper import source_to_timeline
from .studio_video_track import (
    CANDIDATE_LANE_HEIGHT,
    VIDEO_TRACK_HEIGHT,
    VideoThumbnailCache,
    paint_candidate_lane,
    paint_markers,
    paint_project_video_track,
    paint_video_track,
    paint_video_track_header,
    video_track_header_action_at,
)
from ..design.themed_icons import paint_cached_icon
from ..design.timeline_theme import TimelinePalette, mix, rgba_color, timeline_palette
from ..playback.waveform_cache import WaveformCache, clip_waveform_cache_key
from ..timeline.timeline_cue_gesture import CueInterval, preview_intervals

from ..i18n import bind_text, tr

# The widget is assembled from these collaborators (2026-12-06 split). Names that
# used to live here stay importable from this module.
from .timeline_geometry import (
    _paint_geometry,
    adaptive_timeline_ticks,
    format_timeline_ruler_label,
    TimelineGeometryMixin,
)
from .timeline_caption_index import TimelineCaptionIndexMixin
from .timeline_viewport import TimelineViewportMixin
from .timeline_media_lanes import TimelineMediaLanesMixin
from .timeline_waveform_lanes import (
    WAVEFORM_FLOOR_DB,
    _RESOLVED_SOURCES,
    _resolved_source,
    waveform_cache_slot,
    waveform_db_heights,
    TimelineWaveformLanesMixin,
)
from .timeline_paint import TimelinePaintMixin
from .timeline_hit_testing import TimelineHitTestingMixin
from .timeline_selection import TimelineSelectionMixin
from .timeline_inline_edit import _TimelineInlineEdit, TimelineInlineEditMixin
from .timeline_pointer_press import TimelinePointerPressMixin
from .timeline_pointer_motion import TimelinePointerMotionMixin
from .timeline_keyboard import TimelineKeyboardMixin
from .timeline_static_damage import TimelineStaticDamageMixin
from .timeline_static_pan import PAN_SETTLE_MS, TimelineStaticPanMixin
from .timeline_static_ripple import TimelineStaticRippleMixin
from .timeline_static_zoom import TimelineStaticZoomMixin


class WaveformTimeline(
    TimelineGeometryMixin,
    TimelineCaptionIndexMixin,
    TimelineViewportMixin,
    TimelineMediaLanesMixin,
    TimelineWaveformLanesMixin,
    TimelinePaintMixin,
    TimelineHitTestingMixin,
    TimelineSelectionMixin,
    TimelineInlineEditMixin,
    TimelinePointerPressMixin,
    TimelinePointerMotionMixin,
    TimelineKeyboardMixin,
    TimelineStaticDamageMixin,
    TimelineStaticPanMixin,
    TimelineStaticZoomMixin,
    TimelineStaticRippleMixin,
    TimelineFeedbackMixin,
    QWidget,
):
    # Asked for in every paint, set only when used (see SubtitleStudioPage: a name Qt does not know is slow).
    _track_gain_drag = _gain_previews = _clip_gain_previews = _file_drop_preview = _media_drop_preview = None
    _timing_paint_input = _shot_layer = owns_shortcut = _wave_arrivals = None
    _track_resize_near = _caption_layout_pending = _caption_transform_active = _gain_line_click = False
    _track_gain_row = ''

    # The visible length or the project length changed (the toolbar zoom slider follows it).
    view_changed = Signal()
    cue_selected = Signal(str)
    cue_navigation_requested = Signal(str)
    cue_start_requested = Signal(str)
    seek_requested = Signal(float)
    scrub_finished = Signal(float)
    scrub_cancelled = Signal()
    timing_changed = Signal(str, int, int)
    timing_preview_changed = Signal(object)
    timing_edit_started = Signal(object)
    timing_edit_committed = Signal(object)
    timing_edit_finished = Signal(bool)
    context_menu_requested = Signal(str, object, str)
    subtitle_layer_changed = Signal(str)
    razor_split_requested = Signal(str, int)
    merge_pair_requested = Signal(str, str)
    video_razor_requested = Signal(int)
    video_clip_razor_requested = Signal(str, str, int)
    audio_clip_razor_requested = Signal(str, str, int)
    range_edit_committed = Signal(object, object)
    edit_blocked = Signal(str)
    video_lock_toggled = Signal()
    video_track_action_requested = Signal(str, str)
    match_frame_requested = Signal(str, int)
    nested_sequence_requested = Signal(str, str)     # (track, clip): a nest was double-clicked (2026-12-09)
    video_track_reorder_requested = Signal(str, str)
    audio_track_action_requested = Signal(str, str)
    track_gain_preview = Signal(str, float)
    track_gain_committed = Signal(str, float)
    track_gain_cancelled = Signal()
    # A source's further audio streams were folded or unfolded (video track id).
    stream_lanes_toggled = Signal(str)
    track_delete_requested = Signal(str, str)
    track_menu_requested = Signal(str, str, object)
    video_track_menu_requested = Signal(str, str, object)
    video_clip_selected = Signal(str, str)
    video_clip_move_committed = Signal(str, str, int)
    video_clip_reassign_committed = Signal(str, str, str, int)
    # 2026-09-06（四图反馈·图二）：主轨 segment 纵向拖上叠加轨=提取为独立片段。
    video_segment_lift_requested = Signal(str, str)
    # 四十八轮（用户"要更换V1和V2的轨道"+agy 语义判定）：拖片段跨到主轨泳道
    # =两条轨层级对调（等效轨道头换序），不是序列插入。
    video_track_swap_requested = Signal(str, str)
    video_clip_trim_committed = Signal(str, str, int, int)
    audio_clip_trim_committed = Signal(str, str, int, int)
    segment_selected = Signal(str)
    segment_selection_changed = Signal(object)
    candidate_clicked = Signal(str)
    text_edit_committed = Signal(str, bool, str)
    # cue id, text position, global point under the cursor (Ctrl+Enter in the inline editor)
    text_split_requested = Signal(str, int, object)
    speaker_changed = Signal(str, str, str)
    selection_changed = Signal(object)
    interaction_changed = Signal(bool)
    subtitle_visibility_changed = Signal(str, bool)
    snap_changed = Signal(bool)
    group_move_committed = Signal(object, int)
    speaker_track_reorder_requested = Signal(str, str)   # source speaker, target speaker (2026-11-20)
    group_copy_committed = Signal(object, int)
    selection_count_changed = Signal(int)
    transition_selected = Signal(str)
    transition_length_preview = Signal(str, int)        # being dragged, ms
    transition_length_committed = Signal(str, int)
    subtitle_lock_changed = Signal()

    TRACK_HEADER_WIDTH = 228
    RULER_HEIGHT = 34
    VIDEO_CLIP_TRIM_HANDLE_PX = 10.0
    # While playback follows, the static picture also covers this share of
    # the content width beyond the right edge (see _follow_scroll).
    FOLLOW_OVERSCAN = 0.6
    _render_extra_px = 0
    _clock_selection = None
    _clock_selection = None

    SPEAKER_TRACK_HEIGHT = 48
    TRANSLATION_TRACK_HEIGHT = 44
    WAVEFORM_TRACK_HEIGHT = 52
    AUDIO_TRACK_HEIGHT = 36
    # 2026-10-09 (M16): spare height grows waveform rows up to this before
    # the subtitle lanes step up (only when the user set no audio height).
    AUDIO_TRACK_AUTO_MAX = 72
    VIDEO_TRACK_HEIGHT = VIDEO_TRACK_HEIGHT
    CANDIDATE_LANE_HEIGHT = CANDIDATE_LANE_HEIGHT
    # 2026-09-18 VIII：三类轨高独立可调（右侧 rail + 泳道分界线拖动）。
    # 未设置 override 时保持既有默认（常量/说话人量化档位）。
    TRACK_HEIGHT_BOUNDS = {
        "video": (32, 240),      # 默认 58（VIDEO_TRACK_HEIGHT）
        "audio": (24, 200),      # 默认 36（AUDIO_TRACK_HEIGHT）
        "subtitle": (40, 200),   # 默认量化档位 52/68/84/96
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(180)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.project: SubtitleProject | None = None
        self.cache: WaveformCache | None = None
        self.waveform_caches: dict[str, WaveformCache] = {}
        self.waveform_clip_keys: dict[str, str] = {}
        self._timeline_palette_cache: TimelinePalette | None = None
        self.visible_start_ms = 0
        self.visible_duration_ms = 60_000
        self._view_mode = 'initial'
        self._range_drag = self._range_preview = None
        self._media_cut = self._media_cut_key = None
        self._media_cut_region = QRegion()
        self._media_edge_hover = None
        self.playhead_ms = 0
        self.selected_id = ""
        self.selected_audio_track_id = ""
        self.selected_ids: set[str] = set()
        self.selection_scope = SelectionScope.empty()
        # "translation" after a click on the selected cue's translation block
        # (2026-10-22, user: select the translation so E edits it).
        self.selected_lane = ""
        self.bilingual = False
        self.waveform_visible = True
        self.spectrogram_visible = False
        self._spectrogram_tiles = None
        self.word_times_visible = False
        self.uncertain_edges_visible = False
        self.sound_events_visible = False
        self._selection_timing_markers = (None, ())
        self.waveform_state = "EMPTY"
        self.waveform_message = ""
        self.hidden_speakers: set[str] = set()
        self.locked_speakers: set[str] = set()
        self.selected_track_header = None
        self.selected_gap = None
        self._hover_header_action: tuple[str, str] | None = None
        self._drag = None
        self._pan_drag = None
        self._track_resize_hover = False
        self._pan_drag_moved = False
        self._scrub_drag = False
        self._scrub_interrupt_timer = QTimer(self)
        self._scrub_interrupt_timer.setSingleShot(True)
        self._scrub_interrupt_timer.timeout.connect(
            lambda: self.finish_scrub(commit=self.isVisible()))
        self.snap_enabled = True
        from .waveform_timing import WaveformTiming
        self.waveform_timing = WaveformTiming(self)
        self._resize_hover = None
        self._snap_target = None
        self._snap_bypass = False
        self._snap_alt_held = False
        self._drag_preview: tuple[int, int] | None = None
        self._drag_speaker_preview = ""
        self._drag_originals: dict[str, CueInterval] = {}
        self._ctrl_duration_drag = False
        self._timing_preview: dict[str, CueInterval] = {}
        self._rehearsing = False               # a timing window is open (``rehearse_timing``)
        self._drag_origin_time = 0
        self._pending_timing_pointer = None
        self._timing_frame_timer = QTimer(self)
        self._timing_frame_timer.setSingleShot(True)
        self._timing_frame_timer.setInterval(0)
        self._timing_frame_timer.timeout.connect(self._flush_timing_preview)
        self.timing_preview_metrics = []
        self.selected_audio_clip_ids: set[str] = set()
        self._unified_selection = False
        self._group_drag = None
        self.selection_feedback_metrics = []
        self._selection_feedback_pending = None
        self._marquee_base = None
        self._marquee_modifiers = Qt.NoModifier
        self._marquee_candidates = []
        self.selected_transition_id = ""
        self._transition_drag = None        # an end being dragged (transition_length)
        self.selected_clip_edge = None
        self._marquee_origin: QPoint | None = None
        self._marquee_rect: QRectF | None = None
        self.tool_mode = "selection"
        # Razor/merge interaction state. The razor preview must show the exact
        # split the controller would commit, so both go through
        # describe_split(); see timeline_razor and _merge_state. Since
        # 2026-10-10 hovering shows the cut inside the cue block (two halves,
        # measured words, thin line); the card that covered the waveform is
        # gone. Hover/drag only repaint their own region.
        self._razor_drag: dict[str, object] | None = None
        self._razor_hover: dict[str, object] | None = None
        self._razor_alignment_cache: dict[tuple, tuple] = {}
        self._razor_resolved: tuple | None = None
        self._razor_painted = QRegion()
        self._razor_swallow_release = False
        self.razor_committed_preview = None
        self._merge_anchor_id = ""
        self._merge_drag: dict[str, object] | None = None
        self._merge_hover_id = ""
        self._merge_painted = QRegion()
        self._merge_swallow_release = False
        self.horizontal_scrollbar = QScrollBar(Qt.Orientation.Horizontal, self)
        self.horizontal_scrollbar.setObjectName("timelineHorizontalScroll")
        self.horizontal_scrollbar.valueChanged.connect(self._horizontal_scrolled)
        self.vertical_scrollbar = QScrollBar(Qt.Orientation.Vertical, self)
        self.vertical_scrollbar.setObjectName("timelineTrackScroll")
        self.vertical_scrollbar.valueChanged.connect(lambda _value: self.update())
        self._inline_editor: _TimelineInlineEdit | None = None
        self._inline_target: tuple[str, bool] | None = None
        self._inline_binding = None
        self.active_subtitle_layer = "original"
        self.subtitle_target_language = ""
        self.translation_selected_ids: set[str] = set()
        self.explicit_subtitle_id = ""
        self._cues_by_start: list[StudioCue] = []
        self._timeline_cue_by_id: dict[str, StudioCue] = {}
        self._timeline_row_by_id: dict[str, int] = {}
        self._cue_starts: list[int] = []
        self._cue_prefix_max_ends: list[int] = []
        self._cue_interval_index = IntervalEndIndex()
        self._speaker_ids: list[str] = []
        # 2026-10-12 speaker roles: secondary speakers share one row
        # (studio_speaker_roles); overlapping lines get sub-lanes there.
        self._group_members: tuple[str, ...] = ()
        self._group_expanded = False
        self._group_lane_by_cue: dict[str, int] = {}
        self._group_lane_count = 1
        self._project_duration_ms = 0
        self._text_layout_cache: dict[str, tuple[tuple, str]] = {}
        self._text_layout_hits = self._text_layout_misses = 0
        self._visible_cue_window_key: tuple[int, int] | None = None
        self._visible_cue_window: list[StudioCue] = []
        self._dense_cue_span_cache: dict[
            tuple[int, int, int, tuple[str, ...]],
            dict[str, tuple[tuple[int, int], ...]],
        ] = {}
        self.selected_segment_id = ""
        self.selected_segment_ids: set[str] = set()
        self.selected_video_track_id = ""
        self.selected_video_clip_id = ""
        self._clip_drag: dict[str, object] | None = None
        self._clip_scroll_timer = QTimer(self)
        self._clip_scroll_timer.setInterval(30)
        self._clip_scroll_timer.timeout.connect(self._scroll_clip_drag)
        self._feedback_refinement_timer = QTimer(self)
        self._feedback_refinement_timer.setSingleShot(True)
        self._feedback_refinement_timer.setInterval(100)
        self._feedback_refinement_timer.timeout.connect(self._media_refinement_ready)
        self._segment_drag: dict[str, object] | None = None
        self._track_reorder_drag: dict[str, object] | None = None
        # 2026-11-20: a subtitle track's header dragged up or down to another place.
        self._speaker_reorder_drag: dict[str, object] | None = None
        self.thumbnail_requests_enabled = True
        from .video_filmstrip import FilmstripCache
        self.filmstrip_visible = True
        self._thumbnails = FilmstripCache(self)
        self.interaction_changed.connect(lambda active:self._thumbnails.set_interacting(active))
        self._thumbnails.updated.connect(self._thumbnail_refinement_ready)
        self._thumbnails.image_failed.connect(self._image_failed)
        from .transport_cursor_overlay import TransportCursorOverlay
        self._transport_overlay = TransportCursorOverlay(self)

        # 2026-09-18 VIII：三类轨高独立可调。2026-12-10: dragged at a lane's
        # lower edge (header or lanes) or set from the 轨道高度 button; the
        # grips in the scroll-bar column are gone (timeline_geometry.py).
        self._track_height_overrides: dict[str, int] = {}
        self._track_resize_drag: dict | None = None
        self._track_resize_hover_kind = ""
        self._track_resize_hover_target = ""
        self._track_resize_hover_x = 0.0

    def _timeline_palette(self) -> TimelinePalette:
        if self._timeline_palette_cache is None:
            self._timeline_palette_cache = timeline_palette()
        return self._timeline_palette_cache

    def refresh_theme_palette(self) -> None:
        """Called by apply_application_theme after a theme switch."""
        self._timeline_palette_cache = None
        self._retained_headers = None
        self.update()

    def set_tool_mode(self, mode: str) -> None:
        self.selected_gap = None
        normalized = mode if mode in {"razor", "merge", "track_forward"} else "selection"
        if normalized == self.tool_mode:
            return
        had_preview_state = (
            self._merge_drag is not None
            or bool(self._merge_anchor_id)
        )
        self._clear_razor_preview()
        self._clear_media_razor()
        self._media_edge_hover = None
        self.tool_mode = normalized
        self._merge_drag = None
        self._merge_anchor_id = ""
        self._merge_hover_id = ""
        self._merge_painted = QRegion()
        cursor = (
            Qt.CursorShape.CrossCursor if normalized == "razor"
            else Qt.CursorShape.PointingHandCursor if normalized == "merge"
            else Qt.CursorShape.SizeHorCursor if normalized == "track_forward"
            else Qt.CursorShape.ArrowCursor
        )
        if normalized=='track_forward':
            pixmap=QPixmap(30,22);pixmap.fill(Qt.transparent)
            with QPainter(pixmap) as painter:
                painter.setRenderHint(QPainter.Antialiasing)
                path=QPainterPath();path.moveTo(2,11);path.lineTo(23,11);path.moveTo(15,4);path.lineTo(23,11);path.lineTo(15,18)
                painter.setPen(QPen(QColor('#17121d'),6,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin));painter.drawPath(path)
                painter.setPen(QPen(QColor('#FFD8F0'),3,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin));painter.drawPath(path)
            self._forward_cursor=QCursor(pixmap,2,11);self.setCursor(self._forward_cursor)
        else:self.setCursor(cursor)
        if had_preview_state:
            # Clear any leftover cut line / anchor highlight from the tool.
            self.update()

    def finish_scrub(self, *, commit: bool = True) -> bool:
        """Release pointer ownership even when Qt cannot deliver mouse-up."""
        if not self._scrub_drag:
            return False
        self._scrub_interrupt_timer.stop()
        self._scrub_drag = False
        if commit:
            self.scrub_finished.emit(self.playhead_ms / 1000.0)
        else:
            self.scrub_cancelled.emit()
        self.interaction_changed.emit(False)
        self.unsetCursor()
        return True

    def event(self, event) -> bool:
        if event.type()==QEvent.Type.ToolTip and event.pos().y()<6 and event.pos().x()>=self.TRACK_HEADER_WIDTH:
            area=getattr(self,'_render_work_area',None)
            if area is not None and (area.starts or area.pending):
                from ..i18n import tr
                QToolTip.showText(event.globalPos(),area.error or tr('红色：需要预渲染　黄色：处理中　绿色：可用　蓝灰色：可用，实时播放流畅'),self)
                return True
        if event.type() == QEvent.Type.ToolTip and event.pos().y() <= self.RULER_HEIGHT and event.pos().x() < self.TRACK_HEADER_WIDTH:
            note = self.range_note()
            if note:
                QToolTip.showText(event.globalPos(), note, self)
                return True
        if (event.type() == QEvent.Type.NativeGesture
                and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture):
            # Cocoa magnification is incremental (0.1 means 10% larger).
            scale = 1.0 + event.value()
            if self.project is not None and math.isfinite(scale) and scale > 0:
                self._zoom_at(event.position().x(), 1.0 / scale)
                event.accept()
                return True
        if (event.type() in (QEvent.Type.WindowDeactivate, QEvent.Type.UngrabMouse, QEvent.Type.FocusOut)
                and hasattr(self, '_clip_scroll_timer')):
            self.cancel_selection_gesture(interrupted=True)
            # Hiding can deliver deactivate/ungrab before hideEvent. Let
            # hideEvent cancel first, so navigation never resumes playback.
            if self._scrub_drag:
                self._scrub_interrupt_timer.start(0)
        return super().event(event)

    def set_project(self, project: SubtitleProject | None) -> None:
        self.waveform_timing.cancel()
        # Rebinding the same project also retires inspector drafts.
        self._selection_binding = object()
        new_project = project is not self.project
        if new_project:
            self._native_lanes = self._native_caption = None
            self._retained_headers = None
            self._moving_patch_surface = None
            self._previous_wheel_pan = self._wheel_picture = None
            self._wheel_pan_pending = False
            self._last_navigation_click = self._selection_before_press = None
            self._rough_audition = None
            self._rough_ranges = ()
            self.cancel_selection_gesture(interrupted=True, replacing=True)
            self.finish_scrub(commit=False)
            # Invalidate in-flight demand immediately, including while the
            # next project is hidden and has not painted its viewport yet.
            # Valid content-addressed images remain reusable in memory.
            self._thumbnails.retire_project()
            worker = getattr(self, "_waveform_tile_worker", None)
            if worker is not None:
                worker.retire_project()
            self._manual_view_hold = False
            self._clear_media_razor()
            self._clear_razor_preview()
            self._media_edge_hover = None
            if self.puppet_rows is not None:
                self.puppet_rows.leave()
        if project is not self.project:
            self._cancel_inline_edit()
            self.set_subtitle_layer("original")
            self.explicit_subtitle_id = ""
        if project is not None:
            from ..timeline.studio_caption_timeline import ensure_independent_captions
            ensure_independent_captions(project)
        self._page_tail_start_ms = 0
        self.selected_gap = None
        if project is not self.project:self.selected_track_header=None
        if getattr(self._thumbnails,'closed',False):
            from .video_filmstrip import FilmstripCache
            self._thumbnails=FilmstripCache(self)
            self._thumbnails.updated.connect(self._thumbnail_refinement_ready)
            self._thumbnails.image_failed.connect(self._image_failed)
        self.cancel_timing_edit()
        if project is not self.project:
            if getattr(self._thumbnails,'index_link',None):
                self._thumbnails.index_link.reset()
            self._unified_selection = False
            self.selected_audio_clip_ids.clear()
            self.selected_segment_ids.clear()
            self.selected_ids.clear()
            self.selected_segment_id = self.selected_id = ""
            self.selected_transition_id = ""
            self.selected_clip_edge = None
            self._group_drag = None
            self._marquee_origin = self._marquee_rect = None
            self.selection_count_changed.emit(0)
            self.cache = None
            self.waveform_caches.clear()
            self.waveform_clip_keys.clear()
            getattr(self, "_waveform_envelope_cache", {}).clear()
            getattr(self, "_waveform_tile_cache", {}).clear()
            getattr(self, "_waveform_tile_shown", {}).clear()
            getattr(self, '_waveform_partial_tiles', {}).clear()
            self._wave_reveals = []
            self._display_wave_rects = {}
            # 时间轴是跨工程常驻控件：上一工程的播放头绝不许漏进下一个
            # 工程（2026-09-20 新工程被残留位置污染的防线）。已存工程的
            # 保存位置由 open_project hydration 在其后 set_playhead 恢复。
            self.playhead_ms = 0
        self._clip_drag = None
        self._clip_scroll_timer.stop()
        self.project = project
        from ..timeline.studio_caption_timeline import locked_caption_speakers
        self.locked_speakers = locked_caption_speakers(project) if project else set()
        self.filmstrip_visible = bool(project.studio_state.get('video_thumbnails_visible', True)) if project else True
        self.snap_enabled = bool(project.studio_state.get("timeline_snap_enabled", True)) if project else True
        self.thumbnail_requests_enabled = True
        self._rebuild_cue_index()
        self.selected_video_track_id = (
            str(project.studio_state.get("selected_video_track_id") or "")
            if project else ""
        )
        if project and not any(
            track.id == self.selected_video_track_id for track in project.video_tracks
        ):
            self.selected_video_track_id = project.video_tracks[0].id if project.video_tracks else ""
        self.selected_video_clip_id = ""
        if new_project:
            duration = self._project_duration_ms
            self.visible_duration_ms = min(max(10_000, duration or 60_000), 300_000)
            self.visible_start_ms = 0
            self._view_mode = 'initial'
        self._sync_track_minimum_height()
        self._sync_scrollbars()
        self.update()

    def set_cache(self, cache: WaveformCache | None) -> None:
        # A newer picture of a waveform already shown is a refinement.
        previous = self.cache
        refinement = (cache is not None and previous is not None and cache is not previous
                      and str(getattr(cache.metadata, 'source_path', ''))
                      == str(getattr(previous.metadata, 'source_path', '')))
        self.cache = cache
        if self.project and cache:
            from ..projects.unified_document import attached
            written = attached(self.project) is not None        # a length of its content comes in a step, not from a drawing
            source = _resolved_source(cache.metadata.source_path)
            target = next(
                (
                    asset for asset in self.project.media_pool
                    if _resolved_source(asset.canonical_source) == source
                ),
                None,
            )
            if target is not None:
                stream = int(getattr(cache.metadata, "audio_stream", 0) or 0)
                self.waveform_caches[waveform_cache_slot(target.asset_id, stream)] = cache
                if not target.duration_ms and not written:
                    target.duration_ms = cache.metadata.duration_ms
            if (not written and _resolved_source(self.project.media.path) == source
                    and int(self.project.media.duration_ms or 0) <= 0):
                # Waveform buckets round up to their block boundary. They are
                # display data, not a replacement for the saved media clock.
                # A late cache must not extend an exact recognition result.
                self.project.media.duration_ms = int(cache.metadata.duration_ms or 0)
        publication = getattr(cache, "publication", None)
        visible = getattr(self, "_display_wave_windows", {}).get(publication) if publication is not None else None
        if (visible and getattr(previous, "publication", None) is publication
                and all(cache.tile_source(*request) == source for request, source in visible.items())):
            return
        self._media_refinement_ready(throttle=refinement, scope="waveform")

    def _media_refinement_ready(self, *_, throttle=False, scope=None, region=None):
        # Decoded cache data stays current. Its optional quality repaint must
        # not compete with a live canvas gesture for a full timeline layout.
        scopes = self.__dict__.setdefault('_pending_refinement_scopes', set())
        if scope == 'waveform':
            if region is None:
                self._wave_patch_all = True
            else:
                self._wave_patch_region = getattr(self, '_wave_patch_region', QRegion()) | region
        if scope:
            scopes.add(scope)
        elif not scopes:
            scopes.add("all")
        if getattr(self,'_caption_transform_active',False):
            self._media_refinement_pending=True
            return
        if (self._scrub_drag or self._range_drag is not None or self._clip_drag is not None
                or self._drag or self._marquee_origin is not None or self._group_drag
                or (self.tool_mode == 'razor' and perf_counter() - getattr(self, '_feedback_motion_at', 0) < .10)):
            if not self._feedback_refinement_timer.isActive():
                self._feedback_refinement_timer.start()
            return
        if throttle and self._throttle_refinement():
            return
        waveform_only = scopes == {"waveform"} and getattr(self, '_refinement_repaint', None) != "pinned"
        scopes.clear()
        if (getattr(self, '_static_timeline_cache', None) is None or self._static_timeline_dirty
                or getattr(self, '_partition_repaint', None)):
            self.update()
            return
        self._refinement_repaint = "audio" if waveform_only else "pinned"
        dirty = self._pinned_media_band()
        if waveform_only:
            dirty = self._wave_damage(self._static_timeline_cache)
        QWidget.update(self, dirty)

    def _wave_damage(self, cached):
        region = getattr(self, '_wave_patch_region', QRegion())
        if not getattr(self, '_wave_patch_all', False) and not region.isEmpty() and cached[3][0] == self.visible_start_ms:
            return region
        region = QRegion()
        for lane in self._audio_track_rects().values():
            region |= QRegion(lane.toAlignedRect())
        return region

    def _pinned_media_band(self):
        top = round(self._track_viewport().bottom())
        return QRect(0, top, self.width(), max(0, self._canvas_bottom() - top))

    def _throttle_refinement(self) -> bool:
        """Defer a repeated media refinement; True when it was deferred.

        2026-11-19 (user: opening a project froze the workbench): a long
        recording publishes its progressive waveform, tiles and filmstrip
        cells dozens of times while it opens, and each one redrew the whole
        static timeline (0.3 s here, 0.5-3 s on a 175% desktop). Refinements
        now redraw at most once per interval, scaled to what the last full
        picture cost, so the page keeps most of each second for input.
        """
        wait = REFINEMENT_MIN_INTERVAL_S
        last_cost = getattr(self, '_static_render_seconds', 0.0)
        wait = max(wait, last_cost * REFINEMENT_COST_FACTOR)
        remaining = wait - (perf_counter() - getattr(self, '_static_rendered_at', 0.0))
        if remaining <= 0:
            return False
        timer = getattr(self, '_refinement_throttle_timer', None)
        if timer is None:
            timer = self._refinement_throttle_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._media_refinement_ready)
        if not timer.isActive():
            timer.start(max(1, int(remaining * 1000)))
        return True

    def _image_failed(self, source, generation, reason):
        from pathlib import Path
        from ..i18n import tr
        cache = self._thumbnails
        if (self.sender() is not cache or cache.closed or cache.generation != generation or self.project is None
                or not any(asset.canonical_source == source for asset in self.project.media_pool)):
            return
        if getattr(self, '_image_error_generation', None) != (id(cache), generation):
            self._image_error_generation = id(cache), generation
            self._image_errors = set()
        if source not in self._image_errors:
            self._image_errors.add(source)
            self.edit_blocked.emit(tr('读不出这个媒体文件：{name}', name=Path(source).name) + ' · ' + reason)

    def _thumbnail_refinement_ready(self, *_):
        # Decode results can arrive after a gesture has suspended the worker.
        # Keep the latest cells; don't repaint behind the moving cursor.
        if (self._scrub_drag or self._clip_drag is not None or self._drag
                or self._marquee_origin is not None or self._group_drag):
            self._media_refinement_ready(scope='filmstrip')
            return
        # A thumbnail changes video lane pixels, not the ruler, headers or waveforms.
        # Decoder replies can arrive one cell at a time. While moving the
        # caption selection, combine them instead of painting a full lane for
        # each reply. The decoded cells remain available to any normal paint.
        now = perf_counter()
        from ..playback.playback_gc_budget import recent_gui_interaction
        since = getattr(self, '_filmstrip_held_since', None)
        moving = (getattr(self, '_view_motion', False) and self.isVisible()
                  and now - self._last_view_input < .10)
        selecting = (now < getattr(self, '_caption_input_until', 0.) or moving
                     or now < getattr(self,'_filmstrip_edit_until',0.))
        if ((selecting or (since is not None and recent_gui_interaction(.1)))
                and (since is None or now - since < 2.) and not self._following()):
            if since is None:
                self._filmstrip_held_since = now
            timer = getattr(self, '_caption_filmstrip_timer', None)
            if timer is None:
                timer = self._caption_filmstrip_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(self._thumbnail_refinement_ready)
            if not timer.isActive():
                timer.start(100)
            return
        self._filmstrip_held_since = None
        cached=getattr(self,'_static_timeline_cache',None)
        if (not cached or self._following() or self._static_timeline_dirty or self._static_damage is not None
                or getattr(self,'_partition_repaint',False) or getattr(self,'_refinement_repaint',None)
                or cached[3][:2] != (self.visible_start_ms, self.visible_duration_ms)
                or cached[3][3] or getattr(self,'_caption_transform_active',False)):
            self._media_refinement_ready(throttle=True, scope="filmstrip")
            return
        # FilmstripCache coalesces decoder replies for 16 ms. One pass
        # repaints the union, without traversing every lane once per row.
        sources = getattr(self._thumbnails, 'changed_sources', set())
        damage = getattr(self, '_filmstrip_damage', {})
        if not sources or None in sources or not damage:
            rows = self._video_lane_boxes()
        else:
            rows = [box for path in sources for box in damage.get(path, ()) if not box.isEmpty()]
        sources.clear()
        if not rows:
            return
        image = cached[1]
        with self._timeline_paint_pass():
            patched = self._paint_static_rects(image, self._timeline_palette(), image.devicePixelRatioF(), rows, cached[3][4])
        if not patched:
            self._media_refinement_ready(throttle=True, scope="filmstrip")
            return
        region = QRegion()
        for rect in rows:
            region |= QRegion(rect)
        QWidget.update(self, region)

    def set_caption_transform_active(self, active):
        self._caption_transform_active=bool(active)
        if not active and getattr(self,'_media_refinement_pending',False):
            self._media_refinement_pending=False
            self.update()

    def refresh_media_graph(self, *, unchanged_caption_token=None, runtime=None, retained_partition=None) -> None:
        # The immediate graph paint already requests all visible frames.
        # Collect newly decoded cells during the same gesture for one patch.
        if runtime is not None and self.isVisible():
            self._filmstrip_edit_until=perf_counter()+.08
        self._pointer_geometry_cache = None
        self._clear_razor_preview()
        if self.project and not any(
            track.id == self.selected_video_track_id for track in self.project.video_tracks
        ):
            self.selected_video_track_id = self.project.video_tracks[0].id if self.project.video_tracks else ""
        from ..projects.studio_runtime_state import state_for
        canonical = bool(self.project and self.project.render_settings.get('_cue_domain') == 'timeline')
        published=runtime
        if self.project and runtime is None:
            runtime=state_for(self.project)
        tree = getattr(runtime, '_caption_tree', None)
        canonical_rows = tree if tree is not None and 'cues' not in vars(self.project) else self.project.cues if self.project else None
        token = (id(canonical_rows),runtime.language_source_revision) if self.project else None
        indexed = getattr(self, '_indexed_caption_token', None)
        media_only = (unchanged_caption_token is not None and indexed == unchanged_caption_token
                      and token is not None and token[0] == unchanged_caption_token[0])
        if retained_partition and canonical and media_only:
            # A retained razor only splits V1 and its linked A1. Track
            # geometry, caption coordinates, zoom and project extent are identical.
            self._indexed_caption_token = token
            if getattr(self, '_static_timeline_cache', None) and not self._static_timeline_dirty:
                pending = getattr(self, '_partition_repaint', None)
                self._partition_repaint = (min(pending[0], retained_partition[0]),
                                           max(pending[1], retained_partition[1])) if pending else retained_partition
                view = self._picture_view()
                if (view and not view[3] and not view[4] and not self._following()
                        and view[:3] == (self.visible_start_ms, self.visible_duration_ms, self._content_right())):
                    # A cut can cross the dense LOD threshold, changing every
                    # visible media card. The caption rows stay untouched.
                    with self._in_picture(view):
                        rows = self._media_repaint_region()
                    if not rows.isEmpty():
                        QWidget.update(self, rows)
                        return
                QWidget.update(self)
            else:
                self.update()
            return
        if canonical and (token == indexed or media_only):
            self._refresh_project_extent()
            self._indexed_caption_token = token
        elif tree is not None and self._adopt_caption_tree(runtime):
            pass
        elif published is not None:
            self._rebuild_cue_index(published=published)
        else:
            self._rebuild_cue_index()
        self._sync_track_minimum_height()
        self._sync_scrollbars()
        self.update()

    def set_waveform_state(self, state: str, message: str = "") -> None:
        previous = (self.waveform_state, self.waveform_message)
        self.waveform_state = state if state in {"EMPTY", "LOADING", "READY", "ERROR"} else "ERROR"
        self.waveform_message = str(message or "")
        # set_cache already covers new waveform pixels when the label agrees.
        if previous == (self.waveform_state, self.waveform_message):
            return
        self._media_refinement_ready(throttle=previous[0] == self.waveform_state, scope="waveform")

    @measured('playhead_target')
    def set_playhead(self, milliseconds: int) -> None:
        if self._scrub_drag:
            return  # A late decoder observation cannot drag the pointer back.
        self._paint_playhead_at(milliseconds)

    def _paint_playhead_at(self, milliseconds: int) -> None:
        """Invalidate only the old and new transport cursor, including drag."""
        previous = self.playhead_ms
        next_value = self._bounded_time_ms(milliseconds)
        if next_value == previous:
            return
        self.playhead_ms = next_value
        self._playhead_last_update = perf_counter()
        self._refresh_pointer_feedback()
        self._thumbnails.note_activity()
        region = self._transport_cursor_region(previous) | self._transport_cursor_region(next_value)
        if PLAYBACK_PROBE_ENABLED:
            playback_mark('playhead_update_request', project_ms=self.playhead_ms,
                          dirty_rects=region.rectCount(), dirty_width=region.boundingRect().width(),
                          dirty_height=region.boundingRect().height())
        if self._scrub_drag and getattr(self, '_static_timeline_cache', None) and not getattr(self, '_static_timeline_dirty', True):
            # Cursor-only paint is a cached raster blit (<1ms in the audit).
            # Present pointer feedback before its seek work. Ordinary Clock
            # ticks remain coalesced by Qt; never rebuild the base here.
            self._transport_overlay.repaint(region)
        else:
            self._transport_overlay.update(region)

    def _playhead_label_bounds(self, x, milliseconds):
        width = min(112 + 10 * max(0, len(str(max(0, milliseconds) // 3600000)) - 2),
                    max(1, self._content_right() - self.TRACK_HEADER_WIDTH))
        return max(self.TRACK_HEADER_WIDTH, min(x - width / 2, self._content_right() - width)), width

    def _transport_cursor_region(self, milliseconds: int) -> QRegion:
        x = self._time_to_x(milliseconds)
        label_left, width = self._playhead_label_bounds(x, milliseconds)
        # 竖线脏区同样钳在内容区，播放头在视口左侧之外时不弄脏轨头列。
        content_left = self.TRACK_HEADER_WIDTH
        cursor_left = max(content_left, round(x) - 2)
        region = QRegion(QRect(cursor_left, 0, 5, self._canvas_bottom()+2))
        region |= QRegion(QRectF(label_left-2, 2, width+4, 27).toAlignedRect())
        return region.intersected(QRegion(self.rect()))

    def set_snap_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self.snap_enabled:
            return
        self.snap_enabled = enabled
        self._refresh_pointer_feedback()
        if self.project is not None:
            self.project.studio_state["timeline_snap_enabled"] = enabled
        self.snap_changed.emit(enabled)
        self.update()

    def set_bilingual(self, enabled: bool) -> None:
        if not enabled and self.active_subtitle_layer == "translation":
            self._cancel_inline_edit()
            self.set_subtitle_layer("original")
        if self.bilingual == bool(enabled):
            # Reapplying a mode after a media-only splice changes neither
            # translation data nor geometry. Other callers may have new text:
            # the bilingual controls reapply the mode after every undo-stack
            # change (2026-12-06). Only translations that differ from the last
            # time are redrawn (2026-12-07).
            if self.bilingual and not getattr(self, '_partition_repaint', None):
                self._damage_changed_translations()
            return
        self.bilingual = bool(enabled)
        self._sync_scrollbars()
        self.updateGeometry()
        self.update()

    def set_waveform_visible(self, enabled: bool) -> None:
        self.waveform_visible = bool(enabled)
        self._sync_scrollbars()
        self.update()

    @property
    def audio_layers_visible(self):
        return self.waveform_visible or self.spectrogram_visible

    def set_spectrogram_visible(self, enabled):
        self.spectrogram_visible = bool(enabled)
        if enabled and self._spectrogram_tiles is None:
            from .spectrogram_tiles import SpectrogramTiles
            self._spectrogram_tiles = SpectrogramTiles(self)
            self._spectrogram_tiles.repaint_requested.connect(self.update)
        self._sync_scrollbars()
        self.update()

    def set_word_times_visible(self, enabled):
        self.word_times_visible = bool(enabled)
        self.update()

    def set_uncertain_edges_visible(self, enabled):
        self.uncertain_edges_visible = bool(enabled)
        self.update()

    def set_sound_events_visible(self, enabled):
        self.sound_events_visible = bool(enabled)
        self.update()

    def set_subtitle_layer(self, layer: str) -> None:
        self.active_subtitle_layer = layer
        self.selected_lane = "translation" if layer == "translation" else ""
        if layer != "translation":
            self.translation_selected_ids.clear()
        if self.project:
            from ..subtitle_rules.subtitle_translation import container_target
            self.subtitle_target_language = container_target(self.project)
        self.subtitle_layer_changed.emit(layer)

    def update(self, *args):
        self._pointer_geometry_cache = None
        self._exact_zoom_view = None
        # A whole-widget update invalidates the static timeline. A partial
        # one (a rect or region) only records damage that the next paint
        # redraws into the cached picture (timeline_static_damage), unless
        # the picture is already stale. The transport cursor calls
        # QWidget.update directly and reuses it.
        # Keep the backing raster allocated. At 175% DPI discarding it on
        # each followed cue repeatedly destroys/reallocates a multi-MB pixmap.
        if self._record_static_damage(args):
            if self._render_extra_px:
                super().update()  # args are picture coordinates; presenting is one blit
            else:
                super().update(*args)
            return
        self._static_damage = None
        self._ripple_shift = None
        self._static_timeline_dirty = True
        self._partition_repaint = False
        self._refinement_repaint = None
        super().update(*args)

    def closeEvent(self,event):
        self._moving_patch_surface = None
        self._retained_headers = None
        self._thumbnails.close()
        super().closeEvent(event)

    @measured('timeline_paint')
    def paintEvent(self, event):
        self._finish_caption_layout()
        started = perf_counter()
        if PLAYBACK_PROBE_ENABLED:
            playback_mark('timeline_paint_begin', project_ms=self.playhead_ms,
                          dirty_width=event.rect().width(), dirty_height=event.rect().height(),
                          static_dirty=getattr(self, '_static_timeline_dirty', True))
        self._paint_timeline(event)
        if PLAYBACK_PROBE_ENABLED:
            playback_mark('timeline_paint_end', project_ms=self.playhead_ms)
        pending = getattr(self, "_timing_paint_input", None)
        if pending is not None:
            received, row = pending
            row["input_to_paint_ms"] = (perf_counter() - received) * 1000
            row["paint_ms"] = (perf_counter() - started) * 1000
            self._timing_paint_input = None
        feedback=getattr(self,"_selection_feedback_pending",None)
        if feedback is not None:
            now=perf_counter();feedback["input_to_paint_ms"]=(now-feedback.pop("received"))*1000
            feedback["paint_ms"]=(now-started)*1000
            last=getattr(self,"_last_selection_feedback_paint",None)
            feedback["update_interval_ms"]=(now-last)*1000 if last is not None else None
            self._last_selection_feedback_paint=now
            rows=getattr(self,"selection_feedback_metrics",[]);rows.append(feedback)
            self.selection_feedback_metrics=rows[-128:];self._selection_feedback_pending=None

    def _static_shift(self, view, dpr):
        """Device pixels to shift the cached picture left, or None to redraw it.

        Reuse needs the same zoom and content width, a view that only moved
        right since the picture was drawn, and drawn pixels still covering
        it. Rounding to whole device pixels leaves the cached content at most
        half a device pixel from the live mapping; it is redrawn exactly when
        the overscan runs out or anything else invalidates it.
        """
        if view is None:
            return None
        start, duration, right, extra, without_clock_selection = view
        if duration != self.visible_duration_ms or right != self._content_right():
            return None
        if without_clock_selection and not self._clock_selection_is_dynamic():
            return None
        moved = self.visible_start_ms - start
        if moved == 0 or (self._at_panned_picture(view) and not getattr(self, '_refinement_repaint', None)
                          and not getattr(self, '_partition_repaint', False)):
            return 0
        if moved < 0 or extra <= 0:
            return None
        shift = round(moved * (right - self.TRACK_HEADER_WIDTH) / max(1, duration) * dpr)
        return shift if shift <= extra * dpr else None

    def _render_static(self, backing, palette, extra, without, *, media_partition=False, patch=None):
        """Draw the static picture (``extra`` px of follow overscan).

        ``patch`` (a QRect or QRegion) redraws only that part of the current picture:
        the painter is already translated and the waveform display state of
        the full picture stays as it is.
        """
        if patch is None and getattr(self, '_waveform_repaint_region', None) is None:
            self._display_wave_windows = {}
            self._display_wave_rects = {}
            if media_partition != 'audio':
                self._wave_reveals = []
        selection = (self.selected_id, self.selected_ids, self.selection_scope)
        duration, overscan = self.visible_duration_ms, self._render_extra_px
        # The marquee is drawn entirely in the dynamic pass, including selected
        # media. A refinement or resize must not bake a transient choice in.
        media_selection = None
        if self._marquee_origin is not None:
            media_selection = (self.selected_segment_id, self.selected_segment_ids,
                               self.selected_video_clip_id, self.selected_audio_clip_ids)
            self.selected_segment_id, self.selected_segment_ids = "", set()
            self.selected_video_clip_id, self.selected_audio_clip_ids = "", set()
        if without or media_selection is not None:
            self.selected_id, self.selected_ids, self.selection_scope = "", set(), SelectionScope.empty()
        try:
            if extra:
                # Same pixels per millisecond, a wider content area and window.
                content = self._content_right() - self.TRACK_HEADER_WIDTH
                backing.fillRect(QRectF(0, 0, self.width() + extra, self.height()), QColor(palette.background))
                self._render_extra_px = extra
                self.visible_duration_ms = round(duration * (content + extra) / content)
                self._paint_timeline_contents(backing, QPaintEvent(QRect(0, 0, self.width() + extra, self.height())),
                                              palette, media_partition=media_partition)
            else:
                self._paint_timeline_contents(backing, QPaintEvent(patch if patch is not None else self.rect()),
                                              palette, media_partition=media_partition)
        finally:
            self._render_extra_px = overscan
            self.visible_duration_ms = duration
            self.selected_id, self.selected_ids, self.selection_scope = selection
            if media_selection is not None:
                (self.selected_segment_id, self.selected_segment_ids,
                 self.selected_video_clip_id, self.selected_audio_clip_ids) = media_selection

    @contextmanager
    def _timeline_paint_pass(self):
        """Share layout within one raster pass, including decoder callbacks.

        Fractional row edges can involve neighbouring waveforms. Keep their
        misses on the tile worker even when painting outside paintEvent.
        """
        previous_geometry = getattr(self, '_paint_geometry_cache', None)
        previous_jobs = getattr(self, '_waveform_tile_jobs', None)
        self._paint_geometry_cache = {}
        jobs = self._waveform_tile_jobs = {}
        try:
            yield
        finally:
            self._paint_geometry_cache = previous_geometry
            self._waveform_tile_jobs = previous_jobs
        if jobs:
            worker = getattr(self, '_waveform_tile_worker', None)
            if worker is None:
                from .waveform_tiles import WaveformTileWorker
                self._waveform_tile_worker = worker = WaveformTileWorker(self)
                worker.ready.connect(self._waveform_tile_ready)
            worker.submit(jobs, self.project)

    def draws_an_edit(self) -> bool:
        """The next paint makes the picture of the film anew, not only the playhead."""
        return bool(getattr(self, '_static_timeline_dirty', False) or self._ripple_shift is not None
                    or self._static_damage is not None)

    def _paint_timeline(self, event):
        with self._timeline_paint_pass():
            self._paint_timeline_frame(event)

    def prepare_static_picture(self) -> bool:
        """Build the static picture now, without painting the widget.

        For opening readiness (2026-11-19): grab() of the timeline also ran
        the whole window's pending layout, every hidden page included (the
        model workshop's cards, Home), 0.2-0.3 s while a project opened. The
        next real paint only blits this picture. False without a project or
        a size to draw at.
        """
        if self.project is None or self.width() <= 0 or self.height() <= 0:
            return False
        with self._timeline_paint_pass():
            self._static_picture(self._timeline_palette(), self.devicePixelRatioF())
        return True

    def _paint_timeline_frame(self, event):
        palette = self._timeline_palette()
        dpr = self.devicePixelRatioF()
        image, shift = self._static_picture(palette, dpr)
        self._paint_timeline_present(event, image, shift, palette, dpr)

    def _static_picture(self, palette, dpr):
        """(picture, device-pixel shift) of the static layer, drawn if stale."""
        key = (self.width(), self.height(), dpr, palette, self.font().key())
        cached = getattr(self, "_static_timeline_cache", None)
        self._paint_item_counts = {'viewport_height': self.height()}
        self._paint_envelope_hits = self._paint_envelope_misses = 0
        wheel_extra = self._wheel_overscan(cached, dpr)
        shift = None
        if cached is not None and cached[0] == key and not getattr(self, '_static_timeline_dirty', False):
            shift = self._static_shift(cached[3] if len(cached) > 3 else None, dpr)
        slid = False
        if self._ripple_shift is not None:
            # The edit's own paint slides the picture (timeline_static_ripple).
            began = perf_counter()
            slid = shift is not None and self._slide_ripple(cached, shift, palette, dpr)
            self._ripple_shift = None
            if slid:
                self._static_patch_seconds = perf_counter() - began
            else:
                shift = None
                self._static_timeline_dirty = True
        refinement = getattr(self, '_refinement_repaint', None)
        if (shift is None and self._zoom_preview_wanted and cached is not None and cached[0] == key
                and not getattr(self, '_static_timeline_dirty', False)
                and not getattr(self, '_partition_repaint', False)):
            # A zoom in motion stretches the picture (timeline_static_zoom).
            # Media that arrives meanwhile is drawn by the settling redraw.
            preview = self._zoom_preview_picture(cached, palette, dpr)
            if preview is not None:
                self._last_paint_stats = {**cached[2], 'static_cache_hit': False, 'static_zoom_preview': True}
                return preview, 0
        if (shift is None and not wheel_extra and cached is not None and cached[0] == key
                and not getattr(self, '_static_timeline_dirty', False)
                and not refinement and not getattr(self, '_partition_repaint', False)):
            # A pan at the same zoom scrolls the picture (timeline_static_pan).
            began = perf_counter()
            if self._pan_static_picture(cached, palette, dpr):
                self._static_patch_seconds = perf_counter() - began
                self._last_paint_stats = {**cached[2], 'static_cache_hit': False, 'static_pan_patch': True}
                return self._static_timeline_cache[1], 0
        if refinement:
            # A broader result may have arrived while the waveform repaint
            # was queued. Include it before clearing the refinement timer.
            scopes = getattr(self, '_pending_refinement_scopes', set())
            waveform_only = refinement == "audio" and not (scopes - {"waveform"})
            began = perf_counter()
            followed = shift is not None and bool(cached[3][3])
            if shift is not None and not getattr(self, '_partition_repaint', None) and (self._static_damage is None or followed):
                if waveform_only:
                    patched = self._patch_waveform_rows(cached, palette, dpr)
                    statistic = 'waveform_row_repaint'
                else:
                    patched = self._patch_media_picture(cached[1], palette, cached[3], dpr)
                    statistic = 'media_patch'
                if patched:
                    counts = {**cached[2], **self._paint_item_counts}
                    self._static_timeline_cache = (key, cached[1], counts, cached[3])
                    cached = self._static_timeline_cache
                    self._finish_static_refresh(began)
                    self._last_paint_stats = {**counts, 'static_cache_hit': False,
                                              'static_shift_px': shift, statistic: True}
                    if self._static_damage is None:
                        return cached[1], shift
                else:
                    shift = None
            else:
                shift = None
        if getattr(self, '_partition_repaint', False):
            span = self._partition_repaint
            self._partition_repaint = False
            began = perf_counter()
            if (shift == 0 and self._static_damage is None
                    and cached[3][0] == self.visible_start_ms and not cached[3][3] and not cached[3][4]
                    and not self._following()
                    and getattr(self, '_partition_cached_selection', None) == self._drawn_media_selection()
                    and self._patch_media_rows(cached[1], palette, dpr, span, cached[2].get('video_dense_lod'))):
                counts = {**cached[2], **self._paint_item_counts}
                self._static_timeline_cache = (key, cached[1], counts, cached[3])
                self._static_layout_sig = self._static_layout_signature()
                self._static_media_edges = self._media_row_edges()
                self._static_rendered_at = perf_counter()
                self._static_render_seconds = self._static_rendered_at-began
                self._last_paint_stats = {**counts, 'static_cache_hit':False, 'retained_media_repaint':True}
                return cached[1], 0
            if shift is None or not (cached[3][3] or cached[3][4]) or not self._damage_media_span(cached[3], span):
                shift = None  # playing: the span joins the damage below
        if shift is not None and self._static_damage is not None:
            began = perf_counter()
            if self._patch_static_damage(cached[1], palette, dpr, cached[3]):
                self._static_patch_seconds = perf_counter() - began
                self._last_paint_stats = {**cached[2], 'static_cache_hit': False, 'static_damage_patch': True}
                return cached[1], shift
            shift = None
        if shift is None:
            following = self._following()
            content = self._content_right() - self.TRACK_HEADER_WIDTH
            extra = wheel_extra or (round(content * self.FOLLOW_OVERSCAN) if following and content > 1 else 0)
            size = (max(1, round((self.width() + extra) * dpr)), max(1, round(self.height() * dpr)))
            if cached is not None and cached[0] == key and (cached[1].width(), cached[1].height()) == size:
                image = cached[1]
            else:
                image = QPixmap(*size)
                image.setDevicePixelRatio(dpr)
            # First paint can install fallback fonts while drawing icons.
            header_key = self._edit_header_key(key) if cached is not None else None
            retained = self._retained_headers
            fixed_headers = self._fixed_headers_for_zoom(cached, key, dpr)
            if retained is not None and retained[0] == header_key:
                fixed_headers = retained[1]
            image.fill(Qt.GlobalColor.transparent)
            render_started = perf_counter()
            without = self._clock_selection_is_dynamic()
            current = origin = self.visible_start_ms
            if wheel_extra:
                # Centre the current view within the same overscan playback
                # uses. Only the raster moves; hit tests keep the real clock.
                origin = max(self._scroll_minimum(), current - round(self.visible_duration_ms * extra / (2 * content)))
            view = (origin, self.visible_duration_ms, self._content_right(), extra, without)
            self._using_fixed_headers = fixed_headers is not None
            backing = QPainter(image)
            try:
                self.visible_start_ms = origin
                backing.setFont(self.font())
                self._render_static(backing, palette, extra, without)
                if fixed_headers is not None:
                    backing.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
                    backing.drawPixmap(0, 0, fixed_headers)
                    self._paint_item_counts['fixed_headers_reused'] = True
            finally:
                self.visible_start_ms = current
                self._using_fixed_headers = False
                backing.end()
            if header_key is not None and fixed_headers is None:
                column = image.copy(0, 0, round((self.TRACK_HEADER_WIDTH - 4) * dpr), image.height())
                self._retained_headers = None if column.isNull() else (header_key, column)
            self._static_timeline_cache = (key, image, dict(self._paint_item_counts), view)
            self._moving_patch_surface = None
            self._partition_cached_selection = self._drawn_media_selection()
            self._static_timeline_dirty = False
            self._static_damage = None
            # An edit, resize or theme change can already have replaced
            # the approximate pan/zoom/ripple with this exact raster. Its
            # pending settle must not invalidate the same picture again.
            if self._static_pan_settle is not None:
                self._static_pan_settle.stop()
            self._wheel_picture = view if wheel_extra else None
            if wheel_extra:
                self._schedule_static_settle(PAN_SETTLE_MS)
            self._end_zoom_preview()
            self._ripple_settling = False
            self._static_media_edges = self._media_row_edges()
            self._drawn_translation_selection = self._translation_selection()
            self._static_full_seconds = perf_counter() - render_started
            self._static_dense_overview = bool(self._paint_item_counts.get('dense_cue_overview'))
            with self._in_picture(view):
                self._static_layout_sig = self._static_layout_signature()
            self._static_media_duration = self._duration_ms()
            self._finish_static_refresh(render_started)
            self._last_paint_stats = {**self._paint_item_counts, 'static_cache_hit': False}
            shift = self._static_shift(view, dpr) if wheel_extra else 0
        else:
            image = cached[1]
            self._last_paint_stats = {**cached[2], 'static_cache_hit': not slid, 'static_shift_px': shift}
            if slid:
                self._last_paint_stats['static_ripple_slide'] = True
        return image, shift

    def _patch_media_picture(self, image, palette, view, dpr):
        band = self._pinned_media_band()
        top = round(band.top() * dpr)
        end = min(image.height(), round((band.top() + band.height()) * dpr))
        if end <= top:
            return False
        patch = QPixmap(image.width(), end - top)
        if patch.isNull():
            return False
        patch.setDevicePixelRatio(dpr)
        patch.fill(Qt.GlobalColor.transparent)
        offset = top / dpr
        visible_start = self.visible_start_ms
        # Paint in the cache's coordinates. During playback its overscan
        # still covers the current view, which is displayed with `shift`.
        backing = QPainter(patch)
        try:
            backing.setFont(self.font())
            backing.translate(0, -offset)
            self.visible_start_ms = view[0]
            self._render_static(backing, palette, view[3], view[4], media_partition="pinned")
        finally:
            self.visible_start_ms = visible_start
            backing.end()
        backing = QPainter(image)
        try:
            backing.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            backing.drawPixmap(QPointF(0, offset), patch)
        finally:
            backing.end()
        return True

    def _finish_static_refresh(self, started):
        # The picture includes every media refinement delivered before the
        # paint. A later result can schedule another one.
        self._refinement_repaint = None
        self._wave_patch_region = QRegion()
        self._wave_patch_all = False
        self.__dict__.get('_pending_refinement_scopes', set()).clear()
        refinement_timer = getattr(self, '_refinement_throttle_timer', None)
        if refinement_timer is not None and refinement_timer.isActive():
            refinement_timer.stop()
        self._static_rendered_at = perf_counter()
        self._static_render_seconds = self._static_rendered_at - started

    def _paint_timeline_present(self, event, image, shift, palette, dpr):
        painter = QPainter(self)
        try:
            outlined = getattr(self, '_outlined_media', None), getattr(self, '_media_outline_region', QRegion())
            self._draw_timeline_layers(painter, image, shift, palette, dpr)
        finally:
            painter.end()
        if outlined != (self._outlined_media, self._media_outline_region):
            # Whoever changed the choice may have asked for another part of the lanes only.
            missed = (outlined[1] | self._media_outline_region) - event.region()
            if not missed.isEmpty():
                QWidget.update(self, missed)

    def _draw_timeline_layers(self, painter, image, shift, palette, dpr):
        if shift == 0 and image.width() == round(self.width() * dpr):
            painter.drawPixmap(0, 0, image)
        else:
            # Track headers stay; the time-mapped content moves left by whole
            # device pixels; the column right of the content is background.
            right = self._content_right()
            painter.save()
            painter.setClipRect(QRect(0, 0, self.TRACK_HEADER_WIDTH, self.height()))
            painter.drawPixmap(0, 0, image)
            painter.setClipRect(QRect(self.TRACK_HEADER_WIDTH, 0, right - self.TRACK_HEADER_WIDTH, self.height()))
            painter.drawPixmap(QPointF(-shift / dpr, 0), image)
            painter.restore()
            painter.fillRect(QRect(right, 0, self.width() - right, self.height()), QColor(palette.background))
        view = self._static_timeline_cache[3]
        if getattr(self, '_wave_reveals', None):
            self._paint_wave_reveals(painter, shift / dpr)
        if view[4] and self.selected_id:
            # The playing caption's selection, outlined like a selected clip.
            rect = self._active_cue_rect(self.selected_id)
            if not rect.isEmpty():
                painter.save()
                painter.setClipRect(self._track_viewport())
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(QPen(QColor(palette.clip_selected_border), 3.0))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 6, 6)
                painter.restore()
        self._outlined_media = self._media_selection_key()
        if self._marquee_rect is not None:
            self._media_outline_region = QRegion()          # drawn with the box, on ground the box repaints
        else:
            zoomed = self._last_paint_stats.get('static_zoom_preview')
            with self._in_picture(None if zoomed else view):
                # On the grid of the picture: rounding to device pixels must not move an outline off its card.
                painter.save()
                painter.setClipRect(QRect(self.TRACK_HEADER_WIDTH, 0,
                                          max(0, self._content_right() - self._render_extra_px - self.TRACK_HEADER_WIDTH),
                                          self.height()), Qt.ClipOperation.IntersectClip)
                painter.translate(-shift / dpr, 0)
                self._media_outline_region = self._paint_media_selection(painter, palette).translated(-round(shift / dpr), 0)
                painter.restore()
        self._paint_item_counts = {'viewport_height': self.height()}
        if (self._drag or self.waveform_timing.gesture or self._rehearsing) and self._timing_preview:
            speaker_rects,translation,_waveform=self._track_layout()
            rows=list(speaker_rects.values())+([translation] if translation else [])
            if rows:
                top=min(row.top() for row in rows);bottom=max(row.bottom() for row in rows)
                # Paint only visible caption content. Headers, the ruler, and
                # lanes below a vertically scrolled row stay in the base.
                region = self._track_viewport().intersected(
                    QRectF(self.TRACK_HEADER_WIDTH, top, self._content_right()-self.TRACK_HEADER_WIDTH,
                           bottom-top+2))
                painter.save()
                painter.setClipRect(region)
                self._paint_timeline_contents(painter,QPaintEvent(region.toAlignedRect()),palette,timing_only=True)
                painter.restore()
            self._paint_timing_guides(painter,palette)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._paint_active_cues(painter, palette)
        ranges = getattr(self, "_rough_ranges", ())
        if ranges and self.project is not None:
            from bisect import bisect_left
            first = bisect_left(ranges, self.visible_start_ms, key=lambda r: r[1])
            for i in range(first, len(ranges)):
                start, end = ranges[i]
                left = max(self.TRACK_HEADER_WIDTH, self._time_to_x(start))
                if left >= self._content_right():
                    break
                right = min(self._content_right(), self._time_to_x(end))
                if right > left:
                    painter.fillRect(QRectF(left, self.RULER_HEIGHT-5, right-left, 5), QColor("#ed6854"))
        preview_range = getattr(self, "_rough_audition", None) or getattr(self, "_highlight_preview_range", None)
        if preview_range:
            start, end = preview_range
            left=max(self.TRACK_HEADER_WIDTH,self._time_to_x(start))
            right=min(self._content_right(),self._time_to_x(end))
            if right>left:
                painter.save()
                tint=QColor(palette.clip_selected_border)
                tint.setAlpha(28)
                painter.fillRect(QRectF(left,0,right-left,self.height()),tint)
                painter.setPen(QPen(QColor(palette.clip_selected_border),2))
                painter.drawRect(QRectF(left,2,right-left,max(4,self.RULER_HEIGHT-4)))
                painter.drawText(QRectF(left+5,2,max(0,right-left-10),self.RULER_HEIGHT-4),
                                 Qt.AlignmentFlag.AlignVCenter,tr('本次查看范围'))
                key=getattr(self,'_highlight_key_moment',None)
                if key is not None:
                    x=self._time_to_x(key)
                    painter.drawLine(QPointF(x,0),QPointF(x,self.height()))
                painter.restore()
        self._paint_media_drop_preview(painter, palette)
        if self.selected_gap:
            track_id, start, end = self.selected_gap
            row = self._audio_track_rects().get(track_id) or self._video_track_rect(track_id)
            left = max(self.TRACK_HEADER_WIDTH, self._time_to_x(start))
            right = min(self._content_right(), self._time_to_x(end))
            color = QColor(palette.clip_selected_border)
            color.setAlpha(45)
            rect = QRectF(left, row.top()+3, max(0, right-left), row.height()-6)
            painter.fillRect(rect, color)
            painter.setPen(QPen(QColor(palette.clip_selected_border), 1, Qt.PenStyle.DashLine))
            painter.drawRect(rect)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, tr('空白 · {key} 闭合', key=self._delete_key_text()))
        if self._group_drag and self._group_drag.get('moved'):
            self._paint_selection_feedback(painter, palette, moving=True)
        if self._marquee_rect is not None:
            self._paint_selection_feedback(painter, palette)
            self._paint_marquee(painter, palette)
        self._paint_edge_feedback(painter, palette)
        self.waveform_timing.paint(painter, palette)
        from .timeline_track_gain import paint_line
        paint_line(self, painter)
        from .transition_length import paint as paint_transition_drag
        paint_transition_drag(self, painter, palette)
        self._paint_media_edges(painter, palette)
        self._paint_range_feedback(painter, palette)
        self._paint_track_resize_grips(painter, palette)
        # The lane edge under the pointer or being dragged (track height).
        if self._track_resize_drag is not None or self._track_resize_hover_target:
            self._paint_track_resize_feedback(painter, palette)
        if self.tool_mode == "razor":
            # Dynamic layer over the cached raster; never dirties the base.
            from . import timeline_razor
            timeline_razor.paint(self, painter, palette, self._razor_resolution())
            self._paint_media_razor(painter, palette)
        elif self.tool_mode == "merge":
            from . import timeline_merge
            timeline_merge.paint(self, painter, palette, self._merge_preview_state())

    def _patch_waveform_rows(self, cached, palette, dpr):
        image, view = cached[1], cached[3]
        region = QRegion()
        width = math.ceil(image.width()/dpr)
        for rect in self._audio_track_rects().values():
            row = rect.toAlignedRect()
            if row.top() < self.RULER_HEIGHT:
                return False
            region |= QRegion(QRect(0,row.top(),width,row.height()))
        dirty = getattr(self, '_wave_patch_region', QRegion())
        partial = not getattr(self, '_wave_patch_all', False) and not dirty.isEmpty()
        if partial:
            region &= dirty
        if region.isEmpty():
            return False
        bounds = region.boundingRect()
        # Align to the cached picture's device pixels. Rounding the logical
        # origin shifts the waveform (and its cut creases) at fractional DPI.
        pixels = QTransform.fromScale(dpr, dpr).mapRect(QRectF(bounds)).toAlignedRect()
        origin = QPointF(pixels.left()/dpr, pixels.top()/dpr)
        scratch = QPixmap(pixels.size())
        scratch.setDevicePixelRatio(dpr)
        scratch.fill(Qt.transparent)
        painter = QPainter(scratch)
        current = self.visible_start_ms
        arrivals = self._wave_arrivals = []
        # Preserve the rest of the viewport's tile locations while painting
        # only the newly arrived pieces into this small translated device.
        self._waveform_repaint_region = region if partial else None
        try:
            self.visible_start_ms = view[0]
            painter.translate(-origin)
            painter.setFont(self.font())
            self._render_static(painter, palette, view[3], view[4], media_partition="audio")
        finally:
            self._waveform_repaint_region = None
            self._wave_arrivals = None
            self.visible_start_ms = current
            painter.end()
        reveals = self.__dict__.setdefault('_wave_reveals', [])
        started = perf_counter()
        for area in arrivals:
            area = area.intersected(bounds)
            if not area.isEmpty() and region.contains(area) and self.isVisible():
                pixels = QTransform.fromScale(dpr, dpr).mapRect(QRectF(area)).toAlignedRect()
                reveals.append((started, area, image.copy(pixels)))
        painter = QPainter(image)
        try:
            painter.setClipRegion(region)
            painter.drawPixmap(origin, scratch)
        finally:
            painter.end()
        return True

    def _paint_wave_reveals(self, painter, shift):
        now = perf_counter()
        painter.save()
        painter.setClipRect(QRect(self.TRACK_HEADER_WIDTH, 0, self._content_right()-self.TRACK_HEADER_WIDTH,
                                  self.height()), Qt.ClipOperation.IntersectClip)
        for started, area, previous in self._wave_reveals:
            progress = (now - started) / .120
            if progress >= 1:
                continue
            progress = max(0., progress)
            painter.setOpacity(1 - progress * progress * (3 - 2 * progress))
            painter.drawPixmap(QRectF(area).translated(-shift, 0), previous, QRectF(previous.rect()))
        painter.restore()
        if self._wave_reveals:
            timer = getattr(self, '_wave_present_timer', None)
            if timer is None:
                timer = self._wave_present_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setTimerType(Qt.TimerType.PreciseTimer)
                timer.timeout.connect(self._update_wave_reveals)
            if not timer.isActive():
                timer.start(15)

    def _update_wave_reveals(self):
        cached = getattr(self, '_static_timeline_cache', None)
        if not cached or not self.isVisible():
            self._wave_reveals = []
            return
        dpr = self.devicePixelRatioF()
        shift = self._static_shift(cached[3], dpr) or 0
        dirty = QRegion()
        for _, area, _ in self._wave_reveals:
            dirty |= QRegion(QRectF(area).translated(-shift/dpr, 0).toAlignedRect())
        now = perf_counter()
        self._wave_reveals = [item for item in self._wave_reveals if now - item[0] < .120]
        if not dirty.isEmpty():
            QWidget.update(self, dirty)

    def _media_repaint_region(self):
        region = QRegion()
        for rect in (*self._lanes_with_rows().values(), *self._audio_track_rects().values()):
            region |= QRegion(rect.toAlignedRect().intersected(self.rect()))
        return region

    def _patch_media_rows(self, image, palette, dpr, span, prior_lod):
        # Several existing lane painters replace their clip. Render to a
        # private device, then blit only the video and audio rows into the
        # previous correct static picture.
        region = self._media_repaint_region()
        if region.isEmpty():
            return False
        # Repaint the whole original clip, its outer joins and the track
        # header. Time mapping and the neighbours' full shapes stay exact.
        left = math.floor(self._time_to_x(span[0])) - 32
        right = math.ceil(self._time_to_x(span[1])) + 32
        left, right = max(0,left), min(self.width(),right)
        columns = QRegion(QRect(0,0,self.TRACK_HEADER_WIDTH,self.height()))
        if right >= self.TRACK_HEADER_WIDTH and left <= self._content_right():
            columns |= QRegion(QRect(left,0,max(1,right-left+1),self.height()))
        else:
            # An off-screen split still changes the track's header count.
            left = right = self.TRACK_HEADER_WIDTH
        region &= columns
        # A narrow clip can still have a rounded cap or join wider than its
        # true interval. Include neighbours beyond the copied columns.
        # A long original clip may fill the viewport. It still does not
        # invalidate the captions. Crop the device on whole pixel boundaries.
        bounds = region.boundingRect()
        top = max(0, math.floor((bounds.top() - 32) * dpr))
        end = min(image.height(), math.ceil((bounds.bottom() + 33) * dpr))
        width = min(image.width(), math.ceil((bounds.right() + 33) * dpr))
        scratch = QPixmap(width, end - top)
        if scratch.isNull():
            return False
        scratch.setDevicePixelRatio(dpr)
        scratch.fill(Qt.transparent)
        painter = QPainter(scratch)
        try:
            self._partition_time_window = (self._x_to_time(left-32)-1, self._x_to_time(right+32)+1)
            painter.setFont(self.font())
            painter.translate(0, -top / dpr)
            # Keep the sample windows of untouched rows as well. Their
            # progressive updates still have to invalidate the backing.
            self._paint_timeline_contents(painter, QPaintEvent(self.rect()), palette, media_partition=True)
        finally:
            painter.end()
            self._partition_time_window = None
        if prior_lod != self._paint_item_counts.get('video_dense_lod'):
            return False
        painter = QPainter(image)
        try:
            painter.setClipRegion(region)
            painter.drawPixmap(QPointF(0, top / dpr), scratch)
        finally:
            painter.end()
        return True

    def restore_transport_paint(self):
        """One foreground invalidation; the ordinary clock owns later frames."""
        if not QApplication.mouseButtons():
            self.finish_scrub(commit=False)
            self._range_release(cancel=True)
        overlay=self._transport_overlay
        overlay.setGeometry(self.rect())
        overlay.show()
        overlay.raise_()
        overlay.update(self._transport_cursor_region(self.playhead_ms))

    def _zoom_at(self, x: float, factor: float) -> None:
        from .timeline_zoom_slider import overview_span
        self.hold_manual_view()
        self._thumbnails.note_activity()
        anchor_x = min(self._content_right(), max(self.TRACK_HEADER_WIDTH, x))
        anchor = self._x_to_time(anchor_x)
        maximum = overview_span(self._duration_ms()) if self._duration_ms() else 18_000_000
        visible = round(min(maximum, max(1000, self.visible_duration_ms * factor)))
        ratio = (anchor_x - self.TRACK_HEADER_WIDTH) / max(1, self._content_right() - self.TRACK_HEADER_WIDTH)
        self._zoom_step = True
        try:
            self.set_visible_window(round(anchor - visible * ratio), visible)
        finally:
            self._zoom_step = False

    def wheelEvent(self, event: QWheelEvent):
        # Windows Qt translates Alt+vertical wheel into angleDelta().x().
        # Trackpads may supply only pixelDelta; a phase/end event can be zero.
        # Read one signed component, so neither fallback nor propagation applies
        # the same wheel event twice. Keep the existing per-event pan/zoom step.
        angle, pixel = event.angleDelta(), event.pixelDelta()
        delta = angle.y() or angle.x() or pixel.y() or pixel.x()
        if not delta:
            event.accept()
            return
        if self._puppets_open and self.puppet_rows.wheel(event, delta):
            event.accept()
            return
        vertical = self.vertical_scrollbar
        modifiers = event.modifiers()
        # Qt normally maps physical Command to ControlModifier on Cocoa;
        # accepting Meta there also covers physical Control and unswapped keys.
        zoom_keys = Qt.KeyboardModifier.ControlModifier
        if sys.platform == "darwin":
            zoom_keys |= Qt.KeyboardModifier.MetaModifier
        if (not modifiers & zoom_keys and vertical.maximum() > vertical.minimum()
                and (modifiers & Qt.KeyboardModifier.ShiftModifier or event.position().x() < self.TRACK_HEADER_WIDTH)):
            # 2026-11-27 (user: people do not find how to scroll down to the lower or unfolded
            # tracks; the plain wheel moves through time). The wheel over the track names, or
            # Shift+wheel anywhere, scrolls the rows up and down when they do not all fit.
            step = (round(-delta * max(24, self._speaker_track_height()) / 120) if not angle.isNull() else -delta)
            vertical.setValue(vertical.value() + step)
            event.accept()
            return
        if modifiers & zoom_keys:
            steps = delta / (120 if not angle.isNull() else 100)
            self._zoom_at(event.position().x(), .8 ** max(-100, min(100, steps)))
        else:
            self.hold_manual_view()
            self._thumbnails.note_activity()
            shift = (round(-delta * self.visible_duration_ms * .12 / 120)
                     if not angle.isNull() else
                     round(-delta * self.visible_duration_ms / max(1, self._content_right()-self.TRACK_HEADER_WIDTH)))
            before = self.visible_start_ms
            self.set_visible_window(before + shift, self.visible_duration_ms)
            self._note_wheel_pan(before)
        if self.tool_mode == "razor" and self._razor_drag is None:
            # Keep the hover cut under the pointer after zooming/scrolling.
            self._update_razor_hover(event.position(), event.modifiers())
        event.accept()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Use the actual reserved width on both sides. The styled scrollbar
        # differs from sizeHint(); even an unchanged resize after navigation
        # otherwise multiplies the zoom on every return.
        old_width = event.oldSize().width() - self.TRACK_HEADER_WIDTH - self.vertical_scrollbar.width()
        new_width = self._content_right() - self.TRACK_HEADER_WIDTH
        if getattr(self, '_preserve_zoom_on_resize', False) or getattr(self, '_workspace_resizing', False):
            pass
        elif old_width > 1 and new_width > 1 and self._view_mode == 'manual':
            self.visible_duration_ms = max(1000, round(self.visible_duration_ms * new_width / old_width))
        elif self._view_mode == 'fit':
            self.fit_all_time()
        self._sync_scrollbars()
        self._refresh_pointer_feedback()
        overlay = getattr(self, '_transport_overlay', None)
        if overlay is not None:
            overlay.setGeometry(self.rect())
