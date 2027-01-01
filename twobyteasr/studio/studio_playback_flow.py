"""Playback flow: position tracking, seeks, play/pause, volume/speed,
and visual route preparation for Subtitle Studio."""

from __future__ import annotations

from ..diagnostics.studio_events import observed
from ..diagnostics.playback_probe import measured

from collections.abc import Mapping
from threading import Lock
from time import monotonic
from weakref import ref
from PySide6.QtCore import QTimer, Qt, QObject, Signal, Slot
from ..timeline.clip_time_mapper import preview_source_seconds
from ..timeline.studio_edit_sequence import (sequence_of, timeline_duration_ms)
from .studio_helpers import _format_ms, format_timeline_timecode
from ..playback.transport_coordinator import Forwarded, TransportCoordinator, clock_domain_of, transport_of
from ..timeline.studio_sequence_mapper import (source_to_timeline, timeline_to_source)
from .studio_widgets import _icon
from ..caption_style.style_recipe import (recipe_payload_for_style, route_recipe)
from ..rendering.visual_runtime import VisualOwner


def _source_rates(page, path=None):
    """Nominal source rate for tolerances, CFR grid only for direct observations."""
    from ..playback.playback_plan import source_rates
    project = page.project
    active = getattr(page, "_active_video_preview_source_path", "")
    source = (path or active or getattr(page.video, "_media_path", "")
              or getattr(getattr(project, "media", None), "path", ""))
    render = getattr(getattr(page, "_revision_store", None), "render", None)
    return source_rates(project, source, mapping_revision=getattr(render, "mapping_revision", None),
                        asset_id=getattr(page, "_active_video_preview_asset_id", None) if active else None)


def _picture_signature(item):
    return tuple(item.get(k) for k in ('track_id', 'clip_id', 'asset_id', 'source_path',
                                        'source_in_ms', 'source_out_ms'))


def _linear_playing_picture(item, video, point):
    from ..playback.frame_readiness import same_media_path
    if (item.get('mode') != 'primary' or item.get('playback_rate') != 1
            or item.get('transition_active') or item.get('one_frame') or item.get('hold_tail')
            or not same_media_path(item.get('source_path'), video._media_path)):
        return False
    start, end, first, stop, source = (item.get(k) for k in (
        'timeline_in_ms', 'timeline_out_ms', 'source_in_ms', 'source_out_ms', 'source_ms'))
    return (all(type(x) is int for x in (start, end, first, stop, source))
            and start <= point < end and end - start == stop - first
            and source == first + point - start)


def _display_playhead_time(page, milliseconds):
    """Use the logical cursor for both displays, preserving an active timecode edit."""
    text = format_timeline_timecode(milliseconds)
    label = getattr(page, 'position_label', None)
    if label is not None and label.text() != text:
        label.setText(text)
    field = getattr(page, 'timecode_input', None)
    if field is not None and not field.hasFocus() and field.text() != text:
        field.setText(text)


def _retained_preview_ms(plan, position):
    """A closed cursor can name the end. No decoder may sample that endpoint."""
    end = getattr(plan, 'graph_duration_ms', 0)
    if 0 < end <= position and plan.video_at(end - 1):
        return end - 1
    return None


def _terminal_picture_time(controller, target, project_ms, seconds):
    """Keep even the last fraction of a frame when its exact PTS is available."""
    latest = getattr(controller, 'final_sample_start', None)
    end = target.get('source_out_ms')
    if (not callable(latest) or target.get('mode') != 'primary'
            or target.get('timeline_out_ms') != project_ms + 1
            or type(end) is not int or target.get('transition_active') or target.get('one_frame')):
        return seconds
    pts = latest(target.get('source_path'), end)
    if isinstance(pts, (int, float)) and seconds < pts < end / 1000.:
        return pts
    return seconds


def _step_at_edit(page, backwards):
    """Seek directly across a proven boundary, before a raw step can expose a cut."""
    video = page.video
    if (getattr(page, '_playback_mode', None) != 'mapped' or not video._paused
            or not getattr(page, 'project', None)):
        return None
    piece = page._mapped_sequence_segment()
    point = page.timeline.playhead_ms
    if piece is None or not piece.timeline_in_ms <= point < piece.timeline_out_ms:
        return None
    if backwards and point == piece.timeline_in_ms:
        return max(0, point - 1)

    actor = video.controller
    owns = getattr(actor, 'owns_video_picture', None)
    if callable(owns):
        if not owns(piece.source_path):
            return None
        frame = actor.observed_property('video-frame-info') or {}
        generation = video._playback_clock.generation
        if actor.source_epoch != generation or frame.get('generation') != generation:
            return None
        pts, end = frame.get('pts'), frame.get('end')
        position = actor.observed_position().get('position')
    else:
        from ..playback.frame_readiness import same_media_path, video_frame_witness
        witness = video_frame_witness(video)
        if not witness['ready'] or not same_media_path(witness.get('path'), piece.source_path):
            return None
        info = witness.get('frame_info') or {}
        pts, duration = info.get('pts'), info.get('duration')
        if not isinstance(pts, (float, int)) or not isinstance(duration, (float, int)):
            return None
        end = pts + duration
        position = witness.get('position')
    from math import isfinite
    if (not all(isinstance(t, (float, int)) and isfinite(t) for t in (pts, position, end))
            or not 0 <= pts <= position < end):
        return None
    if backwards and pts <= piece.source_in_ms / 1000. < end:
        return max(0, piece.timeline_in_ms - 1)
    if not backwards and pts < piece.source_out_ms / 1000. <= end:
        return piece.timeline_out_ms
    return None


class _CaptionFrameBridge(QObject):
    """At most one GUI notification for the actor's latest observed frame."""
    wake=Signal()

    def __init__(self, page, controller):
        super().__init__(page)
        self.controller=controller
        self._lock=Lock()
        self._latest=None
        self._retired=False
        self.wake.connect(self._deliver)
        weak_bridge=ref(self)
        def notify(observation):
            bridge=weak_bridge()
            if bridge is not None:
                bridge.offer(observation)
        self._notify = notify
        controller._position_observer=notify

    def offer(self, observation):
        with self._lock:
            if self._retired:
                return
            pending=self._latest
            if pending is not None:
                stamp=(observation.get('source_generation',0),observation.get('actor_sequence',0))
                last=(pending.get('source_generation',0),pending.get('actor_sequence',0))
                if stamp >= last:
                    self._latest=observation
                return
            self._latest=observation
        self.wake.emit()

    @Slot()
    def _deliver(self):
        with self._lock:
            observation,self._latest=self._latest,None
        page=self.parent()
        if observation is not None and page is not None and page.video.controller is self.controller:
            page._caption_observation_ready(observation)

    def retire(self):
        with self._lock:
            self._latest=None
            self._retired=True
        if getattr(self.controller, "_position_observer", None) is self._notify:
            self.controller._position_observer = None
        self.controller=None
        self.deleteLater()

