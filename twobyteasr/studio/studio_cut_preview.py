"""Own asynchronous preparation and binding of a project-time cut preview."""
from __future__ import annotations

from pathlib import Path
from subprocess import SubprocessError
from tempfile import TemporaryDirectory
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, Signal, Slot

from ..playback.audio_engine import studio_ffmpeg_path
from ..playback.cut_preview import (
    describe_primary_cut_preview, eligible_automatic_cut_preview, prepare_primary_cut_preview,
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
        self.ready = None
        self.worker = None
        self.cancel = None
        self.completed.connect(self._completed, Qt.ConnectionType.QueuedConnection)
        self.destroyed.connect(lambda: self.cancel.set() if self.cancel is not None else None)

    def _describe(self, project, plan):
        spec = describe_primary_cut_preview(project, plan)
        return spec if not self.automatic or eligible_automatic_cut_preview(project, plan, spec) else None

    def refresh(self, project):
        plan = playback_plan(project)
        if self.requested is not None and self.requested[0] is plan:
            return
        spec = self._describe(project, plan)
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
        ffmpeg = studio_ffmpeg_path()
        retain = (self.bound[2],) if self.bound else ()
        temp = self.temp
        automatic = self.automatic

        def prepare():
            try:
                path = prepare_primary_cut_preview(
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
            self.requested = (plan, self._describe(page.project, plan))
        current = self.requested
        if current[1] != request[1] or cancelled and not path:
            self._start()
            return
        if path:
            self.ready = (*current, path)
        page._studio_trace('PLAYBACK_CUT_PREVIEW_PREPARED', ready=bool(path), detail=error,
                           revision=plan.revision, runs=len(request[1].runs))

    def current(self):
        if self.bound is None or self.page.project is None:
            return None
        plan = playback_plan(self.page.project)
        if self.bound[0] is not plan:
            self.refresh(self.page.project)
        return self.bound if self.bound[0] is plan else None

    def bind(self, project_ms):
        if self.ready is None or self.page.project is None:
            return False
        plan, spec, path = self.ready
        if plan is not playback_plan(self.page.project) or self.bound is not None:
            return False
        page = self.page
        video = page.video
        if project_ms >= spec.duration_ms or not video._paused or not video._media_attached:
            return False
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
        self.bound = self.ready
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
        self.page._active_video_preview_key = ''
        self.page._refresh_edit_playback_state()
        self.page._refresh_ass_preview()

    def close(self):
        if self.cancel is not None:
            self.cancel.set()
        self.requested = self.ready = self.bound = None

    def audio_layers(self, project_ms):
        _, spec, path = self.bound
        if not spec.audible or project_ms >= spec.duration_ms:
            return []
        return [dict(track_id=spec.track_id, source_path=path, clip_id='project-time-cut-preview',
                     source_ms=project_ms, project_ms=project_ms, source_in_ms=0,
                     source_out_ms=spec.duration_ms, timeline_in_ms=0, timeline_out_ms=spec.duration_ms,
                     playback_rate=1., stream_index=0, audio_enabled=True, track_muted=False,
                     gain_db=0., project_gain_db=0., primary_media=True)]
