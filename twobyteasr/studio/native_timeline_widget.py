"""Opt-in native drawing surface for the existing WaveformTimeline controller.

Keep the exact signal connections, PlaybackClock, command owners, capture and
undo stack. A transparent-for-input child owns only the pixels to the right
of the headers. Qt still has a complete renderer for specialized tools.
"""

from __future__ import annotations

import logging
import sys
import sysconfig
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer
from PySide6.QtGui import QPlatformSurfaceEvent
from PySide6.QtWidgets import QApplication, QWidget

from . import native_timeline_paint as paint
from .native_timeline_input import NativeTimelineInput
from .native_timeline_projection import TimelineProjection
from .studio_timeline import WaveformTimeline

_log = logging.getLogger(__name__)


def load_canvas():
    """Load just this checkout's ABI-matched extension, never a sibling build."""
    name = 'tb_timeline_canvas'
    folder = Path(__file__).resolve().parents[2] / 'native' / name / 'artifacts'
    path = folder / (name + sysconfig.get_config_var('EXT_SUFFIX'))
    if sys.platform != 'win32' or not path.is_file():
        return None
    spec = spec_from_file_location(name, path)
    if not spec or not spec.loader:
        return None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    if getattr(module, 'API_VERSION', None) != 2:
        return None
    return module.Canvas()


def create_timeline(default):
    """Invoked only by Studio's explicit native-timeline branch."""
    if default is WaveformTimeline and QApplication.platformName() == 'windows':
        try:
            canvas = load_canvas()
            if canvas is not None:
                return NativeTimelineWidget(canvas=canvas)
        except (ImportError, OSError, RuntimeError):
            _log.exception('Timeline extension unavailable')
    return default()


class _SurfaceLease(QObject):
    """Qt's destroyed signal comes too late for a swapchain on Windows."""

    def __init__(self, owner, canvas):
        super().__init__(owner)
        self.canvas = canvas
        self.hwnd = 0
        self.adapter = ''

    def attach(self, widget):
        hwnd = int(widget.winId())
        if self.hwnd != hwnd:
            self.release()
            window = widget.windowHandle()
            if not hwnd or window is None:
                raise RuntimeError('missing native child window')
            window.installEventFilter(self)
            self.adapter = self.canvas.attach(hwnd)
            self.hwnd = hwnd

    def release(self):
        if self.hwnd:
            self.hwnd = 0
            self.canvas.detach()

    def eventFilter(self, obj, event):
        if (
            event.type() == QEvent.Type.PlatformSurface
            and event.surfaceEventType() == QPlatformSurfaceEvent.SurfaceEventType.SurfaceAboutToBeDestroyed
        ):
            self.release()
        return False


class _Surface(QWidget):
    def __init__(self, timeline, canvas):
        super().__init__(timeline)
        self.setObjectName('studioTimelineCanvas')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.lease = _SurfaceLease(self, canvas)
        self.installEventFilter(self.lease)

    def paintEvent(self, event):
        # Never let a QWidget style fill or erase the swapchain.
        pass


