"""Studio owns one rolling preview session and rejects late worker receipts."""
from threading import Event, Thread
import base64
import os
import time

from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot

from ..playback.cut_preview import describe_primary_cut_preview
from ..playback.playback_plan import playback_plan
from ..playback.rolling_control import RollingProcess
from ..playback.transport_coordinator import transport_of
from ..playback.rolling_handoff import graph_for, payload, seek_cached
from ..playback.rolling_prefetch import Schedule
from ..playback.audio_playback_graph import AudioPlaybackGraph
from ..playback.rolling_output import QtAudioOutput, SampleQueue


class StudioRollingPreview(QObject):
    worker_event = Signal(object, object)

    def __init__(self, page, *, audio_factory=QtAudioOutput):
        super().__init__(page)
        self.page = page
        self._edit_seek = None
        self.audio_factory = audio_factory
        self.audio_graph = AudioPlaybackGraph()
        self.pulse = QTimer(self)
        self.pulse.setTimerType(Qt.TimerType.PreciseTimer)
        self.pulse.setInterval(5)
        self.pulse.timeout.connect(self._tick)
        self.requested = self.bound = self.session = None
        self.worker_event.connect(self._receive, Qt.ConnectionType.QueuedConnection)
        # Qt disconnects slots belonging to an object during destruction.
        # A non-QObject lifetime cell remains callable even after its C++ owner.
        lifetime = self._lifetime = []
        def dispose(*_):
            for channel in lifetime:
                channel.close()
            lifetime.clear()
        self.destroyed.connect(dispose)
        if hasattr(page.video, "playback_state_changed"):
            page.video.playback_state_changed.connect(self._transport_changed)

    def _tick(self):
        session = self.session
        if not session or not session.get("audio"):
            return
        audio = session["audio"]
        if self.page.project is None or session["plan"].project_identity != id(self.page.project):
            self.close()
            return
        failure = getattr(audio,"failure",lambda:None)()
        if failure:
            self._receive(session,{"status":"failed","reason":failure})
            return
        if self.page.video._playback_rate != 1.:
            # Rates requiring pitch-correct time stretch use the existing native route.
            point = audio.clock_sample()/48000
            resume = self.page.video.playback_intended
            self.abandon()
            self.page._seek(point)
            if resume:
                self.page.video.set_paused(False)
            return
        audio.tick()
        if self.session is not session:
            return
        session["played"] = audio.clock_sample()
        self._credit(session, session["played"])
        volume = getattr(self.page, "volume_slider", None)
        if volume is not None:
            audio.volume(volume.value()/100.)
        if audio.queue.starved and not session.get("deadline_hold") and not session["pending"] and audio.queue.playing:
            self._deadline_hold(session, audio.queue.cursor)
        elif session.get("deadline_hold") and audio.queue.available() and not session["pending"]:
            self._deadline_release(session)

    def _deadline_hold(self, session, sample):
        if session.get("deadline_hold") or session["pending"]:
            return
        resume = self.page.video.playback_intended
        session["deadline_hold"] = dict(sample=sample, resume=resume)
        audio = session.get("audio")
        if audio:
            audio.pause(True)
        self.page.video.set_paused(True)
        self.page._studio_trace("ROLLING_PREVIEW_PCM_DEADLINE", sample=sample, revision=session["graph"].revision)

    def _deadline_release(self, session):
        held = session.pop("deadline_hold", None)
        if held and held["resume"]:
            audio = session.get("audio")
            if audio:
                audio.pause(False)
            self.page.video.set_paused(False)

    @staticmethod
    def _credit(session, played):
        value = session["audio"].queue.cursor
        info = (session["serial"], value, played)
        if session.get("credit") != info:
            session["credit"] = info
            session["channel"].send(dict(command="clock", sample=value, played=played, serial=info[0]))

    def _clock(self):
        session = self.session
        if not session or not session.get("audio"):
            return {}
        audio = session["audio"]
        sample = audio.clock_sample()
        clock = getattr(self.page.video, "_playback_clock", None)
        state = (sample, audio.queue.playing, session["epoch"])
        if state != session.get("observation"):
            session["observation"] = state
            session["sequence"] = session.get("sequence", 0)+1
            session["observed_at"] = time.monotonic()
        return dict(source_path=self.bound[2] if self.bound else "", state="PAUSED" if not audio.queue.playing else "PLAYING",
            paused=not audio.queue.playing, estimated_source_ms=(sample+session["clock_offset"])/48,
            clock_sequence=session["sequence"], transport_generation=(getattr(clock, "generation", 0),),
            session_generation=1, endpoint_generation=1, source_generation=session["epoch"],
            clock_monotonic_ts=session["observed_at"], effective_rate=1.)

    def _release_edit_seek(self, token=None):
        guard = self._edit_seek
        if guard is None or (token is not None and token is not guard):
            return
        self._edit_seek = None
        old, installed, had_instance = guard
        if vars(self.page).get("_seek") is installed:
            if had_instance:
                self.page._seek = old
            else:
                del self.page._seek

    def _own_edit_seek(self, session):
        # The clip transaction publishes the graph first and its resulting
        # playhead second, then calls the page seek once on the same Qt stack.
        # Consume only that continuation. Ordinary seeks keep their normal path.
        page = self.page
        if not getattr(page, "_defer_clip_edit_seek", False) or not callable(getattr(page, "_seek", None)):
            return
        self._release_edit_seek()
        old = page._seek
        had = "_seek" in vars(page)
        def committed(seconds, *args, **kw):
            self._release_edit_seek()
            if self.session is not session or args or kw:
                return old(seconds, *args, **kw)
            point = round(seconds*1000)
            if point != session.get("edit_point"):
                self._retarget(session, point)
            sync = getattr(page, "_sync_multitrack_preview_at", None)
            if callable(sync):
                sync(point)
        guard = (old, committed, had)
        self._edit_seek = guard
        page._seek = committed
        QTimer.singleShot(0, self, lambda:self._release_edit_seek(guard))

    def _retarget(self, session, point):
        point = min(max(point, 0), session["spec"].duration_ms-1)
        session["serial"] += 1
        if session["pending"] is None:
            session["pending"] = {"resume":self.page.video.playback_intended}
        audio = session.get("audio")
        if audio:
            audio.pause(True)
            audio.queue.fence(Schedule(session["graph"]), point*48)
        self.page.video.set_paused(True)
        session["channel"].send(dict(command="edit", serial=session["serial"], point=point, point_sample=point*48,
            fence=True, **payload(session["graph"])))

    def _transport_changed(self, paused):
        session = self.session
        if session and "channel" in session:
            if session.get("audio"):
                session["audio"].pause(bool(paused) or session["pending"] is not None or session.get("warming", False))
            session["channel"].send(dict(command="transport", paused=bool(paused) and not session.get("warming") and not session.get("deadline_hold"), speed=self.page.video._playback_rate))

    def refresh(self, project):
        plan = playback_plan(project)
        if self.requested is not None and self.requested[0] is plan:
            return
        spec = describe_primary_cut_preview(project, plan)
        self.requested = (plan, spec)
        if self.bound is not None and self.bound[0].project_identity == plan.project_identity and self.bound[1] == spec:
            self.bound = (plan, spec, self.bound[2])
            session = self.session
            if session and "channel" in session and session["plan"] is not plan and session["pending"] is None:
                graph = graph_for(project, plan, spec)
                session.update(plan=plan, spec=spec, graph=graph, serial=session["serial"]+1)
                if session.get("audio"):
                    session["audio"].queue.fence(Schedule(graph))
                session["channel"].send(dict(command="edit", serial=session["serial"], point=self.page.timeline.playhead_ms,
                                             fence=False, **payload(graph)))

    def current(self):
        if self.bound is None or self.page.project is None:
            return None
        self.refresh(self.page.project)
        return self.bound if self.bound[0] is self.requested[0] else None

    def request_play(self, project_ms):
        if self.bound is not None:
            if self.session and self.session.get("warming"):
                self.session["warm_intent"] = not self.session.get("warm_intent", True)
                return True
            if self.session and (self.session.get("pending") or self.session.get("deadline_hold")):
                pending = self.session.get("pending") or self.session["deadline_hold"]
                if pending.pop("blocked", False):
                    pending["resume"] = True
                    self._retarget(self.session, int(self.page.timeline.playhead_ms))
                else:
                    pending["resume"] = not pending["resume"]
                return True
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
        frequency = 60 / max(1., float(page.video._playback_rate))
        fps = min((15, 20, 24, 30, 40, 48, 60), key=lambda candidate:abs(candidate-frequency))
        graph = graph_for(page.project, plan, spec)
        audio = None
        if spec.audible:
            if page.video._playback_rate != 1.:
                self.session = None
                page._studio_trace("ROLLING_PREVIEW_COMPATIBILITY", reason="native time stretch owns this transport rate")
                return False
            try:
                audio = self.audio_factory(SampleQueue(Schedule(graph), project_ms*48), self)
            except (ValueError, RuntimeError) as exc:
                self.session = None
                page._studio_trace("ROLLING_PREVIEW_COMPATIBILITY", reason=str(exc))
                return False
        session.update(serial=1, graph=graph, fps=fps, pending=None, audio=audio, warming=audio is not None,
            clock_offset=-project_ms*48, epoch=1, previous_clock=getattr(page.video, "_external_clock_provider", None),
            previous_clock_enabled=getattr(page.video, "_external_clock_enabled", False))
        def publish(event):
            if event["status"] == "pcm" and audio is not None:
                if session["cancelled"].is_set():
                    return
                raw = base64.b64decode(event["data"], validate=True)
                if len(raw) != event["sample_count"]*8:
                    raise ValueError("invalid rolling audio block")
                audio.queue.offer(event["revision"], event["project_sample"], raw)
                return
            try:
                self.worker_event.emit(session, event)
            except RuntimeError:
                pass
        size = page.video_compositor.raster_size()
        w, h = page.project.media.width, page.project.media.height
        if w and h:
            zoom = min(1., size.width()/w, size.height()/h)
            w, h = round(w*zoom), round(h*zoom)
        else:
            w, h = size.width(), size.height()
        channel = session["channel"] = RollingProcess(dict(**payload(graph), protocol="rolling-revisions-v1",
            width=max(2, w//2*2), height=max(2, h//2*2),
            start_ms=project_ms, serial=1, fps=fps, speed=page.video._playback_rate,
            audit=os.environ.get("TWOBYTEASR_ROLLING_TRACE") == "1", pcm_owner="application" if audio else "mpv"), publish)
        session["publish"] = publish
        page._studio_trace("ROLLING_PREVIEW_REQUEST", revision=plan.revision, runs=len(spec.runs), project_sample_fps=fps)
        if audio is not None:
            # The audio callback supplies decode credit even while Qt is
            # handling an edit. The GUI timer supplies the device's played position.
            def consumed():
                session["channel"].send(dict(command="clock", sample=audio.queue.cursor,
                    played=session.get("played", max(project_ms*48, audio.queue.cursor-800)), serial=session["serial"]))
            audio.queue.on_consumed = consumed
        self._lifetime.append(channel)
        channel.start()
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
        if status == "listening":
            from ..playback.rolling_mpv_options import install
            install(page.video.controller, message["url"], lambda:not session["cancelled"].is_set(), session["publish"],
                    pcm_clock=session.get("audio") is not None)
            return
        if status == 'attach':
            self.refresh(page.project)
            plan, spec = self.requested
            if plan.project_identity != session['plan'].project_identity or spec != session['spec']:
                self.close()
                return
            self._attach(plan, spec, message['url'], session['start_ms'])
            return
        if status == "first":
            if message["serial"] != session["serial"]:
                return
            session["warming"] = False
            pause = not session.get("warm_intent", True)
            if session.get("audio"):
                session["audio"].pause(pause)
            page.video.set_paused(pause)
            page._sync_play_button(pause)
            return
        if status == "player_held":
            if message["serial"] == session["serial"]:
                session["channel"].send(dict(command="held", serial=message["serial"]))
            return
        if status in {"adopted", "fenced", "ready", "presentable", "spliced", "hold", "deadline_miss", "deadline_ready", "end"}:
            if message["serial"] != session["serial"]:
                return
            if status == "deadline_miss" and not session.get("audio") and not session["pending"]:
                self._deadline_hold(session, message["project_sample"])
            if status == "deadline_ready" and not session["pending"]:
                self._deadline_release(session)
            if status == "fenced":
                if session["pending"] is None:
                    session["pending"] = {"resume":page.video.playback_intended}
                page.video.set_paused(True)
                def confirm():
                    try:
                        page.video.controller._send(["set_property", "pause", True], timeout=.4)
                        session["publish"](dict(status="player_held", serial=message["serial"]))
                    except (OSError, RuntimeError) as exc:
                        session["publish"](dict(status="hold", serial=message["serial"], reason=str(exc)))
                Thread(target=confirm, daemon=True, name="rolling-pause-fence").start()
            if status == "ready":
                seek_cached(page.video.controller, message, session["fps"],
                    lambda:self.session is session and session["serial"] == message["serial"] and not session["cancelled"].is_set(),
                    session["publish"])
            elif status in {"presentable", "spliced"}:
                point = message["project_sample"]//48
                page.video.set_project_time_mapping(enabled=True, timeline_in_ms=point, source_in_ms=message["transport_sample"]/48)
                session["warming"] = False
                session["clock_offset"] = message["transport_sample"]-message["project_sample"]
                session["epoch"] += 1
                pending = session["pending"]
                session["pending"] = None
                if session.get("audio"):
                    session["audio"].pause(not (pending and pending["resume"]))
                session["channel"].send(dict(command="accepted", serial=session["serial"]))
                if pending and pending["resume"] and status != "spliced":
                    page.video.set_paused(False)
                session["prime_limit"] = message["project_sample"]+(0 if status == "spliced" else 5*48000//session["fps"])
            elif status == "hold":
                if session["pending"] is None:
                    session["pending"] = {"resume":False}
                session["pending"]["blocked"] = True
                if session.get("audio"):
                    session["audio"].pause(True)
                page.video.set_paused(True)
                page._show_studio_hint("剪点尚无可确认的新画面，已暂停预览。")
            page._studio_trace("ROLLING_PREVIEW_"+status.upper(), **{k:v for k, v in message.items() if k != "signature"})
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
        session = self.session
        audio = session["audio"]
        owner = self.audio_graph.rolling_owner(spec.track_id, url, audible=spec.audible, dedicated=audio is not None)
        video.set_project_time_mapping(enabled=True, timeline_in_ms=start_ms, source_in_ms=0)
        video.set_external_clock_enabled(False)
        video.set_source_rate_multiplier(1.)
        if not video.switch_media_at_async(url, '', source_seconds=0., project_ms=start_ms,
                                           streaming=True, stream_audio=owner.mpv_output_enabled):
            controller.post_set_audio_enabled(False)
            video.set_project_time_mapping(enabled=False)
            self.close()
            page._show_studio_hint('未能连接实时剪辑预览。')
            return
        video.set_media_time_mapping({}, has_video=True)
        page._active_mpv_audio_enabled = owner.mpv_output_enabled
        self.bound = (plan, spec, url)
        transport_of(page).enter_cut_preview()
        video._duration = video._duration_override = spec.duration_ms/1000
        page._refresh_ass_preview()
        page._sync_video_compositor(start_ms)
        page._apply_active_video_track_volume(spec.track_id)
        page._studio_trace('ROLLING_PREVIEW_BOUND', revision=plan.revision, runs=len(spec.runs), project_ms=start_ms)
        if audio is None:
            video.set_paused(False)
            page._sync_play_button(False)
        else:
            if hasattr(video, "set_external_clock_provider"):
                video.set_external_clock_provider(self._clock, enabled=True)
            self.pulse.start()
            video.set_paused(True)
            serial = session["serial"]
            def first():
                deadline = time.monotonic()+3.
                while not session["cancelled"].is_set() and session["serial"] == serial and time.monotonic() < deadline:
                    try:
                        path = controller._send(["get_property", "path"], timeout=.3)
                        path = path.get("data") if isinstance(path, dict) else path
                        info = controller._send(["get_property", "video-frame-info"], timeout=.3)
                        if path == url and isinstance(info, dict) and info.get("data", info):
                            session["publish"](dict(status="first", serial=serial))
                            return
                    except (OSError, RuntimeError):
                        pass
                    time.sleep(.005)
                session["publish"](dict(status="hold", serial=serial, reason="no first video frame"))
            Thread(target=first, daemon=True, name="rolling-first-picture").start()

    def audio_layers(self, project_ms):
        _, spec, url = self.bound
        if self.session and self.session.get("audio"):
            return []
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
        if ("channel" in session and spec is not None and (session.get("audio") is not None or not spec.audible) and self.bound is not None
                and session["plan"].project_identity == plan.project_identity and int(self.page.timeline.playhead_ms) < spec.duration_ms):
            session["edit_point"] = int(self.page.timeline.playhead_ms)
            self._own_edit_seek(session)
            if session["plan"] is plan:
                return False
            graph = graph_for(project, plan, spec)
            point = max(0, int(self.page.timeline.playhead_ms))
            before, after = Schedule(session["graph"]), Schedule(graph)
            local = (session["pending"] is not None or
                   before.first_difference(after, point*48, min(before.stops[-1], after.stops[-1], point*48+9600)) is not None)
            audio = session.get("audio")
            point_sample = point*48
            allow_fast = bool(audio is not None and audio.queue.playing and session["pending"] is None and
                            not session["warming"] and audio.queue.cursor >= session.get("prime_limit", session["start_ms"]*48+12*48000//session["fps"]))
            if audio is not None:
                if audio.queue.playing or abs(point_sample-audio.queue.cursor) < 48 or (session["pending"] and session["pending"]["resume"]):
                    point_sample = min(audio.queue.cursor, after.stops[-1])
                if before.first_difference(after, audio.queue.cursor, audio.queue.end) is not None:
                    local = True
                if local:
                    audio.pause(True)
                audio.queue.fence(after, point_sample if local else None)
            session.update(plan=plan, spec=spec, graph=graph, serial=session["serial"]+1)
            self.bound = plan, spec, self.bound[2]
            if local:
                if session["pending"] is None:
                    session["pending"] = {"resume":self.page.video.playback_intended}
                if not allow_fast:
                    self.page.video.set_paused(True)
            session["channel"].send(dict(command="edit", serial=session["serial"], point=point, point_sample=point_sample, fence=local, allow_fast=allow_fast, **payload(graph)))
            self.page._studio_trace("ROLLING_PREVIEW_EDIT", revision=plan.revision, project_ms=point, fenced=local)
            return False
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
        transport_of(page).enter_gap()
        video.enter_timeline_gap(point, int(plan.duration_ms))
        page._studio_trace('ROLLING_PREVIEW_GRAPH_RETIRED', revision=plan.revision, project_ms=point)
        return resume

    def close(self):
        self._release_edit_seek()
        if getattr(self.page, '_close_requested', False):
            self.requested = None
        self.pulse.stop()
        session, self.session = self.session, None
        if session is not None:
            if session.get("audio"):
                session["audio"].queue.on_consumed = None
                session["audio"].close()
                if hasattr(self.page.video, "set_external_clock_provider"):
                    self.page.video.set_external_clock_provider(session["previous_clock"], enabled=session["previous_clock_enabled"])
            session['cancelled'].set()
            if 'channel' in session:
                session['channel'].close()
                if session['channel'] in self._lifetime:
                    self._lifetime.remove(session['channel'])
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
