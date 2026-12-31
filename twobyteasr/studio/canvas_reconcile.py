"""Following the player while it runs: the display tick, mpv's observed position, end of media and dropped-frame figures.

Part of ``MpvCanvas`` (see ``studio_video_canvas.py``).
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from time import perf_counter

from PySide6.QtCore import QTimer

from ..playback.studio_mpv import MpvController


def _embedded_reload_landed(canvas):
    """Is the new picture from this exact binding, rather than the failed one?"""
    controller = canvas.controller
    generation = canvas._playback_clock.generation
    return (controller.source_epoch == generation
            and controller.applied_seek_state().get('generation') == generation
            and controller.owns_video_picture(canvas._media_path)
            and controller.source_alive())


class CanvasReconcileMixin:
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

    def _player_speed(self, observation) -> float:
        """The speed on its way to the player counts, not the one an older sample was taken at."""
        current = getattr(self.controller, 'current_speed', None)
        return current() if callable(current) else float(observation.get('playback_rate', self._playback_rate))

    def _hold_unsent_seek(self) -> None:
        # Nor may a place of the last film end the wait for the next one: paused, every later right place is
        # refused as a step back, and an edit at the playhead goes somewhere the picture is not.
        if (self._playback_clock.exact_seek_pending and isinstance(self.controller, MpvController)
                and (self.controller.transport.waiting('seek') or not self.controller.shows_wanted_file())):
            self._playback_clock.seek_not_sent_yet()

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
        if int(observation.get('source_generation', 0)) != self._playback_clock.generation:
            return
        properties = getattr(self.controller, 'observed_properties', lambda: {})()
        if (not self._playback_clock.exact_seek_pending and properties.get('eof-reached')
                and self._offer_project_eof()):
            return
        self._hold_unsent_seek()
        previous=self._playback_clock.snapshot()
        sequence=int(observation.get('actor_sequence',0))
        generation=int(observation.get('source_generation',0))
        if generation==previous.source_generation and sequence<=previous.actor_sequence:return
        snapshot,accepted,_=self._playback_clock.observe(
            self._source_position_to_project_ms(float(observation['position'])),
            source_generation=generation,actor_sequence=sequence,
            observed_monotonic_ts=float(observation['observed_monotonic_ts']),
            playback_rate=self._player_speed(observation),
            paused=bool(observation.get('paused',self._paused)),seeking=bool(observation.get('seeking',False)),
            seek_completed=bool(observation.get('seek_completed',False)),
            source='cached_video_frame',presentation_media_ms=self.visual_position()*1000.,align_forward=True,
            observed_perf_counter_ts=observation.get('observed_perf_counter_ts'))
        if accepted:
            self._last_mpv_time_pos_ms=float(observation['position'])*1000.
            self._adopt_playback_snapshot(snapshot,emit=False)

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
        if getattr(self, '_recovery_blocked', False):
            return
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
        terminal_hold = (self._eof_reached and self._paused
                         and (self._startup_state == 'READY' or self._clock_only))
        if terminal_hold and (self._clock_only or not self._playback_clock.exact_seek_pending):
            # Preserve the project's closed cursor after its last legal image
            # arrived. A W/delete can have a final seek still in flight.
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
        # Foreground activation can run before the cold-start worker emits
        # its controller. Only that load's live request owns this empty slot.
        pending = getattr(self, '_initial_player_request', None)
        if self.controller is None and pending and self._startup_state == 'MEDIA_OPENING':
            intent = pending['intent']
            if (intent['generation'] == self._load_generation
                    and intent['project'] is getattr(page, 'project', None)
                    and intent['path'] == self._media_path):
                if time.monotonic() >= pending['deadline']:
                    self._initial_player_request = None
                    self._fail_player_recovery('播放器初始化超时。请重试或返回工程库。')
                return
        if not self.controller or not self.controller.running:
            if self._media_path and isinstance(self.controller, MpvController):
                self._request_player_recovery('mpv_process_exited')
                return
            self._enter_playback_source_dead("mpv_process_exited")
            return
        if isinstance(self.controller, MpvController):
            self.controller.transport.timeline(getattr(page, 'project', None))
            expired = self.controller.transport.check_deadlines()
            status = self.controller.actor_status()
            if (status.get('recovery_exhausted') or not status.get('thread_alive')
                    or getattr(self.controller, '_needs_media_reload', False)):
                self._request_player_recovery('mpv_transport_stalled')
                return
            if self._watch_waiting(status):
                return
            if status.get('degraded'):
                self.controller.transport.recovering()
                if self._startup_state == 'READY':
                    self._startup_play_requested = self.playback_intended
                    self._set_startup_state('RECOVERING')
                    self._set_interpolation_base(self._base_time, paused=True, reason='transport_hold')
                return
            if expired is not None:
                self._reconcile_expired_command(expired, status)
                return
            failure = getattr(self.controller, '_last_media_failure', None)
            if failure and failure['media_epoch'] == self.controller._subtitle_binding_epoch:
                if getattr(getattr(page, '_cut_preview', None), 'recover_original', lambda: False)():
                    return
                self._fail_player_recovery('媒体读取失败，播放器无法解码当前素材。请重新定位或检查素材文件。', player=False)
                return
            failure = getattr(self.controller, '_last_async_failure', None)
            if (failure and failure['media_epoch'] == self.controller._subtitle_binding_epoch
                    and failure['command_id'] == 'loadfile' and failure['category'] == 'command_rejected'):
                if getattr(getattr(page, '_cut_preview', None), 'recover_original', lambda: False)():
                    return
                self._fail_player_recovery('媒体加载命令失败。请检查素材是否存在并可读取。', player=False)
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
                speed = self._player_speed({'playback_rate': snapshot.get("speed") or self._playback_rate})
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
                # At a demux boundary mpv may revoke video-frame-info
                # while its last seek witness remains valid.
                if (page is not None and current_frame['ready'] and authorized_picture
                        and isinstance(frame_info, Mapping)):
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
                if frame_ready:
                    self._graphics_picture_ready()
            audio_ready = bool(
                not self._media_has_video
                and value is not None
                and not idle_active
                and (not eof_reached or self._startup_state != 'READY')  # opened at its very end
            )
            startup_ready = audio_ready or frame_ready
            if isinstance(self.controller, MpvController):
                self.controller.transport.observed(paused, ready=startup_ready and not seeking and not idle_active)
            if self._startup_state != "READY" and value is not None and not idle_active:
                if self._startup_state == "MEDIA_OPENING":
                    self._set_startup_state("CLOCK_SYNCING")
                if startup_ready:
                    if (getattr(self, '_playback_source_dead', False)
                            and getattr(self.controller, 'backend', '') in ('qt-video-sink', 'diagnostic-video-memory')):
                        # Retrying a live embedded controller keeps the same
                        # project owner. There is no new mpv actor to clear
                        # the dead flag before the queued Play is consumed.
                        if seeking or not frame_ready or not _embedded_reload_landed(self):
                            return
                        self._playback_source_dead = False
                        self._recovery_untold = True
                    play_requested = self._startup_play_requested
                    paused = True
                    self._set_startup_state("READY", media_clock_seconds=float(value))
                    if self._recovery_untold and page is not None and hasattr(page, 'save_state'):
                        self._recovery_untold = False
                        page.save_state.setText('播放器已恢复')
                        self.setToolTip('')
                    # A frame proves this decoder route. Keep recent attempts
                    # so a player that crashes just after READY cannot spin.
                    self.set_presentation_blocked('player-recovery', False)
                    if play_requested:
                        # Cold-open Play goes through the same PCM/frame gate
                        # as a normal pause→play transition.
                        self._queue_requested_startup_play()
            # Decoder timestamps belong to the current source, whose in-point
            # can be beyond the entire project's duration. Clamp only after
            # mapping to the project clock; otherwise B@102s in a 15s edit is
            # mistaken for EOF and a paused seek can never settle.
            actual = max(0.0, float(value or 0.0))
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
            # A queued EOF/time-pos from the preceding file has no meaning
            # under the new source mapping. Let the seek witness settle first.
            if source_generation != self._playback_clock.generation:
                return
            if self._duration_override > 0:
                self._duration = self._duration_override
            elif duration is not None and not self._playback_clock.exact_seek_pending:
                self._duration = max(0.0, float(duration))
            project_actual_ms = self._source_position_to_project_ms(actual)
            at_end = self._duration > 0 and project_actual_ms >= self._duration*1000 - 1
            if not self._playback_clock.exact_seek_pending and (eof_reached or (at_end and (paused or idle_active))):
                if not self._offer_project_eof():
                    self._set_eof(True)
                return
            if terminal_hold:
                if not paused or seeking:
                    return
            else:
                self._eof_reached = False
            # A target time-pos can arrive before the decoder has a picture.
            # Real mpv witnesses carry the seek epoch; legacy backends expose PTS.
            witnessed = (video_frame_witness(self, settling_seek=True)["ready"] if
                         self._playback_clock.exact_seek_pending else frame_ready) if isinstance(self.controller, MpvController) else (
                frame_ready and self._last_video_frame_pts_ms is not None
                and abs(self._last_video_frame_pts_ms - actual * 1000.) <= 50.)
            frame_boundary = getattr(page, '_frame_step_boundary_target', None) is not None
            self._hold_unsent_seek()
            clock_snapshot, accepted, _reason = self._playback_clock.observe(
                project_actual_ms,
                source_generation=source_generation,
                actor_sequence=actor_sequence,
                observed_monotonic_ts=observed_at,
                playback_rate=speed,
                paused=paused,
                seeking=seeking,
                seek_completed=bool(observation.get('seek_completed') or witnessed or audio_ready),
                source=source,
                discontinuity=frame_boundary,
                decoder_owned=bool(isinstance(self.controller,MpvController)
                                   and getattr(self,'_media_has_video',True)),
                presentation_media_ms=self.visual_position() * 1000.0,
                observed_perf_counter_ts=observation.get('observed_perf_counter_ts'),
            )
            if accepted:
                if terminal_hold:
                    # Acknowledge the last retained picture, not a request
                    # to move the editor's end cursor back to its PTS.
                    self._adopt_playback_snapshot(clock_snapshot, emit=False)
                else:
                    self._adopt_playback_snapshot(clock_snapshot)
            release_generation = self._gap_mask_release_generation
            if (release_generation is not None and not seeking
                    and source_generation >= release_generation
                    and not self._playback_clock.exact_seek_pending):
                self._release_gap_mask(reason='frame')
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
