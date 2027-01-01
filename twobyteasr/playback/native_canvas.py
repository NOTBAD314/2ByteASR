"""Qt host for the native project transport. No per-frame image crosses Python."""

from __future__ import annotations

import time
import weakref

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QImage, QPainter, QPlatformSurfaceEvent

from .native_controller import NativeClock, NativeController
from .native_engine import InProcessCaptions
from .native_plan import encode, file_edl, project_edl
from .playback_plan import playback_plan
from .transport_coordinator import transport_of


class _ProjectPreview:
    """Studio's cut-preview interface for an already project-timed decoder.

    There is no edit-list file to write, bind or switch at a seam. The canvas
    keeps responsibility for the one graph revision that is actually audible.
    """

    session = None
    automatic = False
    shift = 0
    map = view = worker = pending_start = bound = ready = requested = None
    seek_sent = False

    def __init__(self, canvas):
        self._canvas = weakref.ref(canvas)

    def refresh(self, project):
        canvas = self._canvas()
        plan = playback_plan(project)
        if self.bound and self.bound[0] is plan:
            return
        self.bound = self.ready = (plan, plan, str(project.media.path or ""))
        self.requested = (plan, plan)
        if canvas and canvas.controller is not None:
            canvas.sync_plan(project, plan)

    def current(self):
        canvas = self._canvas()
        page = canvas._studio_page() if canvas else None
        if page is None or page.project is None:
            return None
        self.refresh(page.project)
        return self.bound

    def audio_layers(self, project_ms):
        page = self._canvas()._studio_page()
        return page._multitrack_audio_layers(project_ms) if page else []

    def request_play(self, _point):
        self.current()
        return False

    def place(self, _point):
        self.current()
        return "here"

    def abandon(self):
        self.bound = self.ready = self.requested = None

    close = abandon


class _Shuttle:
    """Use the existing Studio shortcuts, IME/focus guards and command palette."""

    def __init__(self, canvas):
        self._canvas = weakref.ref(canvas)

    def run(self, direction):
        canvas = self._canvas()
        if (
            not canvas
            or not canvas._navigation_visible
            or not canvas.controller
            or not canvas.controller.started
        ):
            return False
        page = canvas._studio_page()
        if page is None or not page.project:
            return False
        canvas.shuttle(direction)
        page._sync_play_button(canvas._paused)
        return True


