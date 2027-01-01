"""Translate Rust transport observations and overlay geometry to Studio protocols."""

from __future__ import annotations

import time
import weakref
from pathlib import Path

from PySide6.QtGui import QImage

from .native_engine import create_engine
from .playback_clock import PlaybackClock


class NativeClock(PlaybackClock):
    """Read-only during playback. Never extrapolate over an audio stall."""

    def accept(self, state, fps, source):
        now = time.monotonic()
        self._generation = self._source_generation = state["epoch"]
        self._actor_sequence = state["presented"]
        self._observed_perf_counter_ts = time.perf_counter()
        self._observed_monotonic_ts = now
        frame = state["presented_frame"]
        at = state["position_ms"]
        self._observed_media_ms = (
            frame * 1000 * fps[1] / fps[0] if state["ready"] and frame is not None else at
        )
        self._paused = not state["playing"]
        self._playback_rate = state["rate"]
        self._seeking = self._exact_seek_pending = not state["ready"] and not state["error"]
        self._seek_target_ms = at if self._seeking else None
        self._presentation_anchor_ms = at
        self._presentation_anchor_ts = now
        self._presentation_anchor_perf = self._observed_perf_counter_ts
        self._source = source
        self._snapshot = self._make_snapshot(now, at)
        self._record("native", accepted=True, reason=source)
        return self._snapshot

    def presentation_position_ms(self, **_time):
        return self._snapshot.presentation_media_ms

    def precise_presentation_ms(self):
        return self.presentation_position_ms()

    def media_frame_ms(self, rate=None, *, now_perf=None):
        return self._snapshot.observed_media_ms

    def sample_presentation(self, **_time):
        return self._snapshot