class StudioPlaybackFlowMixin:
    # One transport state (``transport_coordinator``); these names read and write it.
    _playback_mode = Forwarded('transport', 'mode', TransportCoordinator)
    _predicted_cut_jump = Forwarded('transport', 'predicted_cut', TransportCoordinator)
    _seek_loop_breaker = Forwarded('transport', 'breaker', TransportCoordinator)

    """Feature-domain mixin; host class provides widgets and state."""

    def _queue_foreground_transport_restore(self):
        if getattr(self, '_close_requested', False) or self.project is None:return
        timer=getattr(self, '_foreground_transport_timer', None)
        if timer is None:
            timer=self._foreground_transport_timer=QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._restore_foreground_transport)
        self._foreground_transport_owner=(id(self.project), self.session.generation)
        if not timer.isActive():timer.start(0)

    def _restore_foreground_transport(self):
        if (getattr(self, '_close_requested', False) or self.project is None or not self.isVisible()
                or getattr(self, '_project_view_state', '') != 'open'
                or self._foreground_transport_owner != (id(self.project), self.session.generation)):
            return
        video=self.video
        # Activation never navigates or reloads media, and never changes the
        # user's play/pause intent. Consume only this controller's cache.
        if not video._navigation_visible or getattr(video, '_recovery_blocked', False):return
        if not video._sync_timer.isActive():video._sync_timer.start()
        if not video._timer.isActive():video._timer.start()
        video._reconcile_position()
        if video.controller is None and not getattr(video, '_clock_only', False):
            # A detached timeline still owns a playhead in project time.
            # Restore its viewport now, before a newly started audio drag.
            # Neither startup nor decoder recovery owns a usable sample.
            if (getattr(self, '_loading_project_media', False)
                    or getattr(video, '_startup_state', 'READY') != 'READY'
                    or getattr(video, '_initial_player_request', None) is not None
                    or getattr(video, '_recovery_request', None) is not None):
                return
            self._playhead_ui_pending = None
            self._apply_project_playhead(self.timeline.playhead_ms)
        else:
            self._playhead_ui_pending = None
            self._position_changed(video.visual_position(), _bypass_throttle=True)
        self.timeline.restore_transport_paint()
        self._studio_trace('FOREGROUND_TRANSPORT_RESTORED',
            generation=video._playback_clock.generation, paused=video._paused,
            timeline_ms=self.timeline.playhead_ms, scrub=self.timeline._scrub_drag,
            last_paint=getattr(self.timeline, '_playhead_paint', None))

    def _invalidate_audio_tail(self):
        self._owned_audio_tail = None
        self._audio_tail_seek_pending = None
        self.video._playback_clock.set_presentation_hold(False)
        self.video.set_external_clock_enabled(bool(self.project is not None
            and not getattr(self, '_close_requested', False)
            and not getattr(self.video, '_media_has_video', True)))

    def _owned_tail_sample(self, *, paused):
        from ..playback.owned_audio_tail import owned_audio_sample
        engine = getattr(self, 'audio_engine', None)
        if engine is None:
            return None
        payload = engine.clock_observation()
        source = str(getattr(self, '_active_video_preview_source_path', ''))
        rate = float(self.video._playback_rate) * float(getattr(self.video, '_source_rate_multiplier', 1.))
        if owned_audio_sample(payload, engine._last_payload,
                generation=self.video._playback_clock.generation,
                session=engine._session_generation, source=source, paused=paused, rate=rate):
            return payload
        return None

    def _begin_audio_tail(self, *, paused=False):
        from ..playback.owned_audio_tail import OwnedAudioTail, audio_pcm_drained
        payload = self._owned_tail_sample(paused=paused)
        if payload is None or (not paused and audio_pcm_drained(payload)):
            return False
        active = str(getattr(self, '_active_video_preview_clip_id', ''))
        clip = next((c for t in self.project.video_tracks for c in t.clips if c.id == active), None)
        if clip is None or int(self.timeline.playhead_ms) >= clip.timeline_out_ms:
            return False
        self._owned_audio_tail = OwnedAudioTail(id(self.project),
            str(self._active_video_preview_key), active, str(self._active_video_preview_source_path),
            self.video._playback_clock.generation, self.audio_engine._session_generation,
            tuple(payload['transport_generation']), int(payload.get('source_generation') or 0),
            clip.timeline_out_ms, paused, float(payload['effective_rate']))
        self._audio_tail_seek_pending = None
        self.video._playback_clock.set_presentation_hold(False)
        self._audio_only_subtitle_active = True
        self.video.set_external_clock_enabled(True)
        self._studio_trace('VIDEO_EOF_AUDIO_TAIL', paused=paused,
            generation=self.video._playback_clock.generation,
            source_ms=payload.get('estimated_source_ms'), clip_id=active)
        return True

    def _prepare_audio_tail_seek(self, source_seconds, project_ms, *, transition=False):
        """A seek beyond the last video frame waits for real, owned audio PCM."""
        receipt = getattr(self, '_owned_audio_tail', None) if transition else None
        payload = self._owned_tail_sample(paused=bool(self.video._paused)) if receipt is not None else None
        if payload is None or not receipt.matches(project=self.project,
                key=str(self._active_video_preview_key), clip=str(self._active_video_preview_clip_id),
                generation=self.video._playback_clock.generation, payload=payload):
            receipt = None
        self._invalidate_audio_tail()
        if getattr(self, '_playback_mode', 'source') == 'cut_preview':
            return
        if self.project is None or not getattr(self.video, '_media_has_video', True):
            return
        from ..media.media_service import GLOBAL_MEDIA_SERVICE
        try:
            metadata = GLOBAL_MEDIA_SERVICE.cached_metadata(self._active_video_preview_source_path)
        except (OSError, RuntimeError, ValueError):
            return
        if metadata is None:
            return
        end = float(metadata.video_stream_end_ms or 0)
        source_ms = float(source_seconds) * 1000
        if not metadata.has_audio or end <= 0 or source_ms < end:
            return
        from ..playback.owned_audio_tail import AudioTailWait
        self._audio_tail_seek_pending = AudioTailWait(id(self.project),
            str(self._active_video_preview_key), str(self._active_video_preview_clip_id),
            str(self._active_video_preview_source_path), self.video._playback_clock.generation,
            self.audio_engine._session_generation,
            float(self.video._playback_rate) * float(getattr(self.video, '_source_rate_multiplier', 1.)),
            int(project_ms), source_ms, receipt)
        import time
        self._audio_tail_seek_started = time.monotonic()
        self.video._playback_clock.set_presentation_hold(True)

    def _refresh_audio_tail_clock(self):
        if self.project is None or getattr(self, '_close_requested', False):
            self._invalidate_audio_tail()
            return False
        pending = getattr(self, '_audio_tail_seek_pending', None)
        if pending is not None:
            if (not self._audio_tail_waiting()
                    or (pending.visual_receipt is not None and not self._audio_tail_visual_active())):
                self._invalidate_audio_tail()
                return False
            self._begin_audio_tail(paused=bool(self.video._paused))
        token = getattr(self, '_owned_audio_tail', None)
        if token is None:
            return False
        payload = self._owned_tail_sample(paused=bool(self.video._paused))
        if payload is None or not token.matches(project=self.project,
                key=str(self._active_video_preview_key), clip=str(self._active_video_preview_clip_id),
                generation=self.video._playback_clock.generation, payload=payload):
            self._invalidate_audio_tail()
            return False
        from ..playback.owned_audio_tail import audio_pcm_drained
        if not self.video._paused and audio_pcm_drained(payload):
            self._studio_trace('VIDEO_AUDIO_TAIL_DRAINED', source_ms=payload.get('estimated_source_ms'))
            self._invalidate_audio_tail()
            self._advance_project_boundary(token.boundary_ms)
            return False
        self._audio_only_subtitle_active = True
        self.video.set_external_clock_enabled(True)
        return True

    def _audio_tail_waiting(self):
        pending = getattr(self, '_audio_tail_seek_pending', None)
        import time
        return bool(pending is not None and self.project is not None
            and not getattr(self, '_close_requested', False)
            and time.monotonic() - self._audio_tail_seek_started <= 10.
            and pending.matches(project=self.project, key=str(self._active_video_preview_key),
                clip=str(self._active_video_preview_clip_id), source=str(self._active_video_preview_source_path),
                generation=self.video._playback_clock.generation, session=self.audio_engine._session_generation,
                rate=float(self.video._playback_rate) * float(getattr(self.video, '_source_rate_multiplier', 1.))))

    def _audio_tail_visual_active(self):
        if getattr(self, '_owned_audio_tail', None) is not None:
            return True
        if not self._audio_tail_waiting():
            return False
        pending = self._audio_tail_seek_pending
        from ..playback.owned_audio_tail import held_video_frame_ready
        controller = self.video.controller
        return bool(pending.may_hold_visual(self.audio_engine._last_payload)
            and held_video_frame_ready(pending.visual_receipt,
                generation=self.video._playback_clock.generation,
                attached=self.video._media_attached, running=controller is not None and controller.running,
                frame=getattr(controller, 'observed_position', lambda:{})(),
                properties=getattr(controller, 'observed_properties', lambda:{})()))

    def _audio_tail_startup_caption_ready(self):
        from ..rendering.caption_scene import active_cues
        from ..playback.owned_audio_tail import tail_caption_publication_ready
        expected = tuple(c.id for c in active_cues(self, self._caption_sample_ms()))
        self._present_caption_scene()
        return tail_caption_publication_ready(getattr(self, '_caption_scene', None),
            project=self.project, generation=self.video._playback_clock.generation,
            expected=expected, publications=getattr(self.video, '_prepared_caption_publications', ()))

    def _finish_project_playback(self):
        if self.video._eof_reached:
            return
        if getattr(self,'_decoder_cut_stop',None):
            self.video.set_paused(True,align_position=False)
        else:
            self.video.set_paused(True)
        # Source duration can differ from the project end. Do not use the
        # canvas' legacy _set_eof(), which reanchors to that source duration.
        self.video._eof_reached = True
        self._sync_play_button(True)

    def _stop_current_cue_loop(self, reason, *, target_ms=None):
        if not getattr(self, '_loop_enabled', False):
            return
        region = self._loop_region_ms
        self._loop_enabled = False
        self._loop_region_ms = None
        self._loop_cue_id = ''
        self._cue_loop_entered = False
        button = getattr(self, 'loop_cue_button', None)
        if button is not None:
            button.setChecked(False)
        self._studio_trace('CUE_LOOP_STOPPED', reason=reason, target_ms=target_ms, region_ms=region)

    def _exit_cue_loop_for_navigation(self, target_ms):
        region = getattr(self, '_loop_region_ms', None)
        if region and not region[0] <= target_ms < region[1]:
            self._stop_current_cue_loop('navigate_outside', target_ms=target_ms)

    def _restart_cue_loop_at(self, milliseconds, *, resume=False):
        # Only real, advancing project-time playback owns a loop boundary.
        # Seek feedback, scrubbing, pause and stale decoder events do not.
        region = getattr(self, '_loop_region_ms', None)
        if (not getattr(self, '_loop_enabled', False) or not region
                or self.video._paused or getattr(self, '_timeline_scrub_active', False)
                or getattr(self, '_dispatching_project_seek', False)
                or getattr(self.video, '_seek_hold_active', False)
                or getattr(self.video, '_seek_hold_entering', False)
                or getattr(getattr(self.video, '_playback_clock', None), 'exact_seek_pending', False)
                or getattr(getattr(self, '_caption_seek_preparation', None), 'pending', None) is not None):
            return False
        if milliseconds < region[1]:
            self._cue_loop_entered = milliseconds >= region[0]
            return False
        if not getattr(self, '_cue_loop_entered', False):
            return False  # A stale position on the far side cannot start a loop.
        self._cue_loop_entered = False
        self._studio_trace('CUE_LOOP_WRAP', boundary_ms=int(milliseconds), region_ms=region)
        self._seek(region[0] / 1000.0)
        if resume:
            self.video.set_paused(False)
        return True

    def _advance_project_boundary(self, boundary_ms):
        end = timeline_duration_ms(self.project)
        point = min(end, max(0, int(boundary_ms)))
        replay = getattr(self, '_review_playback', None)
        if replay is not None and getattr(replay, 'audition', False) and not replay.finished:
            if point >= replay.stop_ms:
                self._complete_bounded_cue_playback(replay)
            elif point < end:
                self._review_seeking = True
                try:
                    self._seek(point / 1000.0, cut_jump=True)
                    self.video.set_paused(False)
                finally:
                    self._review_seeking = False
        elif self._restart_cue_loop_at(point, resume=True):
            return
        elif point < end:
            self._seek(point / 1000.0, cut_jump=True)
            self.video.set_paused(False)
        else:
            self._finish_project_playback()
            self._apply_project_playhead(end)

    def _handle_source_eof(self):
        """A decoder EOF belongs to the active clip, never the whole project."""
        if self.project is None or getattr(self, '_close_requested', False):
            return False
        clock = self.video._playback_clock
        observation = getattr(self.video.controller, 'observed_position', lambda: {})()
        if clock.exact_seek_pending or (observation and int(observation.get('source_generation', -1)) != clock.generation):
            return True  # ignore the previous load/seek's late EOF
        if self.video._paused:
            return True  # EOF must never override an explicit user pause
        if getattr(self, '_playback_mode', 'source') == 'cut_preview':
            kept = getattr(getattr(self, '_cut_preview', None), 'map', None)
            self._advance_project_boundary(kept.until if kept is not None else timeline_duration_ms(self.project))
            return True
        bound = getattr(self, '_decoder_cut_stop', None)
        if (bound and bound[:2] == (id(self.project), id(self.video.controller))
                and observation.get('position') is not None):
            fps, _ = _source_rates(self)
            remaining = bound[2] - 1000 * float(observation['position'])
            segment = self._mapped_sequence_segment()
            picture = max(1000 / float(fps), self._source_frame_ms(segment) if segment is not None else 0) if fps else 0
            if fps and -1 <= remaining <= picture + 1:
                # The stop can cover several contiguous razor pieces. A
                # genuine early source EOF still takes the audio-tail path.
                self._advance_project_boundary(bound[3])
                return True
        if self._audio_tail_waiting():
            return True  # a resumed tail waits for this epoch's unpaused PCM
        resume=getattr(getattr(self,'audio_engine',None),'release_video_wait',None)
        if callable(resume):
            try:
                if resume(generation=clock.generation,source=str(getattr(self,'_active_video_preview_source_path','')),
                          rate=self.video._playback_rate*getattr(self.video,'_source_rate_multiplier',1.)):
                    return True
            except RuntimeError as exc:
                self.video.set_paused(True)
                self._show_video_error(str(exc))
                return True
        if self._refresh_audio_tail_clock() or self._begin_audio_tail():
            return True
        active = getattr(self, '_active_video_preview_clip_id', '')
        clip = next((c for t in self.project.video_tracks for c in t.clips if c.id == active), None)
        boundary = clip.timeline_out_ms if clip else timeline_duration_ms(self.project)
        # A held outgoing frame can report EOF after the actual edit. Never
        # rewind a running project clock to that edit or skip its next clip.
        if clip is not None:
            from ..playback.playback_plan import playback_plan
            window = playback_plan(self.project).window_clips.get(clip.id)
            if window is not None:
                point = int(self.timeline.playhead_ms)
                boundary = max(boundary, min(point, window.timeline_out_ms))
        self._advance_project_boundary(boundary)
        return True

    def _continue_into_contiguous_segment(self, sequence, current, source_ms):
        """Hand playback to the next piece of a razor cut without seeking mpv.

        The decoder is already presenting the next piece's first frames, so
        only the active piece changes. A real jump (deleted range, other file,
        other speed) returns None and keeps the boundary seek.
        """
        from ..timeline.studio_sequence_mapper import contiguous_successor
        segment = current
        while source_ms >= segment.source_out_ms:
            following = contiguous_successor(sequence, segment)
            if following is None:
                return None
            segment = following
        mapped = source_to_timeline(sequence, source_ms, segment=segment)
        if mapped is None:
            return None
        self._active_video_preview_clip_id = segment.id
        self._active_video_preview_source_in_ms = int(segment.source_in_ms)
        self._active_video_preview_timeline_in_ms = int(segment.timeline_in_ms)
        self._contiguous_cut_handoffs = getattr(self, '_contiguous_cut_handoffs', 0) + 1
        self._studio_trace('PLAYBACK_CUT_CONTINUED', from_segment=current.id, to_segment=segment.id,
                           source_ms=int(source_ms), project_ms=int(mapped.timeline_ms))
        return mapped

    # The visual tick reports every 16 ms. Arm the jump when the piece ends
    # within the next few ticks and fire it about one frame early, so the
    # pause reaches mpv while the piece's own last frame is on screen (that
    # frame then stays up during the seek; only ~20 ms of tail audio is cut).
    PREDICTED_CUT_WINDOW_MS = 50
    PREDICTED_CUT_LEAD_MS = 20

    def _arm_predicted_cut_jump(self, sequence, mapped, source_ms):
        """Start a real-jump cut at the predicted out point, not one tick late.

        Without this the jump starts only once the clock has passed the out
        point, i.e. after mpv presented the first frame of the deleted range;
        that deleted frame then stayed frozen on screen for the whole seek.
        Razor cuts (contiguous successor) and the last piece keep their paths.
        """
        from ..timeline.studio_sequence_mapper import contiguous_successor
        runtime = getattr(self.project, '_edit_sequence_runtime', None)
        segment = (runtime.segment_by_id.get(mapped.segment_id)
                   if runtime is not None and runtime.sequence is sequence
                   else next((s for s in sequence.segments if s.id == mapped.segment_id), None))
        clock = self.video._playback_clock
        if (segment is None or clock.exact_seek_pending or not self.video.controller
                or getattr(clock.snapshot(), 'source', '') == 'frame_step'
                or segment.timeline_out_ms >= sequence.timeline_duration_ms):
            return
        rate = max(.01, float(self.video._playback_rate) * float(getattr(self.video, '_source_rate_multiplier', 1.)))
        remaining = (int(segment.source_out_ms) - int(source_ms)) / rate  # wall-clock ms
        if remaining <= 0 or remaining > self.PREDICTED_CUT_WINDOW_MS:
            return
        token = (id(self.project), clock.generation, segment.id)
        if contiguous_successor(sequence, segment) is not None or not transport_of(self).arm_cut(token):
            return
        delay = max(0, round(remaining) - self.PREDICTED_CUT_LEAD_MS)
        QTimer.singleShot(delay, self, lambda: self._fire_predicted_cut_jump(token, segment.timeline_out_ms))

    def _fire_predicted_cut_jump(self, token, boundary_ms):
        if not transport_of(self).take_cut(token):
            return
        video = self.video
        clock = video._playback_clock
        if (self.project is None or getattr(self, '_close_requested', False) or video._paused
                or not video.controller or clock.exact_seek_pending
                or token != (id(self.project), clock.generation, getattr(self, '_active_video_preview_clip_id', ''))
                or getattr(getattr(self, '_caption_seek_preparation', None), 'pending', None) is not None):
            return
        self._studio_trace('PLAYBACK_CUT_PREDICTED', boundary_ms=int(boundary_ms))
        self._advance_project_boundary(boundary_ms)

    def _arm_list_handover(self, milliseconds):
        """Leave an older edit list just before the place where the film differs from it."""
        cut = getattr(self, '_cut_preview', None)
        kept = getattr(cut, 'map', None)
        clock = self.video._playback_clock
        if (kept is None or cut.whole() or clock.exact_seek_pending
                or getattr(self.video, '_seek_hold_active', False)):
            return
        remaining = (kept.until - milliseconds) / max(.01, float(self.video._playback_rate))
        token = (id(self.project), clock.generation, ('list', kept.until, kept.shift))
        if not 0 < remaining <= self.PREDICTED_CUT_WINDOW_MS or not transport_of(self).arm_cut(token):
            return
        QTimer.singleShot(max(0, round(remaining) - self.PREDICTED_CUT_LEAD_MS), self,
                          lambda: self._fire_list_handover(token))

    def _fire_list_handover(self, token):
        if not transport_of(self).take_cut(token):
            return
        clock = self.video._playback_clock
        kept = getattr(getattr(self, '_cut_preview', None), 'map', None)
        if (self.project is None or getattr(self, '_close_requested', False) or self.video._paused
                or kept is None or clock.exact_seek_pending
                or token != (id(self.project), clock.generation, ('list', kept.until, kept.shift))
                or getattr(getattr(self, '_caption_seek_preparation', None), 'pending', None) is not None):
            return
        self._studio_trace('PLAYBACK_LIST_HANDOVER', boundary_ms=kept.until)
        self._advance_project_boundary(kept.until)

    def _continue_on_list(self, cut):
        """The sample playing now is still in the film, and so is what the player holds after it.

        Only its project time changed: the clock and the map move together.
        The player gets no command and the sound no new epoch.
        """
        video, engine = self.video, self.audio_engine
        prior = engine._last_payload
        if (not prior or prior.get('paused') or not prior.get('project_pcm') or prior.get('source_path') != cut.bound[2]
                or prior.get('transport_generation', (None,))[0] != video._playback_clock.generation
                or prior.get('session_generation') != engine._session_generation
                or engine._av_sync_map_payload or not engine.ready_for_playback()):
            return False
        # The clip on screen says where its sample went. The same shot used twice must not be taken for it.
        from ..timeline.studio_edit_sequence import runtime_of
        position = video.visual_position() * 1000
        moved = 0
        name, source_in, timeline_in = cut.on_screen or ('', 0, 0)
        clip = runtime_of(self.project).segment_by_id.get(name)
        if clip is not None and clip.source_in_ms <= source_in + position - timeline_in < clip.source_out_ms:
            moved = clip.timeline_in_ms - clip.source_in_ms - timeline_in + source_in
        # Otherwise only the film's own picture at this very moment counts: a razor leaves it in a new clip.
        kept = cut.follow(position, moved)
        if kept is None:
            return False
        transport_of(self).cancel_cut()
        self._playhead_ui_pending = None
        before = cut.shift
        moved = cut.use(kept)
        video.move_project_clock(before - kept.shift)
        point = int(video.visual_position() * 1000)
        cut.note_clip(point)
        self.timeline.set_playhead(point)
        self._apply_project_playhead(point, defer_follow=True)
        if moved:
            cut.captions_moved()
        self._studio_trace('LIVE_EDIT_CONTINUED', project_ms=point, source_ms=point + kept.shift,
                           generation=video._playback_clock.generation)
        return True

    def _live_history_sample(self):
        """Capture the playing clip before undo changes the graph; never locate by file alone."""
        video = self.video
        if (self._playback_mode not in ('mapped', 'source') or video._paused
                or video._project_time_mapping_enabled or getattr(video, '_av_sync_map', None)
                or getattr(video, '_seek_hold_active', False) or getattr(video, '_playback_source_dead', False)
                or getattr(self, '_owned_audio_tail', None) or len(self.project.video_tracks) != 1):
            return None
        point = self._live_split_cursor(None)
        if point is None:
            return None
        actor = video.controller
        observation = getattr(actor, 'observed_position', lambda: {})()
        epoch = video._playback_clock.generation
        position = observation.get('position')
        if (observation.get('source_generation') != epoch or observation.get('seeking')
                or observation.get('paused', True) or not isinstance(position, (float, int))):
            return None
        picture = self._multitrack_preview_layers(point)
        if len(picture) != 1:
            return None
        item = picture[0]
        clip = item.get('clip_id')
        if (not clip or self._active_video_preview_clip_id != clip
                or not _linear_playing_picture(item, video, point)
                or not item['source_in_ms'] <= position * 1000 < item['source_out_ms']):
            return None
        return (id(self.project), actor, epoch, _picture_signature(item), item['source_ms'])

    def _live_history_cursor(self, sample, fallback):
        """A ripple can move an unchanged later clip. Rebind sound at its new coordinate."""
        from ..timeline.studio_edit_sequence import runtime_of
        project_id, actor, epoch, identity, source = sample
        video = self.video
        if (id(self.project) != project_id or video.controller is not actor or video._paused
                or video._playback_clock.generation != epoch or video._playback_clock.exact_seek_pending
                or getattr(video, '_seek_hold_active', False)):
            return fallback
        piece = runtime_of(self.project).segment_by_id.get(identity[1])
        if (piece is None or piece.duration_ms != piece.source_duration_ms
                or not piece.source_in_ms <= source < piece.source_out_ms):
            return fallback
        point = piece.timeline_in_ms + source - piece.source_in_ms
        picture = self._multitrack_preview_layers(point)
        if (len(picture) != 1 or _picture_signature(picture[0]) != identity
                or not _linear_playing_picture(picture[0], video, point)
                or picture[0]['source_ms'] != source):
            return fallback
        return point

    def _live_split_cursor(self, fallback):
        """A pure split changes clip ownership but not project time.

        If the audio graph must be rebuilt, do not replay the historical
        cursor stored when the razor first ran. Never retain an unproven
        sound buffer. The ordinary refresh still rebuilds the active graph.
        """
        from math import ceil, isfinite
        from ..playback.frame_readiness import same_media_path
        video = self.video
        if (video._paused or not video.controller or not video._media_attached
                or video._startup_state != 'READY' or video._clock_only
                or video._playback_clock.exact_seek_pending
                or getattr(self, '_timeline_scrub_active', False)
                or getattr(self, '_review_playback', None)
                or getattr(self, '_loop_enabled', False)
                or getattr(getattr(self, '_caption_seek_preparation', None), 'pending', None)):
            return fallback
        cursor = int(self.timeline.playhead_ms)
        if (self._playback_mode not in ('mapped', 'source') or video._project_time_mapping_enabled
                or getattr(video, '_av_sync_map', None)):
            return cursor
        # The ruler is updated on a different tick than the decoder. Rounding
        # a fresher observed PTS down to its millisecond can repeat a frame.
        observation = getattr(video.controller, 'observed_position', lambda: {})()
        position = observation.get('position')
        if (observation.get('source_generation') != video._playback_clock.generation
                or observation.get('seeking') or observation.get('paused', True)
                or not isinstance(position, (float, int)) or not isfinite(position)):
            return cursor
        layers = self._multitrack_preview_layers(cursor)
        if len(layers) != 1:
            return cursor
        item = layers[0]
        if (item.get('mode') != 'primary' or item.get('transition_active') or item.get('one_frame')
                or not same_media_path(item.get('source_path'), video._media_path)):
            return cursor
        start, end, first, stop, reported = (item.get(k) for k in (
            'timeline_in_ms', 'timeline_out_ms', 'source_in_ms', 'source_out_ms', 'source_ms'))
        rate = float(item.get('playback_rate') or 1.)
        if (not all(type(x) is int for x in (start, end, first, stop, reported))
                or not start <= cursor < end or not 0 < rate <= 8
                or not first <= position * 1000 < stop
                or abs(reported - first - (cursor - start) * rate) > 1):
            return cursor
        live = start + ceil((position * 1000 - first) / rate - 1e-7)
        return min(end - 1, max(cursor, live))

    def _continue_live_edit(self, *, split):
        """Retain playback only when the current source sample survives a native edit.

        Undo of a razor partition must not replay the film from the old cursor.
        A ripple may move the current interval, but the decoder stays in source
        time. A removed sample, shortened PCM tail or changed route needs a seek.
        """
        video, project = self.video, self.project
        transport = getattr(getattr(video, 'controller', None), 'transport', None)
        if transport is not None:
            transport.timeline(project)
        if (video._paused or not video.controller or not video._media_attached
                or video._startup_state != 'READY' or video._clock_only
                or video._playback_clock.exact_seek_pending
                or getattr(self, '_loop_enabled', False) or getattr(self, '_review_playback', None)
                or getattr(self, '_timeline_scrub_active', False) or getattr(self, '_owned_audio_tail', None)
                or getattr(getattr(self, '_caption_seek_preparation', None), 'pending', None)
                or len(project.video_tracks) != 1):
            return False
        cut = getattr(self, '_cut_preview', None)
        if self._playback_mode == 'cut_preview':
            return bool(getattr(cut, 'automatic', False) and cut.bound is not None and self._continue_on_list(cut))
        if (video._playback_rate != 1 or video._project_time_mapping_enabled
                or self._playback_mode not in ('source', 'mapped') or len(project.audio_tracks) != 1):
            return False
        from ..playback.audio_engine import can_keep_live_pcm
        from ..timeline.studio_edit_sequence import runtime_of
        engine = self.audio_engine
        prior = engine._last_payload
        if (not prior or prior.get('paused') or prior.get('transport_generation', (None,))[0] != video._playback_clock.generation
                or prior.get('session_generation') != engine._session_generation
                or prior.get('project_ms') is None or prior.get('source_ms') is None
                or engine._av_sync_map_payload or not engine.ready_for_playback()):
            return False
        runtime = runtime_of(project)
        source = prior['source_ms']
        point = prior['project_ms']
        if not split:
            current = runtime.segment_by_id.get(prior.get('clip_id'))
            if (current is None or current.duration_ms != current.source_duration_ms
                    or not current.source_in_ms <= source < current.source_out_ms):
                return False
            point = current.timeline_in_ms + source - current.source_in_ms
        picture = self._multitrack_preview_layers(point)
        sound = self._multitrack_audio_layers(point)
        if len(picture) != 1 or len(sound) != 1 or not can_keep_live_pcm(prior, sound[0]):
            return False
        base = picture[0]
        if (base['mode'] != 'primary' or base['playback_rate'] != 1 or base.get('one_frame')
                or base.get('transition_active') or base['source_ms'] != source
                or base['source_path'] != video._media_path or base['source_path'] != prior['source_path']
                or base['clip_id'] != sound[0]['clip_id'] or base['asset_id'] != sound[0]['asset_id']):
            return False
        transport_of(self).cancel_cut()
        self._playhead_ui_pending = None
        self.timeline.set_playhead(point)
        retained = (base['track_id'], (base['clip_id'],), base['source_path'], source,
                    video._media_path, video.controller, video._playback_clock.generation)
        engine._retaining_live_pcm = prior
        try:
            self._sync_multitrack_preview_at(point, retained_sample=retained)
        finally:
            engine._retaining_live_pcm = None
        self._apply_project_playhead(point, defer_follow=True)
        self._studio_trace('LIVE_EDIT_CONTINUED', project_ms=point, source_ms=source,
                           generation=video._playback_clock.generation)
        return True

    def _mapped_sequence_segment(self):
        from ..timeline.studio_edit_sequence import segment_at
        sequence = sequence_of(self.project)
        active = getattr(self, "_active_video_preview_clip_id", "")
        runtime = getattr(self.project, '_edit_sequence_runtime', None)
        if runtime is not None and runtime.sequence is sequence:
            return runtime.segment_by_id.get(active) or runtime.segment_at(int(self.timeline.playhead_ms))
        return next((s for s in sequence.segments if s.id == active), None) or segment_at(
            sequence, int(self.timeline.playhead_ms))

    def _caption_clock_rate(self):
        # EDL and secondary layers already report project time. Even a CFR
        # source need not start on its original grid after a trim or retime.
        if (self._playback_mode in ("cut_preview", "multitrack")
                or getattr(self.video, "_project_time_mapping_enabled", False)):
            return None
        return _source_rates(self)[1]

    def _caption_sample_ms(self, milliseconds=None):
        """Use the Clock's observed frame for captions and smooth time for UI."""
        preparing=getattr(self,'_caption_seek_preparation',None)
        request=getattr(preparing,'pending',None)
        if request is not None and request.get('phase')=='prepare':
            return request['held_sample_ms']
        cached=getattr(self,'_caption_tick_time_ms',None)
        if cached is not None:return cached
        value=self.timeline.playhead_ms if milliseconds is None else milliseconds
        video=self.video;clock=getattr(video,'_playback_clock',None)
        if (clock is None or video._paused or clock.exact_seek_pending
                or not getattr(video, "_media_has_video", True) or getattr(video, "_clock_only", False)
                or getattr(self, "_audio_only_subtitle_active", False)):
            return value
        observed = clock.media_frame_ms(self._caption_clock_rate())
        if self._playback_mode == "mapped" and self.project:
            from ..timeline.caption_frame_time import observed_project_ms
            mapped = observed_project_ms(self._mapped_sequence_segment(), observed)
            # An old clip can still report a PTS while its successor loads.
            # Never reinterpret this source position as a project time.
            return value if mapped is None else mapped
        return observed

    @measured('qt_position')
    def _position_changed(self, seconds: float, *, defer_follow: bool = False, _bypass_throttle: bool = False) -> None:
        if (getattr(self, '_dispatching_project_seek', False) or getattr(self, '_loading_project_media', False)
                or getattr(self, '_closing_project', False)):
            return
        preparing=getattr(self,'_caption_seek_preparation',None)
        request=getattr(preparing,'pending',None)
        if (request and request.get('phase') == 'dispatch' and request.get('transport_first')
                and getattr(self.video, '_seek_hold_entering', False)):
            # Pausing the old frame synchronously publishes its old clock.
            # The committed seek immediately below the hold owns the new
            # graph. Remapping here would issue a second, stale decoder seek.
            return
        if request is not None and request.get('phase')=='prepare':
            self.timeline.set_playhead(request['target'])
            return  # Keep input feedback separate from the held media clock.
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
            # The visual tick is already paced at 16 ms. Passing it through a
            # second independent 16 ms timer delayed cue identity one frame.
            and getattr(getattr(clock,'snapshot',lambda:None)(),'source','')!='visual_tick'
        ):
            self._playhead_ui_pending = (seconds, defer_follow, clock.generation,
                                         getattr(self, '_playback_mode', 'source'))
            timer = self._ensure_playhead_flush_timer()
            if timer is not None and not timer.isActive():
                timer.start()
            return
        # An unthrottled update is always fresher than anything queued.
        self._playhead_ui_pending = None
        playback_mode = getattr(self, "_playback_mode", "source")
        masks = getattr(self.video, 'object_masks', None)
        if masks and masks.opened and masks.paused_edit_ms is not None and self.video._paused:
            # While drawing, the layer compositor presents the explicitly requested still.
            # Late native seek observations can differ by several frames from that still.
            if not masks.tracking:
                self._apply_project_playhead(masks.paused_edit_ms, defer_follow=defer_follow)
            return
        if clock is not None and getattr(clock, "exact_seek_pending", False):
            target = getattr(clock, "_seek_target_ms", None)
            if target is not None:
                display_ms = int(target)
                if playback_mode == "mapped" and self.project:
                    # The seek target is SOURCE time on the primary route;
                    # the playhead displays timeline time.
                    pending_map = source_to_timeline(
                        sequence_of(self.project), display_ms,
                        segment=self._mapped_sequence_segment(),
                    )
                    if pending_map is not None:
                        display_ms = pending_map.timeline_ms
                self._apply_project_playhead(display_ms, defer_follow=defer_follow)
                return
        milliseconds = int(float(seconds) * 1000)
        if playback_mode == "mapped" and self.project:
            if transport_of(self).repair_domain(clock_domain_of(self.video)):
                # "mapped" means SOURCE positions. A project-time canvas
                # (multitrack/imported clip, gap) must never be compared
                # with a source in-point: that comparison was the cut/undo
                # infinite loop (2026-12-06). Repair the mode and use the
                # project time as it is.
                self._studio_trace("TRANSPORT_DOMAIN_REPAIRED", position_ms=milliseconds,
                                   stale_mode="mapped", clock_domain="project")
                self._apply_project_playhead(milliseconds, defer_follow=defer_follow)
                return
            sequence = sequence_of(self.project)
            current_segment = self._mapped_sequence_segment()
            if (current_segment is not None and clock is not None and clock.snapshot().source == 'frame_step'
                    and (milliseconds < current_segment.source_in_ms or milliseconds >= current_segment.source_out_ms)
                    and self._step_across_mapped_boundary(sequence, current_segment, milliseconds)):
                return
            if (current_segment is not None and self.video._paused and clock is not None
                    and getattr(self, '_paused_piece_start', None) == (
                        id(self.project), clock.generation, current_segment.id,
                        current_segment.timeline_in_ms, current_segment.source_in_ms)
                    and clock.snapshot().source != 'frame_step'
                    and 0 < milliseconds - current_segment.source_in_ms < self._source_frame_ms(current_segment)):
                # The first decoded PTS can be later than the requested cut.
                # Keep its exact PCM origin when the paused preview rebinds.
                milliseconds = current_segment.source_in_ms
            if (current_segment is not None
                    and 0 < current_segment.source_in_ms - milliseconds < self._source_frame_ms(current_segment)):
                # The picture that covers the first moment of a piece begins before it: an exact seek there
                # answers with that picture's own time. Asking again brings the same picture, and never ends.
                milliseconds = current_segment.source_in_ms
            mapped = source_to_timeline(sequence, milliseconds, segment=current_segment)
            if (mapped is None and current_segment is not None
                    and milliseconds >= current_segment.source_out_ms):
                mapped = self._continue_into_contiguous_segment(sequence, current_segment, milliseconds)
            if mapped is None:
                if current_segment is not None and milliseconds < current_segment.source_in_ms:
                    # A seek that is pausing for its hold reports the old
                    # position against the piece it is about to seek into;
                    # that seek follows at once, so do not post a second one.
                    if self.video.controller and not getattr(self.video, '_seek_hold_entering', False):
                        if self._corrective_seek_allowed(current_segment.source_in_ms):
                            self.video.seek(current_segment.source_in_ms / 1000.0, accurate=True,
                                            project_ms=int(current_segment.timeline_in_ms))
                        else:
                            # A loop, not playback: keep the playhead on the
                            # piece and stop re-seeking the same in-point.
                            self._apply_project_playhead(int(current_segment.timeline_in_ms),
                                                         defer_follow=defer_follow)
                    return
                if current_segment is not None and self.video.controller and not self.video._paused:
                    self._advance_project_boundary(current_segment.timeline_out_ms)
                return
            if clock is not None and not self.video._paused:
                self._arm_predicted_cut_jump(sequence, mapped, milliseconds)
            milliseconds = mapped.timeline_ms
        elif playback_mode == 'cut_preview' and clock is not None:
            begin = getattr(getattr(self, '_cut_preview', None), 'begins_after', None)
            if callable(begin):
                milliseconds = begin(milliseconds)
            if not self.video._paused:
                self._arm_list_handover(milliseconds)
        if not defer_follow and self._restart_cue_loop_at(milliseconds):
            return
        self._apply_project_playhead(milliseconds, defer_follow=defer_follow)

    def _recording_seek_target(self, runtime, piece, source, target):
        """A sub-frame remainder can contain no new PTS before the decoder's end mark."""
        from math import ceil, isfinite
        from ..playback.frame_readiness import first_picture_seconds, same_media_path, video_frame_witness
        end = piece.source_out_ms
        if (not piece.source_in_ms <= target * 1000 <= end
                or not same_media_path(piece.source_path or self.project.media.path, source)):
            return target
        following = runtime.segment_at(piece.timeline_out_ms)
        # At EOF segment_at may return this same piece. Only a distinct
        # contiguous successor makes rounding up to the next PTS safe.
        if (following is not None and following is not piece
                and piece.source_out_ms == following.source_in_ms
                and same_media_path(following.source_path or self.project.media.path, source)):
            return target
        frame = self._source_frame_ms(piece)
        if not isfinite(frame) or frame <= 0 or end - target * 1000 >= frame:
            return target
        # Prefer a matching observed presentation interval, including VFR.
        # No file reads, synchronous IPC or media scan on the GUI thread.
        witness = video_frame_witness(self.video, settling_seek=True)
        if witness['ready'] and same_media_path(witness.get('path'), source):
            info = witness.get('frame_info') or {}
            pts, duration = info.get('pts'), info.get('duration')
            if (isinstance(pts, (int, float)) and isinstance(duration, (int, float))
                    and 0 <= pts <= target < end / 1000 <= pts + duration):
                return pts
        # Without a measured interval use the recording's own first timestamp
        # and frame grid. A time rounded onto the out point is already excluded.
        origin = (first_picture_seconds(self.project, source) or 0.) * 1000
        # The final in-range PTS can be under half a millisecond before the
        # integral boundary. Rounding that PTS to a millisecond loses a frame.
        from math import nextafter, inf
        last = ceil(nextafter((end - origin) / frame, -inf)) - 1
        pts_ms = origin + last * frame
        if last < 0 or not piece.source_in_ms <= pts_ms < end:
            return target
        if (target * 1000 >= end - 1 and (following is None or following is piece
                or getattr(self, '_frame_step_boundary_target', None) == piece.timeline_out_ms - 1)):
            return pts_ms / 1000
        return min(target, pts_ms / 1000)

    def _source_frame_ms(self, segment) -> float:
        """How long one picture of the piece's recording stands."""
        from ..playback.playback_plan import frame_duration_ms
        path = segment.source_path or self.project.media.path
        return frame_duration_ms(_source_rates(self, path)[0])

    def _corrective_seek_allowed(self, target_ms: int) -> bool:
        """Circuit breaker for automatic (non-user) re-seeks.

        Three corrective seeks to the same target within 500 ms are a
        transport loop. Refuse the third, record it once per trip and let
        the next user seek or a different target re-arm the breaker.
        """
        breaker = transport_of(self).breaker
        if breaker.allow(int(target_ms)):
            return True
        self._studio_trace('SEEK_LOOP_BREAKER', target_ms=int(target_ms),
                           playback_mode=str(getattr(self, '_playback_mode', '')),
                           tripped=int(breaker.tripped))
        return False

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
        seconds, defer_follow, generation, mode = pending
        clock=getattr(self.video,'_playback_clock',None)
        if clock is not None and (generation != clock.generation
                or mode != getattr(self, '_playback_mode', 'source')):
            return
        if clock is not None and not self.video._paused and not clock.exact_seek_pending:
            # The GUI can be busy switching a cue. Its queued position is then
            # old, while the independent follower has already extrapolated
            # past it. Sample the same Clock now instead of resetting demand
            # to that old position with a fresh timestamp.
            elapsed = getattr(self.video, '_clock', None)
            seconds=clock.sample_presentation(
                source='ui_flush',
                elapsed_ms=elapsed.elapsed() if elapsed is not None else None,
            ).presentation_media_ms/1000.
        self._position_changed(seconds, defer_follow=defer_follow, _bypass_throttle=True)

    @measured('apply_playhead')
    def _apply_project_playhead(self, milliseconds: int, *, defer_follow: bool = False) -> None:
        # Several owner/cache checks share this GUI tick. Read widget/DPI
        # geometry once, without caching across edits, resizes or queued work.
        previous=getattr(self,'_caption_tick_geometry',None)
        previous_time=getattr(self,'_caption_tick_time_ms',None)
        previous_scene=getattr(self,'_caption_playhead_sample',None)
        previous_layers=getattr(self,'_playhead_layer_cache',None)
        self._playhead_layer_cache={}
        self._caption_playhead_sample={}
        sampler=getattr(self,'_caption_sample_ms',None)
        self._caption_tick_time_ms=sampler(milliseconds) if callable(sampler) else milliseconds
        size=getattr(self,'_advanced_preview_size',None)
        self._caption_tick_geometry=size() if callable(size) else None
        try:
            self._apply_project_playhead_frame(milliseconds,defer_follow=defer_follow)
        finally:
            self._caption_tick_geometry=previous
            self._caption_tick_time_ms=previous_time
            self._caption_playhead_sample=previous_scene
            self._playhead_layer_cache=previous_layers

    def _apply_project_playhead_frame(self, milliseconds: int, *, defer_follow: bool = False) -> None:
        milliseconds = max(0, int(milliseconds))
        self._shown_playhead_ms = milliseconds          # what _seek compares with (2026-12-10)
        if getattr(self, '_highlight_preview', None):
            from .highlight_workflow import tick
            tick(self, milliseconds)
        if getattr(self, '_review_playback', None) is not None:
            self._review_playback_tick(milliseconds)
        rough_cut_tick = getattr(self, '_rough_cut_playback_tick', None)
        if callable(rough_cut_tick) and rough_cut_tick(milliseconds):
            return
        from ..playback.playback_plan import playback_plan
        duration = playback_plan(self.project).duration_ms if self.project else 0
        if duration and milliseconds >= duration and not self.video._paused:
            milliseconds = duration
            self._finish_project_playback()
        # Queue the cursor's minimal damage before caption/list work. This
        # remains a consumer of PlaybackClock, with no presentation timer.
        if not getattr(self, '_timeline_scrub_active', False):
            self.timeline.set_playhead(milliseconds)
        arm=getattr(self,'_arm_caption_boundary',None)
        if callable(arm):arm(milliseconds)
        # Buffering/loading still has a paused observation while the user's
        # play request is pending. A rebind must preserve that request.
        intended = getattr(self.video, 'playback_intended', None)
        if intended is None:
            intended = not self.video._paused or bool(getattr(self.video, '_buffered_play_pending', False))
        paused = not intended
        if getattr(self.video, '_startup_state', 'READY') != 'READY' and getattr(self.video, '_startup_play_requested', False):
            paused = False
        preview = self._activate_multitrack_preview(milliseconds)
        if preview is not None:
            target, switched = preview
            if switched:
                try:
                    if not bool(target.get("switch_seek_posted")):
                        self.video.seek(
                            preview_source_seconds(target, milliseconds),
                            accurate=True,
                            project_ms=milliseconds,
                        )
                    self.video.set_paused(paused)
                except RuntimeError:
                    pass
        if hasattr(self, "advanced_cue_overlay") and self.advanced_cue_overlay.isVisible():
            self.advanced_cue_overlay.sync_time(
                milliseconds, paused=bool(getattr(self.video, "_paused", True)),
            )
        now = monotonic()
        update_labels = (paused or defer_follow or milliseconds == duration or
                         now >= getattr(self, '_playback_labels_due', 0.))
        if update_labels:
            self._playback_labels_due = now + .1
            _display_playhead_time(self, milliseconds)
        self._update_active_cues(milliseconds)
        deferred_follow = bool(
            defer_follow
            and self.project
            and not self._review_mode
            and self.follow_playhead_toggle.isChecked()
            and not self._editing_has_focus()
        )
        self._activate_selected_advanced_if_needed()
        present_scene = getattr(self, '_present_caption_scene', None)
        if not (getattr(getattr(self, '_caption_scene', None), 'active', False)
                and callable(present_scene) and present_scene()):
            self.ensure_active_subtitle_renderer(reason="seek_playhead" if deferred_follow else "playhead")
        # Follow moves only the timeline's view. A focused field elsewhere
        # (字号, the timecode box, the AI prompt) used to switch it off
        # (2026-10-27, user: follow is on but does nothing); only the
        # timeline's own text editor sits on that view and needs it still.
        inline_editor = getattr(self.timeline, '_inline_editor', None)
        if self._playhead_centered():
            self.timeline.center_playhead(milliseconds)
        elif (self.follow_playhead_toggle.isChecked()
                and not (inline_editor is not None and inline_editor.isVisible())
                and not getattr(self.timeline, '_scrub_drag', False)
                and not getattr(self.timeline, '_pan_drag', None)):
            # 播放态连续微滚跟随（2026-09-18 III：翻页跟随在窄视口下每 ~6s
            # 跳一页=用户"时间轴 6 秒一跳"）；暂停/seek 保持单次翻页 reveal。
            if not bool(getattr(self.video, "_paused", True)):
                self.timeline.follow_playing_playhead(milliseconds)
            else:
                self.timeline.reveal_playhead(milliseconds)
        elif not self.follow_playhead_toggle.isChecked():
            self.timeline.page_playhead(milliseconds)
        self._sync_timeline_duration_label(duration)
        if update_labels and duration and not self.position_slider.isSliderDown():
            value = round(milliseconds * 1000 / duration)
            if self.position_slider.value() != value:
                self.position_slider.setValue(value)
        # Playback never enters the formal editor selection/transaction path.
        # Follow affects the timeline viewport only, never cue-list scrolling.

    def _retire_caption_clock(self):
        self._caption_boundary_deadline = self._caption_waiting_observation = None
        self._checked_caption_observation = self._caption_interval = None
        self._active_video_preview_asset_id = None
        timer = getattr(self, "_caption_boundary_timer", None)
        if timer is not None:
            timer.stop()
        bridge = getattr(self, "_caption_frame_bridge", None)
        if bridge is not None:
            bridge.retire()
            self._caption_frame_bridge = None

    def _caption_boundary_owner(self):
        runtime = getattr(getattr(self, "session", None), "runtime", None)
        render = getattr(getattr(self, "_revision_store", None), "render", None)
        return (id(self.project), id(runtime), getattr(runtime, "revision", None),
                getattr(runtime, "playback_revision", None), getattr(render, "mapping_revision", None),
                self.video._playback_clock.generation, self._playback_mode,
                getattr(self, "_active_video_preview_clip_id", ""),
                getattr(self, "_active_video_preview_asset_id", None),
                getattr(self, "_active_video_preview_source_path", ""))

    def _arm_caption_boundary(self, milliseconds):
        """One boundary deadline samples the same Clock, never extends a cue.

        A 16 ms UI cadence can straddle a cue start even with ready pixels.
        The deadline carries no independent advancing position and is checked
        again after seeks, pauses, project replacement and clock corrections.
        """
        if getattr(self, "_close_requested", False) or getattr(self, "_closing_project", False):
            return
        clock=getattr(self.video,'_playback_clock',None)
        runtime=getattr(getattr(self,'session',None),'runtime',None)
        if (clock is None or runtime is None or self.video._paused or getattr(self.video, "_clock_only", False)
                or not getattr(self.video, "_media_has_video", True) or getattr(self, "_audio_only_subtitle_active", False)):
            return
        controller=getattr(self.video,'controller',None)
        if controller is not None and hasattr(controller,'observed_position'):
            bridge=getattr(self,'_caption_frame_bridge',None)
            if bridge is None or bridge.controller is not controller:
                if bridge is not None:
                    bridge.retire()
                self._caption_frame_bridge=_CaptionFrameBridge(self,controller)
        sample=self._caption_sample_ms(milliseconds)
        generation = self._caption_boundary_owner()
        prior=getattr(self,'_caption_interval',None)
        if prior and prior[0]==generation and prior[1]<=sample<prior[2]:
            boundary=prior[2]
        else:
            next_index=runtime.started_by(int(sample))
            times=[cue.end_ms for cue in runtime.cues_at(sample) if cue.end_ms>sample]
            if next_index<len(runtime._cue_starts):times.append(runtime._cue_starts[next_index])
            if not times:return
            boundary=min(times)
            self._caption_interval=(generation,sample,boundary)
        # Wake at the exact half-open edit boundary. The decoder observation,
        # not the export FPS, determines which picture first reaches it.
        frame_rate = self._caption_clock_rate()
        if self._playback_mode == "mapped":
            from ..timeline.media_edit_time import source_at
            current_segment = self._mapped_sequence_segment()
            if (current_segment is None or
                    not current_segment.timeline_in_ms <= boundary < current_segment.timeline_out_ms):
                # The following piece can jump backwards in the same file.
                return
            boundary = source_at(current_segment, boundary)
        key = (id(self.project), clock.generation, boundary, float(self.video._playback_rate), generation)
        if key==getattr(self,'_caption_waiting_observation',None):return
        timer=getattr(self,'_caption_boundary_timer',None)
        if timer is None:
            timer=self._caption_boundary_timer=QTimer(self)
            timer.setSingleShot(True);timer.setTimerType(Qt.PreciseTimer)
            timer.timeout.connect(self._caption_boundary_due)
        import math
        delay=max(1,math.ceil(clock.milliseconds_until_media_frame(boundary,frame_rate)))
        if (key==getattr(self,'_caption_boundary_deadline',None) and timer.isActive()
                and timer.remainingTime()<=delay+1):return
        self._caption_boundary_deadline=key
        timer.start(delay)

    def _caption_observation_ready(self, observation):
        """An arriving media frame can make a prepared boundary due immediately.

        Steady frames do no layout, rasterization or UI repaint here. Waiting
        for the next 16 ms visual tick would miss a short genuine gap's exit.
        """
        key=getattr(self,'_caption_boundary_deadline',None)
        clock=getattr(self.video,'_playback_clock',None)
        if (key is None or clock is None or self.video._paused or getattr(self,'_close_requested',False)
                or getattr(self, "_closing_project", False)
                or observation.get('source_generation') != clock.generation
                or key[4] != self._caption_boundary_owner()):
            return
        # Queued notifications can refer to a sample already consumed from
        # the actor's latest-value store. A new deadline or sample must
        # always be checked, including a short real gap between two cues.
        sequence=observation.get('actor_sequence')
        previous=getattr(self,'_checked_caption_observation',None)
        if sequence is not None and previous is not None and previous[0]==key:
            current=clock.snapshot()
            if (not current.exact_seek_pending and current.actor_sequence==previous[1]
                    and sequence<=previous[1]):
                return
        self.video._observe_cached_video_clock()
        if clock.media_frame_ms(self._caption_clock_rate()) >= key[2]:
            self._caption_boundary_due()
        elif sequence is not None:
            self._checked_caption_observation=(key,clock.snapshot().actor_sequence)

    @Slot()
    def _caption_boundary_due(self):
        key=getattr(self,'_caption_boundary_deadline',None)
        self._caption_boundary_deadline=None
        self._caption_waiting_observation=None
        if getattr(self, "_close_requested", False) or getattr(self, "_closing_project", False):
            return
        clock=getattr(self.video,'_playback_clock',None)
        if (key is None or clock is None or self.video._paused or id(self.project)!=key[0]
                or clock.generation != key[1] or key[4] != self._caption_boundary_owner()):
            return
        self.video._observe_cached_video_clock()
        if key[4] != self._caption_boundary_owner() or clock.exact_seek_pending:
            return
        if clock.media_frame_ms(self._caption_clock_rate()) < key[2]:
            # The estimate is due but the decoder has not presented that frame.
            # The existing observation callback resumes it; do not spin a 1ms
            # timer or publish a future cue and roll back on the next frame.
            self._caption_boundary_deadline=key
            self._caption_waiting_observation=key
            return
        elapsed=getattr(self.video,'_clock',None)
        seconds=clock.sample_presentation(source='caption_boundary',
            elapsed_ms=elapsed.nsecsElapsed()/1_000_000 if elapsed is not None else None).presentation_media_ms/1000.
        self._position_changed(seconds,_bypass_throttle=True)

    def _sync_timeline_duration_label(self, duration_ms: int) -> None:
        """播放头 tick 上的廉价同步：文本变化才 setText。

        一分钟内保留非零毫秒，避免短片变速后总时长被显示为零。
        较长工程仍用紧凑读数，给窄窗口留出空间。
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
        if duration_ms < 60_000 and int(duration_ms) % 1000:
            text += f".{int(duration_ms) % 1000:03d}"
        label.setText(f"/ {text}")

    def _finish_deferred_seek_feedback(self, milliseconds: int) -> None:
        if (getattr(self, '_timeline_scrub_active', False)
                or abs(milliseconds - self.timeline.playhead_ms) > 1):
            return
        self._update_active_cues(milliseconds)
        self._activate_selected_advanced_if_needed()
        self.ensure_active_subtitle_renderer(reason="deferred_seek")

    def _follow_playhead_selection(self, milliseconds: int) -> None:
        """What plays now and which caption the playhead is at, including paused seeks."""
        self._update_active_cues(milliseconds)

    @measured('active_cues')
    def _update_active_cues(self, milliseconds: int) -> None:
        from ..projects.studio_runtime_state import state_for
        self._follow_caption_editor(milliseconds, clock_sample=True)
        self.cue_controller.sync_playhead_target(milliseconds, rule=self._playhead_target_rule())
        sample=getattr(self,'_caption_sample_ms',None)
        if callable(sample):milliseconds=sample(milliseconds)
        session = self.session
        runtime = session.runtime
        if self.project is not None and runtime is None:
            runtime = session.runtime = state_for(self.project)
        candidates = runtime.cues_at(milliseconds) if runtime is not None else ()
        from ..subtitle_rules.display_continuity import visible_display_cues
        candidates = visible_display_cues(self.project, candidates) if self.project is not None else ()
        from ..playback.playback_plan import visible_cue_ids_at
        ids = visible_cue_ids_at(self.project, milliseconds, candidates)
        previous = self._cue_lookup.get(session.active_cue_id)
        active = next((cue for cue in candidates if previous and cue.speaker_id == previous.speaker_id), None)
        active = active or next(iter(candidates), None)
        session.active_cue_id = active.id if active else ""
        if ids == session.active_cue_ids:
            return
        session.active_cue_ids = ids
        self.cue_model.set_active_cues(ids)
        self.timeline.set_active_cues(ids)
        prepare = getattr(self, '_prepare_caption_window', None)
        if callable(prepare): prepare(milliseconds)

    def _timeline_cue_clicked(self, cue_id: str) -> None:
        """A choice of the user: it stays while the film plays on."""
        self._manual_selection_hold = True
        cue = self._cue_lookup.get(cue_id)
        if cue:
            self.session.preferred_subtitle_speaker = cue.speaker_id
        self.select_cue(cue_id)
        self._remember_subtitle_navigation(cue_id)

    def _follow_toggle_changed(self, checked: bool) -> None:
        # Viewport policy never changes the user's explicit editing target.
        pass

    def _slider_seek(self, value: int) -> None:
        if self.project:
            duration = timeline_duration_ms(self.project)
            if duration:
                self._seek(value * duration / 1_000_000)

    @measured('seek_request')
    @observed('player.seek')
    def _seek(self, seconds: float, *, accurate: bool = True, preserve_subtitle_target: bool = False,
              cut_jump: bool = False) -> None:
        """Seek the project playhead.

        ``cut_jump`` marks playback crossing into the next piece of the edit
        (a deleted range lies between them). The timeline time does not move,
        only the decoder's source position does, so the user-seek cover (a
        screenshot of the last frame plus caption preparation, ~75 ms before
        mpv even starts seeking) is skipped. The seek hold that keeps audio
        and picture on one anchor still applies.
        """
        cut_preview = getattr(self, '_cut_preview', None)
        if getattr(cut_preview, 'pending_start', None) is not None:
            cut_preview.pending_start = None
            self._sync_play_button(True)
        if hasattr(cut_preview, 'request_play') and cut_preview.session is not None:
            cut_preview.abandon()
        transport_of(self).cancel_cut()
        requested_ms = round(seconds * 1000)
        target_ms = self.timeline._bounded_time_ms(requested_ms)
        if not accurate or requested_ms != target_ms or seconds < 0:
            seconds = target_ms / 1000.0
        hint = getattr(self, 'navigation_preview', None)
        if hint is not None and (accurate or cut_jump):
            hint.emit(target_ms, 'cut' if cut_jump else 'seek')
        if not cut_jump and accurate and getattr(self, '_loop_enabled', False):
            self._cue_loop_entered = False
            # Retire the loop on committed navigation only. An intermediate
            # scrub sample can leave the range and then end back inside it.
            self._exit_cue_loop_for_navigation(target_ms)
        # 2026-12-10: an edit or its undo seeks again, paused, to the time already shown, to show the new
        # frame. That is not navigation: the view stays where the user left it (with 播放头居中 it was
        # centred on the playhead by force, "the view starts at -14 s"). A ruler click paints the playhead
        # before it seeks, so the reference is the time last shown, not the timeline's playhead.
        shown = getattr(self, '_shown_playhead_ms', None)
        moved = (shown is None or abs(round(seconds * 1000) - shown) > 50
                 or not getattr(self.video, '_paused', True))
        if not moved:
            self.timeline.hold_manual_view()
        self._shown_playhead_ms = round(seconds * 1000)
        if getattr(self, '_review_playback', None) is not None and not getattr(self, '_review_seeking', False):
            self._release_review_playback()
        if not preserve_subtitle_target:
            self._subtitle_locate_window_target_ms = None
            self._subtitle_endpoint_hold = False
            # User selection is independent of both the view mode and an
            # ordinary seek. Only retire the last endpoint request's position.
            self._subtitle_navigation_requested_ms = None
        if not cut_jump:
            masks = getattr(self.video, 'object_masks', None)
            if masks and masks.opened and self.video._paused:
                masks.paused_edit_ms = round(seconds * 1000)
            self.timeline.set_playhead(round(seconds * 1000))
        recovery = getattr(self.video, '_recovery_request', None)
        intent = recovery.get('intent') if recovery is not None else None
        if intent is not None and intent['project'] is self.project:
            # Defer mapping until the replacement owns a live controller.
            # A drag or an edit can move across source/clip boundaries.
            intent['timeline_ms'] = target_ms
            return
        preparation = getattr(self, '_caption_seek_preparation', None)
        preparing = getattr(preparation, 'pending', None)
        intended = getattr(self.video, 'playback_intended', False)
        if (not cut_jump and target_ms > 0 and self.project is not None
                and (intended or (accurate and getattr(self.video, '_media_attached', False)))):
            from ..playback.playback_plan import playback_plan
            plan = playback_plan(self.project)
            end = plan.duration_ms
            # A paused W, delete or redo can leave the old file attached. A
            # caption beyond the last video can also extend the project clock.
            # The displayed sample still belongs to the last retained clip.
            retained = _retained_preview_ms(plan, target_ms)
            if retained is not None or (intended and target_ms >= end > 0):
                if preparing is not None:
                    preparation.cancel()
                self._playhead_ui_pending = None
                if intended:
                    self.video.set_paused(True, align_position=False)
                lookup = retained if retained is not None else end - 1
                self._seek_immediate(lookup / 1000, accurate=True, terminal_edit=True)
                # The decoder uses the last interior instant; the transport
                # and ruler still show the closed cursor, including caption tails.
                self._shown_playhead_ms = min(target_ms, end)
                self.timeline.set_playhead(self._shown_playhead_ms)
                _display_playhead_time(self, self._shown_playhead_ms)
                self.video._eof_reached = target_ms >= end
                self._sync_play_button(True)
                return
        if cut_jump and preparing is None and not self.video._paused:
            self._studio_trace('PLAYBACK_CUT_JUMP', target_ms=round(seconds * 1000))
            StudioPlaybackFlowMixin._seek_immediate(self, seconds, accurate=accurate, cut_jump=True)
        else:
            from .caption_seek_preparation import coordinate_caption_seek
            if not coordinate_caption_seek(self, seconds, accurate):
                StudioPlaybackFlowMixin._seek_immediate(self, seconds, accurate=accurate)
        if moved and self._playhead_centered():
            self.timeline.center_playhead(round(seconds * 1000), force=True)

    def _seek_immediate(self, seconds: float, *, accurate: bool = True, cut_jump: bool = False,
                        terminal_edit: bool = False) -> None:
        if getattr(self, "_empty_playback_state", False) or not self.video.controller:
            return
        timeline_ms = round(seconds * 1000)
        self._flv_seek_index_request = None
        if (timeline_ms != getattr(self, '_subtitle_locate_window_target_ms', None)
                and not getattr(self.timeline,'_viewport_manipulated',lambda:False)()):
            self.timeline._manual_view_hold = False
            if self._playhead_centered():
                self.timeline._follow_suspended_until = 0
        if not getattr(self, '_highlight_seeking', False):
            self._highlight_preview = None
        self._invalidate_audio_tail()
        visual_expectation = self._prepare_visual_route_for_time(timeline_ms)
        try:
            from ..timeline.clip_time_mapper import ClipTimeTrace, record_clip_time_trace

            self._explicit_project_seek = True
            self._next_decoder_cut_stop = None
            previous_audio_preflight = getattr(self,'_cut_audio_preflight',False)
            self._cut_audio_preflight = previous_audio_preflight or cut_jump
            # A gap/audio-only bind publishes position_changed synchronously.
            # That sample is from the binding step, before the seek has picked
            # its final clock. Publish captions and the cursor once below.
            prior_dispatch=getattr(self,'_dispatching_project_seek',False)
            self._dispatching_project_seek=True
            try:
                preview = self._activate_multitrack_preview(timeline_ms)
            finally:
                self._dispatching_project_seek=prior_dispatch
                self._explicit_project_seek = False
                self._cut_audio_preflight = previous_audio_preflight
            source_seconds = seconds
            if preview is not None:
                target, _switched = preview
                source_seconds = preview_source_seconds(target, timeline_ms, requested_seconds=seconds)
                if terminal_edit or getattr(self, '_frame_step_boundary_target', None) == timeline_ms:
                    source_seconds = _terminal_picture_time(self.video.controller, target, timeline_ms, source_seconds)
                record_clip_time_trace(
                    ClipTimeTrace(
                        project_target_ms=int(timeline_ms),
                        clip_id=str(target.get("clip_id") or ""),
                        track_id=str(target.get("track_id") or ""),
                        timeline_in_ms=int(target.get("timeline_in_ms") or 0),
                        source_in_ms=int(target.get("source_in_ms") or 0),
                        playback_rate=float(target.get("playback_rate") or 1.0),
                        computed_source_ms=int(target["source_ms"]),
                        decoder_requested_ms=(timeline_ms + getattr(getattr(self, '_cut_preview', None), 'shift', 0)
                                              if getattr(self, '_playback_mode', 'source') == 'cut_preview'
                                              else source_seconds * 1000),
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
            prepared = getattr(self, '_playback_mode', 'source') == 'cut_preview'
            cut = getattr(self, '_cut_preview', None)
            if prepared:
                source_seconds = seconds + getattr(cut, 'shift', 0) / 1000.0
            self._defer_next_video_position_follow = True
            from time import perf_counter
            seek_begun = perf_counter()
            short_preview = prepared and getattr(getattr(self, '_cut_preview', None), 'automatic', False)
            previous_dispatch = getattr(self, '_dispatching_project_seek', False)
            self._dispatching_project_seek = True
            try:
                # A terminal W can replace the EDL with the original recording.
                # switch_media_at_async has just posted loadfile with that exact
                # source PTS. A second seek revokes the first eligible epoch.
                loaded = (terminal_edit and not prepared and preview is not None and _switched
                          and target.get('switch_seek_posted') and target.get('mode') == 'primary'
                          and getattr(self, '_playback_mode', None) == 'mapped'
                          and getattr(self.video.controller, 'owned_frames', None) is not None
                          and self.video._paused and not self.video.playback_intended
                          and not getattr(self.video, '_seek_hold_active', False)
                          and not getattr(self.video, '_av_sync_map', None)
                          and not getattr(self.video, '_media_streaming', False)
                          and not getattr(self, '_next_decoder_cut_stop', None))
                if not loaded and not (prepared and getattr(cut, 'take_seek', lambda: False)()):
                    self.video.seek(source_seconds, accurate=accurate or short_preview, project_ms=timeline_ms)
            finally:
                self._dispatching_project_seek = previous_dispatch
            self._paused_piece_start = None
            if (accurate and preview is not None and target.get('mode') == 'primary'
                    and getattr(self, '_playback_mode', '') == 'mapped'
                    and self.video._paused and not getattr(self.video, 'playback_intended', False)
                    and timeline_ms == target.get('timeline_in_ms')
                    and target.get('source_ms') == target.get('source_in_ms')):
                self._paused_piece_start = (id(self.project), self.video._playback_clock.generation,
                                            target['clip_id'], timeline_ms, target['source_ms'])
            pending_end = getattr(self,'_next_decoder_cut_stop',None)
            self._next_decoder_cut_stop = None
            if pending_end and pending_end[0] is self.video.controller:
                owner,bound = pending_end
                self._decoder_cut_stop = bound if owner.post_source_out(bound[2] if bound else None) else None
            self.video.set_seek_visual_expectation(visual_expectation)
            self.cue_controller.sync_playhead_target(timeline_ms, force=True, rule=self._playhead_target_rule())
            if accurate:
                self._watch_slow_flv_seek(timeline_ms, seek_begun)
            self._schedule_seek_trace_settlement()
            if self._defer_next_video_position_follow:
                self._defer_next_video_position_follow = False
                self._apply_project_playhead(timeline_ms, defer_follow=True)
            if getattr(self, '_composition_owed', False):
                self._sync_video_compositor(timeline_ms)
        except RuntimeError as exc:
            self._defer_next_video_position_follow = False
            self._next_decoder_cut_stop = None
            self._show_video_error(str(exc))

    def _watch_slow_flv_seek(self, timeline_ms, seek_begun):
        source = str(getattr(self.video, '_media_path', '') or '')
        if (not source.lower().endswith('.flv') or self.project is None
                or not callable(getattr(self.video.controller, 'observed_frame', None))):
            return
        request = (self.project, self.video.controller, source, timeline_ms, seek_begun)
        self._flv_seek_index_request = request
        QTimer.singleShot(2000, self, lambda: self._prepare_slow_flv_seek(request))

    def _prepare_slow_flv_seek(self, request, *, indexing=False):
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        project, controller, source, timeline_ms, seek_begun = request
        if (self._flv_seek_index_request is not request or self.project is not project
                or getattr(self, '_close_requested', False) or self.video.controller is not controller
                or self.video._media_path != source or abs(self.timeline.playhead_ms - timeline_ms) > 250):
            return
        frame = controller.observed_frame() or {}
        if frame.get('status') == 'ready' and float(frame.get('command_ack_at') or 0) >= seek_begun:
            return
        if not indexing:
            GLOBAL_INDEXED_MEDIA.resolve(source, reason='slow_exact_flv_seek')
            self._studio_trace('STUDIO_FLV_SEEK_INDEX_REQUESTED', project_ms=timeline_ms)
        state = GLOBAL_INDEXED_MEDIA.status(source).get('state')
        recovering = (getattr(self.video, '_recovery_request', None) is not None
                      or getattr(self.video, '_recovery_installing', False))
        if state == 'READY' and not recovering:
            memo = getattr(self, '_preview_playback_memo', {})
            memo.pop(source, None)
            self._flv_seek_index_request = None
            self._sync_multitrack_preview_at(timeline_ms)
        elif state not in {'FAILED', 'CANCELLED'}:
            QTimer.singleShot(1000, self, lambda: self._prepare_slow_flv_seek(request, indexing=True))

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
            from ..rendering.caption_scene import complete_scene_for_seek
            scene_ready = bool(expected_cue_id and complete_scene_for_seek(
                getattr(self,'_caption_scene',None), expected_cue_id, generation))
            if not expected_cue_id:
                passed = bool(
                    not observed_cue_id
                    and owner == VisualOwner.NONE.value
                    and not owner_cue_id
                    and owner_count == 0
                )
            elif scene_ready:
                passed = bool(observed_cue_id == expected_cue_id and owner_count == 1
                    and owner in {VisualOwner.ADVANCED_LIVE.value,VisualOwner.ADVANCED_FIDELITY.value}
                    and not bool(observed.get('native_overlay_visible')))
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
            preparing=getattr(self,'_caption_seek_preparation',None)
            if preparing is not None and preparing.pending is not None:
                passed=False;trace['T8_passed']=False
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
                "complete_current_scene": scene_ready,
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
        from ..subtitle_rules.display_continuity import visible_display_cues
        candidates = visible_display_cues(project, candidates)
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
        from ..playback.playback_plan import playback_plan
        compositor_promotion = bool(
            cue is not None and not canonical_advanced and len(playback_plan(project).video_at(target_ms)) >= 2
            and len(self._multitrack_preview_layers(target_ms)) >= 2
        )
        from ..timeline.studio_caption_timeline import independent_captions
        independent = independent_captions(project)
        advanced = canonical_advanced or compositor_promotion or independent
        self.video.set_native_subtitle_visible(not advanced)
        if advanced and cue is not None and not independent:
            # 2026-09-18 III：跳转目标是 advanced cue 时在 seek 当拍就预约其
            # 视觉渲染——此前要等 playhead tick 链经 ensure_active 才排程，
            # 冷 cue 多付一段 tick+排程空转（用户"跳转后字幕 1-2s 才对"）。
            # _schedule_advanced_preview 按 identity 去重，±3s 连点同 cue 只排一次。
            self._schedule_advanced_preview(payload, force=False, queue_fidelity=False)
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

    @observed('player.toggle')
    def _toggle_playback(self) -> None:
        recovery = getattr(self.video, '_recovery_request', None)
        if recovery is not None and recovery.get('intent') is not None:
            paused = bool(recovery['intent']['playing'])
            self.video.set_paused(paused)
            self._sync_play_button(paused)
            return
        if (getattr(self, "_empty_playback_state", False)
                or not self.video.controller and not getattr(self.video, 'playback_source_dead', False)):
            return
        if getattr(self, '_review_playback', None) is not None:
            # Transport play/pause is ordinary playback: the selection follows
            # the clock again (a review replay is Space / 重听 in Review).
            self._release_review_playback()
            self._review_space_playing = False
        if (getattr(self.video, "_buffered_play_pending", False)
                or getattr(self.video, "_seek_hold_active", False)):
            # Still "playing" for the user while a seek waits for its audio.
            self.video.set_paused(True)
            self._sync_play_button(True)
            return
        if getattr(self.video, "playback_source_dead", False):
            # mpv/media clock is the playback truth: a dead transport is not
            # "Playing". The play click is the user's revive request.
            revived = bool(self.video.revive_dead_source(paused=False))
            self._sync_play_button(True)
            if revived:
                self.save_state.setText("正在恢复播放器…")
                self.video.setToolTip("")
            else:
                self._show_video_error("播放器已停止且自动恢复失败，请重新打开工程。")
            return
        try:
            if getattr(self, '_loop_enabled', False) and self.video._paused:
                self._exit_cue_loop_for_navigation(int(self.timeline.playhead_ms))
            if self.video.at_eof:
                duration = timeline_duration_ms(self.project) if self.project else 0
                if duration and int(self.timeline.playhead_ms) >= duration - 1:
                    # Restart at the timeline's first retained frame after a head trim.
                    self._seek(0.0)
                    self.video.set_paused(False)
                    self._sync_play_button(False)
                    return
                self._seek(self.timeline.playhead_ms / 1000.0)
            paused = bool(self.video.playback_position_snapshot().paused)
            cut = getattr(self, '_cut_preview', None)
            if paused and cut is not None:
                if getattr(cut, 'pending_start', None) is not None:
                    cut.pending_start = None
                    self._sync_play_button(True)
                    return
                if getattr(cut, 'wait_for_edit_list', lambda: False)():
                    self._sync_play_button(False)
                    return
                point = int(self.timeline.playhead_ms)
                if hasattr(cut, 'request_play'):
                    if cut.request_play(point):
                        return
                elif cut.bind(point):
                    self._sync_video_compositor(point)
            self.video.set_paused(not paused)
            self._sync_play_button(not paused)
        except RuntimeError as exc:
            self._show_video_error(str(exc))

    def _step_across_mapped_boundary(self, sequence, current, source_ms):
        """Keep a real decoded step out of deleted source ranges."""
        rows=list(sequence.segments)
        index=next((i for i,row in enumerate(rows) if row.id==current.id),None)
        if index is None:return False
        if source_ms >= current.source_out_ms and index+1 < len(rows):
            target=rows[index+1].timeline_in_ms
        elif source_ms < current.source_in_ms and index==0:
            target=current.timeline_in_ms
        else:
            previous=rows[index-1] if source_ms < current.source_in_ms else current
            # A boundary seek selects a candidate using the measured source
            # frame rate; the actual landed PTS still owns clock/playhead.
            from fractions import Fraction
            import math
            fps=getattr(self.video.controller,'observed_property',lambda *a:0)('container-fps',0)
            if previous.source_path != current.source_path:
                fps = _source_rates(self, previous.source_path)[0]
            try:fps=float(Fraction(str(fps)))
            except (ValueError,ZeroDivisionError):return False
            if not math.isfinite(fps) or fps<=0:return False
            last=(math.ceil(previous.source_out_ms*fps/1000-1e-7)-1)*1000/fps
            mapped=source_to_timeline(sequence,max(previous.source_in_ms,math.floor(last+1e-7)),segment=previous)
            if mapped is None:return False
            target=mapped.timeline_ms
        self._frame_step_boundary_target=int(target)
        self._seek(target/1000)
        return True

    def _frame_step(self, backwards: bool) -> None:
        if not getattr(self, "_empty_playback_state", False) and self.video.controller:
            preparing=getattr(self,'_caption_seek_preparation',None)
            request=getattr(preparing,'pending',None)
            busy=(request is not None or self.video._playback_clock.exact_seek_pending
                  or getattr(self.video,'_frame_step_pending',None) is not None)
            if busy:
                if not self.video._paused:self.video.set_paused(True,align_position=False)
                if not getattr(self,'_shortcut_is_repeat',False):self._defer_frame_step(backwards,request)
                return
            self._frame_step_boundary_target=None
            masks = getattr(self.video, 'object_masks', None)
            if masks:
                masks.paused_edit_ms = None
            boundary = _step_at_edit(self, backwards)
            if boundary is not None:
                self._frame_step_boundary_target = boundary
                self._seek(boundary / 1000.)
            else:
                self.video.frame_step(backwards, repeat=getattr(self, '_shortcut_is_repeat', False))
            self._sync_play_button(True)

    def _defer_frame_step(self, backwards, seek_request):
        """One initial key may follow an owned seek; repeats never queue up."""
        from time import perf_counter
        intent=dict(project=self.project,controller=self.video.controller,
            seek=seek_request,deadline=perf_counter()+5.)
        self._deferred_frame_step=intent
        def apply():
            if getattr(self,'_deferred_frame_step',None) is not intent:return
            current=getattr(getattr(self,'_caption_seek_preparation',None),'pending',None)
            # The owned seek may advance epochs. New user input, focus/page
            # changes and a replaced seek invalidate this deferred key.
            changed=(self.project is not intent['project'] or self.video.controller is not intent['controller']
                or (current is not None and intent['seek'] is not None and current is not intent['seek']))
            if (changed or not self.isVisible() or self._editing_has_focus()
                    or getattr(self,'_close_requested',False) or perf_counter()>=intent['deadline']):
                self._deferred_frame_step=None
                return
            if (current is not None or self.video._playback_clock.exact_seek_pending
                    or getattr(self.video,'_frame_step_pending',None) is not None):
                QTimer.singleShot(20,apply)
                return
            self._deferred_frame_step=None
            self._frame_step(backwards)
        QTimer.singleShot(20,apply)

    def _sync_play_button(self, paused: bool) -> None:
        if not paused and getattr(self, "_reasr_preview_project", None) is not None:
            from .studio_reasr_batch import stop_preview

            stop_preview(self)
        if paused and not getattr(self, "_rate_transition", False):
            self._clear_shuttle_rate()
        # Registered (not just set) so a theme switch keeps the current glyph.
        from ..design.themed_icons import install_themed_icon
        install_themed_icon(self.play_button, "fa5s.play" if paused else "fa5s.pause", "on_accent")

    def _settled_original_picture(self):
        # A source with an already presented, seek-settled picture owns the playback clock.
        # Followers may catch up after play. Audio and exact-seek readiness remain mandatory.
        video=self.video
        scene=getattr(self,'video_compositor',None)
        base=getattr(scene,'_base_layer',None) or {}
        return bool(getattr(self,'_playback_mode',None)=='source' and base.get('primary_media')
                    and getattr(video,'_media_attached',False) and not video._clock_only
                    and not video.playback_position_snapshot().exact_seek_pending)

    def _original_can_start(self):
        return (self._settled_original_picture() and not self.video._seek_hold_active
                and self._playback_buffers_ready(include_overlays=False))

    def _playback_buffers_ready(self, *, include_seek=True, include_audio=True, include_overlays=True) -> bool:
        seek=getattr(self,'_caption_seek_preparation',None)
        if include_seek and seek is not None and seek.pending is not None:return False
        if include_seek and getattr(self, '_playback_mode', '') == 'cut_preview':
            # The new file may still be opening when the first PCM is ready.
            # Starting the sink then permanently advances sound by the load time.
            from ..playback.frame_readiness import video_frame_witness
            if (getattr(self.video.controller, 'observed_frame', None) and
                    not video_frame_witness(self.video, settling_seek=True)['ready']):
                return False
        if include_audio and not getattr(self, '_silent_preview_selected', False) and not self.audio_engine.ready_for_playback():
            return False
        if not include_overlays:return True
        scene = getattr(self, "video_compositor", None)
        if scene is not None:
            layers = list(scene._layers)
            if scene._composes_base and scene._base_layer:
                layers.append(scene._base_layer)
            for layer in layers:
                source = scene._players.get(str(layer.get("clip_id")))
                target = int(layer['source_ms'])
                within_frame = source is not None and (layer.get('one_frame') or
                                                       source.pts_ms <= target < int(getattr(source, 'frame_end_ms', 0)))
                if source is not None and (source.image.isNull() or (not within_frame and abs(source.pts_ms-target) > 100)):
                    if source.performance_snapshot().get("state") not in {"FAILED", "EOF"}:
                        return False
        return True

    def _audio_output_state_changed(self, state):
        if isinstance(state, dict) and state.get('state') == 'PROJECT_PCM_REFUSED':
            cut = getattr(self, '_cut_preview', None)
            if cut is not None and cut.bound and state.get('source_path') == cut.bound[2]:
                cut.refused_audio_path = cut.bound[2]
                self._sync_video_compositor(int(self.timeline.playhead_ms))
            return
        self.video._advance_buffered_play()
        readiness = self.audio_engine.playback_readiness()
        failed = readiness.failed
        if failed and not getattr(self, '_silent_preview_selected', False):
            if not self.video._paused:
                self.video.set_paused(True)
                self._audio_playback_failed("素材音频解码失败" if readiness.reason == "DECODER_FAILED" else "音频输出设备不可用")
            self._show_audio_status('音频输出不可用 · 工程可编辑，播放已暂停')
        elif self.audio_engine.ready_for_playback() and not getattr(self, '_silent_preview_selected', False):
            self.audio_status_banner.hide()

    def _show_audio_status(self, text):
        self.audio_status_label.setText(text)
        self.audio_status_banner.show()
        self.audio_silent_button.setVisible(not getattr(self, '_silent_preview_selected', False))

    def _retry_audio_output(self):
        self._silent_preview_selected=False
        self._show_audio_status('正在重新准备音频 · 可继续编辑或暂停取消')
        self.audio_engine.retry_playback_output()
        self.video.playback_prepare()
        if getattr(self.video,'_clock_only',False):
            self.video.set_external_clock_enabled(bool(getattr(getattr(self,'_audio_playback_decision',None),'has_owner',False)))
        self.video.set_paused(False)

    def _select_silent_preview(self):
        self.video.set_paused(True)
        self.audio_engine.unload()
        self.audio_engine.set_output_suppressed(True)
        self._silent_preview_selected=True
        self._show_audio_status('无声预览 · 音频输出已停用；点击“重试音频”恢复声音')
        if not getattr(self.video,'_media_has_video',True):
            self.video._clock_only=True
        self.video.set_external_clock_enabled(False)
        self.video.set_paused(False)

    def _audio_playback_failed(self, reason):
        """A bounded failed play ends waiting; only explicit actions retry/silence."""
        from PySide6.QtWidgets import QMessageBox
        self._sync_play_button(True)
        self._show_audio_status('音频输出失败 · 工程可编辑；请重试音频或选择无声预览')
        if getattr(self, '_close_requested', False) or self.project is None:return
        if getattr(self, '_audio_failure_dialog', None) is not None:return
        box=QMessageBox(self)
        box.setWindowTitle('音频输出未就绪')
        box.setText('音频输出失败，播放已停止等待；工程仍可编辑。')
        box.setInformativeText(str(reason)[:400]+'\n检查输出设备后可只重试音频，或明确选择无声预览。')
        retry=box.addButton('重试音频',QMessageBox.ButtonRole.AcceptRole)
        silent=box.addButton('无声预览',QMessageBox.ButtonRole.ActionRole)
        box.addButton('保持暂停',QMessageBox.ButtonRole.RejectRole)
        project=self.project
        self._audio_failure_dialog=box
        def completed(_result):
            self._audio_failure_dialog=None
            if self.project is not project or getattr(self,'_close_requested',False):return
            if box.clickedButton() is retry:
                self._retry_audio_output()
            elif box.clickedButton() is silent:
                self._select_silent_preview()
            box.deleteLater()
        box.finished.connect(completed)
        box.open()

    def _playhead_target_rule(self) -> str:
        """'edit' while a paused user-placed playhead decides Q/W; else the clock rule."""
        if getattr(self, '_review_mode', False):
            return 'clock'
        return 'edit' if bool(getattr(getattr(self, 'video', None), '_paused', True)) else 'clock'

    @observed('player.state')
    def _playback_state_changed(self, paused: bool) -> None:
        if not paused:
            self._paused_piece_start = None
        if getattr(self, '_closing_project', False):
            return
        if hasattr(self, 'timeline'):
            self._sync_navigation_playback_intent(paused)
        masks = getattr(self.video, 'object_masks', None)
        if not paused and masks:
            masks.paused_edit_ms = None
        if not paused and hasattr(self, 'source_monitor'):
            self.source_monitor.pause()
        if getattr(self.video, '_seek_hold_active', False):
            # A seek during playback holds the picture until its audio is
            # ready. The user is still playing: no Q/W retarget, full GC,
            # thumbnail/governor switch or play-button flicker; the audio
            # graph still follows the hold so both clocks stop and resume.
            preparing=getattr(self,'_caption_seek_preparation',None)
            request=getattr(preparing,'pending',None)
            if request is not None and request.get('phase') in ('prepare', 'dispatch'):return
            if self.project and hasattr(self, "timeline"):
                self._sync_video_compositor(int(self.timeline.playhead_ms))
            return
        if paused and getattr(self, "_find_preparation_waiting", False):
            self._find_preparation_waiting = False
            if getattr(self, "_preparing_find_dialog", None) is not None and not self._close_requested:
                QTimer.singleShot(150, self, self._advance_find_preparation)
        if paused and self.project is not None and hasattr(self,'position_label'):
            _display_playhead_time(self, self.timeline.playhead_ms)
        if (paused and self.project is not None and not getattr(self, '_review_mode', False)
                and not getattr(self, '_manual_selection_hold', False)):
            # Paused in a gap: show the caption Q/W would edit (nearest boundary).
            # Inside a caption both rules agree; that selection is left alone.
            playhead = int(self.timeline.playhead_ms)
            runtime = getattr(self.session, 'runtime', None)
            if runtime is not None and not runtime.cues_at(playhead):
                self.cue_controller.sync_playhead_target(playhead, rule='edit')
        budget = getattr(self, '_playback_gc_budget', None)
        if budget is not None:
            budget.set_playing(not paused)
        thumbnails = getattr(getattr(self, 'timeline', None), '_thumbnails', None)
        set_playing = getattr(thumbnails, 'set_playing', getattr(thumbnails, 'set_paused', None))
        if callable(set_playing):
            set_playing(not paused)
        self._prepare_caption_window(int(getattr(self.timeline, 'playhead_ms', 0)))
        selection_state = getattr(getattr(self, 'timeline', None), 'playback_selection_state_changed', None)
        if callable(selection_state):
            selection_state()
        self._sync_play_button(paused)
        self._resource_governor.set_playback(not paused)
        settle = getattr(getattr(self, '_cut_preview', None), 'settle', None)
        if paused and callable(settle):
            settle()
        from .playback_selection_boxes import playback_state_changed as boxes_follow_playback
        boxes_follow_playback(self, paused)   # boxes show while paused only (2026-12-09)
        if paused and self.selected_cue_id and getattr(self, '_selection_needs_hydration', False):
            # Explicit fast review selections may defer their own inspector.
            getattr(self, '_select_cue_observation', self.select_cue)(self.selected_cue_id)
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
            if getattr(getattr(self, '_cut_preview', None), 'shift', 0):
                self._seek(target)               # the list's own times are not the film's
                return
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

    @observed('player.speed')
    def _set_speed(self, value: float) -> None:
        """An explicit dropdown choice persists across ordinary pauses."""
        self._manual_playback_rate = float(value)
        self._shuttle_rate = None
        self._apply_transport_rate(value)

    def _set_preview_scale(self, value: float, *, remember: bool = True) -> None:
        """Playback preview at full, 1/2 or 1/4 size, for main and follower video."""
        from PySide6.QtCore import QSettings
        from ..playback.platform_mpv import preview_scale_value
        scale = preview_scale_value(value)
        self.video.set_preview_scale(scale)
        compositor = getattr(self, "video_compositor", None)
        if compositor is not None:
            compositor.set_preview_scale(scale)
            if remember and getattr(self, 'project', None) is not None and self.video._paused:
                self._sync_video_compositor(int(self.timeline.playhead_ms))
        if remember:
            QSettings("2ByteASR", "2ByteASR").setValue("studio/preview_scale", scale)

    def _apply_transport_rate(self, value: float, *, resume_playback=True) -> None:
        # Internal pause/resume during a rate change is not a user pause.
        # Keep video Clock, the audio graph transport and the dropdown in the
        # same synchronous transition, through their existing public owners.
        prior_transition = getattr(self, "_rate_transition", False)
        self._rate_transition = True
        try:
            resume = bool(resume_playback and self.video.controller and not getattr(self.video, "_paused", True))
            if resume:
                # A speed change immediately resumes. Do not issue a second
                # exact seek to align the transient paused frame.
                if getattr(self, '_playback_mode', '') == 'cut_preview':
                    self.video.set_paused(True, align_position=False)
                else:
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
            else:
                recovery = getattr(self.video, '_recovery_request', None)
                intent = recovery.get('intent') if recovery is not None else None
                if intent is not None and intent['project'] is self.project:
                    intent['speed'] = float(value)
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
            cut = getattr(self, '_cut_preview', None)
            if direction <= 0 and getattr(cut, 'pending_start', None) is not None:
                cut.pending_start = None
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
                if self.video._paused and getattr(cut, 'automatic', False) and cut.bound is None:
                    # L from a paused source uses the same edit-list binding
                    # as Space. Repeated L while preparing only changes speed.
                    if getattr(cut, 'pending_start', None) is None:
                        self._toggle_playback()
                    return
                self.video.set_paused(False)
                self._sync_play_button(False)
        except RuntimeError as exc:
            self._show_video_error(str(exc))

    def _show_video_error(self, message: str) -> None:
        # The preview's own sentences say what happened and what to do; an exception's text does not.
        plain = message.startswith(('播放器', '预览播放器', '媒体', '显卡')) and message.endswith('。')
        self.save_state.setText(message if plain else '视频预览不可用')
        self.video.setToolTip(message)
