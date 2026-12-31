"""Play, pause and speed: what the user asked for and when the player may start.

Part of ``MpvCanvas`` (see ``studio_video_canvas.py``).
"""

from __future__ import annotations

import time
from ..diagnostics.caller_frames import caller_frames


class CanvasTransportMixin:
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

    def _trace_playback_gate(self, event: str, **fields) -> None:
        page = self._studio_page()
        trace = getattr(page, "_studio_trace", None)
        if callable(trace):
            trace(event, generation=int(self._playback_clock.generation), **fields)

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
        ready = bool(getattr(page,'_original_can_start',lambda:False)() or (callable(self.playback_ready) and self.playback_ready()))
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
        emit('player.intent',module='video_canvas',result='received',project_id=getattr(getattr(page,'project',None),'project_id',None),
             requested_paused=bool(paused),previous_paused=self._paused,startup_state=self._startup_state,
             startup_play_requested=self._startup_play_requested,buffered_pending=self._buffered_play_pending,
             caller_frames=[dict(module=f.module,function=f.function,line=f.line) for f in caller_frames(6, skip=1)])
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
            if self._replace_ended_player():
                self._apply_requested_pause(paused)
                return
            self._enter_playback_source_dead("mpv_process_exited")
            self._startup_play_requested = not bool(paused)
            return
        if self._startup_state != "READY":
            self._startup_play_requested = not bool(paused)
            if self._startup_state == 'RECOVERING':
                # Supersede a queued unpause. Keep the new play intent in
                # the canvas until both video and PCM are ready again.
                from ..playback.studio_mpv import MpvController
                if isinstance(self.controller, MpvController) and self.controller.requested_pause() is not True:
                    self.controller.post_set_paused(True)
            return
        if (not paused and self._paused and callable(self.playback_ready) and not buffers_prepared
                and not getattr(page,'_original_can_start',lambda:False)()):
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
            from ..playback.studio_mpv import MpvController
            if isinstance(self.controller, MpvController):
                self._request_player_recovery('pause_submission_rejected')
                if self._recovery_request is not None:
                    self._apply_requested_pause(paused)
                return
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

    def _replace_ended_player(self) -> bool:
        """An order found the process gone before the page's next look did: the next player gets the order."""
        from ..playback.studio_mpv import MpvController
        return (isinstance(self.controller, MpvController) and bool(self._media_path) and not self._playback_source_dead
                and self._request_player_recovery('mpv_process_exited') and self._recovery_request is not None)

    def set_speed(self, value: float) -> None:
        if not self.controller:
            self._keep_for_recovery(speed=value)
            return
        if not self.controller.running and self._replace_ended_player():
            self._keep_for_recovery(speed=value)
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
        if callable(post):
            if not post(decoder_speed):
                self._request_player_recovery('speed_submission_rejected')
                return
        else:
            self.controller.set_speed(decoder_speed)
        from .canvas_clock import sync_monitor_limit
        sync_monitor_limit(self, float(value), decoder_speed)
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