class NativeController:
    backend = "tb_playback"
    supports_native_subtitles = False
    _caption_boundary_publisher = None
    _position_observer = None

    def __init__(self, canvas):
        self.canvas = weakref.ref(canvas)
        self.engine = None
        self.owns_captions = False
        self.runtime_failure = ""
        self.caption_uploads = 0
        self.started = False
        self.running = True
        self.path = ""
        self.size = (1, 1)
        self._overlays = {}
        self._subtitle_path = ""
        self._visual_sequence = 0
        self.state = {
            "playing": False,
            "ready": False,
            "position_ms": 0.0,
            "duration_ms": 0.0,
            "rate": 1.0,
            "pts_ms": None,
            "presented_frame": None,
            "width": 0,
            "height": 0,
            "epoch": 0,
            "eof": False,
            "error": "",
            "backend": "",
            "fallback_reason": "",
            "presented": 0,
        }

    def start(self):
        if self.engine is None:
            self.engine = create_engine()
            self.started = True
            if hasattr(self.engine, "drain_traces"):
                self.backend = "tb_media_runtime"
                # Reserve ownership before Qt can publish a loading cover.
                # _submit confirms the projection or hands it back on fallback.
                self.owns_captions = True

    def poll(self):
        self.state = self.engine.poll_state()
        if self.runtime_failure:
            self.state["fallback_reason"] = self.runtime_failure
        return self.state

    @property
    def source_epoch(self):
        return self.state["epoch"]

    def owns_video_picture(self, _source):
        return self.running and self.state["ready"]

    @property
    def owned_frames(self):
        # The existing W handler samples cut_point before building its edit,
        # then releases the fence on a refused command. No per-page key patch.
        return self

    def cut_point(self, page, painted):
        canvas = self.canvas()
        if (
            not self.started
            or canvas is None
            or canvas._paused
            or canvas._playback_clock.exact_seek_pending
            or not canvas.playback_intended
        ):
            return painted
        return page.timeline._bounded_time_ms(round(self.engine.begin_edit()))

    def retain(self, held):
        if not held and self.running and self.started:
            self.engine.cancel_edit()

    def observed_frame(self):
        s = self.state
        ready = self.running and s["ready"] and s.get("window", False) and not s["error"]
        return {
            "status": "ready" if ready else "pending",
            "path": self.path,
            "source_generation": s["epoch"],
            "actor_sequence": s["presented"],
            "position": None if s["pts_ms"] is None else s["pts_ms"] / 1000,
            "frame_info": self.observed_properties()["video-frame-info"],
            "measurement": "wgpu queue present",
            "backend": s["backend"],
        }

    def observed_properties(self):
        s = self.state
        position = s["position_ms"] / 1000
        pts = s["pts_ms"]
        return {
            "pause": not s["playing"],
            "speed": s["rate"],
            "path": self.path,
            "time-pos": position,
            "playback-time": position,
            "duration": s["duration_ms"] / 1000,
            "video-pts": None if pts is None else pts / 1000,
            "video-frame-info": {}
            if pts is None
            else {"pts": pts / 1000, "estimated-frame-number": s["presented_frame"], "cursor": position},
            "video-out-params": {"w": s["width"], "h": s["height"], "dw": s["width"], "dh": s["height"]},
            "idle-active": not self.running,
            "seeking": not s["ready"],
            "eof-reached": s["eof"],
            "hwdec-current": s["backend"],
            "aid": "no",
            "sub-visibility": False,
            "sub-text": "",
        }

    def observed_property(self, name, default=None):
        return self.observed_properties().get(name, default)

    get_property = observed_property

    def observed_position(self):
        s = self.state
        return {
            "source": "native",
            "actor_sequence": s["presented"],
            "source_generation": s["epoch"],
            "position": s["position_ms"] / 1000,
            "paused": not s["playing"],
            "playback_rate": s["rate"],
            "observed_monotonic_ts": time.monotonic(),
            "observed_perf_counter_ts": time.perf_counter(),
            "seeking": not s["ready"],
            "seek_completed": s["ready"],
        }

    def source_alive(self, **_options):
        return bool(self.running and not self.state["error"])

    def actor_status(self):
        s = self.state
        return {
            "backend": self.backend,
            "thread_alive": self.running,
            "pipe_open": False,
            "frame_sequence": s["presented"],
            "painted_frames": s["presented"],
            "last_error": s["error"],
            "degraded": bool(s["fallback_reason"] or s["error"]),
        }

    def subtitle_diagnostics(self):
        return {
            "native_subtitles_supported": False,
            "subtitle_file": self._subtitle_path,
            "renderer": "tb_caption_fx" if self.owns_captions else "native-overlay",
            "sub-visibility": False,
            "sub-text": "",
        }

    def applied_seek_state(self):
        return {"generation": self.source_epoch, "applied": self.state["ready"]}

    def applied_visual_state(self):
        return {"sequence": self._visual_sequence, "subtitle": {}, "overlays": dict(self._overlays)}

    def set_paused(self, paused):
        canvas = self.canvas()
        if canvas is not None:
            canvas.set_paused(paused)

    def post_set_paused(self, paused, *, position_seconds=None):
        if position_seconds is not None:
            self.engine.seek_ms(float(position_seconds) * 1000)
        self.set_paused(paused)
        return self.running

    def post_set_speed(self, value):
        self.engine.set_rate(float(value))
        return True

    set_speed = post_set_speed

    def post_set_volume(self, _value):
        # mpv base sound always stays off. The audio facade sets master volume.
        return self.running

    set_volume = post_set_volume

    def post_set_audio_enabled(self, _enabled):
        return self.running

    set_audio_enabled = post_set_audio_enabled

    def post_set_subtitle_visible(self, _visible):
        # Subtitle images belong to the Studio overlay producer.
        return self.running

    set_subtitle_visible = post_set_subtitle_visible

    def post_subtitle_file(self, path):
        self._subtitle_path = str(path or "")
        return self.running

    set_subtitle_file = post_subtitle_file

    def caption_slot(self, slot):
        from .studio_mpv import ADVANCED_OVERLAY_ID, SEEK_COVER_OVERLAY_ID
        return int(slot) in (ADVANCED_OVERLAY_ID, SEEK_COVER_OVERLAY_ID)

    def image_overlay(self, slot, image, box):
        if self.owns_captions and self.caption_slot(slot):
            return self.post_remove_overlay(slot)
        if not self.running or not self.started or image.isNull():
            return False
        x, y, w, h = box
        ww, wh = self.size
        sw, sh = self.state["width"], self.state["height"]
        if sw and sh:
            scale = min(ww / sw, wh / sh)
            fw, fh = sw * scale, sh * scale
        else:
            fw, fh = ww, wh
        x, y = x - (ww - fw) * 0.5, y - (wh - fh) * 0.5
        if w <= 0 or h <= 0 or x >= fw or y >= fh or x + w <= 0 or y + h <= 0:
            return self.post_remove_overlay(slot)
        left, top, right, bottom = max(x, 0.0), max(y, 0.0), min(x + w, fw), min(y + h, fh)
        if (left, top, right, bottom) != (x, y, x + w, y + h):
            image = image.copy(
                round((left - x) * image.width() / w),
                round((top - y) * image.height() / h),
                max(1, round((right - left) * image.width() / w)),
                max(1, round((bottom - top) * image.height() / h)),
            )
        image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        rect = (left / fw, top / fh, (right - left) / fw, (bottom - top) / fh)
        if self.caption_slot(slot):
            self.caption_uploads += 1
        self.engine.set_overlay(int(slot), image.width(), image.height(), bytes(image.constBits()), rect)
        self._visual_sequence += 1
        self._overlays[int(slot)] = {"sequence": self._visual_sequence, "visible": True}
        return True

    # Keep the synchronous raw path for legacy control images. The mpv
    # post/ack cover protocol must not become a second seek owner.
    def set_raw_overlay(
        self,
        overlay_id,
        path,
        *,
        valid_when=None,
        on_applied=None,
        on_started=None,
        x,
        y,
        width,
        height,
        stride,
        display_width=None,
        display_height=None,
        offset=0,
        **_options,
    ):
        ok = False
        try:
            if self.owns_captions and self.caption_slot(overlay_id):
                ok = self.post_remove_overlay(overlay_id)
                return ok
            if not self.running or (valid_when and not valid_when()):
                return False
            if min(width, height) <= 0 or stride < width * 4 or stride * height > 128 * 1024 * 1024:
                return False
            if on_started:
                on_started()
            with Path(path).open("rb") as stream:
                stream.seek(int(offset))
                pixels = stream.read(stride * height)
            if len(pixels) != stride * height or (valid_when and not valid_when()):
                return False
            img = QImage(pixels, width, height, stride, QImage.Format_ARGB32_Premultiplied).copy()
            ok = self.image_overlay(overlay_id, img, (x, y, display_width or width, display_height or height))
            return ok
        except (OSError, RuntimeError, ValueError):
            return False
        finally:
            if on_applied:
                on_applied(ok)

    def post_remove_overlay(self, overlay_id, **_options):
        if self.running and int(overlay_id) in self._overlays:
            self.engine.remove_overlay(int(overlay_id))
            self._visual_sequence += 1
            self._overlays.pop(int(overlay_id), None)
        return True

    remove_overlay = post_remove_overlay

    def screenshot_to_file(self, path, *, mode="window", fast=False):
        w, h, pixels = self.engine.grab_frame(video_only=mode == "video")
        if not QImage(pixels, w, h, 4 * w, QImage.Format_RGB32).save(str(path)):
            raise OSError(f"预览帧保存失败 {path}")

    def close(self):
        if self.running:
            self.running = False
            self._position_observer = None
            if self.engine is not None:
                self.engine.close()

    close_soon = close
