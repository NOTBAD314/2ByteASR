"""Own asynchronous preparation and binding of a project-time cut preview."""
from __future__ import annotations

from pathlib import Path
from subprocess import SubprocessError
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import QObject, Qt, Signal, Slot

from ..playback import project_edl
from ..playback.audio_engine import studio_ffmpeg_path
from ..playback.cut_preview import (
    describe_primary_cut_preview, prepare_primary_cut_preview,
)
from ..playback.transport_coordinator import transport_of
from ..playback.playback_plan import playback_plan


class StudioCutPreview(QObject):
    completed = Signal(object)

    def __init__(self, page, *, automatic=False):
        super().__init__(page)
        self.page = page
        self.automatic = automatic
        self.temp = None
        self.requested = None
        self.bound = None
        self.loaded = None          # the list mpv has; after ``retune`` the bound one is another file
        self.ready = None
        self.worker = None
        self.thread = None
        self.outcome = None
        self.cancel = None
        self.pending_start = None
        self.completed.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        self.destroyed.connect(lambda: self.cancel.set() if self.cancel is not None else None)

    def _describe(self, project, plan):
        if self.automatic:
            return project_edl.describe(project, plan)
        return describe_primary_cut_preview(project, plan)

    def refresh(self, project):
        plan = playback_plan(project)
        if self.requested is not None and self.requested[0] is plan:
            return
        spec = self._describe(project, plan)
        self.pending_start = None
        self.requested = (plan, spec)
        if spec is not None and self.ready is not None and self.ready[1] == spec:
            self.ready = (plan, spec, self.ready[2])
            if (self.bound is not None and self.bound[1] == spec
                    and self.bound[0].project_identity == plan.project_identity):
                self.bound = self.ready
            return
        self.ready = None
        if self.worker is not None:
            if self.worker[1] != spec:
                self.cancel.set()
            return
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
        retain = (self.bound[2], self.loaded) if self.bound else ()
        temp = self.temp
        automatic = self.automatic

        self.outcome = None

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
            if self.worker is request:
                self.outcome = outcome
            try:
                self.completed.emit(outcome)
            except RuntimeError:
                pass

        self.thread = Thread(target=prepare, name='studio-cut-preview', daemon=True)
        self.thread.start()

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
            self.requested = (plan, self._describe(page.project, plan))
        current = self.requested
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

    def wait_for_edit_list(self):
        """An immediate Play after an edit may precede the worker's completion signal."""
        if not self.automatic or self.bound is not None or self.page.project is None:
            return False
        self.refresh(self.page.project)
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

    def recover_original(self):
        """If mpv rejects the EDL, return to the original decoder once for this revision."""
        if not self.bound or not isinstance(self.bound[1], project_edl.EditList):
            return False
        page = self.page
        if page.project is None or self.bound[0] is not playback_plan(page.project):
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

    def current(self):
        if self.bound is None or self.page.project is None:
            return None
        plan = playback_plan(self.page.project)
        if self.bound[0] is not plan:
            self.refresh(self.page.project)
        return self.bound if self.bound[0] is plan else None

    def bind(self, project_ms):
        if self.page.project is not None:
            self.refresh(self.page.project)
        if self.ready is None or self.page.project is None:
            return False
        plan, spec, path = self.ready
        if plan is not playback_plan(self.page.project) or self.bound is not None:
            return False
        page = self.page
        video = page.video
        if project_ms >= spec.duration_ms or not video._paused:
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
        if not video.switch_media_at_async(path, '', source_seconds=project_ms/1000, project_ms=project_ms):
            return False
        video.set_media_time_mapping({}, has_video=True)
        self.bound, self.loaded = self.ready, path
        transport_of(page).enter_cut_preview()
        video._duration_override = video._duration = spec.duration_ms/1000
        page._refresh_ass_preview()
        page._studio_trace('PLAYBACK_CUT_PREVIEW_BOUND', project_ms=project_ms,
                           clips=len(spec.runs), revision=plan.revision)
        return True

    def rebind(self, project_ms, timeout=.08):
        """Playing on after an edit: take the edited plan's own list when it is there at once."""
        project = self.page.project
        if not self.automatic or project is None or self.current() is not None:
            return False        # (a list that is loaded and still right only needs a seek)
        if not self._prepared(project, timeout):
            return False
        previous, self.bound = self.bound, None
        if self.bind(project_ms):
            return True
        self.bound = previous
        return False

    def _prepared(self, project, timeout):
        """The list of the present plan, waited for a moment."""
        self.refresh(project)
        deadline = monotonic() + timeout
        while self.ready is None and self.worker is not None:
            self.thread.join(max(0., deadline - monotonic()))
            outcome = self.outcome
            if outcome is None or outcome[0] is not self.worker:
                return False
            self._completed(outcome)        # its queued signal finds another worker and is ignored
        return self.ready is not None

    def retune(self, timeout=.08):
        """A track was muted, soloed or heard again: mpv keeps the pictures it plays, only their sound is another."""
        project, bound = self.page.project, self.bound
        if not self.automatic or project is None or bound is None or not isinstance(bound[1], project_edl.EditList):
            return False
        if self.current() is not None:
            return True
        spec = self.requested[1]
        if (bound[0].project_identity != playback_plan(project).project_identity or not isinstance(spec, project_edl.EditList)
                or (spec.track_id, spec.runs, spec.duration_ms) != (bound[1].track_id, bound[1].runs, bound[1].duration_ms)
                or not self._prepared(project, timeout)):
            return False
        self.bound = self.ready
        self.page._refresh_edit_playback_state()        # (the edit had put the page's clock on the single files)
        return True

    def abandon(self):
        if self.bound is None:
            return
        self.bound = None
        self.page._active_video_preview_key = ''
        self.page._refresh_edit_playback_state()
        self.page._refresh_ass_preview()

    def close(self):
        if self.cancel is not None:
            self.cancel.set()
        self.pending_start = None
        self.requested = self.ready = self.bound = None
        self.worker = None
        temp, self.temp = self.temp, None
        if temp is not None:
            Thread(target=temp.cleanup, name='studio-cut-retire', daemon=True).start()

    def audio_layers(self, project_ms):
        _, spec, path = self.bound
        if not spec.audible or project_ms >= spec.duration_ms:
            return []
        return [dict(track_id=spec.track_id, source_path=path, clip_id='project-time-cut-preview',
                     project_pcm=isinstance(spec, project_edl.EditList),
                     source_ms=project_ms, project_ms=project_ms, source_in_ms=0,
                     source_out_ms=spec.duration_ms, timeline_in_ms=0, timeline_out_ms=spec.duration_ms,
                     playback_rate=1., stream_index=0, audio_enabled=True, track_muted=False,
                     gain_db=0., project_gain_db=0., primary_media=True)]
