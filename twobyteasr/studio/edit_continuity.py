"""Playback goes on through an edit: W, Q, undo and redo while the film plays.

Such an edit used to run like a jump to the edit point. The picture went on
in the old plan until the edit was made, then the whole mix fell silent, an
independent BGM with it, and played its last moments again.

Now the sound sets the time. It never stops; the edited plan is spliced into
it (``playback/continuous_pcm.py``). The picture stops first, on the last frame
that is still right, is sought a little ahead of the sound and starts when the
sound has got there. No black and no silence covers the change.

Where the sound cannot go on (no output, the end of the film, a plan that needs
FFmpeg, faster than ``FASTEST``) the ordinary seek with its fence takes over.

At another speed the same happens: what computer and player need are real
milliseconds, and that many times the speed goes by in the project meanwhile.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, Qt, QTimer

#: Up to this speed an edit goes on in the running sound. (Shuttling at 4x and 8x jumps as before.)
FASTEST = 2.
#: Up to here past an edit playback simply goes on; from further away its undo jumps back to it.
NEAR_MS = 1000
#: How far ahead of the sound the picture is sought at first; then what the last seeks took.
LEAD_MS = 150
LEAD_LIMITS = (100, 400)
#: A picture that got ready later than this is sought again, each time this much further ahead.
LATE_MS = 25
RETRY_MS = 100
TRIES = 3
#: An edit that has not asked for its picture by now (it failed) gets it back all the same.
FORGOTTEN_MS = 600
#: How often it is looked whether a change of the sound alone has reached the running sound, and for how long.
TAKEN_MS = 20
TAKEN_LIMIT_S = .8
#: So long after the picture has started again its distance to the sound is looked at once.
SETTLE_MS = 200
#: Two places in the film that are the same one, each rounded to milliseconds.
ROUNDED_MS = 2
#: Further apart than this (a busy computer started it late) the picture is sought once more.
APART_MS = 60


def continuity_of(page) -> EditContinuity | None:
    owner = getattr(page, '_edit_continuity', None)
    if owner is None and isinstance(page, QObject) and hasattr(page, 'audio_engine') and hasattr(page, 'video'):
        owner = page._edit_continuity = EditContinuity(page)
    return owner


def linked_audio_tracks(project, time_ms):
    """Audio tracks that play the own sound of the film under the playhead, and nothing else there."""
    from ..timeline.studio_clip_edit import video_track_locked
    films = {c.id for t in project.video_tracks if not video_track_locked(project, t)
             for c in t.clips if c.timeline_in_ms <= time_ms < c.timeline_out_ms}
    found = []
    for track in project.audio_tracks:
        here = [c for c in track.clips if c.timeline_in_ms < time_ms + NEAR_MS and c.timeline_out_ms > time_ms]
        if here and all(c.linked_video_clip_id for c in here) and any(c.linked_video_clip_id in films for c in here):
            found.append(track.id)
    return found


class EditContinuity(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.active = False
        self.holds = False          # stopped the picture for an edit: whatever seek follows has to let it go on
        self.expected = None        # (target, reference): the edit's own seek, still to come
        self.target_ms = None
        self.asked_ms = 0.
        self.sought_at = 0.
        self.lead = float(LEAD_MS)
        self.tries = 0
        self.plan = None            # what the running sound was made from
        self.rebound_ms = None
        self.checking = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._due)
        self.forgotten = QTimer(self)
        self.forgotten.setSingleShot(True)
        self.forgotten.setInterval(FORGOTTEN_MS)
        self.forgotten.timeout.connect(self._forgotten)
        self.started = None         # (project, clock generation, project time - mpv's own time): to be looked at
        self.corrections = 0
        self.settle = QTimer(self)
        self.settle.setSingleShot(True)
        self.settle.setInterval(SETTLE_MS)
        self.settle.timeout.connect(self._settled)
        self.taken_by = 0.
        self.taken = QTimer(self)   # runs while only the sound changes
        self.taken.setInterval(TAKEN_MS)
        self.taken.timeout.connect(self._taken)

    # ---- the edit
    def _speed(self):
        """How fast the running sound goes through the project."""
        look = getattr(self.page.audio_engine, 'timeline_speed', None)
        return look() if callable(look) else 1.

    def _possible(self, unseen=False):
        """Can the running sound go on? ``unseen``: with no picture to it now (its video track is switched off)."""
        page, video, speed = self.page, self.page.video, self._speed()
        return bool(page.project is not None and video.playback_intended
                    and (self.active or not (video._seek_hold_active or video._buffered_play_pending))
                    and video._startup_state == 'READY' and video.controller is not None and video.controller.running
                    and bool(video._clock_only or video._external_clock_enabled) == unseen and not video._playback_source_dead
                    and (unseen or video._media_has_video) and speed <= FASTEST
                    # Right after a change of speed the old sound may still play.
                    and abs(float(video._playback_rate) - speed) < 1e-6
                    and abs(float(getattr(page, '_shuttle_speed', 1.) or 1.) - speed) < 1e-6
                    and getattr(page, '_review_playback', None) is None and getattr(page, '_highlight_preview', None) is None
                    and not hasattr(getattr(page, '_cut_preview', None), 'request_play')      # keeps its own continuity
                    and page.audio_engine.timeline_position_ms() is not None)

    def begin(self, silence=(), from_ms=None, unseen=False):
        """Before anything of the edit: stop the picture, keep the sound. True while it applies.

        ``unseen``: also from a place that shows no picture, when the change brings one there.
        ``silence``: audio tracks that are wrong from ``from_ms`` on (None: at once). The one
        picture that mpv has already queued still comes; a seek to empty that queue gets there no sooner.
        """
        if not self._possible() and not (unseen and self._possible(unseen=True)):
            if self.active:
                self.stop()
            return False
        from ..playback.playback_plan import playback_plan
        engine = self.page.audio_engine
        if not self.active:
            self.active, self.tries, self.plan = True, 0, playback_plan(self.page.project)
        self.expected = self.target_ms = None
        self.timer.stop()
        self.settle.stop()
        self.taken.stop()
        self.forgotten.start()
        engine.hold_timeline()
        if silence:
            engine.silence_tracks(silence, *(() if from_ms is None else (from_ms, True)))
        self.holds = True
        self.page.video.begin_caption_seek_hold()
        return self.active

    def edited(self, target_ms, reference_ms=None):
        """The edit is made and asks for ``target_ms``, which was ``reference_ms`` before it."""
        if self.active:
            self.corrections = 1
            self.expected = int(target_ms), int(target_ms if reference_ms is None else reference_ms)

    def seek_target(self, ms):
        """Where the seek of the running edit goes; any other seek ends the continuity."""
        if not self.active:
            if self.taken.isActive():
                self.taken.stop()
                self.page.audio_engine.release_timeline()
            return ms
        page, engine = self.page, self.page.audio_engine
        position = engine.timeline_position_ms()
        if self.expected is None or self.expected[0] != ms or position is None:
            self.stop()
            return ms
        target, reference = self.expected
        self.expected = None
        speed = self._speed()
        move = target - reference
        if not -LEAD_LIMITS[1] * speed <= position - reference <= NEAR_MS * max(1., speed):
            move = round(target - position)     # the edit takes the playhead elsewhere, the sound goes with it
        elif move:
            move = max(move, round(target - position))      # never back into what lies before the edit
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        now = max(0., position + move)          # (an edit to the very start: half a millisecond of rounding)
        # The edited list is loaded by the time of a retry: a seek alone takes less, and what is too much is stood out.
        ahead = round(now + (RETRY_MS * self.tries + 50 if self.tries else self.lead) * speed)
        if ahead >= timeline_duration_ms(page.project) - NEAR_MS//4 * max(1., speed):
            self.stop()
            return ms
        self.forgotten.stop()
        engine.move_timeline(move)
        self._silence_changed(position, now, reference, target)
        self.target_ms, self.sought_at, self.rebound_ms = ahead, 0. if self.tries else time.monotonic(), None
        cut = getattr(page, '_cut_preview', None)
        if hasattr(cut, 'rebind') and cut.rebind(ahead):
            self.rebound_ms = ahead
        return ahead

    def take_rebound(self, ms):
        """The edited plan's list was loaded at this very position: a second seek would decode it twice."""
        rebound, self.rebound_ms = self.rebound_ms, None
        return rebound is not None and rebound == ms

    def sought(self):
        """The picture's seek is on its way: play on through the gate, as after any seek while playing.

        The canvas does that itself only where the seek is what stopped it. So also for a seek
        that ended the continuity: without it the film stood still for good.
        """
        if self.active and self.target_ms is not None:
            self.asked_ms = self.page.video.visual_position() * 1000
        if self.holds:
            self._let_go()

    def _let_go(self):
        video = self.page.video
        token = video.seek_hold.token
        QTimer.singleShot(0, self, lambda: video._resume_after_seek_hold(token))

    def _silence_changed(self, before_ms, after_ms, cut_ms, target_ms):
        from ..playback.playback_plan import playback_plan
        plan = playback_plan(self.page.project)
        early = cut_ms - before_ms > 1.         # the sound is not at the cut yet, and right until then
        if before_ms < cut_ms:
            # What counts is the film from the cut on. A part of a millisecond before it is still the part that stays.
            before_ms, after_ms = cut_ms, round(after_ms + cut_ms - before_ms)

        def heard(source, at):
            return [(x['audio_track_id'], x.get('source_path'), int(x.get('source_ms') or 0)) for x in source.audio_at(int(at))]
        # Right where the edit has moved the film to (Q), or not touched by it at all (an
        # independent BGM, which changes its place only with the splice). A sound that is not
        # at the cut yet comes to the film behind it, only that much later than the picture.
        fits = [*heard(plan, after_ms), *heard(plan, before_ms), *(heard(plan, target_ms) if early else ())]
        wrong = {track for track, path, place in heard(self.plan, before_ms)
                 if not any((track, path) == key[:2] and abs(place - key[2]) <= ROUNDED_MS for key in fits)}
        # (The engine counts with the move already.)
        self.page.audio_engine.silence_tracks(sorted(wrong), *((after_ms,) if early else ()))

    # ---- a change of the sound alone
    def tracks_changed(self, pictures=False):
        """A track was muted, soloed or heard again, by the user or by undo.

        No picture changes with that, so none is stopped or sought: the new mix is
        spliced into the running sound, and what is no longer in it ends at once.
        With ``pictures`` (a video track switched off or on) it goes like an edit that
        moves nothing. True: this was done here, nothing else has to follow the plan.
        """
        page, engine = self.page, self.page.audio_engine
        if self.active:
            # An edit is still waiting for its picture, whose list is an old one now.
            if self.target_ms is None or not self.begin():
                return False
            self.finish_edit()
            return True
        if not self._possible():
            if not pictures or not self.begin(unseen=True):
                return False
            self.finish_edit()
            return True
        from ..playback.playback_plan import playback_plan
        at = int(engine.timeline_position_ms())

        def heard(layers):
            return {(x.get('audio_track_id'), int(x.get('source_ms') or 0)) for x in layers}
        cut = getattr(page, '_cut_preview', None)
        if cut is not None and cut.bound is not None:
            before = cut.bound[0]
            if not cut.retune():
                if not pictures or not self.begin():
                    return False
                self.plan = before
                self.finish_edit()
                return True
            now = heard(before.audio_at(at))
        else:
            layers = engine.playing_layers()
            now, at = heard(layers), int(layers[0].get('project_ms') or 0) if layers else at
        gone = sorted({key[0] for key in now - heard(playback_plan(page.project).audio_at(at)) if key[0]})
        engine.hold_timeline(page.video._playback_clock.generation)
        if gone:
            engine.silence_tracks(gone)
        self.taken_by = time.monotonic() + TAKEN_LIMIT_S
        self.taken.start()
        return False

    def _taken(self):
        if self.page.audio_engine.timeline_taken() or time.monotonic() > self.taken_by:
            self.taken.stop()
            self.page.audio_engine.release_timeline()

    # ---- the picture meets the sound
    def ready(self, buffers):
        """The play gate: everything prepared, and the sound has reached the picture."""
        self.checking = True
        try:
            if not buffers():
                return False
        finally:
            self.checking = False
        if self.target_ms is None:
            return self.expected is None        # made, but its seek waits until the captions are painted
        position = self.page.audio_engine.timeline_position_ms()
        if position is None:
            return True         # the sound was fenced after all and waits as well
        now = time.monotonic()
        if self.sought_at:
            took = min((now - self.sought_at) * 1000, 2. * LEAD_MS)      # a busy window is no measure of seeks
            self.sought_at = 0.
            self.lead = min(LEAD_LIMITS[1], max(LEAD_LIMITS[0], .5 * self.lead + .5 * (took * 1.25 + 30)))
            from ..playback.playback_plan import playback_plan
            self.plan = playback_plan(self.page.project)
        # A seek shows the first frame at or after its target. That one is due when the sound is there.
        # (The canvas may count in source time, so only the distance is read from it.)
        video = self.page.video
        landed = 0. if video._playback_clock.exact_seek_pending else video.visual_position() * 1000 - self.asked_ms
        left = (self.target_ms + min(50., max(0., landed)) - position) / self._speed()
        if left > 1.5:
            if not self.timer.isActive():
                self.timer.start(max(1, round(left)))
            return False
        if left < -LATE_MS:
            self.tries += 1
            late = self.target_ms
            QTimer.singleShot(0, self, lambda: self._again(late))
            return False
        return True

    def _due(self):
        if self.active:
            self.page.video._advance_buffered_play()

    def _again(self, late):
        """The picture came too late for its place: seek it once more, further ahead."""
        position = self.page.audio_engine.timeline_position_ms() if self.active else None
        if position is not None and self.expected is None and self.target_ms == late:
            at = round(position)
            if self.tries <= TRIES:
                self.expected = at, at
            # else: this computer does not catch up; the ordinary seek waits with both.
            self.page._seek(at / 1000.)

    # ---- the end
    def finish_edit(self, waiting=True):
        """An edit that did not seek itself (refused, or nothing to show) still needs its picture back in step."""
        if self.active and self.expected is None and self.target_ms is None:
            at = round(self.page.audio_engine.timeline_position_ms() or self.page.timeline.playhead_ms)
            self.expected = at, at
        # (An edit of the captions seeks once the page has painted it.)
        if self.active and self.expected is not None and not (waiting and getattr(self.page, '_published_seek', None)):
            self.page._seek(self.expected[0] / 1000.)

    def _forgotten(self):
        self.finish_edit(waiting=False)
        if not self.active and self.holds:
            self._let_go()

    def hold_ended(self, resumed):
        """The canvas ends its hold: playing on, or a pause by the user or a failure."""
        self.holds = False
        if not self.active:
            return
        page, ahead, heard = self.page, self.target_ms, self.page.audio_engine.timeline_position_ms()
        if resumed:
            page._studio_trace('PLAYBACK_EDIT_CONTINUED', target_ms=ahead, tries=self.tries, lead_ms=round(self.lead))
        asked, shown = self.asked_ms, self._shown()
        self.stop()
        if resumed and ahead is not None and shown is not None:
            here = ahead + page.video.visual_position() * 1000 - asked
            self.started = page.project, page.video._playback_clock.generation, here - shown
            self.settle.start()
        if not resumed and ahead is not None and heard is not None:
            # Paused while the picture waited ahead of the sound: both stand where the sound was.
            at, project = round(heard), page.project
            QTimer.singleShot(0, self, lambda: self._stand(at, ahead, project))

    def _shown(self):
        """The place mpv itself reports, brought up to now while it runs. (The canvas clock runs by itself.)"""
        video, speed = self.page.video, self._speed()
        look = getattr(video.controller, 'observed_position', None)
        seen = look() if callable(look) else {}
        if seen.get('position') is None:
            return None
        age = 0. if video._paused else time.monotonic() - float(seen['observed_monotonic_ts'])
        return (float(seen['position']) + age * speed) * 1000 if 0. <= age < .5 else None

    def _settled(self):
        """Did the picture start when the sound was there? mpv may have been busy when it was told to."""
        page, video = self.page, self.page.video
        project, generation, offset = self.started
        sound, shown = page.audio_engine.timeline_position_ms(), self._shown()
        if (self.active or sound is None or shown is None or page.project is not project or video._paused or video._seek_hold_active
                or video._playback_clock.generation != generation or video._playback_clock.exact_seek_pending):
            return
        apart = (shown + offset - sound) / self._speed()        # as it is seen and heard
        page._studio_trace('PLAYBACK_EDIT_SETTLED', apart_ms=round(apart), sound_ms=round(sound))
        if abs(apart) > APART_MS and self.corrections > 0 and self.begin():
            self.corrections -= 1
            self.finish_edit()

    def _stand(self, at, ahead, project):
        page, video = self.page, self.page.video
        if (project is not None and page.project is project and not video.playback_intended
                and video.controller is not None and video.controller.running
                and abs(page.timeline.playhead_ms - ahead) <= 50):      # nothing else has moved it since
            page._seek(at / 1000.)

    def stop(self):
        self.active = False
        self.taken.stop()
        self.expected = self.target_ms = self.rebound_ms = self.plan = None
        self.timer.stop()
        if not self.holds:
            self.forgotten.stop()
        self.settle.stop()
        self.page.audio_engine.release_timeline()
