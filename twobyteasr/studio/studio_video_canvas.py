"""mpv video canvas widget with compositor overlay publishing."""

from __future__ import annotations

import copy
import hashlib
import os
import sys
import queue
import threading
import math
import time
import traceback
import uuid
import weakref
from shiboken6 import isValid
from collections import deque
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QElapsedTimer, QRect, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QFrame, QSizePolicy

from ..timeline.media_time import MediaTimeMapping
from ..playback.playback_clock import PlaybackClock, PlaybackPositionSnapshot, backward_replay_windows
from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE
from ..playback.studio_mpv import (
    MpvController, MpvUnavailableError, create_preview_controller, VIDEO_OVERLAY_ID, ADVANCED_OVERLAY_ID,
    TRANSFORM_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID,
)
from ..projects.studio_project import studio_data_root

# 二十七轮：web-live 发布线程的重活半成品（解码+ARGB32+bbox）。放
# live_web_preview 是因为帧格式契约在那里定义；无循环依赖。
from ..rendering.live_web_preview import _decode_frame  # noqa: E402  (import order: const before class)

from ..i18n import bind_text

# Snapshot sources of an ordinary running/idle clock (not seeks or rebinds).
_STEADY_CLOCK_SOURCES = frozenset(
    {"heartbeat", "visual_tick", "cached_video_frame", "audio_engine_clock"})

class _RasterMailbox:
    """Keep one pending frame per overlay slot; a handle cannot evict a picture."""
    def __init__(self):
        self.items = {}
        self.ready = threading.Condition()
        self.closed = False

    def put(self, item):
        with self.ready:
            if item is None:
                self.closed = True
                self.items.clear()
            elif not self.closed:
                self.items[item[1]] = item
            self.ready.notify()

    put_nowait = put

    def get(self):
        with self.ready:
            self.ready.wait_for(lambda: self.items or self.closed)
            if self.closed:
                return None
            return self.items.pop(next(iter(self.items)))

    def qsize(self):
        with self.ready:
            return len(self.items)


