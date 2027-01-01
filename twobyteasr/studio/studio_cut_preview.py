"""Own asynchronous preparation and binding of a project-time cut preview."""
from __future__ import annotations

from pathlib import Path
from subprocess import SubprocessError
from tempfile import TemporaryDirectory
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, Signal, Slot, QTimer

from ..playback import list_map, project_edl
from ..playback.audio_engine import studio_ffmpeg_path
from ..playback.cut_preview import (
    describe_primary_cut_preview, prepare_primary_cut_preview,
)
from ..playback.transport_coordinator import transport_of
from ..playback.playback_plan import playback_plan


class StudioCutPreview(QObject):
    """The edit list in the player, and the newest one beside it.

    ``bound`` is the list the player holds. After an edit it is usually older
    than the film, but most of the film is still in it at another time: ``map``
    and ``shift`` say where, and ``view`` is what the page plays through it.
    ``ready`` is the list written for the film as it is now.
    """
    completed = Signal(object)
    SETTLE_MS = 180            # the film stands still this long before the newest list is loaded
    GAP_SETTLE_MS = 24         # start a paused gap handoff on the next settled GUI turn
    SETTLE_TRIES = 20          # a seek or an opening file is waited for, never longer than this
    WRITE_LATER_MS = 150       # while the film plays, its next list is written after the edit is on screen
    WORTH_A_SEEK_MS = 500      # less film than this ahead is not worth a seek of its own

    def __init__(self, page, *, automatic=False):
        super().__init__(page)
        self.page = page
        self.automatic = automatic
        self.temp = None
        self.requested = None
        self.bound = None
        self.ready = None
        self.worker = None
        self.cancel = None
        self.pending_start = None
        self.map = None
        self.view = None
        self.shift = 0
        self.on_screen = None      # (clip, its source begin, its timeline begin) as last played; an edit clears the page's
        self._seek_sent = False
        self._settle_tries = 0
        self._settling_gap = None
        self._has_gap = False
        self.writing = QTimer(self)
        self.writing.setSingleShot(True)
        self.writing.setInterval(self.WRITE_LATER_MS)
        self.writing.timeout.connect(self._write)
        self.settling = QTimer(self)
        self.settling.setSingleShot(True)
        self.settling.setInterval(self.SETTLE_MS)
        self.settling.timeout.connect(self._settled)
        self.completed.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        self.destroyed.connect(lambda: self.cancel.set() if self.cancel is not None else None)

    def _describe(self, project, plan):
        if self.automatic:
            return project_edl.describe(project, plan)
        return describe_primary_cut_preview(project, plan)

    def _request(self, project, plan):
        spec = self._describe(project, plan)
        self.requested = (plan, spec)
        self._settling_gap = None
        self._has_gap = isinstance(spec, project_edl.EditList) and any(not r.path for r in spec.runs)
        return spec

    def refresh(self, project):
        plan = playback_plan(project)
        if self.requested is not None and self.requested[0] is plan:
            return
        spec = self._request(project, plan)
        self.pending_start = None
        same = None
        if spec is not None:
            if self.ready is not None and self.ready[1] == spec:
                same = self.ready
            elif (self.bound is not None and self.bound[1] == spec
                    and self.bound[0].project_identity == plan.project_identity):
                same = self.bound          # an undo came back to the film the player still holds
        if same is not None:
            self.writing.stop()
            self.ready = (plan, spec, same[2])
            if (self.bound is not None and self.bound[1] == spec and not self.shift
                    and self.bound[0].project_identity == plan.project_identity):
                self.bound = self.ready
                self.map = self.view = None
            if self.worker is not None and self.worker[1] != spec:
                self.cancel.set()
            return
        self.ready = None
        if self.worker is not None:
            if self.worker[1] != spec:
                self.cancel.set()
            return
        if self.automatic and self.bound is not None and getattr(self.page.video, 'playback_intended', False):
            if not self.writing.isActive():
                self.writing.start()       # the seek of this edit goes first
            return
        self._start()

    @Slot()
    def _write(self):
        self.writing.stop()
        if self.worker is None and self.ready is None and self.page.project is not None and not self.page._close_requested:
            self._start()

    def _start(self):
        request = self.requested
        if request is None or request[1] is None:
            return
        if self.temp is None:
            try:
                self.temp = TemporaryDirectory(prefix='2byteasr-cut-preview-', ignore_cleanup_errors=True)
            except OSError as exc:
                self.page._studio_trace('PLAYBACK_CUT_PREVIEW_PREPARED', ready=False, detail=str(exc))
                return
        self.worker = request
        cancel = self.cancel = Event()
        edl = isinstance(request[1], project_edl.EditList)
        ffmpeg = None if edl else studio_ffmpeg_path()
        retain = (self.bound[2],) if self.bound else ()
        temp = self.temp
        automatic = self.automatic

        def prepare():
            try:
                if cancel.is_set():
                    raise InterruptedError
                path = project_edl.prepare(request[1], Path(temp.name), retain, cancelled=cancel.is_set) if edl else prepare_primary_cut_preview(
                    request[1], ffmpeg, Path(temp.name), cancel, retain=retain, automatic=automatic,
                )
                outcome = (request, str(path), '')
            except InterruptedError:
                outcome = (request, '', 'superseded')
            except (OSError, ValueError, KeyError, RuntimeError, SubprocessError, StopIteration) as exc:
                outcome = (request, '', f'{type(exc).__name__}: {exc}')
            try:
                self.completed.emit(outcome)
            except RuntimeError:
                pass

        Thread(target=prepare, name='studio-cut-preview', daemon=True).start()

    @Slot(object)
    def _completed(self, outcome):
        request, path, error = outcome
        if self.worker is not request:
            return
        cancelled = self.cancel.is_set()
        self.worker = None
        self.cancel = None
        page = self.page
        if page.project is None or page._close_requested:
            self.requested = self.ready = None
            return
        plan = playback_plan(page.project)
        if self.requested is None or self.requested[0] is not plan:
            self._request(page.project, plan)
        current = self.requested
        if self.ready is not None and self.ready[0] is current[0]:
            self.settle()
            return                         # the wanted list exists already; this one was overtaken
        if current[1] != request[1] or cancelled and not path:
            self._start()
            return
        if path:
            self.ready = (*current, path)
        elif isinstance(request[1], project_edl.EditList):
            self.retry_plan = plan
        page._studio_trace('PLAYBACK_CUT_PREVIEW_PREPARED', ready=bool(path), detail=error,
                           revision=plan.revision, runs=len(request[1].runs))
        pending, self.pending_start = self.pending_start, None
        if (pending is not None and pending[0] is plan and pending[1] == page.video._play_intent_owner()
                and page.video._paused and page.video._navigation_visible):
            if path:
                page._toggle_playback()
            else:
                page._show_studio_hint(error or '录播索引未就绪，请重试。')
                page._sync_play_button(True)
        elif path:
            self.settle()

    def wait_for_edit_list(self):
        """An immediate Play after an edit may precede the worker's completion signal."""
        if not self.automatic or self.page.project is None:
            return False
        if self.bound is not None and self.current() is not None and self.whole():
            return False
        self.refresh(self.page.project)
        if self.writing.isActive():
            self._write()
        if self.worker is None and self.ready is None and getattr(self, 'retry_plan', None) is self.requested[0]:
            self.retry_plan = None
            self._start()
        if self.worker and self.requested[1] is not None:
            self.pending_start = (self.requested[0], self.page.video._play_intent_owner())
            spec = self.requested[1]
            if any(r.path.lower().endswith('.flv') for r in spec.runs) or any(
                    r[4].lower().endswith('.flv') for r in spec.sound or ()):
                self.page._show_studio_hint('正在为录播剪辑准备播放索引，再按播放可取消等待。')
            return True
        return False

    def prepare_paused(self):
        """Move the first EDL load out of Play, only on a settled, paused open."""
        page = self.page
        if (not self.automatic or self.bound or page.project is None or not self.requested
                or not isinstance(self.requested[1], project_edl.EditList) or not page.video._paused):
            return
        # Publishing the initial view can advance playback_revision after the
        # EDL worker finished. Reuse its file only if the current spec matches.
        self.refresh(page.project)
        if not self.ready or not isinstance(self.ready[1], project_edl.EditList):
            return
        owner = page.video._play_intent_owner()
        request = self.requested
        point = int(page.timeline.playhead_ms)
        delay = self.GAP_SETTLE_MS if self._has_gap else self.SETTLE_MS
        QTimer.singleShot(delay, self, lambda: self._bind_paused(request, owner, point))

    def _bind_paused(self, request, owner, point):
        page = self.page
        video = page.video
        if (self.requested is not request or self.bound or not self.ready or self.pending_start
                or page._close_requested or page.project is None or not page.isVisible()
                or not video._navigation_visible or not video._paused or video.playback_intended
                or video._startup_state != 'READY' or video.playback_source_dead
                or video._seek_hold_active or video._buffered_play_pending
                or video._play_intent_owner() != owner or int(page.timeline.playhead_ms) != point
                or video.playback_position_snapshot().exact_seek_pending
                or getattr(getattr(page, '_caption_seek_preparation', None), 'pending', None)
                or getattr(page, '_review_playback', None) is not None
                or getattr(page, 'export_workspace', None) is not None
                or playback_plan(page.project) is not request[0] or self.ready[0] is not request[0]
                or self.ready[1] != request[1]):
            return
        if self.bind(point):
            page._sync_video_compositor(point)
            page._studio_trace('PLAYBACK_CUT_PREVIEW_PAUSED', project_ms=point)

    def _behind(self):
        """The newest list is written, and the player would not play the film from here to its end."""
        page = self.page
        if (not self.automatic or self.ready is None or page.project is None
                or not isinstance(self.ready[1], project_edl.EditList)
                or self.ready[0] is not playback_plan(page.project)):
            return False
        return self.bound is None or self.current() is None or not self.whole()

    def settle(self):
        """After an edit, load its list while the film stands still. Play then only has to run it."""
        if self.automatic and getattr(self.page.video, '_paused', False) and self._behind():
            # A deletion leaving a hole needs the black segment and its PCM
            # schedule before Play. Refreshes of the same paused view must
            # not continually postpone the same handoff.
            if self._has_gap and self._settling_gap is self.ready and self.settling.isActive():
                return
            self._settling_gap = self.ready if self._has_gap else None
            self._settle_tries = 0
            self.settling.start(self.GAP_SETTLE_MS if self._has_gap else self.SETTLE_MS)

    @Slot()
    def _settled(self):
        page = self.page
        video = page.video
        if (page.project is None or page._close_requested or not video._paused or video.playback_intended
                or self.pending_start or not page.isVisible() or not video._navigation_visible
                or video.playback_source_dead or getattr(page, '_review_playback', None) is not None
                or getattr(page, 'export_workspace', None) is not None or not self._behind()):
            return                         # the next pause, edit or written list asks again
        if (video._startup_state != 'READY' or video._seek_hold_active or video._buffered_play_pending
                or video.playback_position_snapshot().exact_seek_pending
                or getattr(page, '_timeline_scrub_active', False)
                or getattr(getattr(page, '_caption_seek_preparation', None), 'pending', None)):
            self._settle_tries += 1
            if self._settle_tries < self.SETTLE_TRIES:
                self.settling.start(self.SETTLE_MS)
            return
        point = int(page.timeline.playhead_ms)
        if self.bind(point):
            page._sync_video_compositor(point)
            page._studio_trace('PLAYBACK_CUT_PREVIEW_PAUSED', project_ms=point)

    def recover_original(self):
        """If mpv rejects the EDL, return to the original decoder once for this revision."""
        if not self.bound or not isinstance(self.bound[1], project_edl.EditList):
            return False
        page = self.page
        if page.project is None or self.current() is None:
            return False
        point = int(page.timeline.playhead_ms)
        intended = page.video.playback_intended
        self.ready = None
        self.abandon()
        page._studio_trace('PLAYBACK_EDL_REJECTED', project_ms=point)
        page._seek(point/1000, cut_jump=True)
        if intended:
            page.video.set_paused(False)
        return True

    def current(self, project_ms=None):
        """What plays the film as it is now, or None. An edit elsewhere leaves the player as it is."""
        if self.bound is None or self.page.project is None:
            return None
        plan = playback_plan(self.page.project)
        held = self.view or self.bound
        if held[0] is plan:
            return held
        self.refresh(self.page.project)
        if self.bound[0] is plan:
            return self.bound
        film = self._film()
        if film is None:
            return None
        point = int(self.page.timeline.playhead_ms if project_ms is None else project_ms)
        kept = list_map.serve(self.bound[1], film, point, self.shift)
        if kept is None:
            return None
        self.use(kept)
        return self.view or self.bound

    def note_clip(self, project_ms):
        """Remember which clip plays: after an edit it is the only witness of where the sample on screen went."""
        from ..timeline.studio_edit_sequence import runtime_of
        clip = runtime_of(self.page.project).segment_at(int(project_ms))
        self.on_screen = clip and (clip.id, clip.source_in_ms, clip.timeline_in_ms)

    def _film(self):
        """The film as it is now, when the list in the player can be compared with it."""
        film = self.requested[1] if self.requested is not None else None
        if (not self.automatic or self.bound is None or not isinstance(film, project_edl.EditList)
                or not isinstance(self.bound[1], project_edl.EditList)
                or self.bound[1].source_versions != film.source_versions
                or self.bound[0].project_identity != self.requested[0].project_identity):
            return None
        return film

    def whole(self):
        """Nothing between here and the end needs another list."""
        return self.map is None or self.map.until >= self.requested[1].duration_ms

    def serves(self, project_ms):
        return (self.map is None or self.map.serves(project_ms)
                or project_ms >= self.map.until >= self.requested[1].duration_ms)

    def begins_after(self, project_ms):
        """The beginning of what this map plays, for a position the player reports just before it.

        An exact seek there may answer with a picture up to 5 ms before the place. Taken literally that place is
        not in the map, and the whole newest list was loaded for it: 0.6 s of standstill (2026-12-25)."""
        early = self.map.since - project_ms if self.map is not None else 0
        return self.map.since if 0 < early <= 5 else project_ms

    def use(self, found):
        """Play the film through this map. The clock stays in project time; returns if captions must move."""
        plan, film = self.requested
        video = self.page.video
        moved = found.shift != self.shift
        path = self.bound[2]
        if found.shift == 0 and self.bound[1] == film:
            self.bound = self.ready = (plan, film, path)
            self.map = self.view = None
        else:
            loaded = self.bound[1]
            self.map = found
            self.view = (plan, project_edl.EditList(
                film.track_id, loaded.runs, film.duration_ms, loaded.sound if film.sound is not None else None,
                loaded.source_versions), path)
        self.shift = found.shift
        video.set_list_shift(found.shift)
        video._duration_override = video._duration = film.duration_ms/1000
        transport_of(self.page).enter_cut_preview()
        return moved

    def captions_moved(self):
        """The caption file in the player needs the times of the new map: at once, or with the edit's own refresh.

        While the page draws the captions itself the player's are hidden, and writing 10,000 of them competed with
        painting the cut (18 to 25 ms of the interpreter, 2026-12-26)."""
        page = self.page
        if getattr(getattr(page, '_caption_scene', None), 'active', False):
            page._preview_timer.start(80)
        else:
            page._refresh_ass_preview()

    def place(self, project_ms):
        """Have the player able to show this moment of the film as it is now.

        ``here``: it is in the list as it is mapped. ``seek``: the caller seeks
        in the loaded list. ``load``: the newest list was loaded at this place,
        which is the seek. Empty: only the original film can show it.
        """
        self._seek_sent = False
        if self.current(project_ms) is not None and self.serves(project_ms):
            return 'here'
        film = self._film()
        if film is None:
            return ''
        found = list_map.find(self.bound[1], film, project_ms, keep=self.shift)
        if found is not None:
            ahead = found.until - project_ms
            if self.page.video.playback_intended and ahead < self.WORTH_A_SEEK_MS and found.until < film.duration_ms:
                found = None
        if found is None:
            if self._load(project_ms):
                self._seek_sent = True
                return 'load'
            return ''
        if self.use(found):
            self.captions_moved()
        self.settle()
        return 'seek'

    def seek_first(self, project_ms):
        """Send the player to its place in the list before the page works out the rest: the picture takes longest."""
        page = self.page
        page._sync_decoder_cut_stop(project_ms, None)
        page.video.seek((project_ms + self.shift) / 1000, accurate=True, project_ms=project_ms)
        self._seek_sent = True
        if page.video._seek_hold_active:
            let_go = getattr(page.video.controller, 'let_seek_go', None)
            if callable(let_go):
                let_go()                   # a playing film stands still until its new picture is there

    @property
    def seek_sent(self):
        return self._seek_sent

    def take_seek(self):
        """True once after the seek of this place went out already, alone or as a load."""
        sent, self._seek_sent = self._seek_sent, False
        return sent

    def follow(self, position_ms, moved_ms):
        """The map with which the player plays on after an edit moved what it shows by ``moved_ms``, or None."""
        self.refresh(self.page.project)
        film = self._film()
        if film is None or not film.audible:
            return None
        point = int(position_ms) + moved_ms
        kept = list_map.serve(self.bound[1], film, point, self.shift - moved_ms)
        if kept is None or kept.until < film.duration_ms and kept.until - point < self.WORTH_A_SEEK_MS:
            return None
        return kept

    def bind(self, project_ms):
        if self.page.project is not None:
            self.refresh(self.page.project)
        if self.ready is None or self.page.project is None:
            return False
        if not self.page.video._paused:
            return False
        if self.bound is not None and (
                not self.automatic or self.bound[2] == self.ready[2] and not self.shift
                or self.current(project_ms) is not None and self.whole()):
            return False
        return self._load(project_ms)

    def _load(self, project_ms):
        """Put the newest list into the player at this place."""
        if self.ready is None:
            return False
        plan, spec, path = self.ready
        if plan is not playback_plan(self.page.project):
            return False
        page = self.page
        video = page.video
        if project_ms >= spec.duration_ms:
            return False
        if not video._media_attached and not (isinstance(spec, project_edl.EditList)
                                              and getattr(video, '_clock_only', False)):
            return False
        sync = getattr(video, '_av_sync_map', None)
        if sync is not None and not sync.is_identity:
            return False  # never reinterpret a known timestamp hole as content
        if (getattr(page, '_gain_preview_values', None) or getattr(page, '_project_gain_preview', None) is not None
                or getattr(page, '_video_transform_preview_overrides', None)
                or getattr(page, '_video_effects_preview_overrides', None)):
            return False
        video.set_project_time_mapping(enabled=False)
        video.set_external_clock_enabled(False)
        video.set_source_rate_multiplier(1.)
        load = video.switch_media_at_async if video._paused else video.load_as_seek
        if not load(path, '', source_seconds=project_ms/1000, project_ms=project_ms):
            if self.shift:
                video.set_list_shift(self.shift)      # the older list is still the one in the player
            return False
        video.set_media_time_mapping({}, has_video=True)
        self.bound = self.ready
        self.map = self.view = None
        self.shift = 0
        self.note_clip(project_ms)
        transport_of(page).enter_cut_preview()
        video._duration_override = video._duration = spec.duration_ms/1000
        page._refresh_ass_preview()
        page._studio_trace('PLAYBACK_CUT_PREVIEW_BOUND', project_ms=project_ms,
                           clips=len(spec.runs), revision=plan.revision)
        return True

    def abandon(self):
        if self.bound is None:
            return
        self.bound = None
        self._forget_map()
        self.page._active_video_preview_key = ''
        self.page._refresh_edit_playback_state()
        self.page._refresh_ass_preview()

    def _forget_map(self):
        self.map = self.view = None
        if self.shift:
            self.shift = 0
            self.page.video.set_list_shift(0)

    def close(self):
        if self.cancel is not None:
            self.cancel.set()
        self.pending_start = None
        self.settling.stop()
        self._settling_gap = None
        self.writing.stop()
        self.requested = self.ready = self.bound = None
        self._forget_map()
        self.worker = None
        temp, self.temp = self.temp, None
        if temp is not None:
            Thread(target=temp.cleanup, name='studio-cut-retire', daemon=True).start()

    def audio_layers(self, project_ms):
        _, spec, path = self.bound
        at = project_ms + self.shift
        if not spec.audible or not 0 <= at < spec.duration_ms or project_ms >= (self.view or self.bound)[1].duration_ms:
            return []
        return [dict(track_id=spec.track_id, source_path=path, clip_id='project-time-cut-preview',
                     project_pcm=isinstance(spec, project_edl.EditList),
                     source_ms=at, project_ms=project_ms, source_in_ms=0,
                     source_out_ms=spec.duration_ms, timeline_in_ms=0, timeline_out_ms=spec.duration_ms,
                     playback_rate=1., stream_index=0, audio_enabled=True, track_muted=False,
                     gain_db=0., project_gain_db=0., primary_media=True)]