class NativeTimelineWidget(NativeTimelineInput, WaveformTimeline):
    """Host is a normal WaveformTimeline even after a failed device."""

    native_active = False
    _track_resize_hint = False

    def __init__(self, parent=None, *, canvas):
        super().__init__(parent)
        self.canvas = canvas
        self.projection = TimelineProjection(canvas)
        self.surface = None
        self.native_failure = ''
        self.native_active = False
        self.native_frames = 0
        self.native_frame_size = None
        self._native_headers = self._native_font = self._native_view = None
        self._native_rows = None
        self._just_presented = None
        self._native_brush_dirty = True
        self._skipped = 0
        self._retry_surface = QTimer(self)
        self._retry_surface.setSingleShot(True)
        self._retry_surface.timeout.connect(self.update)
        self._coast = QTimer(self)
        self._coast.setTimerType(Qt.TimerType.PreciseTimer)
        self._coast.setInterval(8)
        self._coast.timeout.connect(self._inertia)
        self._velocity = self._remainder = 0.0
        self._last_pan = self._motion_time = 0.0
        self._native_marquee = False
        self._count_only = False

    def _supports_frame(self):
        # A custom Qt overlay needs the Qt backing store. Keep the same
        # controller alive, and resume the surface when that tool closes.
        if self.native_failure or self.project is None or self.width() <= self.TRACK_HEADER_WIDTH + 2:
            return False
        area = getattr(self, '_render_work_area', None)
        # Disabled picture lanes are still editable. The Qt renderer draws
        # them at half opacity, with the same click geometry as enabled lanes.
        if any(not track.enabled and track.clips for track in self.project.video_tracks):
            return False
        if self.waveform_visible and any(
            getattr(c, 'published_stage', None) == 'indexed' for c in self.waveform_caches.values()
        ):
            # The asynchronous index must stay on its tile worker. Its
            # read_window deliberately refuses the GUI thread.
            return False
        if (
            self._range_display_points() != (None, None)
            or (self.project.studio_state.get('clip_transitions')
                and not getattr(self, '_presented_dissolves', False))
            or self.selected_clip_edge
            or self._media_edge_hover
            or self._track_gain_row
            or (self.selected_gap and self._marquee_origin is None)
            or self.selected_track_header
            or self._rough_audition
            or getattr(self, '_highlight_preview_range', None)
        ):
            return False
        return not (
            self._inline_editor
            or self._group_members
            or self._puppets_open
            or self.spectrogram_visible
            or self.word_times_visible
            or self.uncertain_edges_visible
            or self.sound_events_visible
            or self._candidate_lane_visible()
            or self.tool_mode != 'selection'
            or self._clip_drag
            or self._segment_drag
            or self._group_drag
            or self._track_reorder_drag
            or self._speaker_reorder_drag
            or self._track_resize_drag
            or self._track_resize_hint
            or self._range_drag
            or self._range_preview
            or self._rough_ranges
            or self._transition_drag
            or self._file_drop_preview
            or self._media_drop_preview
            or (self._shot_layer and self._shot_layer.visible)
            or self._track_gain_drag
            or self.waveform_timing.gesture
            or (area and (area.starts or area.pending))
        )

    def _to_qt(self, *, release=False):
        if self.surface is not None:
            if release:
                self.surface.lease.release()
            if not self.surface.isHidden():
                self.surface.hide()
        if self.native_active:
            self._restore_marquee()
            self.native_active = False
            self._native_view = None
            self._static_timeline_dirty = True
            self._transport_overlay.show()
            self._transport_overlay.raise_()
            QWidget.update(self)

    def _fail(self, reason):
        if not self.native_failure:
            self.native_failure = str(reason) or type(reason).__name__
            _log.warning('Native timeline disabled: %s', self.native_failure, exc_info=True)
        self._retry_surface.stop()
        self._coast.stop()
        self._to_qt(release=True)
        QWidget.update(self)

    def set_project(self, project):
        self._coast.stop()
        self._native_marquee = self._count_only = False
        self._native_headers = self._native_view = None
        self._presented_dissolves = False
        self.projection.reset(project)
        if project is None:
            self._to_qt(release=True)
        super().set_project(project)

    def closeEvent(self, event):
        self._coast.stop()
        self._retry_surface.stop()
        self._to_qt(release=True)
        super().closeEvent(event)

    def hideEvent(self, event):
        self._coast.stop()
        self._retry_surface.stop()
        super().hideEvent(event)

    def _publish_static_caption_damage(self, before_tree, before_sig, before_token, ids=None):
        self.projection.published(self, before_tree, ids)
        super()._publish_static_caption_damage(before_tree, before_sig, before_token, ids)

    def invalidate_cue(self, cue_id, *, timing=False):
        self.projection.dirty.add(str(cue_id))
        super().invalidate_cue(cue_id, timing=timing)

    def invalidate_cues(self, cue_ids, *, timing=False):
        keys = frozenset(cue_ids)
        self.projection.dirty.update(keys)
        super().invalidate_cues(keys, timing=timing)

    def patch_caption_index(self, affected):
        keys = frozenset(affected)
        self.projection.dirty.update(keys)
        return super().patch_caption_index(keys)

    def refresh_media_graph(self, **kwargs):
        self.projection.media_dirty = True
        self._native_headers = None
        super().refresh_media_graph(**kwargs)

    def _damage_changed_translations(self):
        self.projection.reset_titles = True
        if self.native_active:
            self.update()
        else:
            super()._damage_changed_translations()

    def refresh_theme_palette(self):
        self._native_headers = self._native_font = None
        super().refresh_theme_palette()

    def _open_inline_editor(self, *args, **kwargs):
        self._to_qt()
        super()._open_inline_editor(*args, **kwargs)
        if self._inline_editor is not None:
            self._inline_editor.destroyed.connect(self._inline_closed)
        self.update()

    def _inline_closed(self):
        self.update()

    def set_tool_mode(self, mode):
        previous = self.tool_mode
        super().set_tool_mode(mode)
        if previous != self.tool_mode:
            self.update()

    def _cancel_inline_edit(self):
        super()._cancel_inline_edit()
        self.update()

    def restore_transport_paint(self):
        super().restore_transport_paint()
        if self.native_active:
            self._transport_overlay.hide()
            self.update()

    def _view_key(self):
        return (
            self.visible_start_ms,
            self.visible_duration_ms,
            self._content_right(),
            self._canvas_bottom(),
            self.vertical_scrollbar.value(),
            self.devicePixelRatioF(),
        )

    def _ensure_window(self):
        if self.surface is None:
            self.surface = _Surface(self, self.canvas)
        area = QRect(
            self.TRACK_HEADER_WIDTH, 0, self._content_right() - self.TRACK_HEADER_WIDTH, self._canvas_bottom()
        )
        if self.surface.geometry() != area:
            self.surface.setGeometry(area)
        if self.surface.isHidden():
            self.surface.show()
        if not self.surface.lease.hwnd:
            self._just_presented = None
            self._native_brush_dirty = True
        self.surface.lease.attach(self.surface)
        if not self.native_active:
            self.native_active = True
            self._transport_overlay.hide()
            self._static_timeline_cache = None
            self._static_timeline_dirty = True
            self._static_damage = self._ripple_shift = None

    def _present(self):
        guide = self._snap_target
        box = self._marquee_rect
        rect = None if box is None else (box.x() - self.TRACK_HEADER_WIDTH, box.y(), box.width(), box.height())
        if not self.canvas.present(int(self.playhead_ms), int(guide['time']) if guide else None, rect):
            self._skipped += 1
            if self._skipped >= 3:
                raise RuntimeError('timeline surface did not present after three attempts')
            self._retry_surface.start(16)
            self._native_brush_dirty = True
            return
        self._skipped = 0
        self._native_brush_dirty = False
        self._retry_surface.stop()
        self.native_frames += 1
        self._playhead_paint_count = getattr(self, '_playhead_paint_count', 0) + 1
        position = self.playhead_ms
        if hasattr(self.canvas, 'presentation_state'):
            _, _, _, _, actual, follow = self.canvas.presentation_state()
            if follow:
                position = actual
        self._playhead_paint = dict(
            monotonic=perf_counter(),
            project_ms=int(position),
            x=round(self._time_to_x(position), 3),
            dpr=self.devicePixelRatioF(),
            visible=self.isVisible(),
            updates_enabled=self.updatesEnabled(),
            count=self._playhead_paint_count,
        )

    def _paint_timeline_frame(self, event):
        try:
            if self._supports_frame():
                self._ensure_window()
                # A scrollbar or toolbar can request a parent paint in the
                # same turn as a zoom. Never submit the same viewport twice.
                direct, self._just_presented = self._just_presented, None
                if (
                    not self._native_brush_dirty
                    and direct == self._view_key()
                    and not self._timing_preview
                    and not self._marquee_rect
                ):
                    if event.rect().left() < self.TRACK_HEADER_WIDTH:
                        paint.paint_headers(self)
                    return
                self.native_frame_size = paint.prepare(self, self.projection, self.surface)
                self._native_view = self._view_key()
                paint.paint_headers(self)
                self._present()
                self._last_paint_stats = dict(native=True, frames=self.native_frames)
                return
        except Exception as exc:
            self._fail(exc)
        self._to_qt()
        super()._paint_timeline_frame(event)

    def prepare_static_picture(self):
        if self._supports_frame():
            # The first actual paint configures the swapchain after the window
            # is exposed. Preload geometry without creating HWNDs on hidden pages.
            try:
                self.projection.sync(self)
                self.update()
                return True
            except Exception as exc:
                self._fail(exc)
        return super().prepare_static_picture()

    def draws_an_edit(self):
        if self.native_active:
            return self._native_brush_dirty or self._native_view != self._view_key()
        return super().draws_an_edit()

    def set_active_cues(self, cue_ids):
        ids = frozenset(cue_ids)
        if not self.native_active:
            return super().set_active_cues(ids)
        if ids != self.active_cue_ids:
            self.active_cue_ids = ids
            if (
                self.isVisible()
                and self.updatesEnabled()
                and not self._native_brush_dirty
                and self.surface.lease.hwnd
                and self._native_view == self._view_key()
                and self._supports_frame()
            ):
                try:
                    self.projection._sync_selection(self)
                    self._present()
                    return
                except Exception as exc:
                    self._fail(exc)
            self.update()

    def _paint_playhead_at(self, milliseconds):
        if not self.native_active or not self.isVisible() or not self.updatesEnabled():
            return super()._paint_playhead_at(milliseconds)
        value = self._bounded_time_ms(milliseconds)
        if value == self.playhead_ms:
            return
        self.playhead_ms = value
        self._playhead_last_update = perf_counter()
        self._thumbnails.note_activity()
        if (
            self._native_view != self._view_key()
            or (self._native_brush_dirty and not self._scrub_drag)
            or not self.surface.lease.hwnd
            or not self._supports_frame()
        ):
            self.update()
            return
        try:
            # Only the dynamic suffix is rewritten in the vertex buffer.
            pending = self._native_brush_dirty
            self._present()
            self._native_brush_dirty |= pending
        except Exception as exc:
            self._fail(exc)

    def update(self, *args):
        self._just_presented = None
        self._native_brush_dirty = True
        if self.native_active:
            self._pointer_geometry_cache = None
            self._static_timeline_dirty = True
            # Regions covered by an HWND can be subtracted from its parent's
            # dirty region by Qt. A header pixel guarantees a paint callback.
            QWidget.update(self)
        else:
            super().update(*args)

    def _update_view_moved(self, zoomed):
        if self.native_active:
            self._view_motion = True
            self._last_view_input = perf_counter()
            self._pointer_geometry_cache = None
            view = self._view_key()
            if (
                self.isVisible()
                and self._native_view
                and self._native_view[2:] == view[2:]
                and self.surface.lease.hwnd
                and self.updatesEnabled()
                and self._supports_frame()
            ):
                # A horizontal gesture doesn't change the fixed Qt column.
                # Present before costly layout/decoder events queued elsewhere.
                try:
                    with self._timeline_paint_pass():
                        self.native_frame_size = paint.prepare(
                            self, self.projection, self.surface, moving=not self._native_brush_dirty
                        )
                    self._native_view = view
                    self._present()
                    self._just_presented = view
                    return
                except Exception as exc:
                    self._fail(exc)
            self.update()
        else:
            super()._update_view_moved(zoomed)
