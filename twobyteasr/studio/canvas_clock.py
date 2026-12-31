"""The project clock as the canvas sees it: time domains, mappings, the audio clock and position records.

Part of ``MpvCanvas`` (see ``studio_video_canvas.py``).
"""

from __future__ import annotations

import threading
import time
import traceback
from collections.abc import Mapping
from time import perf_counter

from ..timeline.media_time import MediaTimeMapping
from ..playback.playback_clock import PlaybackPositionSnapshot, backward_replay_windows
from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE


# Snapshot sources of an ordinary running/idle clock (not seeks or rebinds).
_STEADY_CLOCK_SOURCES = frozenset(
    {"heartbeat", "visual_tick", "cached_video_frame", "audio_engine_clock",
     # 2026-12-06: mpv's own time-pos notifications during plain playback
     # wrote MEDIA_CLOCK_POSITION + OWNER 1,461 times in 295 s. Seeks and
     # state changes still log at once (``seeking`` / ``state_changed``).
     "property_change", "mpv_property_change", "legacy_property_poll"})


def sync_monitor_limit(canvas, requested, decoder_rate):
    """One effective project rate for picture and audio when the decoder reaches its cap.

    Keep the requested UI choice for the next clip. Do not write this constraint to media.
    """
    factor = getattr(canvas, '_source_rate_multiplier', 1.)
    previous = getattr(canvas, '_limited_preview_request', None)
    limited = abs(requested * factor - decoder_rate) > 1e-8
    if previous is None and not limited:
        return
    canvas._limited_preview_request = requested if limited else None
    page = getattr(canvas, '_studio_page', lambda: None)()
    if page is None or getattr(page, 'video', None) is not canvas:
        return
    actual = decoder_rate / factor if limited else requested
    page._shuttle_speed = actual
    box = getattr(page, 'speed_box', None)
    if box is None:
        return
    from ..i18n import tr
    blocked = box.blockSignals(True)
    try:
        old = getattr(box, '_limit_label', None)
        if old is not None:
            index, text, tip = old
            box.setItemText(index, text)
            box.setToolTip(tip)
            box._limit_label = None
        index = box.findData(requested)
        if limited and index >= 0 and index == box.currentIndex():
            box._limit_label = (index, box.itemText(index), box.toolTip())
            box.setItemText(index, tr('预览 {rate}×*', rate=f'{actual:.3g}'))
            box.setToolTip(tr('所选预览 {wanted}× 与片段速度叠加后超出播放器范围。当前预览 {actual}×，离开该片段后自动恢复。工程和导出速度不变。',
                              wanted=f'{requested:g}', actual=f'{actual:.5g}'))
    finally:
        box.blockSignals(blocked)


class CanvasClockMixin:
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
            seek_completed=True,  # matching transport and a fresh sample from the PCM clock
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
        if self._startup_state == "READY":
            self._binding_retry_open = False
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
                if owner_changed or source_changed:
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

    def set_list_shift(self, shift_ms: int) -> None:
        """The loaded edit list shows project time ``t`` at its own time ``t + shift_ms``."""
        self.set_project_time_mapping(enabled=bool(shift_ms), timeline_in_ms=max(0, -shift_ms),
                                      source_in_ms=max(0, shift_ms))

    def move_project_clock(self, delta_ms: float) -> None:
        """An edit moved the film while the player plays on: same picture, other project time."""
        self._playback_clock.shift(delta_ms)
        self._base_time = self._clamp_position(self._base_time + delta_ms / 1000.0)
        self._position_trace_samples.clear()     # a step back here is no replay

    @property
    def clock_domain(self) -> str:
        """Time domain of ``position_changed``: ``project`` or ``source``.

        Derived from the mapping/clock-only state itself, so the page can
        never hold a mode that disagrees with what the canvas publishes
        (2026-12-06 cut/undo loop, see ``playback.transport_coordinator``).
        """
        if self._project_time_mapping_enabled or self._clock_only:
            return "project"
        return "source"

    def _decoder_speed(self, transport_rate):
        return max(0.1, min(8.0, float(transport_rate or 1.0) * getattr(self, '_source_rate_multiplier', 1.0)))

    def set_source_rate_multiplier(self, value):
        """Primary mapped clips: source clock advances at edit rate × UI rate.

        Keep UI/audio transport rate separate; AudioGraph already carries each
        clip's rate, so exposing decoder speed there would apply it twice.
        """
        value=max(.01,float(value or 1.0))
        if abs(value-getattr(self,'_source_rate_multiplier',1.0))<.0001:return
        rate = getattr(self, '_limited_preview_request', None) or self._playback_rate
        position=self.visual_position()
        self._source_rate_multiplier=value
        if self.controller:
            speed=self._decoder_speed(rate)
            post=getattr(self.controller,'post_set_speed',None)
            if callable(post):
                if not post(speed):
                    self._request_player_recovery('speed_submission_rejected')
                    return
            else:
                self.controller.set_speed(speed)
            sync_monitor_limit(self, rate, speed)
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

    def _set_playback_time_domain(self, domain: str) -> None:
        """§6/§7：媒体时间域显式属性化，seek/观测是否过 AVSyncMap 由它决定。"""
        normalized = domain if domain in {"source", "content"} else "source"
        if normalized == getattr(self, "_playback_time_domain", ""):
            return
        self._playback_time_domain = normalized
        page = self._studio_page()
        if page is not None:
            page._studio_trace("PlaybackTimeDomain", domain=normalized)