class NativeCanvasMixin:
    native_playback = True
    _plan = None
    _edit_epoch = 0
    _hwnd = 0
    _fps = (30, 1)
    _in_poll = False
    _pending_position = None
    _native_error = ""
    _reattach = None
    _rejected_plan = None
    _runtime_revision = None

    def __init__(self, parent=None, *, studio_owner=None):
        super().__init__(parent, studio_owner=studio_owner)
        self._playback_clock = NativeClock()
        self._preview_binding = _ProjectPreview(self)
        self._native_shuttle = _Shuttle(self)
        self._captions = InProcessCaptions()
        self.destroyed.connect(self._captions.release)
        self.setAttribute(Qt.WA_NoSystemBackground)
        if studio_owner is not None:
            studio_owner._cut_preview = self._preview_binding
        self._ensure_controller_started()

    @property
    def clock_domain(self):
        return "project"

    def _ensure_controller_started(self):
        if self.controller is None:
            self.controller = NativeController(self)
            self.destroyed.connect(self.controller.close)
            self._attach()

    def _attach(self):
        ctl = self.controller
        if not ctl or not ctl.running or not ctl.started or not self.isVisible():
            return
        hwnd = int(self.winId())
        dpr = self.devicePixelRatioF()
        size = (max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr)))
        if self._hwnd != hwnd:
            ctl.engine.attach_window(hwnd, *size)
            self._hwnd = hwnd
        elif ctl.size != size:
            ctl.engine.resize(*size)
        ctl.size = size

    def event(self, event):
        if (
            event.type() == QEvent.PlatformSurface
            and self._hwnd
            and event.surfaceEventType() == QPlatformSurfaceEvent.SurfaceAboutToBeDestroyed
        ):
            ctl = self.controller
            if ctl and ctl.started and self._media_attached and not self._closing:
                state = ctl.poll()
                self._reattach = (
                    self._media_path,
                    self._ass_path,
                    state["position_ms"],
                    state["rate"],
                    state["playing"],
                )
            self._release()
        return super().event(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._reattach is not None and not self._closing:
            path, ass, ms, rate, play = self._reattach
            self._reattach = None
            self.load(path, ass, project_seconds=ms / 1000.0)
            self.set_speed(rate)
            if play:
                self.set_paused(False)
        self._attach()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._attach()

    def sync_plan(self, project, plan=None):
        plan = plan or playback_plan(project)
        if not self.controller:
            return
        page = self._studio_page()
        render = getattr(getattr(page, "_revision_store", None), "render", None)
        revision = getattr(render, "revision_id", None)
        if (plan is self._plan and self._media_attached
                and (self.controller.backend != "tb_media_runtime" or revision == self._runtime_revision)):
            return
        new_project = (
            self._plan is None
            or self._plan.project_identity != id(project)
            or self._rejected_plan is not None
        )
        reload = not new_project and (
            not self._media_attached
            or getattr(getattr(project, "_studio_state_runtime", None), "playback_invalidation", None)
            == "media_relink"
        )
        resume = None
        try:
            self.controller.start()
            if self.controller.backend == "tb_media_runtime":
                from .native_media_runtime import compile_edl
                try:
                    if new_project or reload:
                        self.controller.engine.video_cache.clear()
                    graph = compile_edl(project, plan, video_cache=self.controller.engine.video_cache)
                except (ValueError, KeyError, OSError, TypeError, AttributeError, ArithmeticError, RuntimeError) as error:
                    if not new_project and not reload:
                        resume = self.controller.poll()
                    self._retire_runtime(str(error))
                    new_project = True
                    graph = project_edl(project, plan)
            else:
                graph = project_edl(project, plan)
            try:
                self._submit(graph, new_project or reload)
            except RuntimeError as error:
                if self.controller.backend != "tb_media_runtime":
                    raise
                # Device opening can fail asynchronously before load_plan.
                if not new_project and not reload:
                    resume = self.controller.poll()
                self._retire_runtime(str(error))
                graph = project_edl(project, plan)
                self._submit(graph, True)
            if resume is not None:
                self._resume_compatibility(resume, resume["playing"])
            self._runtime_revision = revision
        except (ValueError, OSError, RuntimeError, TypeError, OverflowError) as exc:
            # A committed edit with an invalid projection must not leave an
            # old picture or sound running. Retry on the next plan revision.
            self._plan = plan
            self._rejected_plan = plan
            if self.controller.started:
                try:
                    self.controller.engine.load_plan('{"duration_ms":0}')
                except RuntimeError:
                    self._release()
                    self._ensure_controller_started()
                    self._plan = self._rejected_plan = plan
            self._paused = True
            self._media_attached = True
            self._last_load_error = f"原生预览无法应用剪辑，已停播。{exc}"
            self._set_startup_state("FAILED")
            self.error.emit(self._last_load_error)
            return
        self._rejected_plan = None
        if reload and page is not None:
            self.controller.engine.seek_ms(float(page.timeline.playhead_ms))
        self._plan = plan
        notice = " ".join(graph.get("warnings", ()))
        if notice:
            self.setToolTip(notice)
            if page is not None and getattr(page, "save_state", None) is not None:
                page.save_state.setText(notice)
        if page is not None:
            transport_of(page).enter_cut_preview()
            if getattr(page, "editor_shuttle", None) is not self._native_shuttle:
                old = getattr(page, "_reverse_timer", None)
                if old is not None:
                    old.stop()
                page.editor_shuttle = self._native_shuttle
            if new_project and hasattr(page.audio_engine, "bind"):
                page.audio_engine.bind(project)

    def _retire_runtime(self, reason):
        """Release the failed worker and its HWND before opening the compatibility transport."""
        from .native_media_runtime import extension
        ctl = self.controller
        ffmpeg = ctl.engine.ffmpeg
        ctl.engine.close()
        ctl.owns_captions = False
        ctl._overlays.clear()
        ctl.runtime_failure = reason
        timeline = getattr(self._studio_page(), "timeline", None)
        canvas = getattr(timeline, "canvas", None)
        if hasattr(canvas, "release_playhead"):
            canvas.release_playhead()
            timeline._presented_dissolves = False
            timeline.update()
        ctl.backend = "tb_playback"
        self._hwnd = 0
        ctl.engine = extension().open_compat(ffmpeg)

    def _resume_compatibility(self, state, playing):
        self.controller.engine.set_rate(state["rate"])
        self.controller.engine.seek_ms(state["position_ms"])
        if playing:
            self.controller.engine.play()
        self._pending_position = None
        self._playback_clock = NativeClock()

    def _submit(self, graph, new_project):
        data = encode(graph)
        self.controller.start()
        self._attach()
        if new_project:
            self.controller.engine.load_plan(data)
            self._edit_epoch = 0
        else:
            self._edit_epoch += 1
            self.controller.engine.hot_swap_plan(data, self._edit_epoch)
        self.controller.owns_captions = self.controller.backend == "tb_media_runtime" and "runtime_scene" in graph
        self._duration = self._duration_override = graph["duration_ms"] / 1000
        self._fps = tuple(graph["fps"])
        self._media_has_video = bool(graph["video"])
        self._media_attached = True
        self._clock_only = False
        self._timer.start()

    def load(self, media_path, ass_path="", *, start_seconds=None, project_seconds=None):
        if self._closing:
            return
        page = self._studio_page()
        project = getattr(page, "project", None)
        self._load_generation = getattr(self, "_load_generation", 0) + 1
        self._ensure_controller_started()
        self._startup_started_at = time.perf_counter()
        self._set_startup_state("MEDIA_OPENING")
        self._media_path = self.controller.path = str(media_path)
        self._ass_path = str(ass_path or "")
        self.controller.post_subtitle_file(ass_path)
        self._video_display_size = (0, 0)
        if project is not None:
            page._cut_preview = self._preview_binding
            self.sync_plan(project)
            self._preview_binding.refresh(project)
            if self._rejected_plan is not None:
                return
        else:
            self._submit(file_edl(media_path), True)
        # The project loader sends a source time for mpv. The project-time
        # engine must not apply a deleted head or a clip's speed twice.
        at = project_seconds if project_seconds is not None else start_seconds
        if project is not None and project_seconds is None:
            at = page.timeline.playhead_ms / 1000.0
        if at is not None and (at or self.controller.poll()["position_ms"]):
            self.controller.engine.seek_ms(at * 1000)
        self._poll("load", publish=False)

    def switch_media_async(self, media_path, ass_path=""):
        self.load(media_path, ass_path)
        return True

    def switch_media_at_async(
        self, media_path, ass_path="", *, project_ms=None, source_seconds=0.0, **_options
    ):
        self.load(
            media_path,
            ass_path,
            start_seconds=source_seconds,
            project_seconds=project_ms / 1000 if project_ms is not None else None,
        )
        return True

    load_as_seek = switch_media_at_async

    def enter_timeline_gap(self, project_ms, duration_ms):
        page = self._studio_page()
        if page is not None and page.project is not None:
            if self.controller is None:
                self.load(page.project.media.path, project_seconds=project_ms / 1000)
            else:
                self.sync_plan(page.project)

    enter_audio_only_source = enter_timeline_gap

    def _poll(self, reason="visual_tick", *, publish=True):
        ctl = self.controller
        if self._closing or not ctl or not ctl.running or not ctl.started or self._in_poll:
            return
        self._in_poll = True
        try:
            page = self._studio_page()
            if page is not None and page.project is not None and self._plan is not None:
                self.sync_plan(page.project)
            if self._rejected_plan is not None:
                return
            s = ctl.poll()
            if ctl.backend == "tb_media_runtime" and page is not None:
                ctl.engine.notify_timeline(page.timeline, s, self._fps)
                if s["error"] and page.project is not None:
                    # A failed renderer may already have exited. Do not submit
                    # a stripped layer stack or continue the old audio epoch.
                    was_playing = not self._paused
                    self._retire_runtime(s["error"])
                    self._submit(project_edl(page.project), True)
                    self._resume_compatibility(s, was_playing)
                    page._present_caption_scene()
                    return
            before = self._paused
            self._playback_clock.accept(s, self._fps, reason)
            self._paused = not s["playing"]
            self._playback_rate = s["rate"]
            self._base_time = s["position_ms"] / 1000
            self._last_audio_pts_ms = s["position_ms"] if s["clock"] == "audio" else None
            self._last_video_frame_pts_ms = s["pts_ms"]
            self._last_mpv_time_pos_ms = s["position_ms"]
            self._eof_reached = s["eof"] and self._paused
            size = s["width"], s["height"]
            if s["error"] and s["error"] != self._native_error:
                self._last_load_error = self._native_error = s["error"]
                self._set_startup_state("FAILED")
                self.error.emit(s["error"])
            if s["ready"]:
                self._native_error = self._last_load_error = ""
                if size != self._video_display_size and all(size):
                    self._video_display_size = size
                    self.video_display_size_changed.emit(*size)
                if self._startup_state != "READY":
                    self._set_startup_state("READY")
                if self._active_seek_trace:
                    self.mark_seek_stage("T5_first_target_frame")
                    self.mark_seek_stage("T6_seeking_false")
            if page is not None:
                audio = getattr(page, "audio_engine", None)
                if hasattr(audio, "observe"):
                    audio.observe(s)
            if before != self._paused:
                self.playback_state_changed.emit(self._paused)
            if publish and s["ready"] and self._pending_position != (s["epoch"], s["position_ms"]):
                self._pending_position = s["epoch"], s["position_ms"]
                # Studio converts the public seconds to integer milliseconds
                # by truncation. Keep the rounded label of a fractional frame.
                self.position_changed.emit((round(s["position_ms"]) + 1.0e-7) / 1000.0)
            if self._paused and s["ready"] and not s["audio"]["scrubbing"]:
                self._timer.setInterval(60)
            elif self._timer.interval() != 16:
                self._timer.setInterval(16)
        finally:
            self._in_poll = False

    def _visual_tick(self):
        self._poll()

    def _reconcile_position(self, *, preparing=False):
        self._poll()

    def prepare_loading_frame(self):
        self._poll()
        return self._startup_state == "READY"

    def visual_position(self):
        return self._base_time

    def set_paused(self, paused, *, align_position=True):
        if self._closing or not self.controller:
            return
        if not self.controller.started:
            # StudioReadiness pauses the previous transport at the beginning
            # of a real open. Let the D3D device start alongside disk I/O,
            # without reserving a device for an empty editor or starting audio.
            if paused and getattr(getattr(self._studio_page(), "_readiness", None), "active", False):
                self.controller.start()
            return
        if paused:
            self.controller.engine.pause()
        elif self._navigation_visible:
            if self._paused:
                from .playback_gc_budget import note_gui_interaction

                note_gui_interaction()
            self.controller.engine.play()
        self._poll("pause" if paused else "play", publish=False)

    def set_speed(self, value):
        if self.controller and self.controller.started:
            value = float(value)
            rate = max(0.25, min(abs(value), 4.0)) * (-1 if value < 0 else 1)
            self.controller.engine.set_rate(rate)
            self._poll("rate", publish=False)

    def set_source_rate_multiplier(self, value):
        # Clip rates have already been integrated in project_edl.
        self._source_rate_multiplier = 1.0

    def seek(self, seconds, *, accurate=True, project_ms=None, scrub_audio=None):
        if self._closing or not self.controller or not self.controller.started:
            return
        page = self._studio_page()
        if page is not None and page.project is not None:
            self.sync_plan(page.project)
        if scrub_audio is None:
            scrub_audio = not accurate or bool(getattr(page, "_timeline_scrub_active", False))
        point = float(project_ms) if project_ms is not None else float(seconds) * 1000
        end = round(self._duration * 1000)
        if (
            page is not None
            and end
            and self._paused
            and point == end - 1
            and getattr(page, "_shown_playhead_ms", None) == end
        ):
            point = end
        generation = self.controller.engine.seek_ms(point, scrub_audio=bool(scrub_audio))
        if self._active_seek_trace:
            self._active_seek_trace["generation"] = generation
        self._poll("seek", publish=False)

    def frame_step(self, backwards=False, *, repeat=False):
        if not self.controller or not self.controller.started:
            return False
        if not self._paused:
            self.set_paused(True)
        state = self.controller.poll()
        at = max(0, state["frame"] + (-1 if backwards else 1))
        self.seek(at * self._fps[1] / self._fps[0], scrub_audio=True)
        return True

    def shuttle(self, direction):
        if not self.controller or not self.controller.started:
            return
        if direction == 0:
            self.set_paused(True)
            self.set_speed(1.0)
            return
        current = self._playback_rate
        magnitude = min(4.0, 2 * abs(current)) if not self._paused and current * direction > 0 else 1.0
        self.set_speed(direction * magnitude)
        self.set_paused(False)

    def publish_compositor_overlay(
        self,
        overlay_id,
        source,
        target_rect,
        *,
        opacity=1.0,
        source_bounds=None,
        phase="",
        context=None,
        prepared_pixels=None,
    ):
        if not self.controller or source is None or target_rect.isEmpty():
            return False
        if self.controller.owns_captions and self.controller.caption_slot(overlay_id):
            return self.controller.post_remove_overlay(overlay_id)
        image = source if isinstance(source, QImage) else source.toImage()
        if source_bounds is not None and not source_bounds.isEmpty():
            image = image.copy(source_bounds)
        if opacity < 1.0:
            faded = QImage(image.size(), QImage.Format_ARGB32_Premultiplied)
            faded.fill(Qt.transparent)
            with QPainter(faded) as painter:
                painter.setOpacity(max(0.0, opacity))
                painter.drawImage(0, 0, image)
            image = faded
        box = tuple(v * self.devicePixelRatioF() for v in target_rect.getRect())
        ok = self.controller.image_overlay(overlay_id, image, box)
        if ok:
            self._active_compositor_overlays.add(int(overlay_id))
            self._compositor_overlay_contexts[int(overlay_id)] = dict(context or {})
        return ok

    def _release(self):
        self._timer.stop()
        self._sync_timer.stop()
        ctl, self.controller = self.controller, None
        if ctl:
            self.destroyed.disconnect(ctl.close)
            ctl.close()
        self._runtime_revision = None
        self._plan = self._pending_position = self._rejected_plan = None
        self._hwnd = 0
        self._media_attached = False
        self._preview_binding.close()

    def unload_project_media(self):
        self._reattach = None
        self._release()
        self._media_path = self._ass_path = ""
        self._paused = True
        self._base_time = self._duration = self._duration_override = 0.0
        self._startup_state = "READY"
        self._playback_clock = NativeClock()
        self._eof_reached = self._clock_only = False
        self._active_compositor_overlays.clear()
        if not self._closing:
            self._ensure_controller_started()

    def detach_player_for_close(self):
        self._reattach = None
        self._release()
        self._captions.release()
        super().detach_player_for_close()
