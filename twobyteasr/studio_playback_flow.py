"""Playback flow: position tracking, seeks, play/pause, volume/speed,
and visual route preparation for Subtitle Studio."""

from __future__ import annotations

from collections.abc import Mapping
from PySide6.QtCore import QTimer, Qt
from .studio_edit_sequence import (sequence_of, timeline_duration_ms)
from .studio_helpers import _format_ms, format_timeline_timecode
from .studio_sequence_mapper import (source_to_timeline, timeline_to_source)
from .studio_widgets import _icon
from .style_recipe import (recipe_payload_for_style, route_recipe)
from .visual_runtime import VisualOwner

class StudioPlaybackFlowMixin:
    """Feature-domain mixin; host class provides widgets and state."""

    def _position_changed(self, seconds: float, *, defer_follow: bool = False, _bypass_throttle: bool = False) -> None:
        if getattr(self, "_defer_next_video_position_follow", False):
            defer_follow = True
            self._defer_next_video_position_follow = False
        clock = getattr(self.video, "_playback_clock", None)
        # 2026-09-02（倍速卡顿二段根治）：播放期 UI 播头更新改为"常驻 20ms
        # 刷新定时器取最新位置"。此前 singleShot(20)+16ms 信号源形成 10/32ms
        # 拍频（实测 stdev≈12ms），2~4 倍速下播头步长忽大忽小=一卡一卡。
        # 定时器在播放期间持续运行，节流分支只写 pending；暂停后某次
        # flush 发现无新位置即自行停表。精确 seek 挂起与暂停态不节流。
        if (
            not _bypass_throttle
            and clock is not None
            and not getattr(clock, "exact_seek_pending", False)
            and not bool(getattr(self.video, "_paused", True))
        ):
            self._playhead_ui_pending = (seconds, defer_follow)
            timer = self._ensure_playhead_flush_timer()
            if timer is not None and not timer.isActive():
                timer.start()
            return
        # An unthrottled update is always fresher than anything queued.
        self._playhead_ui_pending = None
        playback_mode = getattr(self, "_playback_mode", "source")
        if clock is not None and getattr(clock, "exact_seek_pending", False):
            target = getattr(clock, "_seek_target_ms", None)
            if target is not None:
                display_ms = int(target)
                if playback_mode == "mapped" and self.project:
                    # The seek target is SOURCE time on the primary route;
                    # the playhead displays timeline time.
                    pending_map = source_to_timeline(
                        sequence_of(self.project), display_ms,
                    )
                    if pending_map is not None:
                        display_ms = pending_map.timeline_ms
                self._apply_project_playhead(display_ms, defer_follow=defer_follow)
                return
        milliseconds = round(float(seconds) * 1000)
        if playback_mode == "mapped" and self.project:
            sequence = sequence_of(self.project)
            mapped = source_to_timeline(sequence, milliseconds)
            if mapped is None:
                from .studio_sequence_mapper import next_segment_after_source
                nxt = next_segment_after_source(sequence, milliseconds)
                if nxt is not None:
                    if self.video.controller:
                        try:
                            self.video.seek(nxt.source_in_ms / 1000.0, accurate=True)
                        except RuntimeError:
                            pass
                    return
                # Past the last retained segment: the timeline has ended even
                # though the source file would keep playing its deleted tail.
                if (
                    sequence.segments
                    and self.video.controller
                    and not bool(getattr(self.video, "_paused", True))
                ):
                    try:
                        self.video.set_paused(True)
                        self.video._set_eof(True)
                        self._sync_play_button(True)
                        self._apply_project_playhead(int(sequence.timeline_duration_ms))
                    except RuntimeError:
                        pass
                return
            milliseconds = mapped.timeline_ms
        self._apply_project_playhead(milliseconds, defer_follow=defer_follow)

    def _ensure_playhead_flush_timer(self):
        timer = getattr(self, "_playhead_flush_timer", None)
        if timer is not None:
            return timer
        try:
            timer = QTimer(self)
            timer.setInterval(16)
            timer.setTimerType(Qt.TimerType.PreciseTimer)
            timer.timeout.connect(lambda: self._flush_pending_playhead())
            self._playhead_flush_timer = timer
            return timer
        except RuntimeError:
            return None

    def _flush_pending_playhead(self) -> None:
        pending = getattr(self, "_playhead_ui_pending", None)
        self._playhead_ui_pending = None
        if pending is None:
            # No fresh position since the last flush: the producer (visual
            # tick) stopped — paused or EOF. Disarm until playback resumes.
            timer = getattr(self, "_playhead_flush_timer", None)
            if timer is not None and timer.isActive():
                timer.stop()
            return
        import time as _time

        self._playhead_ui_last_ts = _time.monotonic()
        seconds, defer_follow = pending
        clock=getattr(self.video,'_playback_clock',None)
        if clock is not None and not self.video._paused and not clock.exact_seek_pending:
            # The GUI can be busy switching a cue. Its queued position is then
            # old, while the independent follower has already extrapolated
            # past it. Sample the same Clock now instead of resetting demand
            # to that old position with a fresh timestamp.
            seconds=clock.sample_presentation(source='ui_flush').presentation_media_ms/1000.
        self._position_changed(seconds, defer_follow=defer_follow, _bypass_throttle=True)

    def _apply_project_playhead(self, milliseconds: int, *, defer_follow: bool = False) -> None:
        milliseconds = max(0, int(milliseconds))
        preview = self._activate_multitrack_preview(milliseconds)
        if preview is not None:
            target, switched = preview
            if switched:
                try:
                    if not bool(target.get("switch_seek_posted")):
                        self.video.seek(
                            int(target["source_ms"]) / 1000.0,
                            accurate=True,
                            project_ms=milliseconds,
                        )
                    self.video.set_paused(bool(getattr(self.video, "_paused", True)))
                except RuntimeError:
                    pass
        if hasattr(self, "advanced_cue_overlay") and self.advanced_cue_overlay.isVisible():
            self.advanced_cue_overlay.sync_time(
                milliseconds, paused=bool(getattr(self.video, "_paused", True)),
            )
        self.position_label.setText(format_timeline_timecode(milliseconds))
        timecode_input = getattr(self, "timecode_input", None)
        if timecode_input is not None and not timecode_input.hasFocus():
            timecode_input.setText(format_timeline_timecode(milliseconds))
        self.timeline.set_playhead(milliseconds)
        deferred_follow = bool(
            defer_follow
            and self.project
            and not self._review_mode
            and self.follow_playhead_toggle.isChecked()
            and not self._editing_has_focus()
        )
        self._activate_selected_advanced_if_needed()
        self.ensure_active_subtitle_renderer(
            reason="seek_playhead" if deferred_follow else "playhead",
        )
        if self._loop_enabled and self._loop_region_ms and milliseconds >= self._loop_region_ms[1]:
            self._seek(self._loop_region_ms[0] / 1000.0)
            return
        if (self.follow_playhead_toggle.isChecked() and not self._editing_has_focus()
                and not getattr(self.timeline, '_scrub_drag', False)
                and not getattr(self.timeline, '_pan_drag', None)):
            self.timeline.reveal_playhead(milliseconds)
        duration = timeline_duration_ms(self.project) if self.project else 0
        self._sync_timeline_duration_label(duration)
        if duration and not self.position_slider.isSliderDown():
            self.position_slider.setValue(round(milliseconds * 1000 / duration))
        if (
            self.project
            and not self._review_mode
            and self.follow_playhead_toggle.isChecked()
            and not self._editing_has_focus()
        ):
            if deferred_follow:
                QTimer.singleShot(
                    16,
                    lambda value=milliseconds: self._finish_deferred_seek_feedback(value),
                )
            else:
                self._follow_playhead_selection(milliseconds)

    def _sync_timeline_duration_label(self, duration_ms: int) -> None:
        """播放头 tick 上的廉价同步：文本变化才 setText。

        总时长用去毫秒短形态（hh:mm:ss / mm:ss）：当前时间已带毫秒，总时长
        只需定位参照，紧凑排版把传输条占用压到最小（窄窗口友好）。
        """
        label = getattr(self, "timeline_duration_label", None)
        if label is None:
            return
        try:
            if int(getattr(self, "_timeline_duration_label_ms", -1)) == int(duration_ms):
                return
        except (AttributeError, ValueError):
            pass
        self._timeline_duration_label_ms = int(duration_ms)
        if duration_ms <= 0:
            label.setText("")
            return
        seconds = int(duration_ms) // 1000
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        text = f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
        label.setText(f"/ {text}")

    def _finish_deferred_seek_feedback(self, milliseconds: int) -> None:
        if (getattr(self, '_timeline_scrub_active', False)
                or abs(milliseconds - self.timeline.playhead_ms) > 1):
            return
        previous = self.selected_cue_id
        self._follow_playhead_selection(milliseconds)
        # A changed selection already performs both calls through the cue
        # controller. Preserve renderer repair when the cue stayed selected.
        if self.selected_cue_id == previous:
            self._activate_selected_advanced_if_needed()
            self.ensure_active_subtitle_renderer(reason="deferred_seek")

    def _follow_playhead_selection(self, milliseconds: int) -> None:
        if not self.project or self._review_mode or not self.follow_playhead_toggle.isChecked():
            return
        if getattr(self.timeline, "selected_video_clip_id", ""):
            # Playback follow may move the playhead after a video-lane click,
            # but it must not steal the active selection domain from V2/V3.
            return
        runtime = self.session.runtime
        candidates = list(runtime.cues_at(milliseconds)) if runtime else [
            cue for cue in self.project.cues
            if cue.start_ms <= milliseconds < cue.end_ms
        ]
        candidates = [
            cue for cue in candidates
            if self._subtitle_track_visibility.get(cue.speaker_id, True)
            and cue.speaker_id not in getattr(self.timeline, "hidden_speakers", set())
        ]
        # Manual-selection lock: after the user clicks another cue, playback
        # follow must not steal the selection back. The lock clears when the
        # selected cue is under the playhead again, the user re-enables the
        # follow toggle, or an explicit seek happens.
        if getattr(self, "_manual_selection_hold", False):
            if any(cue.id == self.selected_cue_id for cue in candidates):
                self._manual_selection_hold = False
            else:
                return
        active = None
        current = next((cue for cue in candidates if cue.id == self.selected_cue_id), None)
        if current:
            active = current
        elif self.selected_cue_id:
            previous = self._cue_lookup.get(self.selected_cue_id)
            if previous:
                active = next((cue for cue in candidates if cue.speaker_id == previous.speaker_id), None)
        if active is None and candidates:
            active = min(
                candidates,
                key=lambda cue: (
                    abs(cue.start_ms - milliseconds), cue.end_ms - cue.start_ms,
                ),
            )
        if active and active.id != self.selected_cue_id:
            playing = not bool(getattr(self.video, "_paused", True)) or getattr(self, '_timeline_scrub_active', False)
            self.select_cue(active.id, hydrate=not playing)

    def _timeline_cue_clicked(self, cue_id: str) -> None:
        """Manual cue click: lock follow-out until re-aligned with playback."""
        self._manual_selection_hold = True
        self.select_cue(cue_id)

    def _follow_toggle_changed(self, checked: bool) -> None:
        if checked:
            self._manual_selection_hold = False

    def _slider_seek(self, value: int) -> None:
        if self.project:
            duration = timeline_duration_ms(self.project)
            if duration:
                self._seek(value * duration / 1_000_000)

    def _seek(self, seconds: float, *, accurate: bool = True) -> None:
        self._manual_selection_hold = False
        if getattr(self, "_empty_playback_state", False) or not self.video.controller:
            return
        timeline_ms = round(seconds * 1000)
        visual_expectation = self._prepare_visual_route_for_time(timeline_ms)
        try:
            from .clip_time_mapper import ClipTimeTrace, record_clip_time_trace

            preview = self._activate_multitrack_preview(timeline_ms)
            source_seconds = seconds
            if preview is not None:
                target, _switched = preview
                source_seconds = int(target["source_ms"]) / 1000.0
                record_clip_time_trace(
                    ClipTimeTrace(
                        project_target_ms=int(timeline_ms),
                        clip_id=str(target.get("clip_id") or ""),
                        track_id=str(target.get("track_id") or ""),
                        timeline_in_ms=int(target.get("timeline_in_ms") or 0),
                        source_in_ms=int(target.get("source_in_ms") or 0),
                        playback_rate=float(target.get("playback_rate") or 1.0),
                        computed_source_ms=int(target["source_ms"]),
                        decoder_requested_ms=int(target["source_ms"]),
                        decoder_reported_ms=None,
                        frame_pts_ms=None,
                        presentation_ms=int(timeline_ms),
                        generation=int(getattr(self.video, "_playback_clock", None).generation or 0)
                        if getattr(self.video, "_playback_clock", None)
                        else 0,
                        reason="project_seek",
                    )
                )
            elif getattr(self, "_playback_mode", "source") == "mapped" and self.project:
                mapped = timeline_to_source(sequence_of(self.project), timeline_ms)
                if mapped is not None:
                    source_seconds = mapped.source_ms / 1000.0
            self._defer_next_video_position_follow = True
            self.video.seek(source_seconds, accurate=accurate, project_ms=timeline_ms)
            self.video.set_seek_visual_expectation(visual_expectation)
            self._schedule_seek_trace_settlement()
            if self._defer_next_video_position_follow:
                self._defer_next_video_position_follow = False
                self._apply_project_playhead(timeline_ms, defer_follow=True)
        except RuntimeError as exc:
            self._defer_next_video_position_follow = False
            self._show_video_error(str(exc))

    def _schedule_seek_trace_settlement(self, attempt: int = 0) -> None:
        trace = getattr(self.video, "_active_seek_trace", None)
        if not isinstance(trace, dict):
            return
        generation = int(trace.get("generation", -1))
        if self._close_requested:
            self.video._expire_seek_trace(generation, reason="page closing")
            return
        if attempt > 0:
            observed = self.subtitle_visibility_trace(reason="seek_t8_probe")
            expectation = trace.get("visual_expectation")
            expected = dict(expectation) if isinstance(expectation, Mapping) else {}
            expected_cue_id = str(expected.get("cue_id") or "")
            expected_route = str(expected.get("renderer_route") or "none")
            owner = str(observed.get("foreground_owner") or "none")
            owner_cue_id = str(observed.get("foreground_owner_cue_id") or "")
            owner_count = int(observed.get("foreground_owner_count") or 0)
            observed_cue_id = str(observed.get("cue_id") or "")
            observed_route = str(observed.get("renderer_route") or "none")
            if not expected_cue_id:
                passed = bool(
                    not observed_cue_id
                    and owner == VisualOwner.NONE.value
                    and not owner_cue_id
                    and owner_count == 0
                )
            elif expected_route == "advanced":
                passed = bool(
                    observed_cue_id == expected_cue_id
                    and observed_route == "advanced"
                    and owner in {
                        VisualOwner.ADVANCED_LIVE.value,
                        VisualOwner.ADVANCED_FIDELITY.value,
                    }
                    and owner_cue_id == expected_cue_id
                    and owner_count == 1
                    and bool(observed.get("visible"))
                    and bool(observed.get("advanced_canvas_visible"))
                    and not bool(observed.get("native_overlay_visible"))
                )
            else:
                passed = bool(
                    observed_cue_id == expected_cue_id
                    and observed_route == "native"
                    and owner == VisualOwner.NATIVE.value
                    and owner_cue_id == expected_cue_id
                    and owner_count == 1
                    and bool(observed.get("visible"))
                    and bool(observed.get("native_overlay_visible"))
                    and not bool(observed.get("advanced_canvas_visible"))
                )
            trace["T8_passed"] = passed
            trace["T8_attempts"] = attempt
            trace["T8_expected"] = {
                "cue_id": expected_cue_id,
                "renderer_route": expected_route,
            }
            trace["T8_observed"] = {
                "cue_id": observed_cue_id,
                "renderer_route": observed_route,
                "foreground_owner": owner,
                "foreground_owner_cue_id": owner_cue_id,
                "foreground_owner_count": owner_count,
                "visible": bool(observed.get("visible")),
                "native_overlay_visible": bool(observed.get("native_overlay_visible")),
                "advanced_canvas_visible": bool(observed.get("advanced_canvas_visible")),
            }
            if passed:
                self.video.mark_seek_stage(
                    "T8_active_cue_visual_owner_correct",
                    T8_passed=True,
                )
        if self.video._finish_seek_trace(generation):
            return
        if attempt < 80:
            timer = getattr(self, '_seek_trace_timer', None)
            if timer is None:
                timer = self._seek_trace_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setTimerType(Qt.TimerType.PreciseTimer)
                def settle_current():
                    current, count = self._seek_trace_pending
                    active = getattr(self.video, '_active_seek_trace', None)
                    if isinstance(active, dict) and int(active.get('generation', -2)) == current:
                        self._schedule_seek_trace_settlement(count)
                timer.timeout.connect(settle_current)
            # Reuse one diagnostic timer. Registering a new singleShot lambda
            # for every seek/poll took 25 ms in the real GUI profile and left
            # obsolete generation callbacks behind during rapid scrubbing.
            self._seek_trace_pending = (generation, attempt+1)
            timer.start(25)
        else:
            self.video._expire_seek_trace(
                generation,
                reason="seek settlement exceeded 2000 ms",
            )

    def _prepare_visual_route_for_time(self, milliseconds: int) -> dict[str, object]:
        """Queue Native revocation before a seek can expose an Advanced cue."""
        project = self.project
        if project is None:
            return {"cue_id": "", "renderer_route": "none"}
        target_ms = max(0, int(milliseconds))
        runtime = self.session.runtime
        candidates = list(runtime.cues_at(target_ms)) if runtime else [
            cue for cue in project.cues
            if cue.start_ms <= target_ms < cue.end_ms
        ]
        candidates = [
            cue for cue in candidates
            if self._subtitle_track_visibility.get(cue.speaker_id, True)
            and cue.speaker_id not in getattr(self.timeline, "hidden_speakers", set())
        ]
        selected = next(
            (cue for cue in candidates if cue.id == self.selected_cue_id), None
        )
        cue = selected or min(
            candidates,
            key=lambda item: (
                abs(item.start_ms - target_ms), item.end_ms - item.start_ms
            ),
            default=None,
        )
        payload = (
            recipe_payload_for_style(project.style_recipes, cue.style_id)
            if cue is not None else {}
        )
        canonical_advanced = bool(
            isinstance(payload, Mapping)
            and payload
            and route_recipe(payload).engine == "remotion"
        )
        compositor_promotion = bool(
            cue is not None
            and len(self._multitrack_preview_layers(target_ms)) >= 2
            and not canonical_advanced
        )
        advanced = canonical_advanced or compositor_promotion
        self.video.set_native_subtitle_visible(not advanced)
        self._studio_trace(
            "ROUTE_PREPARE",
            cue_id=cue.id if cue is not None else "",
            target_ms=target_ms,
            route="advanced" if advanced else "native",
            canonical_route="advanced" if canonical_advanced else "native",
            multitrack_foreground_promotion=compositor_promotion,
            native_visible=not advanced,
        )
        return {
            "cue_id": cue.id if cue is not None else "",
            "renderer_route": (
                "advanced" if cue is not None and advanced
                else "native" if cue is not None
                else "none"
            ),
            "target_ms": target_ms,
        }

    def _toggle_playback(self) -> None:
        if getattr(self, "_empty_playback_state", False) or not self.video.controller:
            return
        if getattr(self.video, "_buffered_play_pending", False):
            self.video.set_paused(True)
            self._sync_play_button(True)
            return
        if getattr(self.video, "playback_source_dead", False):
            # mpv/media clock is the playback truth: a dead transport is not
            # "Playing". The play click is the user's revive request.
            revived = bool(self.video.revive_dead_source(paused=False))
            self._sync_play_button(not revived)
            if revived:
                self.save_state.setText("播放已恢复")
                self.video.setToolTip("")
            else:
                self._show_video_error("播放器已停止且自动恢复失败，请重新打开工程。")
            return
        try:
            if self.video.at_eof:
                # Timeline 0, not source 0: a head-trimmed sequence must
                # restart at the first retained frame instead of the deleted
                # head (which would immediately trigger the gap re-seek).
                self._seek(0.0)
                self.video.set_paused(False)
                self._sync_play_button(False)
                return
            paused = bool(self.video.playback_position_snapshot().paused)
            self.video.set_paused(not paused)
            self._sync_play_button(not paused)
        except RuntimeError as exc:
            self._show_video_error(str(exc))

    def _frame_step(self, backwards: bool) -> None:
        if not getattr(self, "_empty_playback_state", False) and self.video.controller:
            self.video.controller.frame_step(backwards)
            self._sync_play_button(True)

    def _sync_play_button(self, paused: bool) -> None:
        if paused and not getattr(self, "_rate_transition", False):
            self._clear_shuttle_rate()
        self.play_button.setIcon(_icon("fa5s.play" if paused else "fa5s.pause"))

    def _playback_buffers_ready(self) -> bool:
        if not self.audio_engine.ready_for_playback():
            return False
        scene = getattr(self, "video_compositor", None)
        if scene is not None:
            layers = list(scene._layers)
            if scene._composes_base and scene._base_layer:
                layers.append(scene._base_layer)
            for layer in layers:
                source = scene._players.get(str(layer.get("clip_id")))
                if source is not None and (source.image.isNull() or abs(source.pts_ms-int(layer["source_ms"])) > 100):
                    if source.performance_snapshot().get("state") not in {"FAILED", "EOF"}:
                        return False
        return True

    def _playback_state_changed(self, paused: bool) -> None:
        thumbnails = getattr(getattr(self, 'timeline', None), '_thumbnails', None)
        if callable(getattr(thumbnails, 'set_paused', None)):
            thumbnails.set_paused(not paused)
        self._sync_play_button(paused)
        self._resource_governor.set_playback(not paused)
        if paused and self.selected_cue_id:
            # Playback-follow selections run hydration-free; restore the full
            # editor/inspector state for the cue under the playhead on pause.
            self.select_cue(self.selected_cue_id)
        if self.project and hasattr(self, "timeline"):
            self._sync_video_compositor(int(self.timeline.playhead_ms))
        cue = self._renderer_cue_at_playhead() if self.project else None
        payload = (
            self.project.style_recipes.get(cue.style_id, {})
            if self.project and cue is not None
            else {}
        )
        graph = payload.get("visualGraph") if isinstance(payload, Mapping) else {}
        if isinstance(graph, Mapping) and graph:
            if paused:
                # A paused graph may use Remotion, but it must represent the
                # current cue-local frame rather than the historical 300ms
                # thumbnail. Playback keeps the continuously sampled LIVE
                # compositor as foreground owner.
                self._queue_advanced_preview(payload, delay_ms=0)
            else:
                snapshot = getattr(self, "_advanced_preview_snapshot", None)
                identity = self._advanced_preview_state.identity
                if (
                    snapshot is not None
                    and identity is not None
                    and snapshot.cue_id == cue.id
                ):
                    self._publish_advanced_live(snapshot, identity)
        self.ensure_active_subtitle_renderer(reason="playback_state")

    def _jump(self, seconds: float) -> None:
        if not self.video.controller:
            return
        try:
            current = self.video.visual_position()
            target = max(0.0, current + seconds)
            route_ms = round(target * 1000)
            if getattr(self, "_playback_mode", "source") == "mapped" and self.project:
                # visual_position() is source-domain; the visual route prep
                # expects a timeline position. Translate before preparing.
                mapped = source_to_timeline(sequence_of(self.project), route_ms)
                route_ms = (
                    mapped.timeline_ms if mapped is not None
                    else int(self.timeline.playhead_ms)
                )
            self._prepare_visual_route_for_time(route_ms)
            self.video.seek(target, accurate=True)
        except (RuntimeError, TypeError, ValueError) as exc:
            self._show_video_error(str(exc))

    def _toggle_fullscreen(self) -> None:
        window = self.window()
        if window.isFullScreen():
            window.showNormal()
        else:
            window.showFullScreen()

    def _set_volume(self, value: int) -> None:
        controller = self.video.controller
        if controller is None:
            return
        self._active_video_preview_volume = None
        self._apply_active_video_track_volume(self._active_video_preview_track_id)
        if self.project:
            self._sync_video_compositor(int(self.timeline.playhead_ms))

    def _set_speed(self, value: float) -> None:
        """An explicit dropdown choice persists across ordinary pauses."""
        self._manual_playback_rate = float(value)
        self._shuttle_rate = None
        self._apply_transport_rate(value)

    def _apply_transport_rate(self, value: float, *, resume_playback=True) -> None:
        # Internal pause/resume during a rate change is not a user pause.
        # Keep video Clock, the audio graph transport and the dropdown in the
        # same synchronous transition, through their existing public owners.
        prior_transition = getattr(self, "_rate_transition", False)
        self._rate_transition = True
        try:
            resume = bool(resume_playback and self.video.controller and not getattr(self.video, "_paused", True))
            if resume:
                self.video.set_paused(True)
            self._shuttle_speed = float(value)  # compatibility: effective transport rate
            if hasattr(self, "speed_box"):
                index = self.speed_box.findData(float(value))
                if index >= 0 and index != self.speed_box.currentIndex():
                    self.speed_box.blockSignals(True)
                    self.speed_box.setCurrentIndex(index)
                    self.speed_box.blockSignals(False)
            if self.video.controller:
                self.video.set_speed(value)
            if self.project:
                self._sync_video_compositor(int(self.timeline.playhead_ms))
            if resume:
                self.video.set_paused(False)
        finally:
            self._rate_transition = prior_transition

    def _clear_shuttle_rate(self) -> None:
        if getattr(self, "_shuttle_rate", None) is None:
            return
        self._shuttle_rate = None
        self._apply_transport_rate(1.0, resume_playback=False)

    def _shuttle(self, direction: int) -> None:
        if not self.video.controller:
            return
        reverse_timer = getattr(self, "_reverse_timer", None)
        if reverse_timer is None:
            reverse_timer = QTimer(self)
            reverse_timer.setInterval(42)
            reverse_timer.timeout.connect(lambda: self._frame_step(True))
            self._reverse_timer = reverse_timer
        reverse_timer.stop()
        try:
            if direction < 0:
                self.video.set_paused(True)
                self._sync_play_button(True)
                reverse_timer.start()
            elif direction == 0:
                self.video.set_paused(True)
                self._set_speed(1.0)
                self._sync_play_button(True)
            else:
                current = float(getattr(self, "_shuttle_rate", 0.0) or 0.0)
                speed = 1.0 if current not in (1.0, 2.0, 4.0) else current * 2.0
                self._shuttle_rate = min(8.0, speed)
                self._apply_transport_rate(self._shuttle_rate)
                self.video.set_paused(False)
                self._sync_play_button(False)
        except RuntimeError as exc:
            self._show_video_error(str(exc))

    def _show_video_error(self, message: str) -> None:
        self.save_state.setText("视频预览不可用")
        self.video.setToolTip(message)