class MpvCanvas(QFrame):
    VIDEO_OVERLAY_ID = VIDEO_OVERLAY_ID
    ADVANCED_OVERLAY_ID = ADVANCED_OVERLAY_ID
    TRANSFORM_OVERLAY_ID = TRANSFORM_OVERLAY_ID
    VIDEO_TRANSFORM_OVERLAY_ID = VIDEO_TRANSFORM_OVERLAY_ID
    position_changed = Signal(float)
    playback_state_changed = Signal(bool)
    audio_playback_failed = Signal(str)
    video_display_size_changed = Signal(int, int)
    error = Signal(str)
    workshop_requested = Signal(str)
    _initial_player_ready = Signal(object, object, str)
    _player_recovered = Signal(object, object, str)

    def __init__(self, parent=None, *, studio_owner=None):
        super().__init__(parent)
        self._studio_owner_ref = weakref.ref(studio_owner) if studio_owner is not None else None
        self.setObjectName("videoSurface")
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, sys.platform == 'win32')
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, sys.platform != 'darwin')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # 2026-10-22 (user, 1080p at 125%): the picture may get small when
        # the user drags the timeline up; 220 px pinned the divider.
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.controller: MpvController | None = None
        self._submitted_load_position: dict[str, object] | None = None
        self._media_path = ""
        self._media_streaming = False
        self._navigation_visible = True
        self._navigation_generation = 0
        self._presentation_block_reasons: set[str] = set()
        self._presentation_saved_mask: QRegion | None = None
        self._presentation_parent_mask_active = False
        self._presentation_defer_depth = 0
        self._presentation_defer_pending = False
        self._presentation_retired = False
        self._media_attached = False
        self._clock_only = False
        self._ass_path = ""
        self._subtitle_load_attempts = 0
        self._base_time = 0.0
        self._playback_rate = 1.0
        self._source_rate_multiplier = 1.0
        self._paused = True
        self._duration = 0.0
        self._duration_override = 0.0
        self._video_display_size = (0, 0)
        # Playback preview size (1, 0.5, 0.25); a per-machine viewing choice.
        self._preview_scale = 1.0
        self._eof_reached = False
        self._pending_seek_target: float | None = None
        self._pending_seek_deadline = 0.0
        self._playback_clock = PlaybackClock()
        self._media_time_mapping = MediaTimeMapping()
        self._media_has_video = True
        self._last_mpv_time_pos_ms: float | None = None
        self._last_audio_pts_ms: float | None = None
        self._last_video_frame_pts_ms: float | None = None
        self._project_time_mapping_enabled = False
        self._project_timeline_in_ms = 0
        self._project_source_in_ms = 0
        self._project_playback_rate = 1.0
        self._fallback_observation_sequence = 0
        self._active_seek_trace: dict[str, object] | None = None
        self._seek_trace_history: deque[dict[str, object]] = deque(maxlen=512)
        self._position_trace_samples: deque[float] = deque(maxlen=96)
        self._position_trace_last_loop_key: tuple[int, int] | None = None
        self._position_trace_last_loop_at = 0.0
        self._position_mutation_logged_at = 0.0
        self._clock = QElapsedTimer()
        self._clock.start()
        self._tick_clock = QElapsedTimer()
        self._tick_clock.start()
        self._last_visual_tick_ns = 0
        self._update_intervals_ms: list[float] = []
        self._dropped_visual_frames = 0
        self._compositor_overlay_slots: dict[int, int] = {}
        self._active_compositor_overlays: set[int] = set()
        self._compositor_overlay_contexts: dict[int, dict[str, object]] = {}
        # 二十七轮：web-live 30fps 发布通道——GUI 只算几何，裁剪/写盘/投递在
        # 专用线程（最新帧获胜；epoch 在 overlay 移除时递增作废在途帧）。
        self._web_fast_queue: "queue.Queue[object]" = queue.Queue()
        self._web_live_epoch = 0
        self._web_last_decoded = None
        self.web_publication_metrics = deque(maxlen=600)
        self.web_initial_publication_metrics = deque(maxlen=256)
        self._web_pixel_buffers = {}
        # 双轨轮：视频叠加层（1440p 全幅位图）走同样的异步通道——GUI 线程
        # 每帧同步写 ~14MB 再投递曾是心跳 p95 40ms+ 的主因之一。
        self._video_fast_queue = _RasterMailbox()
        self._handle_overlay_epoch = 0
        self._video_overlay_epoch = 0
        self._video_upload_samples = deque(maxlen=24000)
        self._video_overlay_thread: threading.Thread | None = None
        # 二十八轮：会话门——exit 清场（canvas hideEvent → REMOVE ovl=0）后、
        # worker 退出前，回放泵仍会吐迟到帧；epoch 已 bump 但迟到帧带**新**
        # epoch 入队照样复活 overlay → libass 恢复被消抖循环无限押后（用户
        # 实测"特效字放完，下一条普通字幕直接消失"）。REMOVE 关会话、
        # 首帧 begin 重开，迟到帧一律拒发。
        self._web_live_overlay_active = False
        self._web_overlay_thread: threading.Thread | None = None
        self._overlay_file_lock = threading.RLock()
        self._video_file_lock = threading.RLock()
        self._subtitle_raster_publisher = None
        self._native_subtitle_visible = True
        self._native_subtitle_visibility_controller = None
        self._external_clock_provider = None
        self.playback_prepare = None
        self.playback_ready = None
        self._buffered_play_pending = False
        # Internal pause while a seek during playback waits for its audio.
        self._seek_hold_active = False
        self._seek_hold_entering = False
        self._seek_hold_token = 0
        self._embed_hwnd = 0
        self._native_region_gate = None
        self._native_region_token = None
        self._native_region_result = None
        self._native_region_attempts = 0
        self._native_region_timer = QTimer(self)
        self._native_region_timer.setInterval(25)
        self._native_region_timer.timeout.connect(self._sync_native_region)
        if sys.platform == 'win32' and QApplication.platformName() == 'windows':
            self._replace_native_region_gate()
        self._buffered_play_timer = QTimer(self)
        self._buffered_play_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._buffered_play_timer.setInterval(16)
        self._buffered_play_timer.timeout.connect(self._advance_buffered_play)
        self._pending_play_intent = None
        self._external_clock_sequence = -1
        self._external_clock_enabled = False
        self._external_clock_source_generation = -1
        self._startup_state = "READY"
        self._startup_play_requested = False
        self._startup_started_at = 0.0
        self._initial_player_request = None
        self._initial_player_ready.connect(self._receive_initial_player, Qt.ConnectionType.QueuedConnection)
        self._recovery_request = None
        self._recovery_attempts = 0
        self._recovery_deadline = 0.0
        self._recovery_installing = False
        self._last_load_error = ''
        self._player_recovered.connect(self._receive_player_recovery, Qt.ConnectionType.QueuedConnection)
        # Playback truth contract: the mpv media clock is the only playback
        # truth. When its transport dies (process exit or wedged IPC) the
        # canvas enters an explicit dead state instead of letting the local
        # paused/position mirrors keep advertising "Playing".
        self._playback_source_dead = False
        self._last_hwdec_snapshot: dict[str, object] = {}
        self._compositor_overlay_dir = studio_data_root() / "mpv-overlays" / uuid.uuid4().hex
        from ..rendering.overlay_session import ensure_overlay_session
        ensure_overlay_session(self._compositor_overlay_dir)
        self._sync_overlay_busy = set()
        self._sync_overlay_identity = {}
        self._sync_overlay_generation = {}
        self._media_cache_leases = {}
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._visual_tick)
        self._sync_timer = QTimer(self)
        self._sync_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._sync_timer.setInterval(150)
        self._sync_timer.timeout.connect(self._reconcile_position)

    def _caption_press(self):
        """The page's press-to-drag controller; None for source monitors."""
        page = self._studio_page()
        factory = getattr(page, '_canvas_caption_press_controller', None) if page is not None else None
        return factory() if callable(factory) else None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        press = self._caption_press()
        if press is not None and press.press(event):
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        press = self._caption_press()
        if press is not None and press.move(event):
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        press = self._caption_press()
        if press is not None and press.release(event):
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        from .canvas_visibility import visible_object_at
        page = self._studio_page()
        hit = visible_object_at(page, event.position()) if page is not None else None
        if hit is not None and event.button() == Qt.MouseButton.LeftButton:
            cue_id, layer = hit
            page.timeline.set_subtitle_layer(layer)
            page.select_cue(cue_id)
            self.workshop_requested.emit(cue_id)
            event.accept()
            return
        event.ignore()

    @property
    def playback_source_dead(self) -> bool:
        return bool(self._playback_source_dead)

    def playback_health(self, *, reason: str = "") -> dict[str, object]:
        """Consolidated lifecycle diagnostics for one playback moment."""
        controller = self.controller
        actor_status = (
            controller.actor_status() if callable(getattr(controller, "actor_status", None)) else {}
        )
        observed = (
            controller.observed_properties()
            if callable(getattr(controller, "observed_properties", None)) else {}
        )
        clock = self._playback_clock.snapshot()
        return {
            "reason": str(reason),
            "requested_paused": bool(self._paused),
            "source_dead": bool(self._playback_source_dead),
            "clock_generation": int(clock.playback_generation),
            "clock_position_ms": round(float(clock.presentation_media_ms), 3),
            "clock_paused": bool(clock.paused),
            "clock_source": str(clock.source),
            "media_attached": bool(self._media_attached),
            "media_path": str(self._media_path or ""),
            "startup_state": str(self._startup_state),
            "presentation_blocked": self.presentation_blocked,
            "presentation_owners": sorted(self._presentation_block_reasons),
            "external_clock": self._external_clock_active(),
            "mpv_running": bool(getattr(controller, "running", False)),
            "mpv_pause": observed.get("pause"),
            "mpv_time_pos": observed.get("time-pos"),
            "mpv_core_idle": observed.get("core-idle"),
            "mpv_eof_reached": observed.get("eof-reached"),
            "mpv_idle_active": observed.get("idle-active"),
            "mpv_path": observed.get("path"),
            "actor": actor_status,
        }

    def _enter_playback_source_dead(self, reason: str) -> None:
        """Adopt the dead-transport truth: stop pretending to play."""
        if self._playback_source_dead:
            return
        self._playback_source_dead = True
        self._timer.stop()
        self._sync_timer.stop()
        health = self.playback_health(reason=reason)
        page = self._studio_page()
        if page is not None:
            page._studio_trace("PLAYBACK_SOURCE_DEAD", **health)
        snapshot = self._playback_clock.force_position(
            self._base_time * 1000.0,
            paused=True,
            reason="playback_source_dead",
        )
        self._adopt_playback_snapshot(snapshot)
        self.error.emit("预览播放器已停止（画面/声音不可用）。点击播放按钮可恢复。")

    def _ensure_controller_started(self) -> None:
        """Start the mpv child, replacing one that died while Studio idled."""
        if os.environ.get("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER") == "1":
            return
        if self.controller is not None and self.controller.running:
            return
        self._submitted_load_position = None
        if self.controller is not None:
            try:
                self.controller.close()
            except OSError:
                pass
            self.controller = None
        self.controller = create_preview_controller(self)
        log_path = studio_data_root() / "logs" / "mpv.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        # Qt's Mac child surface needs no native handle. winId() itself
        # promotes the canvas (and ancestors) to native windows, changing
        # the widget stack that owns decoded video and caption overlays.
        window_id = 0 if getattr(self.controller, 'backend', '') == 'qt-video-sink' else int(self.winId())
        # Plain int for the stall watchdog's native probe (no Qt off-thread).
        self._embed_hwnd = int(window_id)
        self.controller.start(window_id, log_path=str(log_path))
        self._request_native_region_sync()
        from ..diagnostics.event_log import emit
        emit("preview.controller_created", module="video_canvas", object_id=id(self),
             hwnd=window_id, parent_id=id(self.parentWidget()), backend=getattr(self.controller, "backend", "mpv"))
        self._native_subtitle_visibility_controller = None
        self._playback_source_dead = False
        if self._preview_scale < 1.0:
            self._apply_preview_scale()

    def _start_initial_player(self, media_path, ass_path, start_seconds):
        """Prepare the first native child off-thread; controls keep editing the graph."""
        page = self._studio_page()
        intent = dict(generation=self._load_generation, project=getattr(page, 'project', None),
                      path=media_path, ass=ass_path, seconds=start_seconds)
        pending = self._initial_player_request
        if pending is not None:
            pending['intent'] = intent
            return
        controller = create_preview_controller(self)
        hwnd = int(self.winId())
        self._embed_hwnd = hwnd
        log_path = studio_data_root() / 'logs' / 'mpv.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        token = self._initial_player_request = dict(intent=intent)
        completed = self._initial_player_ready
        def work():
            try:
                controller.start(hwnd, log_path=str(log_path))
                completed.emit(token, controller, '')
            except Exception as exc:
                try:completed.emit(token, controller, str(exc))
                except RuntimeError:controller.close()
        threading.Thread(target=work, daemon=True, name='studio-initial-player').start()

    def _receive_initial_player(self, token, controller, error):
        intent = token['intent']
        page = self._studio_page()
        current = (self._initial_player_request is token and intent['generation'] == self._load_generation
                   and intent['project'] is getattr(page, 'project', None)
                   and not getattr(page, '_close_requested', False))
        if self._initial_player_request is token:self._initial_player_request = None
        if not current or error:
            threading.Thread(target=controller.close, daemon=True).start()
            if current and error:self.error.emit(error)
            return
        self.controller = controller
        self._playback_source_dead = False
        self._native_subtitle_visibility_controller = None
        self._request_native_region_sync(recheck=True)
        if page is not None and page.project is intent['project']:
            # Resolve the CURRENT graph before any load/play. An eye/mute/Solo
            # change made during startup must win over the old load's defaults.
            page._active_video_preview_key = ''
            page._active_video_preview_volume = None
            page._active_mpv_audio_enabled = None
            page._refresh_edit_playback_state()
            page._sync_multitrack_preview_at(int(page.timeline.playhead_ms))
        else:
            self.load(intent['path'], intent['ass'], start_seconds=intent['seconds'])

    PLAYER_REBUILD_LIMIT = 2
    PLAYER_RECOVERY_BUDGET_S = 15.0

    def _recovery_load_intent(self):
        seconds = self._base_time
        if self._project_time_mapping_enabled and not self._media_streaming:
            seconds = self._media_time_mapping.project_to_source_ms(seconds * 1000,
                timeline_in_ms=self._project_timeline_in_ms, source_in_ms=self._project_source_in_ms,
                playback_rate=self._project_playback_rate) / 1000
        page = self._studio_page()
        request = getattr(page, '_readiness', None)
        return dict(path=self._media_path, ass=self._ass_path, seconds=seconds,
            streaming=self._media_streaming,
            playing=bool(self._startup_play_requested or self.playback_intended),
            generation=getattr(self, '_load_generation', 0),
            project=getattr(page, 'project', None), request=request,
            open_generation=getattr(request, 'generation', None))

    def _fail_player_recovery(self, detail):
        self._last_load_error = detail
        self._playback_source_dead = True
        self._media_attached = False
        self._set_startup_state('FAILED')
        self._timer.stop()
        self._sync_timer.stop()
        self.error.emit(detail)

    def _request_player_recovery(self, reason, *, confirmed=False):
        """One worker owns shutdown/start; only the GUI installs its result."""
        if self._recovery_request is not None:
            self._recovery_request['intent'] = self._recovery_load_intent()
            return True
        old = self.controller
        if not isinstance(old, MpvController) or not self._media_path:
            return False
        if not confirmed and reason in {'mpv_transport_stalled', 'unhealthy_instance_on_load'}:
            if getattr(self, '_recovery_candidate', None) is not None:return True
            token=(old, getattr(self, '_load_generation', 0), old._subtitle_binding_epoch,
                   self._playback_clock.generation, time.monotonic())
            self._recovery_candidate=token
            def confirm():
                if getattr(self, '_recovery_candidate', None) is not token:return
                if (self.controller is not old or token[1] != getattr(self, '_load_generation', 0)
                        or token[2] != old._subtitle_binding_epoch or token[3] != self._playback_clock.generation):
                    self._recovery_candidate=None
                    return
                status=old.actor_status()
                progress=status.get('last_media_progress') or {}
                progressed=(progress.get('media_epoch')==token[2] and progress.get('source_generation')==old.source_epoch
                    and progress.get('monotonic', 0)>=token[4])
                if old.source_alive() and (progressed or not getattr(old, '_needs_media_reload', False)):
                    self._recovery_candidate=None
                    self._studio_page()._studio_trace('PLAYER_RECOVERY_SUPERSEDED', reason='current_generation_progress')
                    return
                loaded=status.get('last_file_loaded') or {}
                if (old.source_alive() and loaded.get('media_epoch')==token[2]
                        and loaded.get('source_generation')==old.source_epoch
                        and time.monotonic()-loaded.get('monotonic',0)<1.5):
                    QTimer.singleShot(50,confirm)
                    return  # bounded current-event path verification, no reopen
                self._recovery_candidate=None
                self._request_player_recovery(reason, confirmed=True)
            QTimer.singleShot(100, confirm)
            return True
        now = time.monotonic()
        if self._recovery_attempts == 0:
            self._recovery_deadline = now + self.PLAYER_RECOVERY_BUDGET_S
        if self._recovery_attempts >= self.PLAYER_REBUILD_LIMIT or now >= self._recovery_deadline:
            self._fail_player_recovery('播放器通信恢复失败。请点击重试，或返回工程库后重新打开。')
            return False
        self._recovery_attempts += 1
        token = dict(intent=self._recovery_load_intent(), cancel=threading.Event(), previous=old)
        self._recovery_request = token
        self._submitted_load_position = None
        self._media_attached = False
        self.clear_caption_boundaries()
        self.stop_web_live_overlays()
        self._video_overlay_epoch += 1
        self._handle_overlay_epoch += 1
        self._active_compositor_overlays.clear()
        old._begin_subtitle_media('')  # Revoke old actor work before detaching it.
        self.controller = None
        self._video_display_size = (0, 0)
        self._set_startup_state('RECOVERING')
        self.set_presentation_blocked('player-recovery', True)
        self._set_interpolation_base(self._base_time, paused=True, reason='player_recovery')
        self._startup_play_requested = token['intent']['playing']
        from ..diagnostics.event_log import emit
        emit('player.recovery', module='video_canvas', result='started', reason=reason,
             instance_id=old.instance_id, attempt=self._recovery_attempts,
             load_generation=getattr(self, '_load_generation', 0), media_path=self._media_path)
        self.error.emit('播放器通信无响应，正在重新初始化。')
        loading = getattr(getattr(self._studio_page(), '_readiness', None), 'loading', None)
        if loading is not None and loading.active:
            loading.stage('准备播放器', '播放器通信无响应，正在重新初始化。')
        hwnd = int(self.winId())
        self._embed_hwnd = hwnd
        log_path = studio_data_root() / 'logs' / 'mpv.log'
        completed = self._player_recovered
        def recover():
            replacement = None
            try:
                emit('player.recovery_snapshot', module='mpv', result='observed',
                     diagnostic=old.recovery_diagnostics())
                old.close()
                if token['cancel'].is_set():
                    return
                replacement = MpvController(old.executable, process_factory=old._process_factory)
                replacement.start(hwnd, log_path=str(log_path))
                if token['cancel'].is_set():
                    replacement.close()
                    return
                completed.emit(token, replacement, '')
            except Exception as exc:
                if replacement is not None:
                    replacement.close()
                try:
                    completed.emit(token, None, type(exc).__name__)
                except RuntimeError:
                    pass
        threading.Thread(target=recover, name='studio-player-recovery', daemon=True).start()
        return True

    def _receive_player_recovery(self, token, controller, error):
        if self._recovery_request is not token or token['cancel'].is_set():
            if controller is not None:
                threading.Thread(target=controller.close, daemon=True).start()
            return
        self._recovery_request = None
        from ..diagnostics.event_log import emit
        emit('player.recovery', module='video_canvas', result='failed' if error else 'completed',
             instance_id=getattr(controller, 'instance_id', None), attempt=self._recovery_attempts,
             error_code=error or None, load_generation=getattr(self, '_load_generation', 0))
        if error:
            self.controller = token['previous']
            self._fail_player_recovery('播放器重新初始化失败。请重试或返回工程库。')
            return
        self.controller = controller
        self._native_subtitle_visibility_controller = None
        self._playback_source_dead = False
        self._request_native_region_sync(recheck=True)
        intent = token['intent']
        page = self._studio_page()
        request = getattr(page, '_readiness', None)
        if (intent is None or intent['generation'] != getattr(self, '_load_generation', 0)
                or intent['path'] != self._media_path or intent['project'] is not getattr(page, 'project', None)
                or request is not intent['request'] or getattr(request, 'generation', None) != intent['open_generation']):
            self.set_presentation_blocked('player-recovery', False)
            return  # Retain an idle instance, never reopen a cancelled project.
        self._recovery_installing = True
        try:
            if intent['streaming']:
                # A rolling stream accepts one playback connection. Re-resolve the project
                # position against its source clips after the old player disconnects.
                page._cut_preview.abandon()
                page._seek(intent['seconds'], cut_jump=True)
                page._sync_play_button(True)
                self._startup_play_requested = False
            else:
                self.load(intent['path'], intent['ass'], start_seconds=intent['seconds'])
                self._startup_play_requested = intent['playing']
            controller.post_set_subtitle_visible(self._native_subtitle_visible)
        finally:
            self._recovery_installing = False
        if page is not None:
            page._preview_timer.start(0)

    def set_preview_scale(self, value: float) -> None:
        """Show playback at full, 1/2 or 1/4 of the source size (preview only)."""
        from ..playback.platform_mpv import preview_scale_value
        self._preview_scale = preview_scale_value(value)
        self._apply_preview_scale()

    def preview_scale(self) -> float:
        return self._preview_scale

    def _apply_preview_scale(self) -> None:
        # The Mac Qt video sink has no decode-side filter; it stays full size.
        post = getattr(self.controller, "post_set_preview_scale", None)
        if callable(post):
            post(self._preview_scale)

    def _trace_compositor_event(
        self, action: str, overlay_id: int,
        context: Mapping[str, object] | None = None,
    ) -> None:
        page = self._studio_page()
        trace = getattr(page, "_studio_trace", None)
        if not callable(trace):
            return
        fields = {**dict(context or {}), **{
            "action": str(action),
            "operation": "PUBLISH" if action in {"CREATE", "UPDATE"} else action,
            "overlay_id": int(overlay_id), "time_monotonic": time.monotonic(),
            "paused": bool(self._paused), "playing": not bool(self._paused),
        }}
        trace("COMPOSITOR_OVERLAY_LIFECYCLE", **fields)

    def _ensure_web_overlay_publisher(self) -> None:
        if self._web_overlay_thread is not None and self._web_overlay_thread.is_alive():
            return
        self._web_overlay_thread = threading.Thread(
            target=self._web_overlay_loop,
            daemon=True,
            name="web-live-overlay-publisher",
        )
        self._web_overlay_thread.start()

    def _web_overlay_loop(self) -> None:
        """web-live 帧发布线程：解码 → bbox → 裁剪 → 双缓冲写盘 → mpv 投递。

        二十七轮终版：worker 只发原始 PNG 字节，解码（~15ms）也下沉到这里
        ——在 worker 发射路径上同步解码曾把周期拖到 47ms≈22fps。
        """
        last_frames = {}
        while True:
            item = self._web_fast_queue.get()
            if item is None:
                for buffer in self._web_pixel_buffers.values():
                    buffer.close()
                self._web_pixel_buffers.clear()
                return
            epoch, overlay_id, payload, full_rect, context = item
            if epoch != self._web_live_epoch:
                continue  # overlay 已被移除/重建：在途帧作废
            controller = self.controller
            if controller is None or not controller.running:
                continue
            try:
                started=perf_counter()
                frame_identity = (epoch, self._sync_overlay_generation.get(overlay_id, 0), (getattr(payload, 'pixel_digest', None) or hashlib.blake2s(payload, digest_size=16).digest()), full_rect.getRect(),
                    tuple(context.get(k) for k in ('cue_id','web_worker_id','web_content_key','web_generation','web_clock_generation')))
                if last_frames.get(overlay_id) == frame_identity:
                    continue
                decoded = _decode_frame(payload)
                if decoded is None:
                    continue
                image, bounds = decoded
                decoded_at=perf_counter()
                if epoch != self._web_live_epoch:continue
                self._web_last_decoded=(epoch,image)
                if bounds is None:
                    # A transparent entrance/exit frame replaces the old bitmap.
                    # Keep the page lease active while clearing its pixels.
                    bounds=QRect(0,0,1,1)
                if full_rect is None or full_rect.isEmpty():
                    continue
                cropped = image if bounds == image.rect() else image.copy(bounds)
                if cropped.isNull():
                    continue
                if cropped.format() != QImage.Format.Format_ARGB32_Premultiplied:
                    cropped = cropped.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
                # 全帧显示矩形按裁剪比例映射到子矩形（纯 QRect 数学，无线程
                # 依赖）。
                scale_x = full_rect.width() / max(1, image.width())
                scale_y = full_rect.height() / max(1, image.height())
                display_rect = QRect(
                    round(full_rect.x() + bounds.x() * scale_x),
                    round(full_rect.y() + bounds.y() * scale_y),
                    max(1, round(bounds.width() * scale_x)),
                    max(1, round(bounds.height() * scale_y)),
                )
                if display_rect.isEmpty():
                    continue
                cropped_at=perf_counter()
                acknowledged=threading.Event()
                applied_state={}
                def applied(ok,state=applied_state,done=acknowledged):
                    state['ok']=ok
                    state['at']=perf_counter()
                    done.set()
                with self._overlay_file_lock:
                    if epoch != self._web_live_epoch:continue
                    locked_at=perf_counter()
                    slot = 1 - self._compositor_overlay_slots.get(overlay_id, 1)
                    from ..rendering.overlay_buffer import OverlayBuffer
                    path = self._compositor_overlay_dir / f"web-overlay-{overlay_id}-{slot}.rgba"
                    pixels = cropped.constBits()
                    buffer = self._web_pixel_buffers.get((overlay_id, slot))
                    if buffer is None or buffer.capacity < len(pixels):
                        self._compositor_overlay_dir.mkdir(parents=True, exist_ok=True)
                        if buffer is not None:
                            buffer.close()
                        buffer = self._web_pixel_buffers[(overlay_id, slot)] = OverlayBuffer(path, len(pixels))
                    allocated_at=perf_counter()
                    buffer.write(pixels)
                    written_at=perf_counter()
                    posted = controller.post_raw_overlay(
                        overlay_id, path,
                        cue_id=context.get('cue_id',''),
                        valid_when=lambda epoch=epoch:epoch==self._web_live_epoch,
                        on_applied=applied,
                        coalesce_key=f"web-overlay:{overlay_id}",
                        x=display_rect.x(), y=display_rect.y(),
                        width=cropped.width(), height=cropped.height(),
                        stride=cropped.bytesPerLine(),
                        display_width=display_rect.width(),
                        display_height=display_rect.height(),
                    )
                    if posted:
                        self._compositor_overlay_slots[overlay_id] = slot
                        self._active_compositor_overlays.add(overlay_id)
                        self._compositor_overlay_contexts[overlay_id] = context
                # The publisher, never Qt, waits for mpv's acknowledgement.
                # Reusing a ring file before mpv reads it can show mixed frames.
                while posted and not acknowledged.wait(.005) and controller.running:
                    pass  # invalid epochs still retain their pixels until ACK
                if applied_state.get('ok') and epoch == self._web_live_epoch:
                    last_frames[overlay_id] = frame_identity
                self.web_publication_metrics.append({**context,'wall':perf_counter(),'epoch':epoch,
                    'applied_at':applied_state.get('at'),
                    'queue_ms':(started-float(context.get('received_perf',started)))*1000,
                    'decode_ms':(decoded_at-started)*1000,'crop_copy_ms':(cropped_at-decoded_at)*1000,
                    'write_ms':(written_at-cropped_at)*1000,
                    'lock_wait_ms':(locked_at-cropped_at)*1000,
                    'allocate_ms':(allocated_at-locked_at)*1000,
                    'mmap_write_ms':(written_at-allocated_at)*1000,
                    'upload_ack_ms':(applied_state.get('at',perf_counter())-written_at)*1000,
                    'applied':applied_state.get('ok',False),'pixels':[cropped.width(),cropped.height()]})
            except (OSError, RuntimeError, ValueError):
                continue

    def _ensure_video_overlay_publisher(self) -> None:
        if self._video_overlay_thread is not None and self._video_overlay_thread.is_alive():
            return
        self._video_overlay_thread = threading.Thread(
            target=self._video_overlay_publisher_run,
            daemon=True,
            name="studio-video-overlay-publisher",
        )
        self._video_overlay_thread.start()

    def _slot_epoch(self, slot):
        return self._handle_overlay_epoch if slot == self.VIDEO_TRANSFORM_OVERLAY_ID else self._video_overlay_epoch

    def queue_video_raster(self, image, display_rect, context):
        """Thread-safe input; geometry and publisher are prepared by the GUI."""
        if not self._media_attached or self.controller is None:return False
        epoch=context.get('publication_epoch')
        if epoch is None or epoch!=self._video_overlay_epoch:return False
        slot = context.get('mask_overlay_slot', VIDEO_OVERLAY_ID)
        context['slot_generation'] = self._sync_overlay_generation.get(slot, 0)
        self._video_fast_queue.put((int(epoch),slot,image,
                                    display_rect,context))
        return True

    def _video_overlay_publisher_run(self) -> None:
        """Write one overlay raster + post it per job, newest frame wins.

        Slot rotation stays inside this single consumer, so a queued frame can
        never overwrite the file mpv is still reading.
        """
        self._compositor_overlay_dir.mkdir(parents=True, exist_ok=True)
        from ..rendering.overlay_buffer import OverlayBuffer
        buffers = {}
        last_frames = {}
        while True:
            item = self._video_fast_queue.get()
            if item is None:
                for buffer in buffers.values():
                    buffer.close()
                return
            epoch, overlay_id, image, display_rect, context = item
            slot_generation = context.get('slot_generation', self._sync_overlay_generation.get(overlay_id, 0))
            def valid(epoch=epoch, slot=overlay_id, generation=slot_generation):
                return epoch == self._slot_epoch(slot) and generation == self._sync_overlay_generation.get(slot, 0)
            if not valid():
                continue  # overlay 已被移除/隐藏：在途帧作废
            controller = self.controller
            if controller is None or not controller.running or image.isNull():
                continue
            try:
                started = perf_counter()
                frame_identity = (epoch, self._sync_overlay_generation.get(overlay_id, 0), image.cacheKey(), display_rect.getRect())
                if last_frames.get(overlay_id) == frame_identity:
                    continue
                acknowledged = threading.Event()
                outcome = {}
                def applied(ok, state=outcome, done=acknowledged):
                    state.update(ok=bool(ok), at=perf_counter())
                    done.set()
                with self._video_file_lock:
                    slot = 1 - self._compositor_overlay_slots.get(overlay_id, 1)
                    path = self._compositor_overlay_dir / f"overlay-{overlay_id}-{slot}.rgba"
                    pixels = image.constBits()
                    buffer = buffers.get((overlay_id, slot))
                    if buffer is None or buffer.capacity < len(pixels):
                        if buffer is not None:
                            buffer.close()
                        buffer = buffers[(overlay_id, slot)] = OverlayBuffer(path, len(pixels))
                    buffer.write(pixels)
                    written = perf_counter()
                    posted = controller.post_raw_overlay(
                        overlay_id, path,
                        valid_when=valid,
                        on_applied=applied,
                        on_started=lambda state=outcome:state.update(command_started=perf_counter()),
                        on_metrics=lambda receipt, state=outcome: state.update(ipc_poll=receipt),
                        x=display_rect.x(), y=display_rect.y(),
                        width=image.width(), height=image.height(),
                        stride=image.bytesPerLine(),
                        display_width=display_rect.width(),
                        display_height=display_rect.height(),
                    )
                # Do not rotate back onto a file still being read by mpv.
                # Waiting belongs to this publisher, never the GUI. The input
                # queue remains bounded/latest-wins while an actor is busy.
                while posted and not acknowledged.wait(.005) and controller.running:
                    pass
                self._video_upload_samples.append(dict(**context, overlay_id=overlay_id,
                    epoch=epoch, started=started, write_ms=(written-started)*1000,
                    raster_queue_ms=(started-context['submitted_at'])*1000 if 'submitted_at' in context else None,
                    applied_at=outcome.get('at'), accepted=outcome.get('ok',False),
                    actor_queue_ms=(outcome['command_started']-written)*1000 if 'command_started' in outcome else None,
                    ipc_ack_ms=(outcome['at']-outcome['command_started'])*1000 if 'command_started' in outcome and 'at' in outcome else None,
                    ipc_poll=outcome.get('ipc_poll'),
                    total_ms=(perf_counter()-started)*1000, queue_frames=self._video_fast_queue.qsize()))
                if posted and outcome.get('ok') and valid():
                    last_frames[overlay_id] = frame_identity
                    self._compositor_overlay_slots[overlay_id] = slot
                    self._active_compositor_overlays.add(overlay_id)
                    self._compositor_overlay_contexts[overlay_id] = context
            except (OSError, RuntimeError, ValueError):
                continue

    def begin_web_live_overlays(self) -> None:
        """开启一个 web-live overlay 会话：作废上一会话在途帧。"""
        self._web_live_epoch += 1
        self._web_last_decoded = None
        self._web_live_overlay_active = True

    def stop_web_live_overlays(self) -> None:
        """结束 web-live overlay 会话：清队列并拒绝后续快速发布。"""
        self._web_live_epoch += 1
        self._web_live_overlay_active = False
        try:
            while True:
                self._web_fast_queue.get_nowait()
        except queue.Empty:
            pass

    def publish_web_live_overlay(
        self,
        overlay_id: int,
        payload: bytes,
        full_rect: QRect,
        *,
        context: Mapping[str, object] | None = None,
    ) -> bool:
        """二十七轮：web-live 30fps 发布通道。

        旧路径每帧在 GUI 线程做 ~6 次全画布拷贝 + 3.7MB 同步写盘
        （≈30-60ms/帧，用户实测视频层 ~10fps 一卡一卡）。本通道 GUI 线程
        只算全帧几何；解码/裁剪/写盘/投递全部在发布线程；队列最新帧获胜。
        """
        if not payload:
            return False
        if full_rect is None or full_rect.isEmpty():
            return False
        if not self._web_live_overlay_active:
            return False  # 会话已关（清场/停泵后的迟到帧）——不得复活 overlay
        controller = self.controller
        if not controller or not controller.running:
            return False
        self._ensure_web_overlay_publisher()
        item = (
            int(self._web_live_epoch), int(overlay_id), payload if isinstance(payload, bytes) else bytes(payload),
            QRect(full_rect), {**dict(context or {}),'received_perf':perf_counter()},
        )
        # 最新帧获胜：丢掉尚未处理的旧帧（视频层只要最新状态）。
        try:
            while True:
                self._web_fast_queue.get_nowait()
        except queue.Empty:
            pass
        self._web_fast_queue.put(item)
        return True

    def clear_caption_boundaries(self):
        controller=self.controller
        boundary=getattr(controller,'_caption_boundary_publisher',None)
        if boundary is not None:boundary.close();controller._caption_boundary_publisher=None

    def register_caption_boundary(self,token,snapshot,pixels,target_rect,frame_rate=None):
        controller=self.controller
        if not controller or not controller.running or not self._media_attached:return
        from ..rendering.caption_boundary_publisher import CaptionBoundaryPublisher,BoundaryPixels
        boundary=getattr(controller,'_caption_boundary_publisher',None)
        if boundary is None:
            boundary=controller._caption_boundary_publisher=CaptionBoundaryPublisher(controller,self.ADVANCED_OVERLAY_ID,frame_rate)
            if not hasattr(self,'_caption_boundary_metrics'):self._caption_boundary_metrics=[]
            boundary.metrics=self._caption_boundary_metrics
        raw=pixels.raw_geometry;bx,by,bw,bh=raw['bounds'];dpr=max(1.,float(self.devicePixelRatioF()))
        x,y,w,h=[round(value*dpr) for value in target_rect.getRect()]
        geometry=dict(x=round(x+bx*w/raw['source_width']),y=round(y+by*h/raw['source_height']),
            width=raw['width'],height=raw['height'],stride=raw['stride'],
            display_width=max(1,round(bw*w/raw['source_width'])),display_height=max(1,round(bh*h/raw['source_height'])))
        boundary.register(token,BoundaryPixels(snapshot.cue_id,snapshot.start_ms,snapshot.end_ms,pixels,geometry))

    def install_object_masks(self, page, layout):
        from .object_mask_ui import MaskController
        from .video_keyframe_editor import bind_video_clock
        bind_video_clock(page)
        self.object_masks = MaskController(page, layout)

    def publish_compositor_overlay(
        self,
        overlay_id: int,
        source: QPixmap | QImage,
        target_rect: QRect,
        *,
        opacity: float = 1.0,
        source_bounds: QRect | None = None,
        phase: str = "",
        context: Mapping[str, object] | None = None,
        prepared_pixels=None,
    ) -> bool:
        """Mirror a Qt-owned visual into mpv without creating another HWND."""
        scene = getattr(self._studio_page(), '_caption_scene', None)
        if (getattr(scene, 'active', False) and int(overlay_id) == self.ADVANCED_OVERLAY_ID
                and (context or {}).get('caller') != 'CaptionScene'):
            return False
        if not self.controller or not self.controller.running or target_rect.isEmpty():
            return False
        boundary=getattr(self.controller,'_caption_boundary_publisher',None)
        cue_id=(context or {}).get('cue_id','')
        if int(overlay_id)==int(self.ADVANCED_OVERLAY_ID) and boundary is not None and cue_id and not boundary.allows(cue_id):
            return False
        # 四十三轮：媒体已卸载（换工程/回主页）后到达的迟到帧一律拒收——
        # 否则旧工程的字幕/特效 overlay 会被重新 add 回 mpv，钉死在新工程
        # 的视频层上（用户实录"上一个工程的字幕一直卡在上面"）。新工程
        # attach 媒体后 _media_attached 回 True，正常发布不受影响。
        if not (self._media_attached or self._clock_only):
            page = self._studio_page()
            trace = getattr(page, "_studio_trace", None)
            if callable(trace):
                trace(
                    "COMPOSITOR_PUBLISH_REJECTED_MEDIA_DETACHED",
                    overlay_id=int(overlay_id),
                    caller=str((context or {}).get("caller", "")),
                )
            return False
        image = source.toImage() if isinstance(source, QPixmap) else QImage(source)
        if image.isNull():
            self.remove_compositor_overlay(overlay_id, context=context)
            return False
        if prepared_pixels is not None and prepared_pixels.raw_path is not None and callable(getattr(self.controller,'post_raw_overlay',None)):
            # The cropped premultiplied bytes are already on disk. Do not put
            # a ready boundary through another raster/crop/write worker.
            if self._subtitle_raster_publisher is not None:self._subtitle_raster_publisher.revoke(int(overlay_id))
            geometry=prepared_pixels.raw_geometry;bx,by,bw,bh=geometry['bounds']
            dpr=max(1.,float(self.devicePixelRatioF()))
            target=QRect(round(target_rect.x()*dpr),round(target_rect.y()*dpr),round(target_rect.width()*dpr),round(target_rect.height()*dpr))
            display=QRect(round(target.x()+bx*target.width()/geometry['source_width']),round(target.y()+by*target.height()/geometry['source_height']),
                max(1,round(bw*target.width()/geometry['source_width'])),max(1,round(bh*target.height()/geometry['source_height'])))
            epoch=self._web_live_epoch;posted_at=perf_counter();cue_id=(context or {}).get('cue_id','')
            metrics=getattr(self,'_prepared_caption_publications',None)
            if metrics is None:metrics=self._prepared_caption_publications=[]
            def applied(ok,keep=prepared_pixels):
                metrics.append(dict(cue_id=cue_id,prepared_at=keep.finished,posted_at=posted_at,applied_at=perf_counter(),
                    applied=bool(ok),alpha_nonzero=keep.raw_geometry['alpha_nonzero'],
                    scene_token=(context or {}).get('scene_token'),sample_ms=(context or {}).get('sample_ms')))
                del metrics[:-128]
            posted=self.controller.post_raw_overlay(int(overlay_id),prepared_pixels.raw_path,
                cue_id=cue_id,
                x=display.x(),y=display.y(),width=geometry['width'],height=geometry['height'],stride=geometry['stride'],
                display_width=display.width(),display_height=display.height(),on_applied=applied,
                valid_when=lambda epoch=epoch:epoch==self._web_live_epoch and (self._media_attached or self._clock_only)
                    and ((context or {}).get('caller')!='CaptionScene' or scene.still_current((context or {}).get('scene_token'))),
                coalesce_key=f'overlay:{overlay_id}' if int(overlay_id)==4 else f'caption-prepared:{overlay_id}')
            if posted:
                action='UPDATE' if int(overlay_id) in self._active_compositor_overlays else 'CREATE'
                self._active_compositor_overlays.add(int(overlay_id))
                self._compositor_overlay_contexts[int(overlay_id)]=dict(context or {})
                self._trace_compositor_event(action,int(overlay_id),context)
                return True
        async_native = (int(overlay_id)==int(self.ADVANCED_OVERLAY_ID) and not self._paused
                and (context or {}).get('web_worker_id') is None
                and str((context or {}).get('caller','')).startswith('AdvancedLiveCanvas.'))
        async_handles = (int(overlay_id)==int(self.TRANSFORM_OVERLAY_ID)
                and (context or {}).get('caller')=='SubtitlePositionOverlay._publish_to_mpv')
        async_mask = (context or {}).get('caller') == 'ObjectMasks'
        if ((async_native or async_handles or async_mask) and float(opacity)>.001
                and callable(getattr(self.controller,'post_raw_overlay',None))):
            # Native cue changes used to hold the video's file lock for a
            # synchronous 10–70ms disk write. The same revocable channel owns
            # resize/selection handles: never reopen files on the GUI thread
            # for every splitter step. remove_compositor_overlay revokes both.
            if self._subtitle_raster_publisher is None:
                from ..rendering.subtitle_raster_publisher import SubtitleRasterPublisher
                self._subtitle_raster_publisher=SubtitleRasterPublisher(self._compositor_overlay_dir)
            dpr=max(1.,float(self.devicePixelRatioF()))
            rect=QRect(round(target_rect.x()*dpr),round(target_rect.y()*dpr),round(target_rect.width()*dpr),round(target_rect.height()*dpr))
            posted=self._subtitle_raster_publisher.submit(int(overlay_id),image,rect,max(0,min(1,float(opacity))),self.controller,cue_id=(context or {}).get('cue_id',''))
            if posted:
                self._active_compositor_overlays.add(int(overlay_id))
                self._compositor_overlay_contexts[int(overlay_id)]=dict(context or {})
            return posted
        if (int(overlay_id)==int(self.ADVANCED_OVERLAY_ID) or (context or {}).get('caller') == 'ObjectMasks') and self._subtitle_raster_publisher is not None:
            self._subtitle_raster_publisher.revoke(int(overlay_id))
        # mpv requires premultiplied BGRA (also Qt's native raster format).
        image = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        clamped_opacity = max(0.0, min(1.0, float(opacity)))
        if clamped_opacity <= 0.001:
            if str(phase or "").upper() == "AFTER_CUE":
                self.remove_compositor_overlay(overlay_id, context={
                    **dict(context or {}), "cue_active": False, "reason": "AFTER_CUE"})
                return False
            page = self._studio_page()
            trace = getattr(page, "_studio_trace", None)
            if callable(trace):
                trace(
                    "COMPOSITOR_TRANSPARENT_FRAME",
                    overlay_id=int(overlay_id),
                    retained=bool(int(overlay_id) in self._active_compositor_overlays),
                    opacity=clamped_opacity,
                    phase=str(phase or ""),
                )
            return False
        if clamped_opacity < 0.999:
            faded = QImage(image.size(), QImage.Format.Format_ARGB32)
            faded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(faded)
            painter.setOpacity(clamped_opacity)
            painter.drawImage(0, 0, image)
            painter.end()
            image = faded

        # Crop transparent margins in C++ before writing the raw bridge file.
        # Advanced frames are normally 1280x720 but only the subtitle/card is
        # opaque, so this keeps drag and motion updates small.
        pixmap = QPixmap.fromImage(image)
        bounds = (
            QRect(source_bounds).intersected(image.rect())
            if source_bounds is not None and not source_bounds.isEmpty()
            else image.rect() if not pixmap.hasAlphaChannel()
            else QRegion(pixmap.mask()).boundingRect().intersected(
                image.rect()
            )
        )
        if bounds.isEmpty():
            if str(phase or "").upper() == "AFTER_CUE":
                self.remove_compositor_overlay(overlay_id, context={
                    **dict(context or {}), "cue_active": False, "reason": "AFTER_CUE"})
                return False
            # A transparent animation frame is a legal intermediate state.
            # Retain the last acknowledged mpv overlay until the owner hides
            # the canvas at AFTER_CUE; deleting it here turns one empty frame
            # into a permanent subtitle disappearance.
            page = self._studio_page()
            trace = getattr(page, "_studio_trace", None)
            if callable(trace):
                trace(
                    "COMPOSITOR_TRANSPARENT_FRAME",
                    overlay_id=int(overlay_id),
                    retained=bool(int(overlay_id) in self._active_compositor_overlays),
                )
            return False
        # Full video rasters are already premultiplied and exactly bounded.
        # Keep their implicit buffer instead of cloning it twice per frame.
        cropped = (image if bounds == image.rect() else image.copy(bounds)).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        scale_x = target_rect.width() / max(1, image.width())
        scale_y = target_rect.height() / max(1, image.height())
        display_rect = QRect(
            round(target_rect.x() + bounds.x() * scale_x),
            round(target_rect.y() + bounds.y() * scale_y),
            max(1, round(bounds.width() * scale_x)),
            max(1, round(bounds.height() * scale_y)),
        )
        # QWidget geometry is device-independent; mpv overlay-add addresses
        # the physical D3D output plane. This conversion is essential at
        # 125/150/175/200% Windows scaling.
        dpr = max(1.0, float(self.devicePixelRatioF()))
        display_rect = QRect(
            round(display_rect.x() * dpr),
            round(display_rect.y() * dpr),
            max(1, round(display_rect.width() * dpr)),
            max(1, round(display_rect.height() * dpr)),
        )
        if (
            str((context or {}).get("caller", "")) == "video_compositor"
            and os.environ.get("TWOBYTEASR_SYNC_OVERLAY_PUBLISH") != "1"
            and self.controller is not None
            and self.controller.running
            and callable(getattr(self.controller, "post_raw_overlay", None))
        ):
            # 双轨轮：大位图视频层的写盘+投递全部下沉到专用线程；GUI 只做
            # 上面的几何计算与门控。队列深度封顶 2（丢旧帧），mpv 端由 actor
            # 的 overlay:{id} 合并键保序。字幕/特效 overlay 与测试宿主保持同步。
            self._ensure_video_overlay_publisher()
            self._video_fast_queue.put((
                int(self._slot_epoch(overlay_id)), int(overlay_id), cropped,
                QRect(display_rect), dict(context or {}, slot_generation=self._sync_overlay_generation.get(overlay_id, 0)),
            ))
            return True
        if not getattr(self, "_compositor_directory_ready", False):
            self._compositor_overlay_dir.mkdir(parents=True, exist_ok=True)
            self._compositor_directory_ready = True
        slot_lock = self._video_file_lock if overlay_id in (self.VIDEO_OVERLAY_ID, self.VIDEO_TRANSFORM_OVERLAY_ID) else self._overlay_file_lock
        with slot_lock:
            geometry = {
                "x": display_rect.x(), "y": display_rect.y(),
                "width": cropped.width(), "height": cropped.height(),
                "stride": cropped.bytesPerLine(),
                "display_width": display_rect.width(), "display_height": display_rect.height(),
            }
            generation = self._sync_overlay_generation.get(int(overlay_id), 0)
            identity = (generation, hashlib.sha256(cropped.constBits()).digest(), tuple(geometry.values()),
                        (context or {}).get('cue_id'), self._web_live_epoch, self._video_overlay_epoch)
            if self._sync_overlay_identity.get(int(overlay_id)) == identity:
                return True
            slots = [slot for slot in (0, 1) if (int(overlay_id), slot) not in self._sync_overlay_busy]
            if not slots:
                # Two immutable submissions are already waiting for reads.
                # Do not overwrite either; the next visual tick retries.
                return False
            slot = slots[0]
            # The video publisher retains mmap-backed overlay-N-S files.
            # A gap/offline synchronous frame must not truncate those files:
            # Windows rejects it with EINVAL while the mapping is alive.
            path = self._compositor_overlay_dir / f"overlay-{int(overlay_id)}-sync-{slot}.rgba"
            path.write_bytes(cropped.constBits())
            from ..rendering.overlay_session import lease_overlay_deferred
            lease = lease_overlay_deferred(path, 'mpv_sync_overlay')
            self._sync_overlay_busy.add((int(overlay_id), slot))
            released = threading.Event()
            def consumed(ok, oid=int(overlay_id), buffer_slot=slot, target=path, held=lease, frame_identity=identity, gen=generation):
                with slot_lock:
                    if released.is_set():
                        return
                    released.set()
                    try:
                        target.unlink(missing_ok=True)
                    except OSError:
                        pass
                    self._sync_overlay_busy.discard((oid, buffer_slot))
                    if ok and gen == self._sync_overlay_generation.get(oid, 0):
                        self._sync_overlay_identity[oid] = frame_identity
                try:
                    held.__exit__(None, None, None)
                except Exception:
                    pass
            try:
                post = getattr(self.controller, "post_raw_overlay", None)
                web_context = dict(context or {}) if (context or {}).get('web_worker_id') is not None else None
                extra = {'on_applied': consumed}
                if (context or {}).get('cue_id'):extra['cue_id']=context['cue_id']
                if web_context is not None:
                    epoch = self._web_live_epoch
                    def web_applied(ok, immutable_context=web_context, web_epoch=epoch):
                        consumed(ok)
                        self.web_initial_publication_metrics.append({**immutable_context,
                            'epoch':web_epoch,'applied':bool(ok),'applied_at':perf_counter(),
                            'channel':'initial_native_overlay'})
                    extra.update(on_applied=web_applied,valid_when=lambda epoch=epoch:epoch==self._web_live_epoch)
                if not callable(post) or not post(int(overlay_id), path, **geometry, **extra):
                    # An asynchronous rejection has already completed its
                    # callback and released the file; never send it again.
                    if callable(post):
                        consumed(False)
                        return False
                    self.controller.set_raw_overlay(int(overlay_id), path, **geometry)
                    if web_context is not None:
                        web_applied(True)
                    else:
                        consumed(True)
            except (OSError, RuntimeError):
                consumed(False)
                return False
        overlay_id = int(overlay_id)
        action = "UPDATE" if overlay_id in self._active_compositor_overlays else "CREATE"
        self._compositor_overlay_slots[overlay_id] = slot
        self._active_compositor_overlays.add(overlay_id)
        self._compositor_overlay_contexts[overlay_id] = dict(context or {})
        self._trace_compositor_event(action, overlay_id, context)
        return True

    def remove_compositor_overlay(
        self, overlay_id: int, *, context: Mapping[str, object] | None = None,
        force: bool = False,
    ) -> bool:
        overlay_id = int(overlay_id)
        scene = getattr(self._studio_page(), '_caption_scene', None)
        if (getattr(scene, 'active', False) and overlay_id == self.ADVANCED_OVERLAY_ID
                and (context or {}).get('caller') != 'CaptionScene' and not force):
            return False
        details = dict(self._compositor_overlay_contexts.get(overlay_id, {}))
        details.update(dict(context or {}))
        illegal = bool(details.get("cue_active") and details.get("scene_alive")
                       and float(details.get("opacity") or 0.0) > 0.0)
        if illegal and not force:
            details["call_stack"] = "".join(traceback.format_stack(limit=12))
            self._trace_compositor_event("REMOVE_REJECTED", overlay_id, details)
            return False
        boundary=getattr(self.controller,'_caption_boundary_publisher',None)
        retired_by_boundary=bool(not force and boundary is not None and details.get('cue_id')
                                 and not boundary.allows(details['cue_id']))
        if (retired_by_boundary and self._compositor_overlay_contexts.get(overlay_id,{}).get('cue_id')
                != details.get('cue_id')):
            # A late hide for the old cue cannot retire a newer overlay owner.
            return False
        self._sync_overlay_identity.pop(overlay_id, None)
        self._sync_overlay_generation[overlay_id] = self._sync_overlay_generation.get(overlay_id, 0) + 1
        if self._subtitle_raster_publisher is not None:
            self._subtitle_raster_publisher.revoke(overlay_id)
        if overlay_id not in self._active_compositor_overlays and not force:
            return False
        # 二十七轮：作废 web-live 快速通道的在途帧（否则发布线程可能在 remove
        # 之后把旧帧重新 add 回 mpv——用户看到"已消失的特效字又闪回来"）。
        # The boundary thread already owns removal of an expired cue's native
        # pixels. Still retire its matching GUI bookkeeping, or the native
        # subtitle debounce believes the old layer exists forever.
        if overlay_id == int(self.ADVANCED_OVERLAY_ID):
            self._web_live_epoch += 1
            # 二十八轮：会话门——清场即关会话；迟到帧在 publish 入口被拒，
            # 直到下一次首帧 begin 重开。
            self._web_live_overlay_active = False
        if overlay_id == int(self.VIDEO_OVERLAY_ID):
            # 双轨轮：作废视频异步通道的在途帧（同 web-live 语义）。
            self._video_overlay_epoch += 1
        if self.controller and self.controller.running and not retired_by_boundary:
            try:
                post = getattr(self.controller, "post_remove_overlay", None)
                extra={'cue_id':details.get('cue_id')} if boundary is not None else {}
                if not callable(post) or not post(overlay_id,**extra):
                    self.controller.remove_overlay(overlay_id)
            except RuntimeError:
                pass
        self._active_compositor_overlays.discard(overlay_id)
        self._compositor_overlay_contexts.pop(overlay_id, None)
        self._trace_compositor_event("REMOVE", overlay_id, details)
        return True

    def active_compositor_overlay_ids(self) -> list[int]:
        return sorted(self._active_compositor_overlays)

    def set_native_subtitle_visible(self, visible: bool) -> None:
        """Apply owner-driven libass visibility without GUI-thread IPC."""
        if getattr(getattr(self._studio_page(), '_caption_scene', None), 'active', False):
            visible = False
        visible = bool(visible)
        controller = self.controller
        if (
            visible == self._native_subtitle_visible
            and controller is self._native_subtitle_visibility_controller
        ):
            return
        if visible and self.ADVANCED_OVERLAY_ID in self._active_compositor_overlays:
            # 十九轮（消抖）：字幕真身 overlay 仍在显示时，"恢复原生 ASS" 的
            # 请求极可能是 seek/路由双路径评估的瞬时抖动（mpv.log 实证每次
            # 切换 sub-visibility true→10-30ms→false，原生 ASS 闪一下又消失）。
            # 延迟重查：真恢复路径会先经 hideEvent 摘掉 overlay；抖动请求在
            # 窗口内被压制，用户看不到闪烁。
            self._native_subtitle_visible = visible
            timer = getattr(self, "_native_visible_debounce", None)
            if timer is None:
                timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setInterval(150)
                timer.timeout.connect(self._apply_deferred_native_visible)
                self._native_visible_debounce = timer
            timer.start()
            return
        timer = getattr(self, "_native_visible_debounce", None)
        if timer is not None and timer.isActive():
            timer.stop()
        self._native_subtitle_visible = visible
        if controller is None or not controller.running:
            self._native_subtitle_visibility_controller = None
            return
        post = getattr(controller, "post_set_subtitle_visible", None)
        if callable(post) and post(visible):
            self._native_subtitle_visibility_controller = controller
            return
        setter = getattr(controller, "set_subtitle_visible", None)
        if callable(setter):
            setter(visible)
            self._native_subtitle_visibility_controller = controller

    def _apply_deferred_native_visible(self) -> None:
        if not self._native_subtitle_visible:
            return
        if self.ADVANCED_OVERLAY_ID in self._active_compositor_overlays:
            # 真身 overlay 仍在——继续保持压制（后续真正恢复时会重走本入口）。
            self._native_visible_debounce.start()
            return
        self._native_subtitle_visible = False  # 让下方统一路径重新执行
        self.set_native_subtitle_visible(True)

    def _accept_new_media_load(self):
        # Source-monitor canvases also use close_player() between previews.
        # A new explicit load may reuse them; the closing workbench may not.
        if getattr(self._studio_page(),'_close_requested',False):return False
        if getattr(self,'_closing',False):
            self._closing=False
            self.set_navigation_visible(self.isVisible())
        return True

    def load(self, media_path: str, ass_path: str = "", *, start_seconds: float | None = None) -> None:
        if not self._accept_new_media_load():return
        # Opening media is a paused preview. Only a transport/audition action
        # may request playback; readiness itself must never create that intent.
        self._load_generation = getattr(self, '_load_generation', 0) + 1
        self._last_load_error = ''
        if not self._recovery_installing:
            self._recovery_attempts = 0
            self._recovery_deadline = 0.0
        self._submitted_load_position = None
        self._startup_play_requested = False
        self._buffered_play_pending = False
        self._buffered_play_timer.stop()
        if os.environ.get("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER") == "1":
            page = self._studio_page()
            duration = page.project.media.duration_ms if page is not None and page.project else 0
            self._paused = True
            self.enter_timeline_gap(round((start_seconds or 0)*1000), duration)
            return
        self._hold_media_cache(media_path)
        self._clock_only = False
        self._active_seek_trace = None
        self._media_path = media_path
        self._media_streaming = False
        self._ass_path = ass_path
        self._video_display_size = (0, 0)
        try:
            self._startup_started_at = perf_counter()
            self._set_startup_state('MEDIA_OPENING')
            self._set_interpolation_base(max(0., float(start_seconds or 0.)),
                                         paused=True, reason='media_opening')
            if self._recovery_request is not None:
                # The existing cleanup worker is shared, but this is a new
                # load's independent opportunity, not an expired old deadline.
                self._recovery_attempts = 1
                self._recovery_deadline = time.monotonic() + self.PLAYER_RECOVERY_BUDGET_S
                self._recovery_request['intent'] = self._recovery_load_intent()
                return
            if isinstance(self.controller, MpvController):
                status = self.controller.actor_status()
                if not self.controller.running or status.get('recovery_exhausted'):
                    self._request_player_recovery('unhealthy_instance_on_load')
                    return
            if self.controller is None and sys.platform == 'win32':
                self._start_initial_player(media_path, ass_path, start_seconds)
                return
            self._ensure_controller_started()
            self._publish_first_picture(media_path)
            self._startup_play_requested = False
            self._startup_started_at = perf_counter()
            self._set_startup_state("MEDIA_OPENING")
            native_mpv = isinstance(self.controller, MpvController)
            if not native_mpv:
                # QMediaPlayer is GUI-owned and this operation performs no IPC.
                self.controller.set_paused(True)
            # Restore the clock before posting loadfile. Resetting it to zero
            # afterwards makes the initial media-graph binding seek back to
            # zero, while the saved timeline still selects its themed cue.
            # The LIVE worker then waits outside that cue and readiness stalls.
            self._set_interpolation_base(
                max(0.0, float(start_seconds or 0.0)),
                paused=True, reason="media_opening",
            )
            if native_mpv and start_seconds is None:
                start_seconds = 0.0
            if start_seconds is None:
                self.controller.load(media_path)
            else:
                # One atomic loadfile-with-start. A separate seek posted
                # during mpv's asynchronous file initialization can be
                # rejected without any error reaching this side, silently
                # losing the restored playhead (post errors are fire-and-
                # forget on the actor).
                start_content = max(0.0, float(start_seconds))
                target = self._clamp_position(self._content_to_source_seconds(start_content))
                self._trace_seek(
                    "load_at_start", project_target_s=start_content,
                    mapped_media_target_s=target,
                )
                # Accepted actor work reserves its epoch at submission. A
                # fast library roundtrip must not start from the epoch of the
                # last completed request while an older seek is still queued.
                self._playback_clock.advance_generation_to(self.controller.source_epoch)
                snapshot = self._playback_clock.begin_seek(int(start_content * 1000))
                self._adopt_playback_snapshot(snapshot, emit=False)
                options = dict(generation=self._playback_clock.generation)
                if native_mpv:
                    options['paused'] = True
                if self.controller.post_load_at(media_path, target, **options):
                    # The first media-graph bind runs before file-loaded can
                    # arrive. Reuse this exact submitted positioning request
                    # once; posting a second seek can be rejected by mpv while
                    # already advancing the actor beyond this load's ACK.
                    media_epoch = getattr(self.controller, '_subtitle_binding_epoch', None)
                    if media_epoch is not None:
                        request = getattr(self._studio_page(), '_readiness', None)
                        self._submitted_load_position = {
                            'controller': self.controller, 'media_epoch': media_epoch,
                            'path': os.path.normcase(os.path.realpath(media_path)),
                            'source_target': float(target),
                            'clock_target_ms': float(snapshot.presentation_media_ms),
                            'generation': self._playback_clock.generation,
                            'load_generation': self._load_generation,
                            'navigation_generation': self._navigation_generation,
                            'open_request': request,
                            'open_generation': getattr(request, 'generation', None),
                        }
                else:
                    if native_mpv:
                        self._request_player_recovery('load_submission_rejected')
                        return
                    self.controller.load(media_path)
            self._media_attached = True
            # 控制器跨 reload 存活且 loadfile 不重置 speed：把传输速率显式
            # 压回，防止旧 2x 残留（2026-09-18 P0 8x 根因）。
            post_speed = getattr(self.controller, "post_set_speed", None)
            transport_rate = self._decoder_speed(self._playback_rate)
            if callable(post_speed):
                post_speed(transport_rate)
            else:
                self.controller.set_speed(transport_rate)
            if ass_path and Path(ass_path).is_file():
                self._subtitle_load_attempts = 0
                self._load_subtitle_when_ready()
            self._timer.start()
            self._sync_timer.start()
            # Immediately attempt to publish real video display size (dw/dh) so the overlay
            # does not stay stuck on PlayRes fallback while the first reconcile is pending.
            self._defer_media_callback(80, self._emit_initial_video_size, source="initial_size")
        except (MpvUnavailableError, RuntimeError, OSError) as exc:
            self._last_load_error = '播放器启动失败：' + str(exc)
            self.error.emit(str(exc))

    def consume_initial_load_position(self, media_path: str, seconds: float, *, project_ms: int) -> bool:
        """Reuse one identical submitted load position, never frame readiness.

        Consuming or rejecting the record is final. A new seek, source load,
        navigation lifetime or controller cannot borrow an older request.
        """
        record = self._submitted_load_position
        self._submitted_load_position = None
        controller = self.controller
        request = getattr(self._studio_page(), '_readiness', None)
        if (record is None or controller is not record['controller']
                or not controller.running or not self._media_attached
                or getattr(controller, '_subtitle_binding_epoch', None) != record['media_epoch']
                or self._load_generation != record['load_generation']
                or self._navigation_generation != record['navigation_generation']
                or request is not record['open_request']
                or getattr(request, 'generation', None) != record['open_generation']
                or self._playback_clock.generation != record['generation']
                or getattr(controller, 'source_epoch', 0) > record['generation']):
            return False
        try:
            path = os.path.normcase(os.path.realpath(media_path))
            current_path = os.path.normcase(os.path.realpath(self._media_path))
            requested = float(seconds)
            mapped = self._content_to_source_seconds(requested)
            target = max(0., mapped) if self._project_time_mapping_enabled else self._clamp_position(mapped)
            clock_target = max(0, int(project_ms)) if self._project_time_mapping_enabled else requested * 1000.
            return (math.isfinite(requested) and requested >= 0 and math.isfinite(mapped)
                    and not (requested > 1. and mapped < 0.)
                    and path == current_path == record['path']
                    and math.isclose(target, record['source_target'], rel_tol=0., abs_tol=1e-6)
                    and math.isclose(clock_target, record['clock_target_ms'], rel_tol=0., abs_tol=1e-6))
        except (OSError, TypeError, ValueError):
            return False

    def switch_media_async(self, media_path: str, ass_path: str = "") -> bool:
        """Switch the resident mpv source through the actor without GUI IPC."""

        self._submitted_load_position = None
        self._clock_only = False
        source = str(Path(media_path).absolute())
        self._hold_media_cache(source)
        self._media_path = source
        self._media_streaming = False
        self._ass_path = str(ass_path or "")
        self._video_display_size = (0, 0)
        controller = self.controller
        if controller is None or not controller.running:
            return False
        self._publish_first_picture(source)
        post = getattr(controller, "post_load", None)
        if not callable(post) or not post(source):
            return False
        self._media_attached = True
        self._subtitle_load_attempts = 0
        if self._ass_path and Path(self._ass_path).is_file():
            self._load_subtitle_when_ready()
        self._timer.start()
        self._sync_timer.start()
        return True

    def switch_media_at_async(
        self,
        media_path: str,
        ass_path: str,
        *,
        source_seconds: float,
        project_ms: int,
        streaming: bool = False,
        stream_audio: bool = False,
    ) -> bool:
        """Atomically rebind mpv and seek while project time stays authoritative.

        2026-09-18（P0 8x 回归）：换绑必须迁移传输速度。mpv 控制器跨工程
        reload 存活，loadfile 新源后仍保留旧 speed（如识别前观看用的 2x），
        而重载后的传输层/UI 默认 1x——视频 2x、音频/字幕 1x、追随器风暴
        纠正=用户看到的"UI 1x 画面 8x"。每次换绑后把控制器速度显式压回
        本画布的传输速率。
        """
        self._submitted_load_position = None
        self._clock_only = False
        controller = self.controller
        post = getattr(controller, "post_load_at", None)
        if controller is None or not controller.running or not callable(post):
            return False
        source = media_path if streaming else str(Path(media_path).absolute())
        if not streaming:
            self._hold_media_cache(source)
            self._publish_first_picture(source)
        target = max(0.0, float(source_seconds))
        display_seconds = max(0, int(project_ms)) / 1000.0
        trace = self._active_seek_trace
        if trace is None or abs(float(trace.get("target_seconds", -1.0)) - display_seconds) > 0.001:
            self.begin_seek_trace(display_seconds, source="media_rebind")
        if self._active_seek_trace is not None:
            self._active_seek_trace["decoder_target_seconds"] = target
            self._active_seek_trace['requested_project_ms'] = int(project_ms)
            self._tag_seek_project_domain(project_ms, target)
        self._trace_seek(
            "source_switch", project_target_s=display_seconds,
            mapped_media_target_s=target,
        )
        clock_ms = max(0, int(project_ms)) if self._project_time_mapping_enabled else target * 1000
        snapshot = self._playback_clock.begin_seek(clock_ms)
        self._eof_reached = False
        self._adopt_playback_snapshot(snapshot, emit=False)
        self.mark_seek_stage("T2_optimistic_playhead_visible")
        if not post(
            source,
            target,
            generation=self._playback_clock.generation,
            **({'streaming': True, 'stream_audio': stream_audio,
                'subtitle_delay': -project_ms/1000} if streaming else {}),
        ):
            return False
        post_speed = getattr(controller, "post_set_speed", None)
        transport_rate = self._decoder_speed(self._playback_rate)
        if callable(post_speed):
            post_speed(transport_rate)
        else:
            controller.set_speed(transport_rate)
        self.mark_seek_stage("T3_seek_command_posted", accurate=True, media_rebind=True)
        self._media_path = source
        self._media_streaming = streaming
        self._ass_path = str(ass_path or "")
        self._video_display_size = (0, 0)
        self._media_attached = True
        self._subtitle_load_attempts = 0
        if self._ass_path and Path(self._ass_path).is_file():
            self._load_subtitle_when_ready()
        self._timer.start()
        self._sync_timer.start()
        return True

    def suspend_media_async(self, *, reanchor: bool = True) -> bool:
        """Clear a gap/offline frame through the actor without blocking Qt."""

        self._submitted_load_position = None
        controller = self.controller
        post = getattr(controller, "post_clear_media", None)
        if controller is None or not controller.running or not callable(post):
            return False
        if not post():
            return False
        self._media_attached = False
        self._subtitle_load_attempts = 0
        self._video_display_size = (0, 0)
        self._eof_reached = False
        self._timer.stop()
        self._sync_timer.stop()
        if reanchor:
            self._set_interpolation_base(self.visual_position(), paused=True)
        self.video_display_size_changed.emit(0, 0)
        return True

    def enter_timeline_gap(self, project_ms: int, duration_ms: int) -> None:
        """Keep the project clock and caption surface alive without a source."""
        if self._clock_only:
            return
        paused = self._paused and not self._buffered_play_pending
        self.clear_caption_boundaries()
        # Retire source observations before any Qt signal can reenter the page.
        # suspend_media_async used to publish the old 3092s source position after
        # the page had switched to project time, clamping a 458s edit to its tail.
        self._clock_only = True
        snapshot = self._playback_clock.begin_unattached_position(project_ms, paused=paused)
        self._buffered_play_pending = False
        self._buffered_play_timer.stop()
        self._duration = max(0, duration_ms) / 1000.0
        self._duration_override = self._duration
        self._adopt_playback_snapshot(snapshot, emit=False)
        self.suspend_media_async(reanchor=False)
        self._media_attached = False
        self._media_path = ''
        self._media_streaming = False
        self._startup_state = 'READY'
        self._playback_source_dead = False
        self._eof_reached = False
        self.position_changed.emit(max(0, project_ms) / 1000.0)
        self._timer.start()

    def enter_audio_only_source(self, project_ms: int, duration_ms: int) -> None:
        """No mpv stream is loaded: the existing PCM sink supplies observations.

        aid=no is deliberate (one audible sink). Loading a WAV with no video
        into that player yields no selected streams, which is not an audio
        decoder failure. Retire the previous async load before adopting PCM.
        """
        self._load_generation = getattr(self, '_load_generation', 0) + 1
        self._last_load_error = ''
        self._external_clock_sequence = self._external_clock_source_generation = -1
        self._clock_only = False  # a different audio clip needs a new epoch too
        self.enter_timeline_gap(project_ms, duration_ms)
        self._media_has_video = False
        self._set_startup_state('MEDIA_OPENING')
        self._sync_timer.start()

    def enter_empty_playback_state(self) -> None:
        """Clear the current frame/subtitles while preserving the mpv process."""
        self._submitted_load_position = None
        self._clock_only = False
        self._load_generation = getattr(self, '_load_generation', 0) + 1
        self._startup_play_requested = False
        self._buffered_play_pending = False
        self._buffered_play_timer.stop()
        # The observation-thread publisher writes directly to mpv, so its
        # last bitmap need not appear in the GUI's active-overlay registry.
        # Revoke producers first, then retire every reserved native slot.
        self.clear_caption_boundaries()
        self.stop_web_live_overlays()
        self._video_overlay_epoch += 1
        self._handle_overlay_epoch += 1
        slots = set(self._active_compositor_overlays) | {
            self.VIDEO_OVERLAY_ID, self.ADVANCED_OVERLAY_ID,
            self.TRANSFORM_OVERLAY_ID, self.VIDEO_TRANSFORM_OVERLAY_ID,
        }
        for overlay_id in sorted(slots):
            self.remove_compositor_overlay(overlay_id, force=True)
        if self.controller and self.controller.running and self._media_attached:
            post = getattr(self.controller, "post_clear_media", None)
            if not callable(post) or not post():
                self.controller.clear_media()
        self._media_attached = False
        self._ass_path = ""
        self._subtitle_load_attempts = 0
        self._duration_override = 0.0
        self._duration = 0.0
        self._video_display_size = (0, 0)
        self._eof_reached = False
        self._timer.stop()
        self._sync_timer.stop()
        self._set_interpolation_base(0.0, paused=True)
        self._startup_state = "READY"
        self.video_display_size_changed.emit(0, 0)

    def _defer_media_callback(self, delay: int, callback, *, source: str) -> None:
        """A queued GUI callback belongs to one load and one visible interval."""
        identity = (getattr(self, '_load_generation', 0), self._navigation_generation, self.controller, self._media_path)
        def apply():
            current = (getattr(self, '_load_generation', 0), self._navigation_generation, self.controller, self._media_path)
            if identity != current or not self._navigation_visible:
                from ..diagnostics.event_log import emit
                emit('preview.callback_discarded', module='video_canvas', source=source,
                     navigation_generation=self._navigation_generation,
                     load_generation=getattr(self, '_load_generation', 0))
                return
            callback()
        QTimer.singleShot(delay, apply)

    def hideEvent(self, event) -> None:
        page = self._studio_page()
        workspace = getattr(page, 'workspace_splitter', None)
        # The picture may be hidden by an audio-only/empty-media hint while
        # the active editor still needs its one project clock. Navigation is
        # owned by the whole workspace, not by the presence of video pixels.
        if not self.window().isMinimized() and (page is None or not page.isVisible() or (workspace is not None and not workspace.isVisible())):
            self.set_navigation_visible(False)
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        page = self._studio_page()
        workspace = getattr(page, 'workspace_splitter', None)
        export = getattr(page, 'export_workspace', None)
        in_export = export is not None and export.isVisible() and export.isAncestorOf(self)
        self.set_navigation_visible(page is None or (page.isVisible() and
                                    (workspace is None or workspace.isVisible() or in_export)))

    @property
    def controller(self):
        return getattr(self, '_controller', None)

    def _replace_native_region_gate(self):
        from .native_video_region import NativeVideoRegionGate
        previous = getattr(self, '_native_region_gate', None)
        if previous is not None:
            previous.close()
            try:
                self.destroyed.disconnect(previous.close)
            except (RuntimeError, TypeError):
                pass
        self._native_region_gate = NativeVideoRegionGate(previous.api if previous is not None else None)
        self.destroyed.connect(self._native_region_gate.close)
        self._native_region_token = None
        self._native_region_result = None

    @controller.setter
    def controller(self, value):
        previous = getattr(self, '_controller', None)
        self._controller = value
        if value is not None and previous is not value:
            self._presentation_retired = False
        gate = getattr(self, '_native_region_gate', None)
        if previous is not value and gate is not None:
            self._native_region_timer.stop()
            if gate.closed and value is not None:
                # close_player also serves reusable source-monitor canvases.
                # A new controller gets a fresh owner; an old gate stays retired.
                self._replace_native_region_gate()
            else:
                gate.reset()
            self._native_region_token = None
            self._native_region_result = None
            self._request_native_region_sync()
        elif previous is not value and hasattr(self, '_presentation_block_reasons'):
            # A reusable Qt-only canvas has no native gate to recreate, but
            # its new controller still owns the pending parent-mask intent.
            self._request_native_region_sync()

    @contextmanager
    def defer_presentation_changes(self):
        """Commit final region ownership after a page transition has painted.

        Navigation generations, pause/cancel and reason membership still
        change immediately. Only native/parent regions wait for the outer exit.
        """
        from shiboken6 import isValid
        if not isValid(self):
            raise RuntimeError('video presentation owner was destroyed')
        if QThread.currentThread() != self.thread():
            raise RuntimeError('video presentation ownership must change on the GUI thread')
        self._presentation_defer_depth += 1
        try:
            yield self
        finally:
            self._presentation_defer_depth -= 1
            if self._presentation_defer_depth == 0:
                pending = self._presentation_defer_pending
                self._presentation_defer_pending = False
                # Do not call thread(), winId(), mask(), or a retired native
                # timer on a QObject that was deleted inside the scope.
                if pending and not self._presentation_retired and isValid(self):
                    if QThread.currentThread() != self.thread():
                        raise RuntimeError('video presentation commit must run on the GUI thread')
                    self._request_native_region_sync(recheck=True)

    def _defer_native_presentation_sync(self):
        if getattr(self, '_presentation_retired', False):
            return True
        if getattr(self, '_presentation_defer_depth', 0):
            self._presentation_defer_pending = True
            return True
        return False

    def _retire_native_presentation(self):
        self._presentation_retired = True
        self._presentation_defer_pending = False
        native_timer = getattr(self, '_native_region_timer', None)
        if native_timer is not None:
            native_timer.stop()
        native_gate = getattr(self, '_native_region_gate', None)
        if native_gate is not None:
            native_gate.close()
        self._native_region_token = self._native_region_result = None

    def _sync_parent_presentation_mask(self):
        if self._defer_native_presentation_sync():
            return
        gate = getattr(self, '_native_region_gate', None)
        taken = False
        if self.presentation_blocked and gate is not None:
            hwnd = int(self.internalWinId() or 0)
            taken = gate.owns_empty(self.controller, hwnd if hwnd == self._embed_hwnd else 0)
        fallback = self.presentation_blocked and not taken
        if fallback == self._presentation_parent_mask_active:
            return
        self._presentation_parent_mask_active = fallback
        if fallback:
            self._presentation_saved_mask = QRegion(self.mask())
            self.setMask(QRegion(QRect(-2, -2, 1, 1)))
        else:
            saved, self._presentation_saved_mask = self._presentation_saved_mask, None
            if saved is None or saved.isEmpty():
                self.clearMask()
            else:
                self.setMask(saved)

    def _request_native_region_sync(self, *, recheck=False):
        if self._defer_native_presentation_sync():
            return
        gate = getattr(self, '_native_region_gate', None)
        if gate is None or gate.closed:
            self._native_region_result = None
            self._sync_parent_presentation_mask()
            return
        controller = self.controller
        process = getattr(controller, '_process', None)
        # This is a read of an existing HWND, never winId()/native promotion.
        hwnd = int(self.internalWinId() or 0)
        host = hwnd if hwnd == self._embed_hwnd else 0
        token = (id(controller), id(process), getattr(process, 'pid', None), host, self.presentation_blocked)
        if not recheck and token == self._native_region_token:
            self._sync_parent_presentation_mask()
            return
        self._native_region_token = token
        self._native_region_result = None
        self._native_region_attempts = 0
        self._native_region_timer.stop()
        self._sync_native_region()

    def _sync_native_region(self):
        if self._defer_native_presentation_sync():
            from shiboken6 import isValid
            if isValid(self) and isValid(self._native_region_timer):
                self._native_region_timer.stop()
            return
        gate = self._native_region_gate
        if gate is None or gate.closed:
            self._native_region_timer.stop()
            self._native_region_result = None
            self._sync_parent_presentation_mask()
            return
        self._native_region_attempts += 1
        hwnd = int(self.internalWinId() or 0)
        result = gate.sync(self.controller, hwnd if hwnd == self._embed_hwnd else 0,
                           self.presentation_blocked)
        retry = result['retry'] and self._native_region_attempts < 120
        if retry:
            self._native_region_timer.start()
        else:
            self._native_region_timer.stop()
        if result['retry'] and not retry:
            result = dict(result, status='binding_timeout', retry=False)
        # Synchronize the child first: a successful retained binding never
        # acquires and immediately removes a temporary parent mask.
        self._sync_parent_presentation_mask()
        result = dict(result, empty_verified=gate.empty_verified,
                      parent_fallback=self._presentation_parent_mask_active)
        if result != self._native_region_result:
            self._native_region_result = result
            from ..diagnostics.event_log import emit
            emit('preview.native_region_gate', module='video_canvas',
                 reasons=sorted(self._presentation_block_reasons), attempts=self._native_region_attempts, **result)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._repaint_vacated(QRect(self.pos(), event.oldSize()))
        if getattr(self, '_presentation_block_reasons', None):
            self._request_native_region_sync(recheck=True)

    def moveEvent(self, event):
        super().moveEvent(event)
        self._repaint_vacated(QRect(event.oldPos(), self.size()))

    def _repaint_vacated(self, old: QRect) -> None:
        """Repaint where this native video window was (2026-11-23).

        User: after opening or closing a side panel, leftover video stayed in the gap. Studio
        fits this window to the letterboxed picture, so a panel toggle moves and resizes it. mpv
        draws from another process; the pixels it left where the window used to be are not in
        Qt's dirty region (nothing Qt drew there changed), so Qt never painted over them and a
        small stale frame stayed on screen (a Qt update() alone did not clear it on the real
        desktop). Sometimes the stale frame sat inside the window's new rectangle, in the video
        window itself, at its old size in the corner. Windows is asked to redraw: the window's
        own pixels at once, and the video window too once mpv has followed the new size."""
        parent = self.parentWidget()
        if parent is None or not old.isValid() or old == self.geometry():
            return
        area = old.adjusted(-1, -1, 1, 1)
        parent.update(area)
        if sys.platform != 'win32' or QApplication.platformName() != 'windows':
            return
        pending = self.__dict__.setdefault('_vacated_window_redraws', {})

        def redraw(key, children: bool):
            region = pending.pop(key)
            from shiboken6 import isValid
            if not isValid(parent):
                return
            window = parent.window()
            if not window.isVisible():
                return
            import ctypes
            from ctypes import wintypes
            ratio = window.devicePixelRatioF() or 1.0
            box = region.united(self.geometry()) if children and self.parentWidget() is parent else region
            corner = parent.mapTo(window, box.topLeft())
            rect = wintypes.RECT(int(corner.x() * ratio), int(corner.y() * ratio),
                                 int((corner.x() + box.width()) * ratio) + 1, int((corner.y() + box.height()) * ratio) + 1)
            # Invalidate and erase in both passes. Clear vacated pixels in
            # the Qt window now, but let Windows deliver paint to the mpv
            # child normally. UPDATENOW with ALLCHILDREN waits on the other
            # process and blocks input during resize.
            flags = 0x0005 | (0x0080 if children else 0x0140)
            ctypes.windll.user32.RedrawWindow(wintypes.HWND(int(window.winId())), ctypes.byref(rect), None, flags)
        # mpv follows the new size from its own process, sometimes well after this frame (under
        # a panel motion's cover later still), so this repeats until it has surely caught up.
        for delay, children in ((0, False), (150, False), (400, True), (900, True)):
            key = parent, delay
            if key in pending:
                pending[key] = pending[key].united(area)
                continue
            pending[key] = area
            QTimer.singleShot(delay, self, lambda key=key, children=children: redraw(key, children))
        # A paused picture is not drawn again at the new size by itself (it stayed a crop of the
        # old frame): ask once, after the moves of one layout change have settled.
        timer = self.__dict__.get('_redraw_timer')
        if timer is None:
            timer = self._redraw_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(120)
            timer.timeout.connect(self._redraw_paused_picture)
        timer.start()

    def _redraw_paused_picture(self, again: bool = True) -> None:
        controller = self.controller
        if controller is None or not self._paused or not getattr(controller, 'running', False):
            return
        redraw = getattr(controller, 'redraw', None)
        if callable(redraw):
            try:
                redraw()
            except Exception:
                return                         # a busy or exiting player: the next frame draws it
        if again:                              # mpv may not have taken the new size yet: once more
            QTimer.singleShot(450, self, lambda: self._redraw_paused_picture(False))

    @property
    def presentation_blocked(self) -> bool:
        return bool(self._presentation_block_reasons)

    def set_presentation_blocked(self, reason: str, blocked: bool) -> None:
        """Clip the retained video surface without suspending frame preparation.

        Use the verified actual mpv child region on Windows. Keep the parent
        mask as a fallback until that live child has accepted NULLREGION, and
        on unsupported/error/retired bindings. Other backends retain the Qt gate.
        An empty QRegion would REMOVE the mask; the nonempty region below lies
        wholly outside the client area. No player/window is recreated, hidden,
        reparented or paused by this presentation gate.

        Each GUI owner releases only its own reason. The original mask is
        restored after the final owner releases, including a loading/navigation
        handoff where one reason clears while the other still holds the gate.
        """
        if QThread.currentThread() != self.thread():
            raise RuntimeError('video presentation ownership must change on the GUI thread')
        reason = str(reason).strip()
        if not reason:
            raise ValueError('a presentation owner reason is required')
        reasons = self._presentation_block_reasons
        if bool(blocked) == (reason in reasons):
            status = (self._native_region_result or {}).get('status')
            self._request_native_region_sync(recheck=status in {'error', 'binding_timeout', 'retired_child'}
                or (status == 'blocked' and not getattr(self._native_region_gate, 'empty_verified', False)))
            return
        if blocked:
            reasons.add(reason)
        else:
            reasons.discard(reason)
        is_blocked = bool(reasons)
        self._request_native_region_sync(recheck=True)
        from ..diagnostics.event_log import emit
        emit('preview.presentation_gate', module='video_canvas', blocked=is_blocked,
             reasons=sorted(reasons), changed_owner=reason,
             deferred=bool(self._presentation_defer_depth),
             mask_bounds=list(self.mask().boundingRect().getRect()),
             hwnd=getattr(self, '_embed_hwnd', 0), parent_fallback=self._presentation_parent_mask_active,
             method='native_child_with_parent_fallback' if self._native_region_gate is not None else 'retained_canvas_region')

    def set_navigation_visible(self, visible: bool) -> None:
        """Suspend an inactive editor while retaining its single controller.

        The presentation mask also fences native child pixels. This method
        retains the existing playback intent and polling policy, including the
        source monitor and the in-page Library switch.
        """
        if getattr(self,'_closing',False):return
        visible = bool(visible)
        self.set_presentation_blocked('navigation', not visible)
        if visible == self._navigation_visible:
            return
        self._submitted_load_position = None
        self._navigation_visible = visible
        self._navigation_generation += 1
        if not visible:
            self._navigation_timers = [timer for timer in (self._timer, self._sync_timer) if timer.isActive()]
            self.set_paused(True)
            self._startup_play_requested = False
            self._buffered_play_pending = False
            self._buffered_play_timer.stop()
            for timer in (self._timer, self._sync_timer):
                timer.stop()
        else:
            timers = getattr(self, '_navigation_timers', None)
            self._navigation_timers = None
            if self._media_attached or self._clock_only:
                for timer in timers or ():
                    timer.start()
                self._defer_media_callback(0, self._emit_initial_video_size, source='surface_resume')
        from ..diagnostics.event_log import emit
        parent = self.parentWidget()
        emit('preview.surface_visibility', module='video_canvas', active=visible, visible=self.isVisible(),
             object_id=id(self), parent_id=id(parent) if parent else None,
             hwnd=self._embed_hwnd, navigation_generation=self._navigation_generation,
             load_generation=getattr(self, '_load_generation', 0), paused=self._paused,
             geometry=list(self.geometry().getRect()))

    def unload_project_media(self) -> None:
        """Release project state while retaining the one reusable mpv actor."""
        if getattr(self, 'object_masks', None) is not None:
            self.object_masks.reset()
        self._load_generation = getattr(self, '_load_generation', 0) + 1
        if self._recovery_request is not None:
            self._recovery_request['intent'] = None
        self._last_load_error = ''
        self.set_presentation_blocked('player-recovery', False)
        self.set_external_clock_enabled(False)
        self.set_project_time_mapping(enabled=False)
        self.enter_empty_playback_state()
        self._media_path = ""
        self._media_streaming = False
        self._ass_path = ""
        self._pending_seek_target = None
        self._pending_seek_deadline = 0.0
        self._project_timeline_in_ms = 0
        self._project_source_in_ms = 0
        self._project_playback_rate = 1.0
        self._media_time_mapping = MediaTimeMapping()
        self._source_rate_multiplier = 1.0
        self._media_has_video = True
        self._last_mpv_time_pos_ms = None
        self._last_audio_pts_ms = None
        self._last_video_frame_pts_ms = None
        self._active_seek_trace = None
        clock = PlaybackClock()
        # The mpv actor keeps its monotonic observation epoch across projects.
        # A fresh clock starting at 0 would never acknowledge the next seek
        # (generation mismatch), pinning the playhead to the seek target.
        if self.controller is not None:
            clock.advance_generation_to(self.controller.source_epoch)
        self._playback_clock = clock
        self._external_clock_sequence = -1
        self._external_clock_source_generation = -1
        self._external_clock_owner = None
        self.position_changed.emit(0.0)
        self._release_media_caches_after_idle()

    def _publish_first_picture(self, path):
        """Tell mpv where this source's first picture is, so a seek to 0 that
        lands on it counts as ready (see MpvController.set_first_picture)."""
        publish = getattr(self.controller, 'set_first_picture', None)
        if callable(publish):
            from ..playback.frame_readiness import first_picture_seconds
            page = self._studio_page()
            publish(path, first_picture_seconds(getattr(page, 'project', None), path))

    def _hold_media_cache(self, path):
        """Keep every decoded project source protected through asynchronous switches."""
        key = str(Path(path).absolute())
        leases = getattr(self, '_media_cache_leases', None)
        if leases is None:
            leases = self._media_cache_leases = {}
        if key not in leases:
            from ..storage.storage_service import cache_lease
            lease = cache_lease(key); lease.__enter__()
            leases[key] = lease

    def _release_media_caches_after_idle(self):
        leases, self._media_cache_leases = getattr(self, '_media_cache_leases', {}), {}
        controller = self.controller
        def release():
            # A stop is asynchronous. Its ACK (or process termination) is the
            # point at which it is safe to remove the old file's lease.
            deadline = time.monotonic() + 5
            while controller is not None and controller.running:
                observe = getattr(controller, 'observed_properties', None)
                state = observe() if callable(observe) else {}
                if state.get('idle-active'):
                    break
                if time.monotonic() >= deadline:
                    # Keep unconfirmed leases; process death makes them stale.
                    self._media_cache_leases.update(leases)
                    return
                time.sleep(.02)
            for lease in leases.values():
                lease.__exit__(None, None, None)
        threading.Thread(target=release, name='media-cache-lease-release', daemon=True).start()

    def restore_after_empty(self, media_path: str, ass_path: str = "") -> None:
        """Reattach media to the existing mpv child; never starts a process."""
        if isinstance(self.controller, MpvController):
            self.load(str(media_path or self._media_path), str(ass_path or ''), start_seconds=0.)
            return
        self._media_path = str(media_path or self._media_path)
        self._ass_path = str(ass_path or "")
        if self.controller is None and sys.platform == 'win32':
            self.load(self._media_path, self._ass_path, start_seconds=0.)
            return
        if not self.controller or not self.controller.running:
            # A controller that died while the hub was open must be replaced,
            # otherwise the reopened project inherits a permanently dead one.
            try:
                self._ensure_controller_started()
            except (MpvUnavailableError, RuntimeError, OSError) as exc:
                self.error.emit(str(exc))
                return
        if not self._media_path:
            return
        if not self._media_attached:
            self.controller.load(self._media_path)
            self.controller.set_paused(True)
        self._media_attached = True
        self._set_interpolation_base(0.0, paused=True)
        if self._ass_path and Path(self._ass_path).is_file():
            self._subtitle_load_attempts = 0
            self._defer_media_callback(0, self._load_subtitle_when_ready, source="restore_subtitle")
        self._timer.start()
        self._sync_timer.start()

    def revive_dead_source(self, *, paused: bool) -> bool:
        """User-initiated recovery from PLAYBACK_SOURCE_DEAD.

        This is not a watchdog: nothing calls it automatically. The play
        button routes here so the human decides when to bring playback back.
        """
        if not self._playback_source_dead:
            return False
        if not self._media_path:
            self.error.emit("播放器恢复失败：当前工程没有已加载的媒体，请重新打开工程。")
            return False
        if isinstance(self.controller, MpvController):
            self._recovery_attempts = 0
            self._recovery_deadline = 0.
            self._startup_play_requested = not bool(paused)
            return self._request_player_recovery('user_retry')
        resume_seconds = self._base_time
        if self._duration > 0.0:
            resume_seconds = min(resume_seconds, self._duration)
        media_path = self._media_path
        ass_path = self._ass_path if self._ass_path and Path(self._ass_path).is_file() else ""
        try:
            self._ensure_controller_started()
            self.load(media_path, ass_path, start_seconds=max(0.0, resume_seconds))
            self.set_paused(bool(paused))
        except (MpvUnavailableError, RuntimeError, OSError) as exc:
            self.error.emit(f"播放器恢复失败：{exc}")
            return False
        return True

    def reload_subtitle(self, ass_path: str) -> None:
        self._ass_path = ass_path
        if self.controller and self.controller.running:
            self._subtitle_load_attempts = 0
            self._load_subtitle_when_ready()

    def set_external_clock_provider(self, provider, *, enabled: bool = False) -> None:
        """Bind an audio-only source clock without creating a second UI clock."""
        self._external_clock_provider = provider if callable(provider) else None
        self._external_clock_sequence = -1
        self._external_clock_source_generation = -1
        self._external_clock_owner = None
        self._external_clock_enabled = bool(enabled and self._external_clock_provider)

    def set_media_time_mapping(
        self, mapping: Mapping[str, object] | MediaTimeMapping | None,
        *, has_video: bool = None,
    ) -> None:
        """Install the canonical source/stream timestamp contract for the media."""
        self._media_time_mapping = (
            mapping if isinstance(mapping, MediaTimeMapping)
            else MediaTimeMapping.from_metadata(mapping)
        )
        if has_video is not None:
            self._media_has_video = bool(has_video)

    def set_av_sync_map(self, sync_map) -> None:
        """Install the source-timestamp ↔ audio-content mapping (gappy FLVs).

        Identity/None restores exact legacy behaviour: the project timeline
        and mpv observations share one domain. With a real map the clock runs
        in audio-content time; mpv seeks and observations translate at this
        boundary only (user spec 2026-09-17 §1.6).
        """
        from ..playback.avsync import AVSyncMap
        self._av_sync_map = sync_map if isinstance(sync_map, AVSyncMap) else None
        applied = self._av_sync_map is not None and not self._av_sync_map.is_identity
        page = self._studio_page()
        if page is not None:
            page._studio_trace(
                "AV_SYNC_MAP_APPLIED", applied=bool(applied),
                total_gap_ms=(self._av_sync_map.total_gap_ms if applied else 0),
            )

    def _content_to_source_seconds(self, seconds: float) -> float:
        sync_map = getattr(self, "_av_sync_map", None)
        if sync_map is None or sync_map.is_identity:
            return float(seconds)
        return sync_map.content_to_source_ms(float(seconds) * 1000.0) / 1000.0

    def _source_to_content_ms(self, source_ms: float) -> float:
        sync_map = getattr(self, "_av_sync_map", None)
        if sync_map is None or sync_map.is_identity:
            return float(source_ms)
        return sync_map.source_to_content_ms(float(source_ms))

    def set_external_clock_enabled(self, enabled: bool) -> None:
        page=self._studio_page()
        if getattr(page,'video',None) is self and getattr(page,'_silent_preview_selected',False):
            enabled=False
        enabled = bool(enabled and self._external_clock_provider)
        if enabled == self._external_clock_enabled:
            return
        self._external_clock_enabled = enabled
        self._external_clock_sequence = -1
        self._external_clock_source_generation = -1
        self._external_clock_owner = None

    def _external_clock_active(self) -> bool:
        provider = self._external_clock_provider
        if not self._external_clock_enabled:
            return False
        if provider is None:
            return False
        try:
            payload = provider()
        except Exception:
            return False
        if not isinstance(payload, Mapping):
            return False
        state = str(payload.get("state") or "").upper()
        return bool(payload.get("source_path")) and state not in {
            "IDLE", "SILENT", "SHUTDOWN_BEGIN", "SHUTDOWN",
        }

    def _observe_external_clock(self) -> bool:
        """Adopt the latest AudioEngine sample into the sole PlaybackClock."""
        page = self._studio_page()
        if getattr(page, '_audio_tail_waiting', lambda:False)():
            return False  # old paused telemetry cannot undo a new play intent
        provider = self._external_clock_provider
        if not self._external_clock_enabled:
            return False
        if provider is None:
            return False
        try:
            payload = provider()
        except Exception:
            return False
        if not isinstance(payload, Mapping) or not payload.get("source_path"):
            return False
        state = str(payload.get("state") or "").upper()
        if state in {"IDLE", "SILENT", "SHUTDOWN_BEGIN", "SHUTDOWN"}:
            return False
        # Decoder/ring generations are private to the audio process. The
        # shared clock must acknowledge the transport seek epoch, not compare
        # an unrelated decoder counter with the user's seek generation.
        transport = payload.get('transport_generation') or ()
        if not transport or int(transport[0]) != self._playback_clock.generation:
            return False
        value = payload.get("estimated_source_ms")
        if value is None:
            return False
        try:
            sequence = int(payload.get("clock_sequence") or 0)
            observed_ms = float(value)
        except (TypeError, ValueError):
            return False
        owner=(int(payload.get('session_generation') or 0),int(payload.get('endpoint_generation') or 0),
               int(payload.get('source_generation') or 0))
        previous_owner=getattr(self,'_external_clock_owner',None)
        if previous_owner is not None and owner<previous_owner:return False
        new_owner=owner!=previous_owner
        if new_owner:
            self._external_clock_sequence=-1
            self._external_clock_owner=owner
        if sequence <= self._external_clock_sequence:
            self._complete_external_clock_startup(payload)
            return False
        self._external_clock_sequence = sequence
        source_generation = int(payload.get("source_generation") or 0)
        # The two physical actors have independent sequence counters. Fence
        # audio telemetry above, then publish it in the shared clock's actor
        # sequence domain; a video EOF must not reject a lower audio counter.
        shared_sequence = max(sequence, self._playback_clock.snapshot().actor_sequence + 1)
        observed_at = float(payload.get("clock_monotonic_ts") or time.monotonic())
        paused = bool(payload.get("paused", self._paused))
        rate = float(payload.get("effective_rate") or self._playback_rate or 1.0)
        if self._clock_only and self._project_time_mapping_enabled:
            rate /= self._project_playback_rate
        discontinuity = (
            new_owner or source_generation != self._external_clock_source_generation
            or self._playback_clock.snapshot().source == "reset"
        )
        self._external_clock_source_generation = source_generation
        snapshot, accepted, _reason = self._playback_clock.observe(
            self._source_position_to_project_ms(observed_ms / 1000.0, content_domain=True),
            source_generation=int(transport[0]),
            actor_sequence=shared_sequence,
            observed_monotonic_ts=observed_at,
            playback_rate=rate,
            paused=paused,
            seeking=False,
            source="audio_engine_clock",
            discontinuity=discontinuity,
            presentation_media_ms=self.visual_position() * 1000.0,
        )
        if accepted:
            self._adopt_playback_snapshot(snapshot)
            self._complete_external_clock_startup(payload)
        return accepted

    def _complete_external_clock_startup(self, payload):
        if self._startup_state == 'READY' or self._playback_clock.exact_seek_pending:
            return
        page = self._studio_page()
        tail = getattr(page, '_owned_audio_tail', None)
        from ..playback.owned_audio_tail import held_video_frame_ready
        tail_frame_ready = held_video_frame_ready(tail,
            generation=self._playback_clock.generation, attached=self._media_attached,
            running=bool(self.controller is not None and self.controller.running),
            frame=getattr(self.controller, 'observed_position', lambda:{})(),
            properties=getattr(self.controller, 'observed_properties', lambda:{})())
        if (self._media_has_video and (not tail_frame_ready
                or not page._audio_tail_startup_caption_ready())):
            return
        if int(payload.get('decoded_bytes') or 0) <= 0:
            return
        play_requested = self._startup_play_requested
        self._set_startup_state('READY', media_clock_seconds=float(payload['estimated_source_ms'])/1000.)
        if play_requested:
            self._queue_requested_startup_play()

    def _emit_initial_video_size(self) -> None:
        """Push real video display size (dw/dh) to listeners as soon as it is known.
        Called shortly after load so the overlay can use actual letterboxed content rect
        instead of PlayRes before the first periodic reconcile tick.
        """
        if not self.controller or not self.controller.running:
            return
        if self._video_display_size != (0, 0):
            return
        try:
            observed = getattr(self.controller, "observed_property", None)
            params = observed("video-out-params", None) if callable(observed) else None
            if params is None and not callable(observed):
                params = self.controller.get_property("video-out-params", {})
            params = params or {}
            if isinstance(params, dict):
                w, h = self._source_display_size(params, observed("video-params", None) if callable(observed) else None)
                if w > 0 and h > 0:
                    self._video_display_size = (w, h)
                    self.video_display_size_changed.emit(w, h)
        except Exception:
            pass

    @staticmethod
    def _source_display_size(out_params: Mapping, source_params: object) -> tuple[int, int]:
        """Display size of the source picture once mpv outputs video.

        The output parameters signal that a frame is ready; the decoder's own
        size stays exact while a reduced preview shrinks (and rounds) output.
        """
        width = int(out_params.get("dw") or out_params.get("w") or 0)
        height = int(out_params.get("dh") or out_params.get("h") or 0)
        if width > 0 and height > 0 and isinstance(source_params, Mapping):
            source_width = int(source_params.get("dw") or source_params.get("w") or 0)
            source_height = int(source_params.get("dh") or source_params.get("h") or 0)
            if source_width > 0 and source_height > 0:
                return source_width, source_height
        return width, height

    def _load_subtitle_when_ready(self) -> None:
        if not self._ass_path or not Path(self._ass_path).is_file():
            return
        if not self.controller or not self.controller.running:
            return
        try:
            post = getattr(self.controller, "post_subtitle_file", None)
            if callable(post):
                # Rejected asynchronous work means the actor is closing/dead.
                # A synchronous retry here waits on that same unhealthy actor.
                post(self._ass_path)
            else:
                self.controller.set_subtitle_file(self._ass_path)
        except RuntimeError as exc:
            self.error.emit(str(exc))

    def _set_interpolation_base(
        self,
        seconds: float,
        *,
        paused: bool | None = None,
        rate: float | None = None,
        reason: str = "explicit_discontinuity",
    ) -> None:
        next_base = self._clamp_position(seconds)
        snapshot = self._playback_clock.force_position(
            next_base * 1000.0,
            paused=paused,
            playback_rate=rate,
            reason=reason,
        )
        self._adopt_playback_snapshot(snapshot)

    def _set_startup_state(self, state: str, **details: object) -> None:
        previous, self._startup_state = self._startup_state, str(state)
        if previous != self._startup_state:
            self._request_native_region_sync(recheck=True)
        page = self._studio_page()
        trace = getattr(page, "_studio_trace", None)
        if callable(trace) and previous != self._startup_state:
            trace("PLAYBACK_STARTUP_STATE", previous=previous, current=self._startup_state,
                  elapsed_ms=round((perf_counter() - self._startup_started_at) * 1000.0, 3),
                  **details)
        if (
            previous in {"MEDIA_OPENING", "CLOCK_SYNCING"}
            and self._startup_state == "READY"
            and getattr(page, "_deferred_source_rebind", False)
        ):
            # 加载完成：补一次被换绑风暴门延迟的源切换（见
            # _activate_multitrack_preview 的 VIDEO_REBIND_DEFERRED）。
            retry = getattr(page, "_retry_deferred_source_rebind", None)
            if callable(retry):
                self._defer_media_callback(0, retry, source="deferred_source_rebind")

    def startup_state_snapshot(self) -> dict[str, object]:
        return {"state": self._startup_state, "play_requested": self._startup_play_requested,
                "elapsed_ms": round((perf_counter() - self._startup_started_at) * 1000.0, 3)}

    def _adopt_playback_snapshot(
        self,
        snapshot: PlaybackPositionSnapshot,
        *,
        emit: bool = True,
    ) -> None:
        previous_ms = self._base_time * 1000.0
        next_base = self._clamp_position(snapshot.presentation_media_ms / 1000.0)
        position_changed = abs(next_base - self._base_time) >= 0.0005
        previous_paused = self._paused
        previous_rate = self._playback_rate
        self._base_time = next_base
        self._paused = bool(snapshot.paused)
        self._playback_rate = float(snapshot.playback_rate) / getattr(self, '_source_rate_multiplier', 1.0)
        self._clock.restart()
        self._trace_position_mutation(previous_ms, next_base * 1000.0, snapshot)
        page = self._studio_page()
        if page is not None:
            owner = ("AUDIO_WAIT" if getattr(page, '_audio_tail_waiting', lambda:False)()
                     else "AUDIO" if self._external_clock_active() else "MPV")
            # 2026-09-18 D2 心跳降采样：heartbeat 快照仅 1Hz 落盘；暂停/倍速/时钟
            # 属主/媒体源变化立即落盘。此前每 150ms 无条件两行长行——暂停态挂机
            # 数小时即数百 MB 日志，后台渲染线程持续磁盘写 + GIL 竞争。非心跳
            # 来源（seek/observe/mutation）保持全量，诊断语义不变。
            now_mono = time.monotonic()
            owner_changed = owner != getattr(self, "_media_clock_owner_logged", None)
            source_changed = str(self._media_path or "") != getattr(self, "_media_clock_source_logged", None)
            state_changed = (
                self._paused != previous_paused
                or self._playback_rate != previous_rate
                or owner_changed
                or source_changed
            )
            # The steady playback ticks (visual tick, cached frame, audio
            # clock) are a heartbeat too: ~70 two-line records a second grew
            # studio-open.log to over a gigabyte. Seeks keep full records.
            heartbeat_gated = (
                str(snapshot.source) in _STEADY_CLOCK_SOURCES
                and not getattr(snapshot, "seeking", False)
                and not state_changed
                and now_mono - getattr(self, "_media_clock_log_at", 0.0) < 1.0
            )
            if not heartbeat_gated:
                self._media_clock_log_at = now_mono
                self._media_clock_owner_logged = owner
                self._media_clock_source_logged = str(self._media_path or "")
                source_media_ms = self._last_mpv_time_pos_ms
                if source_media_ms is None:
                    source_media_ms = self._media_time_mapping.project_to_source_ms(
                        float(snapshot.presentation_media_ms),
                        timeline_in_ms=self._project_timeline_in_ms,
                        source_in_ms=self._project_source_in_ms,
                        playback_rate=self._project_playback_rate,
                    )
                media_fields = {
                    "project_time_ms": round(float(snapshot.presentation_media_ms), 3),
                    "source_media_time_ms": round(float(source_media_ms), 3),
                    "video_stream_pts_ms": round(
                        self._media_time_mapping.source_to_stream_pts_ms(source_media_ms, "video"), 3
                    ),
                    "audio_stream_pts_ms": round(
                        self._media_time_mapping.source_to_stream_pts_ms(source_media_ms, "audio"), 3
                    ),
                    "mpv_time_pos": round(float(source_media_ms) / 1000.0, 6),
                    "timeline_position_ms": round(float(snapshot.presentation_media_ms), 3),
                    "audio_clock_position_ms": (
                        round(float(source_media_ms), 3) if not self._media_has_video else None
                    ),
                    "video_frame_pts_ms": self._last_video_frame_pts_ms,
                    "audio_observed_pts_ms": self._last_audio_pts_ms,
                }
                page._studio_trace(
                    "MEDIA_CLOCK_POSITION",
                    owner=owner,
                    position_ms=round(float(snapshot.presentation_media_ms), 3),
                    **media_fields,
                    source=str(snapshot.source),
                )
                page._studio_trace(
                    "MEDIA_CLOCK_OWNER",
                    owner=owner,
                    has_video=bool(self._media_has_video),
                    source_path=str(self._media_path or ""),
                )
        if emit and (
            position_changed
            or self._paused != previous_paused
            or self._playback_rate != previous_rate
        ):
            self.position_changed.emit(self._base_time)
        if emit and self._paused != previous_paused:
            self.playback_state_changed.emit(self._paused)

    def _studio_page(self):
        """Find the owning SubtitleStudioPage through nested Qt containers."""
        owner_ref=getattr(self, '_studio_owner_ref', None)
        if owner_ref is not None:
            owner=owner_ref()
            return owner if owner is not None and isValid(owner) else None
        current = self.parentWidget()
        while current is not None:
            if callable(getattr(current, "_studio_trace", None)):
                return current
            current = current.parentWidget()
        return None

    def _trace_position_mutation(
        self,
        old_ms: float,
        new_ms: float,
        snapshot: PlaybackPositionSnapshot,
    ) -> None:
        delta = float(new_ms) - float(old_ms)
        if abs(delta) < 0.01:
            return
        raw_reason = str(getattr(snapshot, "source", "unknown") or "unknown")
        if (raw_reason in _STEADY_CLOCK_SOURCES and not snapshot.seeking
                and not snapshot.paused and 0.0 < delta < 500.0):
            # Ordinary forward playback steps: keep the loop detector's
            # samples, write one diagnostic record per second.
            now = time.monotonic()
            if now - self._position_mutation_logged_at < 1.0:
                self._position_trace_samples.append(float(new_ms))
                return
            self._position_mutation_logged_at = now
        page = self._studio_page()
        lowered = raw_reason.casefold()
        if "seek" in lowered:
            source = "USER_SEEK"
        elif "audio" in lowered:
            source = "AUDIO_ENGINE"
        elif "mpv" in lowered or "property" in lowered:
            source = "MPV_OBSERVE"
        elif "project" in lowered or "reset" in lowered:
            source = "PROJECT_OPEN"
        elif "waveform" in lowered:
            source = "WAVEFORM"
        else:
            source = "PLAYBACK_CLOCK"
        project_id = ""
        session_id = ""
        media_id = str(self._media_path or "")
        if page is not None:
            project_id = str(getattr(page, "project_path", "") or "")
            session_id = str(getattr(page, "_studio_session_id", "") or "")
        fields = {
            "wall_time": time.time(),
            "project_id": project_id,
            "studio_session_id": session_id,
            "media_id": media_id,
            "thread": threading.current_thread().name,
            "old_ms": round(float(old_ms), 3),
            "new_ms": round(float(new_ms), 3),
            "delta": round(delta, 3),
            "source": source,
            "reason": raw_reason,
        }
        if page is not None:
            page._studio_trace("POSITION_MUTATION", **fields)
        # Explicit backwards scrub is an intent, not a decoder replay loop.
        # Mixing generations made every wide scrub synchronously serialize
        # the entire trace ring (hundreds of ms per mouse event).
        if source in {"USER_SEEK", "PROJECT_OPEN"} or snapshot.seeking:
            self._position_trace_samples.clear()
            return
        self._position_trace_samples.append(float(new_ms))
        if delta < -100.0 and not snapshot.paused:
            stack = traceback.format_stack(limit=12)
            backward_fields = {**fields, "stack": stack}
            if page is not None:
                page._studio_trace("BACKWARD_POSITION_JUMP", **backward_fields)
            key = (round(float(old_ms) / 50.0), round(float(new_ms) / 50.0))
            now = time.monotonic()
            if (
                key != self._position_trace_last_loop_key
                or now - self._position_trace_last_loop_at > 2.0
            ):
                self._position_trace_last_loop_key = key
                self._position_trace_last_loop_at = now
                windows = backward_replay_windows(
                    list(self._position_trace_samples), tolerance_ms=100.0
                )
                if windows:
                    frozen = GLOBAL_STUDIO_TRACE.freeze_async("backward_position_loop")
                    if page is not None:
                        page._studio_trace(
                            "PLAYBACK_LOOP_DETECTED",
                            **fields,
                            windows=windows[-8:],
                            trace_frozen_path=frozen,
                        )

    def _clamp_position(self, seconds: float) -> float:
        value = max(0.0, float(seconds))
        return min(value, self._duration) if self._duration > 0.0 else value

    def visual_position(self) -> float:
        elapsed_ms = 0.0 if self._paused or self._eof_reached else self._clock.elapsed()
        seconds = self._playback_clock.presentation_position_ms(
            elapsed_ms=elapsed_ms,
        ) / 1000.0
        return self._clamp_position(seconds)

    def playback_position_snapshot(self) -> PlaybackPositionSnapshot:
        return self._playback_clock.snapshot()

    def playback_position_trace(self) -> list[dict[str, object]]:
        return self._playback_clock.trace()

    def project_clock_write_audit(self) -> list[dict[str, object]]:
        return self._playback_clock.write_audit()

    def set_project_time_mapping(
        self,
        *,
        enabled: bool,
        timeline_in_ms: int = 0,
        source_in_ms: int = 0,
        playback_rate: float = 1.0,
    ) -> None:
        self._project_time_mapping_enabled = bool(enabled)
        self._project_timeline_in_ms = int(timeline_in_ms)
        self._project_source_in_ms = int(source_in_ms)
        self._project_playback_rate = max(0.01, float(playback_rate or 1.0))

    def _decoder_speed(self, transport_rate):
        return max(0.1, min(8.0, float(transport_rate or 1.0) * getattr(self, '_source_rate_multiplier', 1.0)))

    def set_source_rate_multiplier(self, value):
        """Primary mapped clips: source clock advances at edit rate × UI rate.

        Keep UI/audio transport rate separate; AudioGraph already carries each
        clip's rate, so exposing decoder speed there would apply it twice.
        """
        value=max(.01,float(value or 1.0))
        if abs(value-getattr(self,'_source_rate_multiplier',1.0))<.0001:return
        rate=self._playback_rate
        position=self.visual_position()
        self._source_rate_multiplier=value
        if self.controller:
            speed=self._decoder_speed(rate)
            post=getattr(self.controller,'post_set_speed',None)
            if not callable(post) or not post(speed):self.controller.set_speed(speed)
            snapshot=self._playback_clock.set_local_state(position*1000,playback_rate=speed,reason='clip_rate_change')
            self._adopt_playback_snapshot(snapshot,emit=False)

    def _source_position_to_project_ms(
        self, source_seconds: float, *, content_domain: bool = False
    ) -> float:
        source_ms = max(0.0, float(source_seconds) * 1000.0)
        if not content_domain:
            # mpv reports file timestamps; the project clock runs in audio
            # content time whenever an AV sync map is active.
            source_ms = self._source_to_content_ms(source_ms)
        if not self._project_time_mapping_enabled:
            return source_ms
        return self._media_time_mapping.source_to_project_ms(
            source_ms,
            timeline_in_ms=self._project_timeline_in_ms,
            source_in_ms=self._project_source_in_ms,
            playback_rate=self._project_playback_rate,
        )

    def begin_seek_trace(self, target_seconds: float, *, source: str = "studio") -> int:
        # Reject already queued pre-seek rasters immediately. The retained
        # native image stays visible until the new decode epoch is ready.
        self._video_overlay_epoch += 1
        self._handle_overlay_epoch += 1
        now = perf_counter()
        target = self._clamp_position(target_seconds)
        baseline_frame = None
        if self.controller is not None:
            observed_property = getattr(self.controller, "observed_property", None)
            if callable(observed_property):
                baseline_frame = observed_property("video-frame-info", None)
        generation = self._playback_clock.generation + 1
        project_ms = target * 1000.0
        seek_mapping = self._media_time_mapping.describe_seek(
            project_ms,
            timeline_in_ms=self._project_timeline_in_ms,
            source_in_ms=self._project_source_in_ms,
            playback_rate=self._project_playback_rate,
        )
        self._active_seek_trace = {
            "generation": generation,
            "target_seconds": target,
            "source": str(source),
            "seek_was_paused": bool(self._paused),
            "baseline_frame": copy.deepcopy(baseline_frame),
            "markers": {"T0_user_input": now, "T1_handler_entered": now},
            "project_time_ms": seek_mapping["project_time_ms"],
            "source_media_time_ms": seek_mapping["source_media_time_ms"],
            "video_stream_pts_ms": seek_mapping["video_stream_pts_ms"],
            "audio_stream_pts_ms": seek_mapping["audio_stream_pts_ms"],
            "time_mapping": seek_mapping,
        }
        return generation

    def set_seek_visual_expectation(self, expectation: Mapping[str, object]) -> None:
        trace = self._active_seek_trace
        if trace is not None:
            trace["visual_expectation"] = dict(expectation)

    def _tag_seek_project_domain(self, project_ms, decoder_seconds):
        trace = self._active_seek_trace
        if trace is None:return
        mapping = self._media_time_mapping.describe_seek(int(project_ms),
            timeline_in_ms=self._project_timeline_in_ms, source_in_ms=self._project_source_in_ms,
            playback_rate=self._project_playback_rate)
        trace.update(project_time_ms=int(project_ms),source_media_time_ms=float(decoder_seconds)*1000,
            time_mapping=mapping,video_stream_pts_ms=mapping['video_stream_pts_ms'],
            audio_stream_pts_ms=mapping['audio_stream_pts_ms'])

    def mark_seek_stage(self, stage: str, **fields: object) -> None:
        trace = self._active_seek_trace
        if trace is None:
            return
        markers = trace.get("markers")
        if not isinstance(markers, dict) or stage in markers:
            return
        markers[str(stage)] = perf_counter()
        trace.update(fields)

    def _record_seek_trace(
        self,
        generation: int,
        *,
        settled: bool,
        failure: str = "",
    ) -> bool:
        trace = self._active_seek_trace
        if trace is None or int(trace.get("generation", -1)) != int(generation):
            return False
        markers = trace.get("markers")
        if not isinstance(markers, dict):
            return False
        if settled:
            self.mark_seek_stage("T9_event_loop_settled")
        t0 = float(markers.get("T0_user_input", perf_counter()))
        result = {
            key: value
            for key, value in trace.items()
            if key != "baseline_frame" and not str(key).startswith("_")
        }
        result["settled"] = bool(settled)
        if failure:
            result["failure"] = str(failure)
        result["elapsed_ms"] = {
            name: round((float(stamp) - t0) * 1000.0, 3)
            for name, stamp in markers.items()
        }
        self._seek_trace_history.append(result)
        self._active_seek_trace = None
        return True

    def _finish_seek_trace(self, generation: int) -> bool:
        trace = self._active_seek_trace
        if trace is None or int(trace.get("generation", -1)) != int(generation):
            return False
        markers = trace.get("markers")
        if not isinstance(markers, dict):
            return False
        required = {
            "T5_first_target_frame",
            "T6_seeking_false",
            "T8_active_cue_visual_owner_correct",
        }
        if not bool(trace.get("seek_was_paused", True)):
            required.add("T7_sustained_progression")
        if not required.issubset(markers) or trace.get("T8_passed") is not True:
            return False
        return self._record_seek_trace(generation, settled=True)

    def _expire_seek_trace(self, generation: int, *, reason: str) -> bool:
        return self._record_seek_trace(
            generation,
            settled=False,
            failure=str(reason),
        )

    def seek_latency_traces(self) -> list[dict[str, object]]:
        result = [copy.deepcopy(item) for item in self._seek_trace_history]
        if self._active_seek_trace is not None:
            result.append(copy.deepcopy(self._active_seek_trace))
        return result

    @property
    def at_eof(self) -> bool:
        return self._eof_reached

    def _set_eof(self, reached: bool) -> None:
        reached = bool(reached)
        self._eof_reached = reached
        if reached:
            self._set_interpolation_base(
                self._duration or self._base_time,
                paused=True,
                reason="eof_transition",
            )

    def _offer_project_eof(self):
        page = self._studio_page()
        callback = getattr(page, '_handle_source_eof', None)
        return bool(callback()) if callable(callback) else False

    def _visual_tick(self) -> None:
        if not self._navigation_visible:
            self._timer.stop()
            return
        page = self._studio_page()
        refresh = getattr(page, '_refresh_audio_tail_clock', None)
        if callable(refresh):
            refresh()
        now_ns = self._tick_clock.nsecsElapsed()
        if self._last_visual_tick_ns:
            interval = (now_ns - self._last_visual_tick_ns) / 1_000_000
            self._update_intervals_ms.append(interval)
            if len(self._update_intervals_ms) > 1200:
                del self._update_intervals_ms[:200]
            self._dropped_visual_frames += max(0, round(interval / 16.667) - 1)
        self._last_visual_tick_ns = now_ns
        self._observe_external_clock()
        self._observe_cached_video_clock()
        if self._paused:
            return
        snapshot = self._playback_clock.sample_presentation(
            elapsed_ms=self._clock.elapsed(),
            source="visual_tick",
        )
        seconds = self._clamp_position(snapshot.presentation_media_ms / 1000.0)
        if self._duration > 0.0 and seconds >= self._duration:
            if not self._offer_project_eof():
                self._set_eof(True)
            return
        self.position_changed.emit(seconds)

    def _observe_cached_video_clock(self) -> None:
        """Consume the actor's immutable sample, without IPC or a second clock.

        Waiting for the 150 ms lifecycle reconcile left the interpolation
        behind media frames even after their observations were in memory.
        """
        page = self._studio_page()
        waiting_tail = getattr(page, '_audio_tail_waiting', lambda:False)()
        if waiting_tail or self._clock_only or self._paused or self._external_clock_active() or not self.controller:return
        get_observation=getattr(self.controller,'observed_position',None)
        if not callable(get_observation):return
        observation=get_observation()
        if observation.get('position') is None:return
        properties = getattr(self.controller, 'observed_properties', lambda: {})()
        if properties.get('eof-reached') and self._offer_project_eof():
            return
        previous=self._playback_clock.snapshot()
        sequence=int(observation.get('actor_sequence',0))
        generation=int(observation.get('source_generation',0))
        if generation==previous.source_generation and sequence<=previous.actor_sequence:return
        snapshot,accepted,_=self._playback_clock.observe(
            self._source_position_to_project_ms(float(observation['position'])),
            source_generation=generation,actor_sequence=sequence,
            observed_monotonic_ts=float(observation['observed_monotonic_ts']),
            playback_rate=float(observation.get('playback_rate',self._playback_rate)),
            paused=bool(observation.get('paused',self._paused)),seeking=bool(observation.get('seeking',False)),
            seek_completed=bool(observation.get('seek_completed',False)),
            source='cached_video_frame',presentation_media_ms=self.visual_position()*1000.,align_forward=True,
            observed_perf_counter_ts=observation.get('observed_perf_counter_ts'))
        if accepted:
            self._last_mpv_time_pos_ms=float(observation['position'])*1000.
            self._adopt_playback_snapshot(snapshot,emit=False)

    def frame_step(self, backwards=False, *, repeat=False):
        """Request one real decoded frame; wait for its position, never add ms."""
        if (not self.controller or not self.controller.running
                or getattr(self, '_frame_step_pending', None) is not None):
            return False
        # Re-pausing an already paused canvas would enqueue an exact seek to
        # the old clock position and undo the frame command that follows it.
        if not self._paused:
            self.set_paused(True, align_position=False)
        if self._playback_clock.exact_seek_pending:
            return False  # Pause still wins over an in-flight seek/play intent.
        observation = self.controller.observed_position()
        if (backwards and float(observation.get('position') or 0)<=0
                or not backwards and getattr(self.controller,'observed_property',lambda *a:False)('eof-reached',False)):
            return False
        intent = dict(controller=self.controller, clock_generation=self._playback_clock.generation,
            source_epoch=self.controller.source_epoch, backwards=bool(backwards), repeat=bool(repeat), started=False, cancelled=False,
            baseline_sequence=int(observation.get('actor_sequence', 0)),
            source_generation=int(observation.get('source_generation', 0)),
            baseline_position=observation.get('position'), deadline=perf_counter()+1.0)
        self._frame_step_pending = intent
        self._eof_reached = False
        post = getattr(self.controller, 'post_frame_step', None)
        if callable(post):
            if not post(backwards, intent=intent):
                self._frame_step_pending = None
                return False
        else:
            # Other platform controllers keep their existing step operation;
            # only their subsequently observed position may advance the clock.
            intent['started'] = True
            self.controller.frame_step(backwards)
        timer = getattr(self, '_frame_step_timer', None)
        if timer is None:
            timer = self._frame_step_timer = QTimer(self)
            timer.setInterval(10)
            timer.setTimerType(Qt.TimerType.PreciseTimer)
            timer.timeout.connect(self._consume_frame_step)
        timer.start()
        return True

    def cancel_frame_step(self, *, cancel_initial=False):
        intent = getattr(self, '_frame_step_pending', None)
        if (intent is not None and not intent.get('started')
                and (intent.get('repeat') or cancel_initial)):
            intent['cancelled'] = True
            self._finish_frame_step()
        # An already executed step still needs its real frame acknowledgement.
        # There is no synthetic repeat timer or pending list to drain.

    def _finish_frame_step(self):
        intent = getattr(self, '_frame_step_pending', None)
        if intent is not None:
            intent['cancelled'] = True
        self._frame_step_pending = None
        timer = getattr(self, '_frame_step_timer', None)
        if timer is not None:
            timer.stop()

    def _consume_frame_step(self):
        intent = getattr(self, '_frame_step_pending', None)
        if intent is None:
            return
        controller = self.controller
        if (controller is not intent['controller'] or not controller.running
                or controller.source_epoch != intent['source_epoch']
                or self._playback_clock.generation != intent['clock_generation']
                or intent.get('error') or perf_counter() >= intent['deadline']):
            self._finish_frame_step()
            return
        if not intent.get('started'):
            return
        if not intent['backwards'] and getattr(controller,'observed_property',lambda *a:False)('eof-reached',False):
            self._finish_frame_step()
            return
        observation = controller.observed_position()
        position = observation.get('position')
        baseline = intent.get('baseline_position')
        if (position is None or baseline is None or not observation.get('paused', True)
                or int(observation.get('actor_sequence', 0)) <= intent['baseline_sequence']
                or int(observation.get('source_generation', 0)) != intent['source_generation']):
            return
        delta = float(position)-float(baseline)
        if (delta >= -1e-9 if intent['backwards'] else delta <= 1e-9):
            return
        snapshot, accepted, _ = self._playback_clock.observe(
            self._source_position_to_project_ms(float(position)),
            source_generation=int(observation['source_generation']), actor_sequence=int(observation['actor_sequence']),
            observed_monotonic_ts=float(observation['observed_monotonic_ts']),
            playback_rate=float(observation.get('playback_rate', self._playback_rate)),
            paused=True, seeking=False, source='frame_step', discontinuity=True,
            presentation_media_ms=self.visual_position()*1000,
            observed_perf_counter_ts=observation.get('observed_perf_counter_ts'))
        if accepted:
            self._last_mpv_time_pos_ms = float(position)*1000
            self._finish_frame_step()
            self._adopt_playback_snapshot(snapshot)

    def prepare_loading_frame(self) -> bool:
        """Consume current cached observations for the owned hidden loading gate."""
        from .studio_readiness import owns_hidden_preparation
        if self._navigation_visible or not owns_hidden_preparation(self._studio_page()):
            return False
        # load() requests both ordinary timers, but their hidden-page guards
        # stop them. Remember that request for the real showEvent; do not run
        # a visual playback clock or pretend this page is visible now.
        if self._media_attached or self._clock_only:
            timers = list(getattr(self, '_navigation_timers', None) or ())
            for timer in (self._timer, self._sync_timer):
                if not any(timer is previous for previous in timers):
                    timers.append(timer)
            self._navigation_timers = timers
        self._reconcile_position(preparing=True)
        return True

    def _reconcile_position(self, *, preparing=False) -> None:
        if getattr(self, '_frame_step_pending', None) is not None:
            self._consume_frame_step()
            return
        if not self._navigation_visible:
            from .studio_readiness import owns_hidden_preparation
            if not preparing or not owns_hidden_preparation(self._studio_page()):
                self._sync_timer.stop()
                return
        page = self._studio_page()
        refresh = getattr(page, '_refresh_audio_tail_clock', None)
        if callable(refresh):
            refresh()
        if getattr(page, '_audio_tail_waiting', lambda:False)():
            return
        if self._eof_reached and self._paused:
            # Keep the terminal project anchor until an explicit seek/play.
            # A delayed decoder pause sample may still point at its last
            # frame (e.g. 24.967s) and must not clear the 25.000s project EOF.
            return
        if self._clock_only:
            if self._external_clock_enabled:
                self._observe_external_clock()
            return
        # Audio-only projects have no meaningful mpv frame clock. Keep mpv's
        # idle/eof observations from stopping the ProjectClock; AudioEngine is
        # the physical source clock and is sampled above.
        if self._external_clock_active():
            self._observe_external_clock()
            return
        if self._recovery_request is not None:
            if time.monotonic() >= self._recovery_deadline:
                token, self._recovery_request = self._recovery_request, None
                token['cancel'].set()
                self._fail_player_recovery('播放器重新初始化超时。请重试或返回工程库。')
            return
        if not self.controller or not self.controller.running:
            if self._media_path and isinstance(self.controller, MpvController):
                self._request_player_recovery('mpv_process_exited')
                return
            self._enter_playback_source_dead("mpv_process_exited")
            return
        if isinstance(self.controller, MpvController):
            status = self.controller.actor_status()
            if (status.get('recovery_exhausted') or not status.get('thread_alive')
                    or getattr(self.controller, '_needs_media_reload', False)):
                self._request_player_recovery('mpv_transport_stalled')
                return
            if status.get('degraded'):
                if self._startup_state == 'READY':
                    self._startup_play_requested = self.playback_intended
                    self._set_startup_state('RECOVERING')
                    self._set_interpolation_base(self._base_time, paused=True, reason='transport_hold')
                return
            failure = getattr(self.controller, '_last_media_failure', None)
            if failure and failure['media_epoch'] == self.controller._subtitle_binding_epoch:
                self._fail_player_recovery('媒体读取失败，播放器无法解码当前素材。请重新定位或检查素材文件。')
                return
            failure = getattr(self.controller, '_last_async_failure', None)
            if (failure and failure['media_epoch'] == self.controller._subtitle_binding_epoch
                    and failure['command_id'] == 'loadfile' and failure['category'] == 'command_rejected'):
                self._fail_player_recovery('媒体加载命令失败。请检查素材是否存在并可读取。')
                return
        if (
            self._media_attached
            and self._startup_state == "READY"
            and callable(getattr(self.controller, "source_alive", None))
            and not self.controller.source_alive()
        ):
            # The child still exists but its IPC has been silent past the
            # heartbeat budget: a wedged core is as dead as an exited one.
            self._enter_playback_source_dead("mpv_transport_stalled")
            return
        try:
            observed = getattr(self.controller, "observed_properties", None)
            snapshot = observed() if callable(observed) else {}
            if callable(observed) and not snapshot:
                # The actor will publish initial observations asynchronously.
                # A GUI heartbeat must never wait for synchronous IPC during
                # startup or immediately after a source change.
                return
            if self._video_display_size == (0, 0):
                video_params = snapshot.get("video-out-params")
                if video_params is None and not callable(observed):
                    video_params = self.controller.get_property("video-out-params", {})
                if isinstance(video_params, dict):
                    display_width, display_height = self._source_display_size(video_params, snapshot.get("video-params"))
                    if display_width > 0 and display_height > 0:
                        self._video_display_size = (display_width, display_height)
                        self.video_display_size_changed.emit(display_width, display_height)
            if snapshot:
                duration = snapshot.get("duration", self._duration)
                paused = bool(snapshot.get("pause", self._paused))
                speed = float(snapshot.get("speed", self._playback_rate) or self._playback_rate)
                eof_reached = bool(snapshot.get("eof-reached", False))
                idle_active = bool(snapshot.get("idle-active", False))
                seeking = bool(snapshot.get("seeking", False))
                value = snapshot.get("time-pos")
                if value is None:
                    value = snapshot.get("playback-time")
                page = self._studio_page()
                frame_info = snapshot.get("video-frame-info")
                self._last_mpv_time_pos_ms = (
                    max(0.0, float(value) * 1000.0) if value is not None else None
                )
                try:
                    self._last_video_frame_pts_ms = (
                        float(frame_info.get("pts")) * 1000.0
                        if isinstance(frame_info, Mapping) and frame_info.get("pts") is not None
                        else None
                    )
                except (TypeError, ValueError):
                    self._last_video_frame_pts_ms = None
                audio_pts = snapshot.get("audio-pts")
                self._last_audio_pts_ms = (
                    float(audio_pts) * 1000.0 if audio_pts is not None else None
                )
                from ..playback.frame_readiness import video_frame_witness, frame_in_clip
                current_frame = (video_frame_witness(self) if isinstance(self.controller, MpvController)
                                 else {'ready': bool(frame_info)})
                open_tail = getattr(page, '_opening_preview_tail', None)
                authorized_picture = not open_tail or open_tail['project'] is not page.project or (
                    getattr(page, '_active_video_preview_clip_id', None) == open_tail['clip_id']
                    and frame_in_clip(current_frame, open_tail['source_range']))
                if page is not None and current_frame['ready'] and authorized_picture:
                    page._studio_mark_startup_milestone('MPV_FILE_LOADED',
                        media_path=self._media_path, instance_id=getattr(self.controller, 'instance_id', None))
                    page._studio_mark_startup_milestone(
                        "FIRST_FRAME_READY",
                        frame_info={
                            "pts": frame_info.get("pts"),
                            "estimated_frame_number": frame_info.get("estimated-frame-number"),
                            "picture_type": frame_info.get("picture-type"),
                        },
                    )
                if page is not None and snapshot.get("audio-pts") is not None:
                    page._studio_mark_startup_milestone(
                        "FIRST_AUDIO_READY",
                        audio_pts=snapshot.get("audio-pts"),
                    )
                    page._studio_mark_startup_milestone("MEDIA_CLOCK_READY", clock_owner="mpv", audio_pts=snapshot.get("audio-pts"))
                if page is not None and not self._media_has_video and value is not None:
                    page._studio_mark_startup_milestone(
                        "FIRST_AUDIO_READY",
                        audio_clock_position_ms=round(float(value) * 1000.0, 3),
                    )
                    page._studio_mark_startup_milestone("MEDIA_CLOCK_READY", clock_owner="mpv", audio_clock_position_ms=round(float(value) * 1000.0, 3))
                codec = str(snapshot.get("video-codec") or "")
                hwdec = str(snapshot.get("hwdec-current") or "")
                hwdec_snapshot = {"codec": codec, "requested": "auto-safe", "selected": hwdec,
                                   "interop": str(snapshot.get("hwdec-interop") or ""),
                                   "software_fallback": bool(codec and not hwdec)}
                if codec and hwdec_snapshot != self._last_hwdec_snapshot:
                    self._last_hwdec_snapshot = hwdec_snapshot
                    if page is not None:
                        page._studio_trace("MPV_HWDEC_SELECTION", **hwdec_snapshot)
                    if self._preview_scale < 1.0:
                        # GPU or CPU scaling depends on the decoder just chosen.
                        self._apply_preview_scale()
            else:
                duration = self.controller.get_property("duration")
                paused = bool(self.controller.get_property("pause", self._paused))
                speed = float(self.controller.get_property("speed", self._playback_rate) or self._playback_rate)
                eof_reached = bool(self.controller.get_property("eof-reached", False))
                idle_active = bool(self.controller.get_property("idle-active", False))
                seeking = bool(self.controller.get_property("seeking", False))
                # Read the clock last. At 8x, anchoring to a timestamp fetched
                # before the other IPC properties can itself introduce visible drift.
                value = self.controller.get_property("time-pos")
                if value is None:
                    value = self.controller.get_property("playback-time")
                frame_info = self.controller.get_property("video-frame-info", {})
                self._last_mpv_time_pos_ms = (
                    max(0.0, float(value) * 1000.0) if value is not None else None
                )
                try:
                    self._last_video_frame_pts_ms = (
                        float(frame_info.get("pts")) * 1000.0
                        if isinstance(frame_info, Mapping) and frame_info.get("pts") is not None
                        else None
                    )
                except (TypeError, ValueError):
                    self._last_video_frame_pts_ms = None
                audio_pts = self.controller.get_property("audio-pts")
                self._last_audio_pts_ms = (
                    float(audio_pts) * 1000.0 if audio_pts is not None else None
                )
            frame_ready = bool(isinstance(frame_info, Mapping) and any(
                frame_info.get(key) is not None
                for key in ("pts", "estimated-frame-number", "picture-type")))
            if isinstance(self.controller, MpvController):
                from ..playback.frame_readiness import video_frame_witness
                frame_ready = video_frame_witness(self)['ready']
            audio_ready = bool(
                not self._media_has_video
                and value is not None
                and not idle_active
                and not eof_reached
            )
            startup_ready = audio_ready or frame_ready
            if self._startup_state != "READY" and value is not None and not idle_active:
                if self._startup_state == "MEDIA_OPENING":
                    self._set_startup_state("CLOCK_SYNCING")
                if startup_ready:
                    play_requested = self._startup_play_requested
                    paused = True
                    self._set_startup_state("READY", media_clock_seconds=float(value))
                    if self._recovery_attempts and page is not None and hasattr(page, 'save_state'):
                        page.save_state.setText('播放器已恢复')
                        self.setToolTip('')
                    # A newly proven usable media ends this outage. A later,
                    # independent fault gets its own budget; a replacement
                    # that never produces a current frame cannot reset it.
                    self._recovery_attempts = 0
                    self._recovery_deadline = 0.0
                    self.set_presentation_blocked('player-recovery', False)
                    if play_requested:
                        # Cold-open Play goes through the same PCM/frame gate
                        # as a normal pause→play transition.
                        self._queue_requested_startup_play()
            if self._duration_override > 0:
                self._duration = self._duration_override
            elif duration is not None:
                self._duration = max(0.0, float(duration))
            # Decoder timestamps belong to the current source, whose in-point
            # can be beyond the entire project's duration. Clamp only after
            # mapping to the project clock; otherwise B@102s in a 15s edit is
            # mistaken for EOF and a paused seek can never settle.
            actual = max(0.0, float(value or 0.0))
            project_seconds = self._source_position_to_project_ms(actual) / 1000.0
            at_end = self._duration > 0.0 and project_seconds >= self._duration - 0.001
            if eof_reached or (at_end and (paused or idle_active)):
                if not self._offer_project_eof():
                    self._set_eof(True)
                return
            self._eof_reached = False
            position_metadata = getattr(self.controller, "observed_position", None)
            observation = position_metadata() if callable(position_metadata) else {}
            observed_value = observation.get("position")
            if observed_value is not None:
                actual = max(0.0, float(observed_value))
            if observation:
                source_generation = int(
                    observation.get("source_generation", self._playback_clock.generation)
                )
                actor_sequence = int(observation.get("actor_sequence", 0))
                observed_at = float(observation.get("observed_monotonic_ts", time.monotonic()))
                source = str(observation.get("source", "mpv_property_change"))
            else:
                self._fallback_observation_sequence += 1
                source_generation = self._playback_clock.generation
                actor_sequence = self._fallback_observation_sequence
                observed_at = time.monotonic()
                source = "legacy_property_poll"
            project_actual_ms = self._source_position_to_project_ms(actual)
            frame_boundary = getattr(page, '_frame_step_boundary_target', None) is not None
            clock_snapshot, accepted, _reason = self._playback_clock.observe(
                project_actual_ms,
                source_generation=source_generation,
                actor_sequence=actor_sequence,
                observed_monotonic_ts=observed_at,
                playback_rate=speed,
                paused=paused,
                seeking=seeking,
                seek_completed=bool(observation.get('seek_completed',False)),
                source=source,
                discontinuity=frame_boundary,
                presentation_media_ms=self.visual_position() * 1000.0,
                observed_perf_counter_ts=observation.get('observed_perf_counter_ts'),
            )
            if accepted:
                self._adopt_playback_snapshot(clock_snapshot)
            if (frame_boundary and frame_ready and not seeking and not self._playback_clock.exact_seek_pending
                    and source_generation == self._playback_clock.generation
                    and abs(self.visual_position()*1000-project_actual_ms)>.001):
                # A rounded pause/seek target can overwrite an already seen
                # fractional frame. Its current, epoch-bound decoded PTS is
                # still authoritative even without a new property sequence.
                actual_frame=self._playback_clock.force_position(project_actual_ms,paused=True,
                    reason='frame_step_boundary_frame')
                self._adopt_playback_snapshot(actual_frame)
            trace = self._active_seek_trace
            if trace is not None:
                generation = int(trace.get("generation", -1))
                applied = getattr(self.controller, "applied_seek_state", lambda: {})()
                if int(applied.get("generation", -2)) == generation:
                    markers = trace.get("markers")
                    if isinstance(markers, dict) and "T4_mpv_seek_accepted" not in markers:
                        markers["T4_mpv_seek_accepted"] = float(
                            applied.get("perf_counter", perf_counter())
                        )
                frame_info = snapshot.get("video-frame-info")
                if isinstance(frame_info, Mapping):
                    try:
                        pts = float(frame_info.get("pts"))
                    except (TypeError, ValueError):
                        pts = -1.0
                    target_seconds = float(
                        trace.get("decoder_target_seconds", trace.get("target_seconds", 0.0))
                    )
                    frame_matches_target = (
                        abs(pts - target_seconds) <= 0.35
                        if pts >= 0.0
                        else abs(actual - target_seconds) <= 0.35
                    )
                    if frame_info != trace.get("baseline_frame") and frame_matches_target:
                        self.mark_seek_stage(
                            "T5_first_target_frame",
                            frame_signal=(
                                "video-frame-info/pts"
                                if pts >= 0.0
                                else "video-frame-info+observed-time-pos"
                            ),
                            frame_pts=pts if pts >= 0.0 else None,
                            frame_timecode=str(frame_info.get("estimated-smpte-timecode") or ""),
                        )
                markers = trace.get("markers")
                if isinstance(markers, dict) and not seeking and "T4_mpv_seek_accepted" in markers:
                    self.mark_seek_stage("T6_seeking_false")
                    if (
                        not paused
                        and "T5_first_target_frame" in markers
                        and "T7_sustained_progression" not in markers
                    ):
                        progress_now = perf_counter()
                        anchor = trace.get("_progression_anchor")
                        if not isinstance(anchor, Mapping):
                            trace["_progression_anchor"] = {
                                "position": actual,
                                "perf_counter": progress_now,
                            }
                        else:
                            anchor_position = float(anchor.get("position", actual))
                            anchor_counter = float(anchor.get("perf_counter", progress_now))
                            min_progress = max(0.03, abs(speed) * 0.025)
                            if (
                                progress_now - anchor_counter >= 0.025
                                and actual - anchor_position >= min_progress
                            ):
                                self.mark_seek_stage(
                                    "T7_sustained_progression",
                                    progression_start_seconds=anchor_position,
                                    progression_observed_seconds=actual,
                                    progression_delta_seconds=round(
                                        actual - anchor_position, 6,
                                    ),
                                )
            active_trace = self._active_seek_trace
            needs_progress_probe = bool(
                isinstance(active_trace, dict)
                and not bool(active_trace.get("seek_was_paused", True))
                and "T7_sustained_progression"
                not in active_trace.get("markers", {})
            )
            # mpv can clear seeking before video-frame-info publishes the new
            # frame. Keep observing both events; returning to 150ms after T6
            # alone adds an avoidable full idle interval to a paused seek.
            needs_target_probe = bool(
                active_trace is not None
                and not {"T5_first_target_frame", "T6_seeking_false"}.issubset(
                    active_trace.get("markers", {})
                )
            )
            self._sync_timer.setInterval(
                16 if self._playback_clock.exact_seek_pending or needs_target_probe
                else 40 if needs_progress_probe else 50 if speed >= 4.0 else 75 if speed >= 2.0 else 150
            )
        except (RuntimeError, TypeError, ValueError):
            pass

    def _trace_seek(
        self,
        reason: str,
        *,
        project_target_s: float,
        mapped_media_target_s: float,
        clamped: bool = False,
        blocked: str = "",
    ) -> None:
        """[SeekTrace]：每次程序 seek 的目标/映射/钳制可追溯（§11）。"""
        page = self._studio_page()
        if page is None:
            return
        sync_map = getattr(self, "_av_sync_map", None)
        page._studio_trace(
            "SeekTrace",
            reason=str(reason),
            project_target=round(float(project_target_s), 3),
            mapped_media_target=round(float(mapped_media_target_s), 3),
            source=str(getattr(self, "_media_path", "") or "")[-80:],
            time_domain=getattr(self, "_playback_time_domain", "source"),
            map_active=bool(sync_map is not None and not sync_map.is_identity),
            map_gaps=len(sync_map.gaps) if sync_map is not None else 0,
            duration=round(float(getattr(self, "_duration", 0.0) or 0.0), 3),
            clamped=bool(clamped),
            blocked=str(blocked),
        )

    def _set_playback_time_domain(self, domain: str) -> None:
        """§6/§7：媒体时间域显式属性化，seek/观测是否过 AVSyncMap 由它决定。"""
        normalized = domain if domain in {"source", "content"} else "source"
        if normalized == getattr(self, "_playback_time_domain", ""):
            return
        self._playback_time_domain = normalized
        page = self._studio_page()
        if page is not None:
            page._studio_trace("PlaybackTimeDomain", domain=normalized)

    def _track_playback_perf(self, *, paused: bool | None = None) -> None:
        """[PlaybackPerf]: bounded-window seek counters + mpv drop statistics.

        Continuous playback must never need per-tick seeks to stay in sync;
        a normal 10 s window showing dozens of seek_requests is a bug signal.
        """
        counters = getattr(self, "_perf_counters", None)
        if counters is None:
            counters = self._perf_counters = {
                "seek_requests": [],
                "window_started": time.monotonic(),
                "playing": False,
            }
            timer = QTimer(self)
            timer.setInterval(10_000)
            timer.timeout.connect(self._emit_playback_perf)
            self._perf_timer = timer
        if paused is not None:
            counters["playing"] = not bool(paused)
            if counters["playing"] and not self._perf_timer.isActive():
                self._perf_timer.start()
            elif paused and self._perf_timer.isActive():
                self._perf_timer.start()  # keep sampling briefly while paused too

    # mpv 累计丢帧计数 → 窗口增量字段。属性名以捆绑 mpv v0.41 实测为准，
    # 读取失败/该上下文不可用时记 "N/A"，绝不默认填 0。
    _MPV_PERF_COUNTER_PROPERTIES = (
        ("decoder-frame-drop-count", "decoder_dropped"),
        ("frame-drop-count", "vo_dropped"),
        ("vo-delayed-frame-count", "vo_delayed"),
        ("mistimed-frame-count", "mistimed"),
    )

    def _emit_playback_perf(self) -> None:
        counters = getattr(self, "_perf_counters", None)
        if counters is None:
            return
        now = time.monotonic()
        window = max(0.001, now - counters["window_started"])
        seeks = [t for t in counters["seek_requests"] if now - t <= window]
        counters["seek_requests"] = []
        counters["window_started"] = now
        controller = self.controller
        observed = getattr(controller, "observed_property", None)
        stats: dict[str, object] = {}
        last = counters.setdefault("last_cumulative", {})
        for name, key in self._MPV_PERF_COUNTER_PROPERTIES:
            value = None
            if callable(observed):
                try:
                    value = observed(name, None)
                except Exception:
                    value = None
            if not isinstance(value, (int, float)):
                stats[key] = "N/A"
                last.pop(key, None)
                continue
            previous = last.get(key)
            # 换源/重载后 mpv 累计计数归零：当前值小于上窗值即按重置重算增量。
            delta = value if (previous is None or value < previous) else value - previous
            last[key] = value
            stats[key] = int(delta)
        vf_fps = None
        if callable(observed):
            try:
                vf_fps = observed("estimated-vf-fps", None)
            except Exception:
                vf_fps = None
        page = self._studio_page()
        if page is not None:
            page._studio_trace(
                "PlaybackPerf",
                seek_requests_10s=len(seeks),
                playing=bool(counters.get("playing")),
                window_s=round(window, 1),
                decoder_dropped_10s=stats.get("decoder_dropped"),
                vo_dropped_10s=stats.get("vo_dropped"),
                vo_delayed_10s=stats.get("vo_delayed"),
                mistimed_10s=stats.get("mistimed"),
                estimated_vf_fps=(
                    round(float(vf_fps), 2) if isinstance(vf_fps, (int, float)) else "N/A"
                ),
            )
            # [PlaybackClockDebug]（§2）：UI/传输速率 vs mpv 实际 speed 失配
            # 立即点名——"UI 1x 画面 8x"回归的第一现场。
            ui_speed = self._decoder_speed(self._playback_rate)
            mpv_speed = None
            if callable(observed):
                try:
                    mpv_speed = observed("speed", None)
                except Exception:
                    mpv_speed = None
            try:
                mpv_speed_value = float(mpv_speed) if mpv_speed is not None else None
            except (TypeError, ValueError):
                mpv_speed_value = None
            if mpv_speed_value is not None and abs(mpv_speed_value - ui_speed) > 0.06:
                sync_map = getattr(self, "_av_sync_map", None)
                page._studio_trace(
                    "PlaybackClockDebug",
                    ui_speed=ui_speed,
                    mpv_speed=mpv_speed_value,
                    source=str(getattr(self, "_media_path", "") or "")[-80:],
                    time_domain=getattr(self, "_playback_time_domain", "source"),
                    map_active=bool(sync_map is not None and not sync_map.is_identity),
                )
        if not counters.get("playing"):
            self._perf_timer.stop()

    def seek(
        self,
        seconds: float,
        *,
        accurate: bool = True,
        project_ms: int | None = None,
    ) -> None:
        """Seek; while playing, hold the picture until the new audio is ready.

        The audio engine restarts its decoder at the new position. On an
        unindexed FLV that takes 0.3–1.5 s before the first PCM, while mpv
        resumed at once: audio then trailed the picture by the whole startup
        time (3.6 s of media at 4x) until the next pause or rate change. The
        hold reuses the buffered-play gate that already protects play start
        and rate changes, so both clocks resume from the same anchor.
        """
        if getattr(self,'_closing',False):return
        self._submitted_load_position = None
        hold = self._should_hold_for_seek()
        if hold:
            self._seek_hold_token += 1
            self._seek_hold_active = True
            self._seek_hold_started = time.monotonic()
            self._trace_playback_gate("SEEK_HOLD_BEGIN", target_s=round(float(seconds), 3))
            self._seek_hold_entering = True
            try:
                self.set_paused(True)
            finally:
                self._seek_hold_entering = False
        self._seek_now(seconds, accurate=accurate, project_ms=project_ms)
        if hold and self._seek_hold_active:
            token = self._seek_hold_token
            # The page moves its playhead and sends the new audio request
            # right after this call; resume (through the gate) after that.
            QTimer.singleShot(0, lambda: self._resume_after_seek_hold(token))

    def begin_caption_seek_hold(self):
        """Preserve play intent while the old complete frame is captured."""
        if not self.playback_intended or self._seek_hold_active:return
        self._seek_hold_token+=1;self._seek_hold_active=True
        self._seek_hold_started=time.monotonic();self._seek_hold_entering=True
        try:self.set_paused(True)
        finally:self._seek_hold_entering=False

    def _playback_gate_detail(self) -> dict:
        page = self._studio_page()
        engine = getattr(page, "audio_engine", None)
        request = dict(getattr(engine, "_last_payload", {}) or {})
        state = dict(getattr(engine, "_telemetry", {}) or {})
        return {"audio_ready": bool(engine.ready_for_playback()) if engine is not None else None,
                "request_generation": request.get("transport_generation"),
                "telemetry_generation": state.get("transport_generation"),
                "telemetry_state": state.get("state"), "buffer_bytes": state.get("buffer_bytes"),
                "request_paused": request.get("paused"), "sync_inflight": getattr(engine, "_sync_inflight", None)}

    @property
    def playback_intended(self) -> bool:
        """The user's play/pause intent, not the momentary transport state.

        Buffering at play start and the seek hold pause the transport while
        the user is still "playing"; code that re-asserts the current state
        must not turn those internal pauses into a user pause.
        """
        return bool(not self._paused or self._buffered_play_pending or self._seek_hold_active)

    def _should_hold_for_seek(self) -> bool:
        return bool(
            (not self._clock_only or self._external_clock_enabled)
            and self.controller is not None
            and self.controller.running
            and not self._playback_source_dead
            and self._startup_state == "READY"
            and callable(self.playback_ready)
            and (not self._paused or self._buffered_play_pending)
        )

    def _resume_after_seek_hold(self, token: int) -> None:
        if not self._seek_hold_active or token != self._seek_hold_token:
            return
        self.set_paused(False)

    def _trace_playback_gate(self, event: str, **fields) -> None:
        page = self._studio_page()
        trace = getattr(page, "_studio_trace", None)
        if callable(trace):
            trace(event, generation=int(self._playback_clock.generation), **fields)

    def _end_seek_hold(self, *, resumed: bool) -> None:
        if not self._seek_hold_active:
            return
        self._seek_hold_active = False
        fields = {}
        if not resumed:
            fields["caller"] = [f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
                                for frame in traceback.extract_stack(limit=9)[:-2]]
        self._trace_playback_gate(
            "SEEK_HOLD_END", resumed=bool(resumed),
            held_ms=round((time.monotonic() - getattr(self, "_seek_hold_started", time.monotonic())) * 1000, 1),
            **fields)
        if not resumed:
            # The page skipped its pause side effects for the internal hold;
            # run them now that the pause is real (user pause or timeout).
            self.playback_state_changed.emit(True)

    def _seek_now(
        self,
        seconds: float,
        *,
        accurate: bool = True,
        project_ms: int | None = None,
    ) -> None:
        if getattr(self,'_closing',False):return
        if self._clock_only:
            target_ms = max(0, int(project_ms if project_ms is not None else seconds * 1000))
            snapshot = self._playback_clock.begin_unattached_position(target_ms, paused=self._paused)
            self._eof_reached = False
            self._adopt_playback_snapshot(snapshot)
            return
        if not self.controller:
            return
        counters = getattr(self, "_perf_counters", None)
        if counters is not None:
            counters["seek_requests"].append(time.monotonic())
        self._track_playback_perf()
        # §10/§12：Python 的 max(0.0, nan) 返回 0.0——NaN 目标若先过钳位
        # 就会静默变成 seek(0)。输入先做有限性检查。
        try:
            requested = float(seconds)
        except (TypeError, ValueError):
            requested = float("nan")
        if not math.isfinite(requested):
            self._trace_seek(
                "mapping_invalid", project_target_s=-1.0,
                mapped_media_target_s=-1.0, blocked="nan_or_none",
            )
            self.set_paused(True)
            return
        content_seconds = max(0.0, requested)
        mapped = self._content_to_source_seconds(content_seconds)
        # §12 禁止静默回零：映射产物非法（NaN/None）或非零目标被映射成
        # 负值时，绝不允许 clamp 把它变成 0 播放——保持当前位置、暂停、
        # 记录错误。只有用户显式 seek 到 0 才允许落 0。
        if mapped != mapped or mapped is None:  # NaN/None guard
            self._trace_seek(
                "mapping_invalid", project_target_s=content_seconds,
                mapped_media_target_s=-1.0, blocked="nan_or_none",
            )
            self.set_paused(True)
            return
        if content_seconds > 1.0 and mapped < 0.0:
            self._trace_seek(
                "mapping_negative", project_target_s=content_seconds,
                mapped_media_target_s=mapped, blocked="negative",
            )
            self.set_paused(True)
            return
        clamped = False
        duration = float(getattr(self, "_duration", 0.0) or 0.0)
        # On secondary lanes _duration is PROJECT duration, while this is a
        # decoder SOURCE seek. A retained source offset may be much larger.
        target = max(0.0, mapped) if self._project_time_mapping_enabled else self._clamp_position(mapped)
        if not self._project_time_mapping_enabled and duration > 0 and target > duration:
            target = duration
            clamped = True
        if abs(target - mapped) > 0.001:
            clamped = True
        self._trace_seek(
            "programmatic", project_target_s=content_seconds,
            mapped_media_target_s=target, clamped=clamped,
        )
        # The playback clock must stay in one time domain. With clip mapping
        # disabled (primary route) the clock runs in the timeline (audio
        # content) domain and mpv observations are translated into it; seeding
        # begin_seek with another domain would make the acknowledgement gate
        # reject every observation for SEEK_ACK_TIMEOUT (playhead frozen at
        # the optimistic target). Multitrack playback enables the clip
        # mapping, so project ms is the clock domain there.
        if project_ms is not None and self._project_time_mapping_enabled:
            clock_ms = max(0, int(project_ms))
        else:
            clock_ms = content_seconds * 1000.0
        trace = self._active_seek_trace
        display_seconds = clock_ms / 1000.0
        if trace is None or abs(float(trace.get("target_seconds", -1.0)) - display_seconds) > 0.001:
            self.begin_seek_trace(display_seconds, source="direct")
        if self._active_seek_trace is not None:
            self._active_seek_trace["decoder_target_seconds"] = target
            if project_ms is not None:
                self._active_seek_trace['requested_project_ms'] = int(project_ms)
                self._tag_seek_project_domain(project_ms, target)
        snapshot = self._playback_clock.begin_seek(clock_ms)
        page = self._studio_page()
        prepare_tail = getattr(page, '_prepare_audio_tail_seek', None)
        if callable(prepare_tail):
            prepare_tail(content_seconds, project_ms if project_ms is not None else round(clock_ms))
        self._sync_timer.start(16)
        self._eof_reached = False
        self._adopt_playback_snapshot(snapshot)
        self.mark_seek_stage("T2_optimistic_playhead_visible")
        post = getattr(self.controller, "post_seek", None)
        posted = False
        if callable(post):
            try:
                extra = {}
                cut = getattr(page, '_next_decoder_cut_stop', None)
                if self._seek_hold_active and cut and cut[0] is self.controller and cut[1]:
                    extra['source_out_ms'] = cut[1][2]
                posted = bool(post(
                    target,
                    accurate=accurate,
                    generation=self._playback_clock.generation,
                    **extra,
                ))
            except TypeError:
                posted = bool(post(target, accurate=accurate))
        if not posted:
            if self._playback_source_dead:
                # Optimistic playhead already moved via begin_seek; the
                # deferred revive will resume from this position.
                self.mark_seek_stage("T3_seek_command_posted", accurate=bool(accurate), source_dead=True)
                return
            self.controller.seek(target, accurate=accurate)
        self.mark_seek_stage("T3_seek_command_posted", accurate=bool(accurate))

    def _queue_requested_startup_play(self) -> None:
        generation = getattr(self, '_load_generation', 0)
        controller = self.controller
        def resume():
            if generation == getattr(self, '_load_generation', 0) and self.controller is controller:
                self.resume_requested_playback()
        self._defer_media_callback(0, resume, source="startup_play")

    def resume_requested_playback(self) -> None:
        page = self._studio_page()
        gate = getattr(page, '_readiness', None)
        if (self._startup_play_requested and self._startup_state == 'READY'
                and not bool(getattr(gate, 'active', False))):
            self._startup_play_requested = False
            self.set_paused(False)

    def _play_intent_owner(self):
        page = self._studio_page()
        return (id(getattr(page, 'project', None)), getattr(self, '_load_generation', 0),
                self._playback_clock.generation, id(self.controller), str(self._media_path or ''))

    def _wait_for_buffered_play(self):
        from ..playback.play_intent import PendingPlay
        owner = self._play_intent_owner()
        pending = getattr(self, '_pending_play_intent', None)
        if pending is None or pending.owner != owner:
            from ..playback.audio_recovery import COLD_OUTPUT_TIMEOUT_S
            engine = getattr(self._studio_page(), 'audio_engine', None)
            cold_pending = getattr(engine, 'cold_output_pending', lambda: False)
            timeout = COLD_OUTPUT_TIMEOUT_S + 2.0 if cold_pending() else 10.0
            now = time.monotonic()
            self._pending_play_intent = PendingPlay(owner, now, now + timeout)
            self._buffered_play_started = now
        self._buffered_play_pending = True
        if not self._buffered_play_timer.isActive():
            self._buffered_play_timer.start()

    def _advance_buffered_play(self):
        pending = getattr(self, '_pending_play_intent', None)
        if not self._buffered_play_pending or pending is None or not self._navigation_visible:
            self._pending_play_intent = None
            self._buffered_play_pending = False
            self._buffered_play_timer.stop()
            return
        page = self._studio_page()
        engine = getattr(page, 'audio_engine', None)
        readiness = getattr(engine, 'playback_readiness', None)
        audio = readiness() if callable(readiness) else None
        ready = bool(callable(self.playback_ready) and self.playback_ready())
        outcome = pending.decision(self._play_intent_owner(), time.monotonic(),
            ready=ready, failure=bool(getattr(audio, 'failed', False)))
        if outcome == 'waiting':
            return
        self._pending_play_intent = None
        self._buffered_play_pending = False
        self._buffered_play_timer.stop()
        if outcome == 'ready':
            self._apply_requested_pause(False, buffers_prepared=True)
        elif outcome in {'failed', 'timeout'}:
            detail = str(getattr(audio, 'reason', '') or '等待音频/画面超时')
            self._trace_playback_gate('PLAYBACK_GATE_FAILED', reason=detail,
                waited_ms=round((time.monotonic()-pending.started)*1000, 1))
            self._end_seek_hold(resumed=False)
            self.audio_playback_failed.emit(detail)

    def set_paused(self, paused: bool, *, align_position: bool = True) -> None:
        if getattr(self,'_closing',False):return
        if not paused and self._paused:
            from ..playback.playback_gc_budget import note_gui_interaction

            note_gui_interaction()
        page = self._studio_page()
        from ..diagnostics.event_log import emit
        import traceback
        emit('player.intent',module='video_canvas',result='received',project_id=getattr(getattr(page,'project',None),'project_id',None),
             requested_paused=bool(paused),previous_paused=self._paused,startup_state=self._startup_state,
             startup_play_requested=self._startup_play_requested,buffered_pending=self._buffered_play_pending,
             caller_frames=[dict(module=Path(f.filename).name,function=f.name,line=f.lineno) for f in traceback.extract_stack(limit=7)[:-1]])
        self._apply_requested_pause(paused, align_position=align_position)

    def _apply_requested_pause(self, paused: bool, *, align_position: bool = True, buffers_prepared: bool = False) -> None:
        if getattr(self,'_closing',False):return
        page = self._studio_page()
        if paused:
            cancel_requested=bool(self._buffered_play_pending or self._startup_play_requested or not self._paused)
            self._pending_play_intent = None
            self._buffered_play_pending = False
            self._buffered_play_timer.stop()
            cancel = getattr(getattr(page, 'audio_engine', None), 'cancel_pending_recovery', None)
            if cancel_requested and callable(cancel):cancel()
        if not paused and not self._navigation_visible:
            return
        if self._recovery_request is not None:
            self._startup_play_requested = not bool(paused)
            if self._recovery_request['intent'] is not None:
                self._recovery_request['intent']['playing'] = not bool(paused)
            return
        if paused:
            self._startup_play_requested = False
        elif bool(getattr(getattr(page, '_readiness', None), 'active', False)):
            self._startup_play_requested = True
            return
        invalidate_tail = getattr(page, '_invalidate_audio_tail', None)
        if self._clock_only:
            if not paused and self._external_clock_enabled:
                if self._startup_state != 'READY':
                    self._startup_play_requested = True
                    return
                # Reuse the buffered-play timer and actual PCM readiness.
                if self._paused and callable(self.playback_ready) and not buffers_prepared:
                    if not self._buffered_play_pending:
                        self._buffered_play_started = time.monotonic()
                        if callable(self.playback_prepare):
                            self.playback_prepare()
                    if not self.playback_ready():
                        self._wait_for_buffered_play()
                        return
            self._buffered_play_pending = False
            self._buffered_play_timer.stop()
            if paused and self._seek_hold_active and not self._seek_hold_entering:
                self._end_seek_hold(resumed=False)
            self._eof_reached = False
            snapshot = self._playback_clock.set_local_state(
                self.visual_position() * 1000, paused=paused, reason='timeline_gap_pause')
            self._adopt_playback_snapshot(snapshot)
            if not paused:
                self._end_seek_hold(resumed=True)
            return
        self._track_playback_perf(paused=paused)
        if paused:
            self._buffered_play_pending = False
            self._buffered_play_timer.stop()
            if self._seek_hold_active and not self._seek_hold_entering:
                # A pause from anyone else ends the internal seek hold.
                self._end_seek_hold(resumed=False)
        if not self.controller:
            return
        if self._playback_source_dead:
            # Transport is dead; keep the requested intent for revive only.
            self._startup_play_requested = not bool(paused)
            return
        if not self.controller.running:
            self._enter_playback_source_dead("mpv_process_exited")
            self._startup_play_requested = not bool(paused)
            return
        if self._startup_state != "READY":
            self._startup_play_requested = not bool(paused)
            return
        if not paused and self._paused and callable(self.playback_ready) and not buffers_prepared:
            if not self._buffered_play_pending:
                self._buffered_play_started = time.monotonic()
                if callable(self.playback_prepare):
                    self.playback_prepare()
            if not self.playback_ready():
                self._wait_for_buffered_play()
                return
        if not paused and self._paused and callable(self.playback_ready) and getattr(self, "_buffered_play_started", 0.0):
            waited = (time.monotonic() - self._buffered_play_started) * 1000
            if waited >= 300:
                self._trace_playback_gate("PLAYBACK_GATE_WAIT", waited_ms=round(waited, 1))
        self._buffered_play_pending = False
        self._buffered_play_timer.stop()
        current = self.visual_position()
        post = getattr(self.controller, "post_set_paused", None)
        target = current
        if self._project_time_mapping_enabled:
            target = (self._project_source_in_ms +
                      (current*1000-self._project_timeline_in_ms)*self._project_playback_rate)/1000
        prepare_tail = getattr(page, '_prepare_audio_tail_seek', None)
        # 2026-10-22 (user: jumping while playing still hitches): the pause that
        # opens a seek hold is followed at once by the real seek. Aligning the
        # paused frame (an exact seek to the old position) made mpv decode twice
        # before the hold could end, about 60 ms of every jump.
        hold_entry = bool(paused and self._seek_hold_entering)
        if bool(paused) != bool(self._paused) and callable(prepare_tail) and not hold_entry:
            prepare_tail(target, round(current*1000), transition=True)
        elif paused and callable(invalidate_tail):
            invalidate_tail()
        try:
            posted = callable(post) and post(paused, position_seconds=target if paused and not hold_entry and align_position else None)
        except TypeError:
            posted = callable(post) and post(paused)
        if not posted:
            self.controller.set_paused(paused)
        if not paused:
            self._eof_reached = False
        snapshot = self._playback_clock.set_local_state(
            current * 1000.0,
            paused=paused,
            reason="local_pause_state",
        )
        self._adopt_playback_snapshot(snapshot)
        if not paused:
            self._end_seek_hold(resumed=True)

    def set_speed(self, value: float) -> None:
        if not self.controller:
            return
        resume = not self._paused or self._buffered_play_pending
        changing = abs(float(value)-self._playback_rate) > .001
        if changing:
            invalidate = getattr(self._studio_page(), '_invalidate_audio_tail', None)
            if callable(invalidate):
                invalidate()
        if changing and resume:
            # Freeze the common presentation anchor until the new atempo
            # generation has real PCM. Long FLV seeks can take seconds; letting
            # mpv advance during that preparation permanently loses sync.
            self.set_paused(True)
        current = self.visual_position()
        post = getattr(self.controller, "post_set_speed", None)
        decoder_speed=self._decoder_speed(value)
        if not callable(post) or not post(decoder_speed):
            self.controller.set_speed(decoder_speed)
        # The command is asynchronous. Reading the actor cache here returns the
        # previous speed and leaves PlaybackClock running at 2x after a 1x
        # reset until the next mpv property event. The requested rate is the
        # local transition truth; reconciliation will correct it from mpv.
        actual_rate = min(8.0, max(0.1, float(value)))
        self._sync_timer.setInterval(50 if actual_rate >= 4.0 else 75 if actual_rate >= 2.0 else 150)
        snapshot = self._playback_clock.set_local_state(
            current * 1000.0,
            playback_rate=decoder_speed,
            reason="local_speed_state",
        )
        self._adopt_playback_snapshot(snapshot)
        if changing and resume:
            self.set_paused(False)

    def playback_metrics(self) -> dict[str, float | int]:
        ordered = sorted(self._update_intervals_ms)
        p95 = ordered[min(len(ordered) - 1, round((len(ordered) - 1) * 0.95))] if ordered else 0.0
        average = sum(ordered) / len(ordered) if ordered else 0.0
        return {
            "samples": len(ordered),
            "average_interval_ms": round(average, 3),
            "p95_interval_ms": round(p95, 3),
            "dropped_frames": self._dropped_visual_frames,
        }

    def close_player(self) -> None:
        detached = self.detach_player_for_close()
        if detached is not None:
            detached.close()

    def detach_player_for_close(self) -> MpvController | None:
        """Stop Qt activity and detach the process owner for background shutdown."""
        if getattr(self, 'object_masks', None) is not None:
            self.object_masks.reset()
        self._closing=True
        self._load_generation=getattr(self,'_load_generation',0)+1
        self._navigation_generation+=1
        self._navigation_visible=False
        self._media_attached=False
        self._pending_play_intent=None
        token, self._recovery_request = self._recovery_request, None
        if token is not None:
            token['cancel'].set()
        self._submitted_load_position = None
        self._retire_native_presentation()
        self._buffered_play_pending = False
        self._buffered_play_timer.stop()
        self._timer.stop()
        self._sync_timer.stop()
        for overlay_id in tuple(self._active_compositor_overlays):
            self.remove_compositor_overlay(overlay_id, force=True)
        subtitle_thread = None
        if self._subtitle_raster_publisher is not None:
            subtitle_thread = self._subtitle_raster_publisher.thread
            self._subtitle_raster_publisher.close()
            self._subtitle_raster_publisher=None
        # 二十七轮：停掉 web-live 发布线程（毒丸；线程 daemon，进程退出也无碍）。
        self._video_overlay_epoch += 1
        self._handle_overlay_epoch += 1
        self._video_fast_queue.put_nowait(None)
        self._web_live_epoch += 1
        try:
            self._web_fast_queue.put_nowait(None)
        except queue.Full:
            pass
        detached = self.controller
        self.controller = None
        if detached is not None:
            from ..diagnostics.event_log import emit
            emit("preview.controller_detached", module="video_canvas", object_id=id(self),
                 hwnd=self._embed_hwnd, navigation_generation=self._navigation_generation)
        leases, self._media_cache_leases = getattr(self, '_media_cache_leases', {}), {}
        def release_after_close():
            deadline = time.monotonic() + 5
            while detached is not None and detached.running:
                if time.monotonic() >= deadline:
                    self._media_cache_leases.update(leases)
                    return
                time.sleep(.02)
            for lease in leases.values():
                lease.__exit__(None, None, None)
        threading.Thread(target=release_after_close, name='media-cache-close-release', daemon=True).start()
        from ..rendering.overlay_session import retire_overlay_session
        retire_overlay_session(self._compositor_overlay_dir,
            workers=(self._web_overlay_thread, self._video_overlay_thread, subtitle_thread),
            controller=detached)
        return detached
