"""Which file the player holds: loading, switching sources, gaps between clips and unloading.

Part of ``MpvCanvas`` (see ``studio_video_canvas.py``).
"""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QTimer

from ..timeline.media_time import MediaTimeMapping
from ..playback.playback_clock import PlaybackClock
from ..playback.studio_mpv import MpvController, MpvUnavailableError


class CanvasMediaBindingMixin:
    def _accept_new_media_load(self):
        # Source-monitor canvases also use close_player() between previews.
        # A new explicit load may reuse them; the closing workbench may not.
        if getattr(self._studio_page(),'_close_requested',False):return False
        if getattr(self,'_closing',False):
            self._closing=False
            self.set_navigation_visible(self.isVisible())
        return True

    def _bind_test_movie(self, page, path):
        existing = getattr(self.controller, 'backend', '') == 'diagnostic-video-memory'
        if not existing and not os.environ.get('TWOBYTEASR_AV_PREVIEW_SHA256'):
            return False
        from ..playback.fixture_media import permit
        if (getattr(getattr(page, 'audio_engine', None), '_output_suppressed', False) is not True
                or permit(path) is None):
            if existing:
                self.controller.clear_media()
            return False
        if self.controller is None:
            from .fixture_controller import FixtureController
            self.controller = FixtureController(self)
            self.controller.start()
            return True
        return existing and self.controller.running

    def load(self, media_path: str, ass_path: str = "", *, start_seconds: float | None = None,
             project_seconds: float | None = None) -> None:
        """``start_seconds`` positions the file. ``project_seconds`` is the same
        moment on the project clock, when that clock runs in project time."""
        if not self._accept_new_media_load():return
        owner = self._recovery_owner_for(media_path)
        changed_owner = owner != self._recovery_owner
        if self._recovery_blocked and not changed_owner:
            return
        if changed_owner:
            self._recovery_blocked = False
            self._playback_source_dead = False
            self._last_local_retry = None
            self._binding_retry_open = False
            self._recovery_owner = owner
        clock_seconds = max(0.0, float((start_seconds if project_seconds is None else project_seconds) or 0.0))
        # Opening media is a paused preview. Only a transport/audition action
        # may request playback; readiness itself must never create that intent.
        self._load_generation = getattr(self, '_load_generation', 0) + 1
        if self._preview_edit_only:
            self._media_path, self._ass_path = media_path, ass_path
            return
        self._last_load_error = ''
        if not self._recovery_installing and changed_owner and not self._graphics_outage:
            self._recovery_window_at = None
            self._recovery_attempts = 0
            self._recovery_deadline = 0.0
        self._submitted_load_position = None
        self._startup_play_requested = False
        self._buffered_play_pending = False
        self._buffered_play_timer.stop()
        if os.environ.get("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER") == "1":
            page = self._studio_page()
            # Never start an external player in this mode. A test may supply
            # one private, digest-pinned movie and a suppressed audio owner.
            if not self._bind_test_movie(page, media_path):
                duration = page.project.media.duration_ms if page is not None and page.project else 0
                self._paused = True
                self.enter_timeline_gap(round((start_seconds or 0)*1000), duration)
                return
            start_seconds = start_seconds or 0.
        else:
            self._hold_media_cache(media_path)
        self._clock_only = False
        self._parked_media_path = ''
        self._arm_gap_mask_release()
        self._active_seek_trace = None
        self._media_path = media_path
        self._media_streaming = False
        self._ass_path = ass_path
        self._video_display_size = (0, 0)
        try:
            self._startup_started_at = perf_counter()
            self._set_startup_state('MEDIA_OPENING')
            self._set_interpolation_base(clock_seconds, paused=True, reason='media_opening')
            if self._recovery_request is not None:
                # Only a new project gets a fresh budget. Timeline edits
                # can switch source/EDL repeatedly during one recovery.
                if changed_owner:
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
                self._start_initial_player(media_path, ass_path, start_seconds, project_seconds=project_seconds)
                return
            self._ensure_controller_started()
            self._publish_first_picture(media_path)
            self._startup_play_requested = False
            self._startup_started_at = perf_counter()
            self._set_startup_state("MEDIA_OPENING")
            native_mpv = isinstance(self.controller, MpvController)
            if native_mpv:
                self.controller.transport.timeline(getattr(self._studio_page(), 'project', None))
            else:
                # QMediaPlayer is GUI-owned and this operation performs no IPC.
                self.controller.set_paused(True)
            # Restore the clock before posting loadfile. Resetting it to zero
            # afterwards makes the initial media-graph binding seek back to
            # zero, while the saved timeline still selects its themed cue.
            # The LIVE worker then waits outside that cue and readiness stalls.
            self._set_interpolation_base(clock_seconds, paused=True, reason="media_opening")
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
                mapped = self._content_to_source_seconds(start_content)
                target = max(0., mapped) if self._project_time_mapping_enabled else self._clamp_position(mapped)
                self._trace_seek(
                    "load_at_start", project_target_s=clock_seconds,
                    mapped_media_target_s=target,
                )
                # Accepted actor work reserves its epoch at submission. A
                # fast library roundtrip must not start from the epoch of the
                # last completed request while an older seek is still queued.
                self._playback_clock.advance_generation_to(self.controller.source_epoch)
                snapshot = self._playback_clock.begin_seek(int(clock_seconds * 1000))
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

        if getattr(self, '_recovery_blocked', False):
            return False
        self._submitted_load_position = None
        self._clock_only = False
        self._parked_media_path = ''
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
        self._arm_gap_mask_release()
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
        if getattr(self, '_recovery_blocked', False):
            return False
        self._submitted_load_position = None
        self._clock_only = False
        controller = self.controller
        if controller is None and not streaming and self._recovery_request is not None:
            self._media_path, self._ass_path = str(Path(media_path).absolute()), str(ass_path or "")
            self._media_streaming = False
            clock = int(project_ms) / 1000. if self._project_time_mapping_enabled else float(source_seconds)
            return self._keep_for_recovery(clock_seconds=max(0., clock))
        post = getattr(controller, "post_load_at", None)
        if controller is None or not controller.running or not callable(post):
            return False
        if isinstance(controller, MpvController):
            controller.transport.timeline(getattr(self._studio_page(), 'project', None))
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
        if not streaming:
            target = self._player_target(target, project_ms, source)
        snapshot = self._playback_clock.begin_seek(clock_ms)
        self._eof_reached = False
        self._adopt_playback_snapshot(snapshot, emit=False)
        self.mark_seek_stage("T2_optimistic_playhead_visible")
        unpark = getattr(controller, "post_unpark_at", None)
        warm = (not streaming and callable(unpark) and self._parked_file_matches(source))
        ass_unchanged = warm and str(ass_path or "") == self._ass_path
        self._parked_media_path = ''
        if warm:
            # Same file as before the gap: mpv still holds it and its decoder.
            if not unpark(target, generation=self._playback_clock.generation, paused=self._paused):
                return False
            self._trace_seek("gap_warm_resume", project_target_s=display_seconds, mapped_media_target_s=target)
        elif not post(
            source,
            target,
            generation=self._playback_clock.generation,
            **({'keep_paused': self._paused} if isinstance(controller, MpvController) else {}),
            **({'streaming': True, 'stream_audio': stream_audio,
                'subtitle_delay': -project_ms/1000} if streaming else {}),
        ):
            return False
        self._arm_gap_mask_release()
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
        if self._ass_path and Path(self._ass_path).is_file() and not ass_unchanged:
            self._load_subtitle_when_ready()
        self._timer.start()
        self._sync_timer.start()
        return True

    def load_as_seek(self, media_path: str, ass_path: str, *, source_seconds: float, project_ms: int) -> bool:
        """Load another file at a place. This load is the seek: one start, one picture, one hold.

        While playing, the picture and the sound wait together as they do for
        a seek inside the file, and both resume from the same place.
        """
        hold = self._should_hold_for_seek()
        if hold:
            self.seek_hold.begin()
            self._trace_playback_gate("SEEK_HOLD_BEGIN", target_s=round(float(project_ms) / 1000., 3))
            with self.seek_hold.pausing():
                self.set_paused(True)
        loaded = self.switch_media_at_async(media_path, ass_path, source_seconds=source_seconds, project_ms=project_ms)
        if loaded:
            self._wake_on_seek_frame()
            self._sync_timer.start(16)
        if hold and self.seek_hold.active:
            token = self.seek_hold.token
            QTimer.singleShot(0, lambda: self._resume_after_seek_hold(token))
        return loaded

    def suspend_media_async(self, *, reanchor: bool = True) -> bool:
        """Clear a gap/offline frame through the actor without blocking Qt."""

        self._submitted_load_position = None
        controller = self.controller
        post = getattr(controller, "post_clear_media", None)
        if controller is None or not controller.running or not callable(post):
            return False
        if not post():
            return False
        self._parked_media_path = ''
        self._gap_mask_release_generation = None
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

    GAP_MASK_RELEASE_TIMEOUT_MS = 600

    def _park_media_for_gap(self) -> bool:
        """Hold the current file paused under a black mask instead of ``stop``."""
        path = str(self._media_path or '')
        controller = self.controller
        park = getattr(controller, 'post_park_media', None)
        if (not path or self._media_streaming or not self._media_attached
                or controller is None or not controller.running or not callable(park) or not park()):
            self._parked_media_path = ''
            return False
        self._parked_media_path = path
        self._gap_mask_token += 1  # a pending release belongs to the previous clip
        self._gap_mask_release_generation = None
        self._submitted_load_position = None
        self._eof_reached = False
        self._sync_timer.stop()
        return True

    def prepare_gap_exit(self, source: str, source_seconds: float) -> bool:
        """Decode the first picture after this gap now, hidden by the mask."""
        prepare = getattr(self.controller, 'post_prepare_gap_exit', None)
        return bool(self._clock_only and callable(prepare) and self._parked_file_matches(source)
                    and prepare(max(0.0, float(source_seconds))))

    def _parked_file_matches(self, source: str) -> bool:
        parked = self._parked_media_path
        if not parked:
            return False
        try:
            return os.path.normcase(os.path.abspath(parked)) == os.path.normcase(os.path.abspath(source))
        except (OSError, ValueError):
            return parked == source

    def _arm_gap_mask_release(self) -> None:
        """Unmask when the new frame is decoded (or after a bounded timeout)."""
        if not getattr(self.controller, '_video_masked', False):
            return
        self._gap_mask_token += 1
        token = self._gap_mask_token
        self._gap_mask_release_generation = self._playback_clock.generation
        QTimer.singleShot(self.GAP_MASK_RELEASE_TIMEOUT_MS, self,
                          lambda: self._release_gap_mask(token, reason='timeout'))

    def _release_gap_mask(self, token: int | None = None, *, reason: str = 'frame') -> None:
        if token is not None and token != self._gap_mask_token:
            return
        self._gap_mask_token += 1
        self._gap_mask_release_generation = None
        controller = self.controller
        post = getattr(controller, 'post_set_video_masked', None)
        if callable(post) and getattr(controller, '_video_masked', False):
            post(False)
            self._trace_gap_mask(reason)

    def _trace_gap_mask(self, reason: str) -> None:
        page = self._studio_page()
        trace = getattr(page, '_studio_trace', None)
        if callable(trace):
            trace('TIMELINE_GAP_MASK_RELEASED', reason=reason,
                  generation=self._playback_clock.generation)

    def enter_timeline_gap(self, project_ms: int, duration_ms: int) -> None:
        """Keep the project clock and caption surface alive without a source."""
        if self._clock_only or getattr(self, '_recovery_blocked', False):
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
        if not self._park_media_for_gap():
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
        self._parked_media_path = ''
        self._gap_mask_release_generation = None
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
        if self.controller and self.controller.running and (
                self._media_attached or getattr(self.controller, '_video_masked', False)):
            post = getattr(self.controller, "post_clear_media", None)
            if callable(post):
                post()
            else:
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

    def unload_project_media(self) -> None:
        """Release project state while retaining the one reusable mpv actor."""
        self._recovery_blocked = False
        self._recovery_owner = None
        self._last_local_retry = None
        self._binding_retry_open = False
        self._recovery_candidate = None
        self._leave_card_alone()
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
        if limited := getattr(self, '_limited_preview_request', None):
            from .canvas_clock import sync_monitor_limit
            sync_monitor_limit(self, limited, limited)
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
        self._retire_media_cache_leases(self.controller)

    def _retire_media_cache_leases(self, controller, *, closing=False):
        from .media_lease_retirement import MediaLeaseRetirement

        owner = getattr(self, "_retiring_media_leases", None)
        if owner is None:
            owner = self._retiring_media_leases = MediaLeaseRetirement()
        leases, self._media_cache_leases = getattr(self, "_media_cache_leases", {}), {}
        owner.submit(controller, leases, closing=closing)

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

    def reload_subtitle(self, ass_path: str, *, before_visibility: bool = False) -> None:
        self._ass_path = ass_path
        if self.controller and self.controller.running:
            self._subtitle_load_attempts = 0
            if before_visibility:
                self._load_subtitle_when_ready(before_visibility=True)
            else:
                self._load_subtitle_when_ready()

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

    def _load_subtitle_when_ready(self, *, before_visibility: bool = False) -> None:
        if not self._ass_path or not Path(self._ass_path).is_file():
            return
        if not self.controller or not self.controller.running:
            return
        self._deferred_scene_ass = None
        if (not before_visibility and isinstance(self.controller, MpvController)
                and not getattr(self, '_native_subtitle_visible', True)
                and getattr(self, '_native_subtitle_visibility_controller', None) is self.controller
                and not self.controller._subtitle_visible
                and self.controller.applied_visual_state()['subtitle']['visible'] is False):
            page = self._studio_page()
            scene = getattr(page, '_caption_scene', None)
            project = getattr(page, 'project', None)
            from ..timeline.studio_caption_timeline import independent_captions
            if (project is not None and getattr(scene, 'active', False)
                    and getattr(scene, 'project', None) is project
                    and not getattr(scene, 'closed', True) and independent_captions(project)):
                # Independent timeline captions are drawn by CaptionScene,
                # including ordinary cues. Attaching a second, invisible ASS
                # on each media change initializes libass on mpv's only IPC
                # channel. Keep the compiled file for native handoff instead.
                self._deferred_scene_ass = (id(project), id(self.controller),
                                            self.controller._subtitle_binding_epoch, self._ass_path)
                trace = getattr(page, '_studio_trace', None)
                if callable(trace):
                    trace('SCENE_ASS_DEFERRED', media_epoch=self.controller._subtitle_binding_epoch)
                return
        try:
            post = getattr(self.controller, "post_subtitle_file", None)
            if callable(post):
                # Rejected asynchronous work means the actor is closing/dead.
                # A synchronous retry here waits on that same unhealthy actor.
                if before_visibility and isinstance(self.controller, MpvController):
                    post(self._ass_path, before_visibility=True)
                else:
                    post(self._ass_path)
            else:
                self.controller.set_subtitle_file(self._ass_path)
        except RuntimeError as exc:
            self.error.emit(str(exc))
