"""Seeking and frame stepping, the hold until the target picture is up, and seek latency records.

Part of ``MpvCanvas`` (see ``studio_video_canvas.py``).
"""

from __future__ import annotations

import copy
import math
import time
from collections.abc import Mapping
from ..playback.transport_coordinator import Forwarded, SeekHold
from ..diagnostics.caller_frames import caller_frames
from time import perf_counter

from PySide6.QtCore import Qt, QTimer


class CanvasSeekMixin:
    # The hold's facts live in one object (``transport_coordinator.SeekHold``).
    _seek_hold_active = Forwarded('seek_hold', 'active', SeekHold)
    _seek_hold_entering = Forwarded('seek_hold', 'entering', SeekHold)
    _seek_hold_token = Forwarded('seek_hold', 'token', SeekHold)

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
            playback_rate=self._player_speed(observation),
            paused=True, seeking=False, seek_completed=True, source='frame_step', discontinuity=True,
            presentation_media_ms=self.visual_position()*1000,
            observed_perf_counter_ts=observation.get('observed_perf_counter_ts'))
        if accepted:
            self._last_mpv_time_pos_ms = float(position)*1000
            self._finish_frame_step()
            self._adopt_playback_snapshot(snapshot)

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
            self.seek_hold.begin()
            self._trace_playback_gate("SEEK_HOLD_BEGIN", target_s=round(float(seconds), 3))
            with self.seek_hold.pausing():
                self.set_paused(True)
        self._seek_now(seconds, accurate=accurate, project_ms=project_ms)
        if hold and self.seek_hold.active:
            token = self.seek_hold.token
            # The page moves its playhead and sends the new audio request
            # right after this call; resume (through the gate) after that.
            QTimer.singleShot(0, lambda: self._resume_after_seek_hold(token))

    def begin_caption_seek_hold(self):
        """Preserve play intent while the old complete frame is captured."""
        if not self.playback_intended or self.seek_hold.active:return
        self.seek_hold.begin()
        with self.seek_hold.pausing():self.set_paused(True)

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
        if not self.seek_hold.current(token):
            return
        self.set_paused(False)

    def _end_seek_hold(self, *, resumed: bool) -> None:
        if not self.seek_hold.active:
            return
        held_ms = self.seek_hold.end()
        fields = {}
        if not resumed:
            fields["caller"] = [str(frame) for frame in caller_frames(7, skip=2)]
        self._trace_playback_gate(
            "SEEK_HOLD_END", resumed=bool(resumed),
            held_ms=round(held_ms, 1),
            **fields)
        if not resumed:
            # The page skipped its pause side effects for the internal hold;
            # run them now that the pause is real (user pause or timeout).
            self.playback_state_changed.emit(True)

    def _wake_on_seek_frame(self) -> None:
        """The first picture of the new place wakes the UI instead of waiting for its next look."""
        from ..playback.studio_mpv import MpvController
        if not isinstance(self.controller, MpvController):
            return
        import weakref
        canvas = weakref.ref(self)

        def notify(controller, generation):
            owner = canvas()
            if owner is not None:
                owner._seek_frame_ready.emit(controller, generation)
        self.controller._seek_frame_ready = notify

    def _player_target(self, target: float, project_ms: int | None, source: str | None = None) -> float:
        """Adjust only the decoder's seek. Keep the transport and audio clocks at the edit."""
        from ..playback.studio_mpv import LANDS_EARLY_S, MpvController
        if target <= 0 or project_ms is None or not isinstance(self.controller, MpvController):
            return target
        page = self._studio_page()
        project = getattr(page, 'project', None)
        if project is None:
            return target
        from ..timeline.studio_edit_sequence import runtime_of
        runtime = runtime_of(project)
        piece = runtime.segment_at(int(project_ms))
        if piece is None:
            return target
        path = str(self._media_path if source is None else source)
        if path.lower().endswith('.edl'):
            # An exact mpv seek accepts frames just before its target. Only a
            # list has a different piece in this interval. Its clock can have
            # a constant offset from the edited project while a list is reused.
            inside = (int(project_ms) - piece.timeline_in_ms) / 1000
            from ..timeline.studio_sequence_mapper import EDL_EDGE_MS
            correction = LANDS_EARLY_S + EDL_EDGE_MS / 1000 - inside
            remaining = (piece.timeline_out_ms - int(project_ms)) / 1000
            if piece.timeline_in_ms > 0 and 0 < correction < remaining:
                return target + correction
            return target
        if getattr(page, '_playback_mode', None) != 'mapped':
            return target
        return page._recording_seek_target(runtime, piece, path, target)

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
        if not self.controller and self._recovery_request is not None and math.isfinite(float(seconds)):
            mapped = project_ms is not None and self._project_time_mapping_enabled
            self._keep_for_recovery(clock_seconds=max(0., project_ms / 1000. if mapped else float(seconds)))
            return
        if not self.controller or getattr(self, '_recovery_blocked', False):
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
        from ..playback.studio_mpv import NO_END, MpvController
        page = self._studio_page()
        if isinstance(self.controller, MpvController):
            self.controller.transport.timeline(getattr(page, 'project', None))
            self._playback_clock.advance_generation_to(self.controller.source_epoch)
        # Capture a matching presentation interval while the current generation
        # still owns it. begin_seek invalidates the old frame witness.
        decoder_target = self._player_target(target, project_ms) if accurate else target
        snapshot = self._playback_clock.begin_seek(clock_ms)
        prepare_tail = getattr(page, '_prepare_audio_tail_seek', None)
        if callable(prepare_tail):
            prepare_tail(content_seconds, project_ms if project_ms is not None else round(clock_ms))
        self._wake_on_seek_frame()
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
                if self._seek_hold_active and cut and cut[0] is self.controller:
                    # With the seek, never after it: behind the old end the player stands at that end, and
                    # what was cut out of the film played on from there (2026-12-25).
                    extra['source_out_ms'] = cut[1][2] if cut[1] else NO_END
                posted = bool(post(
                    decoder_target,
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
            if isinstance(self.controller, MpvController):
                self._request_player_recovery('seek_submission_rejected')
                return
            self.controller.seek(target, accurate=accurate)
        self.mark_seek_stage("T3_seek_command_posted", accurate=bool(accurate))
