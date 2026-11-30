"""Studio owns one rolling preview session and rejects late worker receipts."""
from dataclasses import asdict
import json
import subprocess
import sys
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, Signal, Slot

from ..playback.cut_preview import describe_primary_cut_preview
from ..playback.playback_plan import playback_plan
from ..playback.rolling_audio_cache import RollingAudioPreparation
from ..system.processes import popen_hidden_subprocess


class StudioRollingPreview(QObject):
    worker_event = Signal(object, object)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.requested = self.bound = self.session = None
        self.audio_preparation = RollingAudioPreparation()
        self.destroyed.connect(self.audio_preparation.close)
        self.worker_event.connect(self._receive, Qt.ConnectionType.QueuedConnection)

    def refresh(self, project):
        plan = playback_plan(project)
        if self.requested is not None and self.requested[0] is plan:
            return
        spec = describe_primary_cut_preview(project, plan)
        self.requested = (plan, spec)
        self.audio_preparation.request(spec, getattr(getattr(self.page,'timeline',None),'playhead_ms',0))
        if self.bound is not None and self.bound[0].project_identity == plan.project_identity and self.bound[1] == spec:
            self.bound = (plan, spec, self.bound[2])

    def current(self):
        if self.bound is None or self.page.project is None:
            return None
        self.refresh(self.page.project)
        return self.bound if self.bound[0] is self.requested[0] else None

    def request_play(self, project_ms):
        if self.bound is not None:
            return False
        if self.session is not None:
            self.close()
            return True
        page = self.page
        self.refresh(page.project)
        plan, spec = self.requested
        if spec is None or not 0 <= project_ms < spec.duration_ms or not page.video._media_attached:
            page._studio_trace('ROLLING_PREVIEW_COMPATIBILITY',
                reason='no supported primary cut at the requested playback position')
            return False
        session = self.session = {'cancelled': Event(), 'process': None,
                                  'plan': plan, 'spec': spec, 'start_ms': project_ms}
        entry = '--studio-rolling-preview-worker'
        command = ([sys.executable, entry] if getattr(sys, 'frozen', False) else
                   [sys.executable, '-B', '-m', 'twobyteasr.playback.rolling_preview_worker'])
        frequency = 60 / max(1., float(page.video._playback_rate))
        fps = min((15, 20, 24, 30, 40, 48, 60), key=lambda candidate: abs(candidate-frequency))
        self.audio_preparation.request(spec, project_ms)
        prepared = self.audio_preparation.acquire()
        page._studio_trace('ROLLING_PREVIEW_REQUEST', revision=plan.revision, runs=len(spec.runs),
                           project_sample_fps=fps, transport_rate=page.video._playback_rate,
                           origin_audio_ranges=len(prepared.spans) if prepared else 0)

        def publish(event):
            try:
                self.worker_event.emit(session, event)
            except RuntimeError:
                pass

        def run():
            try:
                # The worker thread retains the artifact until the child has
                # closed all PCM file handles, including across project edits.
                request = json.dumps({**asdict(spec), 'start_ms': project_ms, 'fps': fps,
                                      'prepared_audio': prepared.spans if prepared else ()})
                with popen_hidden_subprocess(command, purpose='Studio rolling preview',
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True, encoding='utf8', own_process_tree=True) as process:
                    session['process'] = process
                    if session['cancelled'].is_set():
                        process.terminate()
                        return
                    process.stdin.write(request+'\n')
                    process.stdin.close()
                    final = False
                    for line in process.stdout:
                        message = json.loads(line)
                        final = message['status'] != 'listening'
                        publish(message)
                    if not final and not session['cancelled'].is_set():
                        publish({'status':'failed', 'reason':'preview worker exited before a receipt'})
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                publish({'status':'failed', 'reason':f'{type(error).__name__}: {error}'})

        Thread(target=run, name='studio-rolling-worker-control', daemon=True).start()
        return True

    @Slot(object, object)
    def _receive(self, session, message):
        if self.session is not session or session['cancelled'].is_set():
            return
        page = self.page
        if page.project is None or page._close_requested:
            self.close()
            return
        status = message['status']
        if status == 'listening':
            self.refresh(page.project)
            plan, spec = self.requested
            if plan.project_identity != session['plan'].project_identity or spec != session['spec']:
                self.close()
                return
            self._attach(plan, spec, message['url'], session['start_ms'])
            return
        page._studio_trace('ROLLING_PREVIEW_WORKER', **message)
        if status == 'failed':
            point = int(page.timeline.playhead_ms)
            page.video.set_paused(True)
            was_bound = self.bound is not None
            self.abandon()
            if was_bound:
                page._seek(point/1000)
            page._show_studio_hint('实时剪辑预览不可用，已回到原预览。')

    def _attach(self, plan, spec, url, start_ms):
        page = self.page
        video = page.video
        controller = video.controller
        video.set_project_time_mapping(enabled=True, timeline_in_ms=start_ms, source_in_ms=0)
        video.set_external_clock_enabled(False)
        video.set_source_rate_multiplier(1.)
        if not video.switch_media_at_async(url, '', source_seconds=0., project_ms=start_ms,
                                           streaming=True, stream_audio=spec.audible):
            controller.post_set_audio_enabled(False)
            video.set_project_time_mapping(enabled=False)
            self.close()
            page._show_studio_hint('未能连接实时剪辑预览。')
            return
        video.set_media_time_mapping({}, has_video=True)
        page._active_mpv_audio_enabled = spec.audible
        self.bound = (plan, spec, url)
        page._playback_mode = 'cut_preview'
        video._duration = video._duration_override = spec.duration_ms/1000
        page._refresh_ass_preview()
        page._sync_video_compositor(start_ms)
        page._apply_active_video_track_volume(spec.track_id)
        page._studio_trace('ROLLING_PREVIEW_BOUND', revision=plan.revision, runs=len(spec.runs), project_ms=start_ms)
        video.set_paused(False)
        page._sync_play_button(False)

    def audio_layers(self, project_ms):
        _, spec, url = self.bound
        if not spec.audible or project_ms >= spec.duration_ms:
            return []
        return [dict(track_id=spec.track_id, audio_enabled=True, source_path=url,
                     source_ms=project_ms, project_ms=project_ms, clip_id='project-time-cut-preview',
                     playback_rate=1., primary_media=True)]

    def fence_edited_graph(self, project):
        """Retire a changed stream before the committed edit refreshes the view."""
        session = self.session
        if session is None:
            return False
        self.refresh(project)
        plan, spec = self.requested
        if session['plan'].project_identity == plan.project_identity and session['spec'] == spec:
            return False
        bound = self.bound is not None
        self.close()
        if not bound:
            return False
        page = self.page
        video = page.video
        resume = video.playback_intended
        point = min(int(page.timeline.playhead_ms), int(plan.duration_ms))
        video.set_paused(True)
        if video.controller is not None:
            video.controller.post_set_audio_enabled(False)
        page._active_mpv_audio_enabled = False
        page._active_video_preview_key = ''
        page._playback_mode = 'multitrack'
        video.enter_timeline_gap(point, int(plan.duration_ms))
        page._studio_trace('ROLLING_PREVIEW_GRAPH_RETIRED', revision=plan.revision, project_ms=point)
        return resume

    def close(self):
        if getattr(self.page,'_close_requested',False):
            self.audio_preparation.request(None,0)
            self.requested=None
        session, self.session = self.session, None
        if session is not None:
            session['cancelled'].set()
            child = session['process']
            if child is not None and child.poll() is None:
                try:
                    child.terminate()
                except OSError:
                    pass
        self.bound = None

    def abandon(self):
        if self.bound is not None:
            self.close()
            page = self.page
            if page.video.controller is not None:
                page.video.controller.post_set_audio_enabled(False)
            page._active_mpv_audio_enabled = False
            page._active_video_preview_key = ''
            page._refresh_edit_playback_state()
            page._refresh_ass_preview()
        else:
            self.close()
