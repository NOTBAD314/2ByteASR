"""mpv video canvas: the widget, its player process and recovery.

``MpvCanvas`` is assembled from the ``canvas_*`` mixins in this folder; each
covers one concern and shares the state created in ``__init__`` here.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import uuid
import weakref
from collections import deque
from pathlib import Path

from shiboken6 import isValid
from PySide6.QtCore import QElapsedTimer, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent, QRegion
from PySide6.QtWidgets import QApplication, QFrame, QSizePolicy

from ..timeline.media_time import MediaTimeMapping
from ..playback.playback_clock import PlaybackClock
from ..playback.studio_mpv import (
    MpvController,
    MpvUnavailableError,
    create_preview_controller,
    VIDEO_OVERLAY_ID,
    ADVANCED_OVERLAY_ID,
    TRANSFORM_OVERLAY_ID,
    VIDEO_TRANSFORM_OVERLAY_ID,
)
from ..projects.studio_project import studio_data_root

from .canvas_overlays import CanvasOverlaysMixin, _RasterMailbox
from .canvas_media_binding import CanvasMediaBindingMixin
from .canvas_native_region import CanvasNativeRegionMixin
from ..playback.transport_coordinator import SeekHold
from .canvas_clock import CanvasClockMixin
from .canvas_reconcile import CanvasReconcileMixin
from .canvas_seek import CanvasSeekMixin
from .canvas_transport import CanvasTransportMixin
from .canvas_waiting import REPLACING, CanvasWaitingMixin


class MpvCanvas(
    CanvasOverlaysMixin,
    CanvasMediaBindingMixin,
    CanvasNativeRegionMixin,
    CanvasClockMixin,
    CanvasReconcileMixin,
    CanvasSeekMixin,
    CanvasTransportMixin,
    CanvasWaitingMixin,
    QFrame,
):
    _frame_step_pending = None          # see SubtitleStudioPage: a name Qt does not know is slow to ask for
    _closing = False
    VIDEO_OVERLAY_ID = VIDEO_OVERLAY_ID
    ADVANCED_OVERLAY_ID = ADVANCED_OVERLAY_ID
    TRANSFORM_OVERLAY_ID = TRANSFORM_OVERLAY_ID
    VIDEO_TRANSFORM_OVERLAY_ID = VIDEO_TRANSFORM_OVERLAY_ID
    position_changed = Signal(float)
    playback_state_changed = Signal(bool)
    audio_playback_failed = Signal(str)
    video_display_size_changed = Signal(int, int)
    error = Signal(str)
    waiting_told = Signal(str)
    workshop_requested = Signal(str)
    _initial_player_ready = Signal(object, object, str)
    _player_recovered = Signal(object, object, str)
    _seek_frame_ready = Signal(object, int)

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
        # Gap keep-alive (2026-12-06): the file mpv still holds, paused and
        # masked black, while the project clock runs through a timeline gap.
        self._parked_media_path = ""
        self._gap_mask_token = 0
        self._gap_mask_release_generation: int | None = None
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
        self.seek_hold = SeekHold()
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
        self._recovery_blocked = False
        self._recovery_owner = None
        self._card_wait = None
        self._last_local_retry = None
        self._binding_retry_open = False          # until the picture is back after one
        self._graphics_outage = False
        self._recovery_window_at = None
        self._preview_edit_only = False
        self._graphics_crashes = deque()
        self._graphics_failure_label = None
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
        self._gap_written = None        # which gap card is in its file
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
        self._seek_frame_ready.connect(self._settle_observed_seek, Qt.ConnectionType.QueuedConnection)

    def _settle_observed_seek(self, controller, generation):
        # The actor has the actual picture. Consume it on the GUI thread
        # without waiting out another timer period or doing synchronous IPC.
        if (self.controller is controller and self._playback_clock.generation == generation
                and self._playback_clock.exact_seek_pending and not getattr(self, '_closing', False)):
            self._reconcile_position()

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

    def _start_initial_player(self, media_path, ass_path, start_seconds, *, project_seconds=None):
        """Prepare the first native child off-thread; controls keep editing the graph."""
        page = self._studio_page()
        intent = dict(generation=self._load_generation, project=getattr(page, 'project', None),
                      path=media_path, ass=ass_path, seconds=start_seconds, project_seconds=project_seconds)
        pending = self._initial_player_request
        if pending is not None:
            pending['intent'] = intent
            return
        controller = create_preview_controller(self)
        hwnd = int(self.winId())
        self._embed_hwnd = hwnd
        log_path = studio_data_root() / 'logs' / 'mpv.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        token = self._initial_player_request = dict(
            intent=intent, deadline=time.monotonic() + self.PLAYER_RECOVERY_BUDGET_S)
        self._sync_timer.start()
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
        if current and not error and time.monotonic() >= token['deadline']:
            error = '播放器初始化超时。请重试或返回工程库。'
        if not current or error:
            threading.Thread(target=controller.close, daemon=True).start()
            if current and error:
                self._fail_player_recovery(error)
            return
        self.controller = controller
        self._apply_preview_scale()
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
            if intent.get('play'):
                self.set_paused(False)
        else:
            self.load(intent['path'], intent['ass'], start_seconds=intent['seconds'],
                      project_seconds=intent.get('project_seconds'))
            if intent.get('play'):
                self.set_paused(False)

    PLAYER_REBUILD_LIMIT = 2
    LOCAL_RETRY_LIMIT = 3
    PLAYER_RECOVERY_BUDGET_S = 15.0

    def _recovery_load_intent(self):
        seconds = self._base_time
        project_seconds = None
        if self._project_time_mapping_enabled and not self._media_streaming:
            project_seconds = seconds  # the clock stays here; mpv loads the source second below
            seconds = self._media_time_mapping.project_to_source_ms(seconds * 1000,
                timeline_in_ms=self._project_timeline_in_ms, source_in_ms=self._project_source_in_ms,
                playback_rate=self._project_playback_rate) / 1000
        page = self._studio_page()
        request = getattr(page, '_readiness', None)
        runtime = getattr(getattr(page, 'project', None), '_studio_state_runtime', None)
        return dict(path=self._media_path, ass=self._ass_path, seconds=seconds,
            revision=getattr(runtime, 'revision', None),
            project_seconds=project_seconds, streaming=self._media_streaming,
            playing=bool(self._startup_play_requested or self.playback_intended),
            generation=getattr(self, '_load_generation', 0),
            project=getattr(page, 'project', None), request=request,
            open_generation=getattr(request, 'generation', None))

    def _recovery_owner_for(self, path):
        page = self._studio_page()
        project = getattr(page, 'project', None)
        if project is None:
            return (None, path)
        return (id(project), getattr(getattr(page, '_readiness', None), 'generation', None))

    def _fail_player_recovery(self, detail, *, player=True):
        """End automatic recovery. ``player``: the player failed, not the media or the card's driver."""
        if self._recovery_blocked:
            return
        self._recovery_blocked = True
        self._stop_waiting()
        if player:
            from ..playback import card_pressure
            if card_pressure.current().short:
                detail = '播放器重新初始化没有成功：显卡被其他程序占满了。空出来后会自动恢复，也可以点击播放重试。'
                self._wait_for_card()
        self._recovery_owner = self._recovery_owner_for(self._media_path)
        self._recovery_candidate = None
        self._pending_play_intent = None
        self._buffered_play_pending = False
        self._buffered_play_timer.stop()
        self._startup_play_requested = False
        if isinstance(self.controller, MpvController):
            self.controller.transport.fail()
            if self.controller.running:
                self.controller.post_failure_park()
        self._last_load_error = detail
        self._playback_source_dead = True
        self._media_attached = False
        self._set_startup_state('FAILED')
        if not self._paused:
            self._set_interpolation_base(self._base_time, paused=True, reason='player_recovery_failed')
        if self._seek_hold_active:
            self._end_seek_hold(resumed=False)
        self._timer.stop()
        self._sync_timer.stop()
        self.error.emit(detail)

    def _reconcile_expired_command(self, expired, status):
        """Resolve one missed intent after independent evidence the pipe works."""
        controller = self.controller
        if (status.get('active_command_id') == expired.command_id
                or status.get('last_exchange_ok_ts', 0.) < controller.transport.clock.wall(expired.deadline)):
            # Do not submit a duplicate while the actor is finishing that very
            # operation. A nonreturning worker must not spin up more children.
            if status.get('seconds_since_exchange', 0) >= self.PLAYER_RECOVERY_BUDGET_S:
                self._fail_player_recovery('播放器命令无响应。请点击播放重试。')
            return
        if not controller.transport.claim_expiry(expired):
            return
        if expired.kind == 'seek' and expired.source_epoch != controller.source_epoch:
            return
        if expired.kind == 'speed':
            desired = controller.requested_speed()
            observed = controller.observed_property('speed')
            if desired is None or (isinstance(observed, (int, float)) and abs(observed - desired) < .001):
                return
            if self._allow_local_retry('speed') and not controller.post_set_speed(desired):
                self._fail_player_recovery('播放器倍速未能恢复。请点击播放重试。')
            return
        if expired.kind == 'pause':
            # Until READY, the decoder must stay parked. The current canvas
            # intent will be handled by resume_requested_playback after READY.
            desired = True if self._startup_state != 'READY' else controller.requested_pause()
            if desired is None or controller.observed_property('pause') is desired:
                return
            if not self._allow_local_retry('pause'):
                return
            if desired:
                if not controller.post_set_paused(True):
                    self._fail_player_recovery('播放器暂停状态未能恢复。请点击播放重试。')
            elif self.playback_intended:
                # Never post a raw unpause from an expired command. Re-enter
                # the normal audio/video preparation gate from a held clock.
                self._set_interpolation_base(self._base_time, paused=True, reason='resume_after_timeout')
                self._startup_play_requested = True
                self._queue_requested_startup_play()
            return
        self._retry_current_binding(expired)

    def _allow_local_retry(self, kind):
        now = time.monotonic()
        if self._last_local_retry is None:
            self._last_local_retry = {}
        recent = [at for at in self._last_local_retry.get(kind, ()) if now - at < 60]
        unproven = kind == 'binding' and self._binding_retry_open
        if unproven or len(recent) >= self.LOCAL_RETRY_LIMIT:
            # It answers questions but keeps missing commands. A new process
            # may do better; how many of those there are is limited there.
            self._last_local_retry = None
            self._binding_retry_open = False
            if not self._request_player_recovery('commands_keep_expiring'):
                self._fail_player_recovery('播放器命令重复超时。请点击播放重试。')
            return False
        self._last_local_retry[kind] = [*recent, now]
        self._binding_retry_open = self._binding_retry_open or kind == 'binding'
        return True

    def _retry_current_binding(self, expired=None):
        if not self._allow_local_retry('binding'):
            return
        controller = self.controller
        intent = self._recovery_load_intent()
        if self._startup_state == 'RECOVERING':
            intent['playing'] = self._startup_play_requested
        # Rebinding retires all work for the old file. Carry forward the
        # latest decoder target and requested rate before changing epoch.
        epoch = controller.source_epoch
        position = controller.transport.latest_seek(epoch) or expired
        if (position is not None and position.source_epoch == epoch
                and position.target_seconds is not None and not intent['streaming']):
            intent['seconds'] = self._source_to_content_ms(position.target_seconds * 1000.) / 1000.
            if self._project_time_mapping_enabled:
                intent['project_seconds'] = self._source_position_to_project_ms(position.target_seconds) / 1000.
        speed = controller.requested_speed()
        if speed is not None and abs(speed - self._decoder_speed(self._playback_rate)) >= .001:
            intent['speed'] = speed / max(.01, getattr(self, '_source_rate_multiplier', 1.))
        self._restore_player_intent(controller, intent)
        if (position is not None and position.source_epoch == epoch
                and position.source_out_ms is not None and not intent['streaming']
                and controller is self.controller and self._media_path == intent['path']):
            controller.post_source_out(position.source_out_ms)

    def _graphics_unavailable(self):
        from ..i18n import tr
        detail = tr("显卡播放已尝试硬件解码、软件解码和软件渲染，仍无法显示画面。可以继续编辑字幕。")
        self._preview_edit_only = True
        self._fail_player_recovery(detail, player=False)
        self.set_presentation_blocked("player-recovery", False)
        self.tell_no_picture(detail)

    def tell_no_picture(self, words):
        """Where the picture would be: why there is none. The next picture takes it away."""
        from PySide6.QtWidgets import QLabel
        from ..i18n import tr
        detail = tr(words)
        label = self._graphics_failure_label
        if label is None:
            self._graphics_failure_label = label = QLabel(self)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        label.setText(detail)
        label.setGeometry(self.rect())
        label.show()
        label.raise_()

    def _graphics_picture_ready(self):
        if self._graphics_failure_label is not None:
            self._graphics_failure_label.hide()
        player = self.controller
        if (not isinstance(player, MpvController) or player.graphics_proven
                or player.graphics_level is None):
            return
        player.graphics_proven = True
        player.graphics_proven_at = time.monotonic()
        self._graphics_outage = False
        self._preview_edit_only = False
        if all(player.graphics_adapter) and not os.environ.get("TWOBYTEASR_DIAGNOSTIC_HWDEC"):
            from ..playback.mpv_graphics import remember
            args = (player.graphics_adapter, player.graphics_level, player.graphics_failure, player.graphics_probe)
            player.graphics_probe = False
            threading.Thread(target=remember, args=args,
                             name="mpv-working-route", daemon=True).start()

    def _request_player_recovery(self, reason, *, confirmed=False):
        """One worker owns shutdown/start; only the GUI installs its result."""
        if self._recovery_blocked and reason != 'user_retry':
            return False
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
                if old.source_alive() and getattr(old, '_needs_media_reload', False):
                    self._retry_current_binding()
                    return
                self._request_player_recovery(reason, confirmed=True)
            QTimer.singleShot(100, confirm)
            return True
        now = time.monotonic()
        code = old.exit_code
        crashed = isinstance(code, int) and (code & 0xffffffff) == 0xc0000005
        if crashed:
            self._graphics_outage = True
        from ..playback.mpv_graphics import PROBE_AFTER_SECONDS
        rung = old.graphics_level
        aged = bool(rung and old.graphics_proven_at is not None and now-old.graphics_proven_at >= PROBE_AFTER_SECONDS)
        probe = reason == "user_retry" or old.graphics_probe or aged
        if reason == "user_retry":
            self._recovery_blocked = False
            self._last_local_retry = None
            self._graphics_outage = False
            self._graphics_crashes.clear()
            self._preview_edit_only = False
            rung = 0
        elif self._preview_edit_only:
            return False
        elif self._graphics_outage and (code is not None or reason == "mpv_route_start_failed"):
            while self._graphics_crashes and now - self._graphics_crashes[0] > 60:
                self._graphics_crashes.popleft()
            self._graphics_crashes.append(now)
            rung = rung - 1 if aged else (rung or 0) + 1
            if rung > 3 or len(self._graphics_crashes) > 3:
                self._graphics_unavailable()
                return False
        if self._recovery_window_at is None:
            self._recovery_window_at = now
        elif now - self._recovery_window_at >= 60:
            self._recovery_window_at = now
            self._recovery_attempts = 0
        self._recovery_deadline = now + self.PLAYER_RECOVERY_BUDGET_S
        if ((not self._graphics_outage or (code is None and reason != "mpv_route_start_failed"))
                and self._recovery_attempts >= self.PLAYER_REBUILD_LIMIT):
            self._fail_player_recovery('播放器通信恢复失败。请点击重试，或返回工程库后重新打开。')
            return False
        self._recovery_attempts += 1
        self._recovery_owner = self._recovery_owner_for(self._media_path)
        token = dict(intent=self._recovery_load_intent(), cancel=threading.Event(), previous=old, graphics_level=rung)
        if reason == 'user_retry':
            point = getattr(getattr(self._studio_page(), 'timeline', None), 'playhead_ms', None)
            if point is not None:
                token['intent']['timeline_ms'] = point
        self._recovery_request = token
        self._stop_waiting()
        # FAILED stopped the timer. A manual retry needs the same bounded
        # supervision as a replacement launched during active playback.
        self._sync_timer.start()
        self._submitted_load_position = None
        self._media_attached = False
        self.clear_caption_boundaries()
        self.stop_web_live_overlays()
        self._video_overlay_epoch += 1
        self._handle_overlay_epoch += 1
        self._active_compositor_overlays.clear()
        old._begin_subtitle_media('')  # Revoke old actor work before detaching it.
        old.transport.recovering()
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
        words = REPLACING.get(reason, '播放器没有响应，正在重新打开。')
        self._recovery_untold = True
        self.error.emit(words)
        loading = getattr(getattr(self._studio_page(), '_readiness', None), 'loading', None)
        if loading is not None and loading.active:
            loading.stage('准备播放器', words)
        hwnd = int(self.winId())
        self._embed_hwnd = hwnd
        log_path = studio_data_root() / 'logs' / 'mpv.log'
        completed = self._player_recovered
        def recover():
            replacement = None
            try:
                emit('player.recovery_snapshot', module='mpv', result='observed',
                     diagnostic=old.recovery_diagnostics())
                failure = None
                if (crashed and reason not in {"user_retry", "mpv_route_start_failed"} and old.graphics_level is not None
                        and not os.environ.get("TWOBYTEASR_DIAGNOSTIC_HWDEC")):
                    from ..playback.mpv_graphics import record_crash
                    failure = (old.graphics_adapter, old.graphics_level,
                               record_crash(old.graphics_adapter, old.graphics_level))
                old.close()
                if token['cancel'].is_set():
                    return
                replacement = MpvController(old.executable, process_factory=old._process_factory)
                replacement.graphics_level = rung
                replacement.graphics_failure = failure
                replacement.graphics_probe = probe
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
            if self._graphics_outage and token.get('graphics_level') is not None:
                self.controller.graphics_level = token['graphics_level']
                self._request_player_recovery('mpv_route_start_failed')
                return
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
        MpvCanvas._restore_player_intent(self, controller, intent)

    def _restore_player_intent(self, controller, intent):
        page = self._studio_page()
        self._recovery_installing = True
        try:
            runtime = getattr(intent['project'], '_studio_state_runtime', None)
            target_ms = intent.get('timeline_ms')
            if intent.get('revision') != getattr(runtime, 'revision', None):
                target_ms = getattr(getattr(page, 'timeline', None), 'playhead_ms', target_ms)
            if page is not None:
                page._active_video_preview_volume = None
                page._active_mpv_audio_enabled = None
            if intent['streaming'] or target_ms is not None:
                # Resolve against the current timeline. Retired one-shot streams
                # and a pre-edit source position must never be reopened here.
                cut = getattr(page, '_cut_preview', None)
                if cut is not None:
                    cut.abandon()
                page._active_video_preview_key = ''
                page._seek(intent['seconds'] if target_ms is None else target_ms / 1000., cut_jump=True)
                page._sync_play_button(not intent['playing'])
            else:
                self.load(intent['path'], intent['ass'], start_seconds=intent['seconds'],
                          project_seconds=intent['project_seconds'])
            if 'speed' in intent:
                self.set_speed(intent['speed'])
            self._startup_play_requested = intent['playing']
            self._apply_preview_scale()
            apply_volume = getattr(page, '_apply_active_video_track_volume', None)
            if callable(apply_volume):
                apply_volume(getattr(page, '_active_video_preview_track_id', ''))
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

    def resizeEvent(self, event):
        super().resizeEvent(event)
        label = getattr(self, "_graphics_failure_label", None)
        if label is not None:
            label.setGeometry(self.rect())
        # First: mpv's own window follows from another process (2026-12-08).
        self._follow_native_child_size()
        self._paint_surface_now()
        self._repaint_vacated(QRect(self.pos(), event.oldSize()))
        if getattr(self, '_presentation_block_reasons', None):
            self._request_native_region_sync(recheck=True)

    def moveEvent(self, event):
        super().moveEvent(event)
        # Windows moves a child window by copying its old pixels, stale ones included.
        self._paint_surface_now()
        self._repaint_vacated(QRect(event.oldPos(), self.size()))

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
        self._recovery_blocked = False
        self._last_local_retry = None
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
            if self.controller is not None or sys.platform != 'win32':
                self._ensure_controller_started()
            self.load(media_path, ass_path, start_seconds=max(0.0, resume_seconds))
            if self._initial_player_request is not None:
                self._initial_player_request['intent']['play'] = not paused
                return True
            self.set_paused(bool(paused))
        except (MpvUnavailableError, RuntimeError, OSError) as exc:
            self.error.emit(f"播放器恢复失败：{exc}")
            return False
        return True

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

    def close_player(self) -> None:
        detached = self.detach_player_for_close()
        if detached is not None:
            getattr(detached, 'close_soon', detached.close)()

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
        self._leave_card_alone()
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
        self._retire_media_cache_leases(detached, closing=True)
        from ..rendering.overlay_session import retire_overlay_session
        retire_overlay_session(self._compositor_overlay_dir,
            workers=(self._web_overlay_thread, self._video_overlay_thread, subtitle_thread),
            controller=detached)
        return detached


if os.environ.get("TWOBYTEASR_NATIVE_PLAYBACK") == "1" or os.environ.get("TWOBYTEASR_MEDIA_RUNTIME") == "1":
    from ..playback.native_engine import canvas_type
    MpvCanvas = canvas_type(MpvCanvas)
