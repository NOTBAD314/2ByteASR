"""Qt video-frame compositor for overlapping Studio video tracks.

The lowest visible layer is the mpv base. This widget paints only overlays.
Each overlay is a SecondaryVideoSource that follows Project PlaybackClock via
ClipTimeMapper source timestamps. Overlay players never write the clock.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import asdict, dataclass, is_dataclass
import os
from pathlib import Path
from time import perf_counter, perf_counter_ns
from typing import Any, Mapping

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget


_RESOLVED_PATHS: dict[str, Path] = {}


def _resolved(path: str) -> Path:
    """Path.resolve() opens every component on Windows; composition is synced
    on each playback tick with the same few media paths."""
    resolved = _RESOLVED_PATHS.get(path)
    if resolved is None:
        resolved = Path(path).resolve()
        if len(_RESOLVED_PATHS) > 256:
            _RESOLVED_PATHS.clear()
        _RESOLVED_PATHS[path] = resolved
    return resolved

from ..timeline.clip_time_mapper import frame_tolerance_ms
from ..media.animated_gif import is_frame_image
from .audio_playback_graph import AudioPlaybackDecision, AudioPlaybackGraph
from .secondary_video import SecondaryVideoSource, SourceState
from .studio_mpv import VIDEO_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID
from . import transform_gizmo


# ADR-0005（四十五轮）：混合模式 → QPainter 合成模式。
_BLEND_COMPOSITION_MODES = {
    "normal": QPainter.CompositionMode.CompositionMode_SourceOver,
    "screen": QPainter.CompositionMode.CompositionMode_Screen,
    "multiply": QPainter.CompositionMode.CompositionMode_Multiply,
    "overlay": QPainter.CompositionMode.CompositionMode_Overlay,
    "softLight": QPainter.CompositionMode.CompositionMode_SoftLight,
    "addition": QPainter.CompositionMode.CompositionMode_Plus,
}


def _hex_rgb(color: str) -> tuple[int, int, int]:
    value = QColor(str(color or "#00FF00"))
    return value.red(), value.green(), value.blue()


def apply_chroma_key(image: QImage, chroma: Mapping[str, Any]) -> QImage:
    """numpy 色键：RGB 距离掩码 → alpha；similarity 内全透，smoothness 带内渐变。

    spillSuppression：掩码边缘的绿色溢出钳制（g 不超过 max(r,b)+30）。
    输入假定 Format_ARGB32（set_composition 已统一转换）。
    """
    similarity = max(0.0, min(1.0, float(chroma.get("similarity", 0.32) or 0.0)))
    smoothness = max(0.0, min(1.0, float(chroma.get("smoothness", 0.10) or 0.0)))
    key_r, key_g, key_b = _hex_rgb(str(chroma.get("color") or "#00FF00"))
    spill = bool(chroma.get("spillSuppression", True))
    width, height = image.width(), image.height()
    if width <= 0 or height <= 0:
        return image
    source = image.convertToFormat(QImage.Format.Format_ARGB32)
    result = QImage(width, height, QImage.Format.Format_ARGB32)
    pixels = np.ndarray((height, width, 4), dtype=np.uint8, buffer=result.bits(),
                        strides=(result.bytesPerLine(), 4, 1))
    pixels[...] = np.ndarray((height, width, 4), dtype=np.uint8, buffer=source.constBits(),
                             strides=(source.bytesPerLine(), 4, 1))
    arguments = (key_r, key_g, key_b, similarity, smoothness, spill)
    bands = _chroma_bands(height, width)
    if len(bands) == 1:
        _chroma_key_rows(pixels, *arguments)
    else:
        # Rows are independent and NumPy releases the GIL in these ufuncs.
        list(_chroma_pool().map(lambda band: _chroma_key_rows(pixels[band[0]:band[1]], *arguments), bands))
    return result


_CHROMA_POOL = None


def redacted_frame(image: QImage, effects: object, pts_ms: float, source_w: float = 0., source_h: float = 0.) -> QImage:
    """Draw a clip's redaction boxes into a decoded overlay frame (2026-11-30).

    The mpv base gets the FFmpeg graph as a ``vf``; layers composited here
    (overlay tracks, or a base the raster must include) get the numpy route.
    """
    from ..media.redaction import active_redactions, apply_redactions_array
    boxes = active_redactions(effects)
    if not boxes or image.isNull():
        return image
    result = image.convertToFormat(QImage.Format.Format_ARGB32).copy()
    width, height = result.width(), result.height()
    pixels = np.ndarray((height, width, 4), dtype=np.uint8, buffer=result.bits(),
                        strides=(result.bytesPerLine(), 4, 1))
    apply_redactions_array(pixels, pts_ms, boxes, int(source_w or width), int(source_h or height),
                           channel_order="BGRA")
    return result


def _chroma_bands(height, width):
    if width * height < 600_000:
        return [(0, height)]
    count = max(1, min(4, (os.cpu_count() or 2) // 2))
    step = -(-height // count)
    return [(top, min(height, top + step)) for top in range(0, height, step)]


def _chroma_pool():
    global _CHROMA_POOL
    if _CHROMA_POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _CHROMA_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix='chroma-key')
    return _CHROMA_POOL


def _chroma_key_rows(pixels, key_r, key_g, key_b, similarity, smoothness, spill):
    """Key one band of BGRA rows in place.

    Same float32 operations in the same order as the original formulation
    (bit-identical output), without full-frame temporaries per step and
    without boolean fancy indexing; export keys every 1080p frame with this.
    """
    # ARGB32 在小端 Windows 上按字节序是 B,G,R,A。
    blue = pixels[:, :, 0].astype(np.float32)
    green = pixels[:, :, 1].astype(np.float32)
    red = pixels[:, :, 2].astype(np.float32)
    distance = np.subtract(red, key_r, dtype=np.float32)
    np.square(distance, out=distance)
    term = np.subtract(green, key_g, dtype=np.float32)
    np.square(term, out=term)
    distance += term
    np.subtract(blue, key_b, out=term, dtype=np.float32)
    np.square(term, out=term)
    distance += term
    np.sqrt(distance, out=distance)
    distance /= np.float32(441.673)
    mask = distance
    mask -= np.float32(similarity)
    mask /= np.float32(max(smoothness, 1e-3))
    np.clip(mask, 0.0, 1.0, out=mask)
    if spill:
        np.maximum(red, blue, out=term)
        term += np.float32(30.0)
        np.minimum(green, term, out=term)
        np.copyto(green, term, where=mask < 1.0)
        pixels[:, :, 1] = green
    alpha = pixels[:, :, 3].astype(np.float32)
    alpha *= mask
    pixels[:, :, 3] = alpha


def _transform_dict(value: object) -> dict[str, Any]:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, Mapping):
        return dict(value)
    return {}


@dataclass(frozen=True)
class CompositionSample:
    project_ms: int
    track_id: str
    clip_id: str
    source_ms: int
    frame_pts_ms: int
    frame_age_ms: float
    decoder_generation: int
    visible: bool


def layer_geometry(width: float, height: float, layer: Mapping[str, Any], source_w: float = 0., source_h: float = 0.):
    transform = _transform_dict(layer.get("transform"))
    width = max(1.0, float(width))
    height = max(1.0, float(height))
    source_w = max(1.0, float(source_w or width))
    source_h = max(1.0, float(source_h or height))
    fit_mode = str(transform.get("fit_mode") or "contain")
    if fit_mode == "stretch":
        fitted_w, fitted_h = width, height
    else:
        factor = (
            max(width / source_w, height / source_h)
            if fit_mode == "cover"
            else min(width / source_w, height / source_h)
        )
        fitted_w, fitted_h = source_w * factor, source_h * factor
    fitted_w *= max(0.01, float(transform.get("scale_x", 1.0)))
    fitted_h *= max(0.01, float(transform.get("scale_y", 1.0)))
    anchor_x = max(0.0, min(1.0, float(transform.get("anchor_x", 0.5))))
    anchor_y = max(0.0, min(1.0, float(transform.get("anchor_y", 0.5))))
    local = QRectF(-anchor_x * fitted_w, -anchor_y * fitted_h, fitted_w, fitted_h)
    matrix = QTransform()
    matrix.translate(
        float(transform.get("position_x", 0.5)) * width,
        float(transform.get("position_y", 0.5)) * height,
    )
    matrix.rotate(float(transform.get("rotation", 0.0)))
    return local, matrix



class VideoCompositionScene(QWidget):
    """Paint overlay video clips above the dynamic mpv base and edit transforms."""

    transform_preview = Signal(str, str, object)
    transform_committed = Signal(str, str, object)
    # 2026-12-05: right-click on the selected clip (global position) — the page offers 适应画布 / 铺满画布.
    context_menu_requested = Signal(object)

    HANDLE_SIZE = 14.0
    # 渲染合帧下限：多轨播放时每个播放器独立供帧（2x 下合计可达 N×120 次/秒），
    # 合成+发布只需要显示级速率。到达突发合并为单次全量渲染。
    MIN_RENDER_INTERVAL_S = 0.012

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("studioVideoCompositionScene")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self._players: dict[str, SecondaryVideoSource] = {}
        self._warm_ids: set[str] = set()
        self._layers: list[dict[str, Any]] = []
        self._selected_clip_id = ""
        self._interaction_enabled = True
        self._video_aspect = 16 / 9
        # The playback preview size (1, 0.5, 0.25) also caps follower decoding.
        self._preview_scale = 1.0
        if parent is not None:
            parent.installEventFilter(self)
        self._layer_polygons: dict[str, QPolygonF] = {}
        # 2026-12-05: the selected clip's local rectangle and matrix, for the transform box
        # (transform_gizmo). ``scale_linked`` reads the 视频 page's 等比 link.
        self._layer_frames: dict[str, tuple[QRectF, QTransform]] = {}
        self.scale_linked = lambda: True
        # 五十轮：mpv 承载的主轨层（served_by_mpv）不参与叠加绘制，但要保留
        # 引用——选中主轨片段时画布也要有变换框（此前只有叠加层可框选/拖拽）。
        self._base_layer: dict[str, Any] | None = None
        self._composes_base = False
        # 2026-12-04 画布背景: the project's setting when it is not plain black, and whether
        # the composition in hand actually lets it show (the lowest layer leaves canvas open).
        self._canvas_background: dict[str, Any] | None = None
        self._backdrop: dict[str, Any] | None = None
        self._async_compositor = None
        # 2026-12-06: slots this scene has handed a picture to (shown or still on its way).
        # Only those are ever asked to be removed; an empty slot used to be "removed" on
        # every publish (2,140 of 2,317 overlay events in one 15-minute session).
        self._published_slots: set[int] = set()
        self._async_video_on = False
        self._drag: dict[str, Any] | None = None
        self._secondary_frame_timestamps_ns: deque[int] = deque(maxlen=1200)
        self._secondary_frame_total = 0
        self._samples: deque[CompositionSample] = deque(maxlen=512)
        self._project_ms = 0
        # ADR-0005：色键结果按 (clip, pts, 参数签名) LRU——暂停/往复 scrub 命中。
        self._chroma_cache: dict[str, OrderedDict[tuple, QImage]] = {}
        self.audio_graph = AudioPlaybackGraph()
        self.audio_decision = AudioPlaybackDecision("")
        self._native_frames: tuple[QImage, QImage] | None = None
        self._rendered_frames: tuple[QImage, QImage] | None = None
        # A paint can arrive before the first update_layers (fresh scene,
        # offscreen first exposure); paintEvent must not raise on _paused.
        self._paused = True
        self._native_publish_timer = QTimer(self)
        self._native_publish_timer.setSingleShot(True)
        self._native_publish_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._native_publish_timer.timeout.connect(self._publish_native_frames)
        self._last_native_publish = 0.0
        self._native_publish_ms: deque[float] = deque(maxlen=512)
        self._native_publish_times: deque[float] = deque(maxlen=1200)
        self._composition_render_ms: deque[float] = deque(maxlen=512)
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._render_timer.timeout.connect(self._render_timer_fired)
        self._render_dirty = False
        self._last_render_ts = 0.0
        self.hide()

    @property
    def has_video_overlays(self) -> bool:
        return bool(self._layers)

    @property
    def _async_video_active(self) -> bool:
        return self._async_video_on

    @_async_video_active.setter
    def _async_video_active(self, active) -> None:
        # The worker posts video pictures to the canvas on its own thread, so the video
        # slot counts as published from the moment the worker is switched on.
        self._async_video_on = bool(active)
        if self._async_video_on:
            self._published_slots.add(VIDEO_OVERLAY_ID)

    def _remove_published(self, owner, slot: int) -> bool:
        """Take ``slot`` off the canvas if this scene (or anyone, as far as the canvas
        knows) put a picture there. An empty slot costs no mpv command and no log line."""
        remove = getattr(owner, "remove_compositor_overlay", None)
        if not callable(remove):
            return False
        shown = slot in self._published_slots
        if not shown:
            active = getattr(owner, "active_compositor_overlay_ids", None)
            try:
                shown = callable(active) and slot in active()
            except (RuntimeError, TypeError):
                shown = True  # cannot tell: ask, as before
        if not shown:
            return False
        # Still claimed while the canvas decides: its own empty-slot check asks this
        # scene, and a worker frame may be on its way without the canvas knowing.
        remove(slot, force=True)
        self._published_slots.discard(slot)
        return True

    def _publish_native_frames(self) -> None:
        frames, self._native_frames = self._native_frames, None
        owner = self.parentWidget()
        publish = getattr(owner, "publish_compositor_overlay", None)
        if not self.isVisible() or frames is None or not callable(publish):
            return
        start = perf_counter()
        shown = []
        for slot, frame in zip((VIDEO_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID), frames):
            if slot == VIDEO_OVERLAY_ID and self._async_video_active:
                continue
            if slot == VIDEO_TRANSFORM_OVERLAY_ID:
                signature = (frame.cacheKey(), self.geometry().getRect())
                if signature == getattr(self, '_published_handles_signature', None):
                    continue
                self._published_handles_signature = signature
            if frame.isNull():
                if slot == VIDEO_OVERLAY_ID and self._layers:
                    continue  # pending base decode; keep the last presented frame
                self._remove_published(owner, slot)
            else:
                shown.append((slot, frame))
        # Removals first, pictures after. Taking a video overlay away starts a new publication
        # epoch on the canvas, and the publisher thread drops pictures queued in an older one.
        # Removing the empty handles after queueing the picture cancelled the first (paused: the
        # only) picture of a composition that had just appeared, e.g. a mask use (2026-12-04).
        for slot, frame in shown:
            # Marked before the call: a picture the canvas queued is on its way even
            # when the call reports nothing shown yet.
            self._published_slots.add(slot)
            publish(slot, frame, self.geometry(), source_bounds=frame.rect(),
                    context={"caller": "video_compositor", "project_ms": self._project_ms})
        self._last_native_publish = perf_counter()
        self._native_publish_times.append(self._last_native_publish)
        self._native_publish_ms.append((self._last_native_publish - start) * 1000)

    def hideEvent(self, event) -> None:
        self._async_video_active=False
        if self._async_compositor is not None:self._async_compositor.configure(None)
        # Cancel queued work before clearing: a late decoder frame must not
        # resurrect a hidden track or an old project's bitmap.
        self._native_publish_timer.stop()
        self._render_timer.stop()
        self._render_dirty = False
        self._native_frames = self._rendered_frames = None
        self._published_handles_signature = None
        owner = self.parentWidget()
        self._remove_published(owner, VIDEO_OVERLAY_ID)
        self._remove_published(owner, VIDEO_TRANSFORM_OVERLAY_ID)
        super().hideEvent(event)

    def _chroma_keyed_image(self, clip_id: str, image: QImage, chroma: Mapping[str, Any], pts_ms: int) -> QImage:
        signature = (
            int(pts_ms),
            str(chroma.get("color") or ""),
            round(float(chroma.get("similarity", 0.32) or 0.0), 4),
            round(float(chroma.get("smoothness", 0.10) or 0.0), 4),
            bool(chroma.get("spillSuppression", True)),
        )
        cache = self._chroma_cache.setdefault(clip_id, OrderedDict())
        hit = cache.get(signature)
        if hit is not None:
            cache.move_to_end(signature)
            return hit
        keyed = apply_chroma_key(image, chroma)
        cache[signature] = keyed
        while len(cache) > 6:
            cache.popitem(last=False)
        return keyed

    def _secondary_frame_arrived(self) -> None:
        self._secondary_frame_timestamps_ns.append(perf_counter_ns())
        self._secondary_frame_total += 1
        if self._async_video_active:
            return
        if self.isVisible() and callable(getattr(self.parentWidget(), 'publish_compositor_overlay', None)):
            # WM_PAINT is coalesced with the rest of the editor and can run
            # at 30–40Hz even when QVideoSink delivers 60Hz. Native video
            # publication follows decoded frames, independently of Qt paint.
            # 渲染合帧：到达间隔小于 MIN_RENDER_INTERVAL_S 的帧合并为一次
            # 渲染（定时到点补渲最后一次到达），多轨/倍速下渲染+发布次数
            # 与轨数解耦、被钉在显示级速率。
            now = perf_counter()
            elapsed = now - self._last_render_ts
            self._render_dirty = True
            if not self._render_timer.isActive():
                # Sibling decoders are polled in the same event-loop turn.
                # Rendering synchronously on V2's signal delays V3's poll and
                # then throttles its already-ready frame for another 12 ms.
                # A bounded 2 ms handover publishes both latest frames once;
                # subsequent arrivals never postpone the scheduled render.
                self._render_timer.start(
                    int(max(2.0, (self.MIN_RENDER_INTERVAL_S - elapsed) * 1000))
                )
        else:
            self.update()

    def _render_and_publish(self) -> None:
        self._render_dirty = False
        self._last_render_ts = perf_counter()
        self._render_composition()
        self._native_publish_timer.stop()
        self._publish_native_frames()

    def _render_timer_fired(self) -> None:
        if not self._render_dirty:
            return
        self._render_dirty = False
        if not (
            self.isVisible()
            and callable(getattr(self.parentWidget(), 'publish_compositor_overlay', None))
        ):
            return
        self._render_and_publish()

    def reset_performance_samples(self) -> None:
        self._secondary_frame_timestamps_ns.clear()
        self._secondary_frame_total = 0
        self._native_publish_ms.clear()
        self._native_publish_times.clear()
        self._composition_render_ms.clear()
        if self._async_compositor is not None:
            with self._async_compositor.condition:
                self._async_compositor.samples.clear()
                self._async_compositor.submitted_count = 0

    def performance_snapshot(self) -> dict[str, object]:
        from ..diagnostics.publication_metrics import event_rate, percentile95
        async_samples=list(self._async_compositor.samples.copy()) if self._async_compositor else []
        timestamps = list(self._secondary_frame_timestamps_ns)
        intervals = [
            (right - left) / 1_000_000.0
            for left, right in zip(timestamps, timestamps[1:])
            if right > left
        ]
        ordered = sorted(intervals)
        p95 = (
            ordered[max(0, min(len(ordered) - 1, int(len(ordered) * 0.95) - 1))]
            if ordered else None
        )
        duration_seconds = (
            (timestamps[-1] - timestamps[0]) / 1_000_000_000.0
            if len(timestamps) >= 2 else 0.0
        )
        fps = (len(timestamps) - 1) / duration_seconds if duration_seconds > 0 else 0.0
        now = perf_counter()
        submitted = ([row.get('submitted_at', row['compose_end']) for row in async_samples]
                     if self._async_video_active else list(self._native_publish_times))
        submission = event_rate(submitted, now)
        submission['measurement'] = 'composition mailbox submission; not native ACK or display'
        render_p95 = (percentile95(row['composition_ms'] for row in async_samples)
                      if self._async_video_active else percentile95(self._composition_render_ms))
        return {
            'composition_thread': 'worker' if self._async_video_active else 'gui',
            'worker_composition_p95_ms': percentile95(row['composition_ms'] for row in async_samples),
            'worker_submitted_frames': len(async_samples),
            'worker_invalidated_rate': (getattr(self._async_compositor, 'invalidated_count', 0)
                                        / max(1, getattr(self._async_compositor, 'rendered_count', 0))),
            'worker_submitted_total': self._async_compositor.submitted_count if self._async_compositor else 0,
            'composition_submission': submission,
            "frame_count": len(timestamps),
            "frame_count_total": self._secondary_frame_total,
            "frame_samples_overwritten": max(0, self._secondary_frame_total - len(timestamps)),
            "frame_sample_capacity": self._secondary_frame_timestamps_ns.maxlen,
            "duration_seconds": round(duration_seconds, 3),
            "fps": round(fps, 3),
            "interval_p95_ms": round(p95, 3) if p95 is not None else None,
            "players": len(self._players),
            "layers": len(self._layers),
            "native_publish_count": len(submitted),
            "native_publish_window_seconds": 2.,
            # Compatibility field for existing diagnostic readers. Its scope
            # is now explicit and both composition paths feed the same value.
            "native_publish_fps": submission['events_per_second'],
            "native_publish_status": submission['status'],
            "native_publish_measurement": submission['measurement'],
            "native_publish_p95_ms": round(float(np.percentile(self._native_publish_ms, 95)), 3)
            if self._native_publish_ms else None,
            "render_p95_ms": render_p95,
        }

    def telemetry(self) -> list[dict[str, object]]:
        return [asdict(item) for item in self._samples]

    def prewarm(self, layers: list[Mapping[str, Any]]) -> None:
        """Decode imminent clip entry frames without presenting or playing audio."""
        upcoming = [layer for layer in layers if not any(
            old.get('track_id') == layer.get('track_id') and old.get('source_path') == layer.get('source_path')
            and old.get('source_out_ms') == layer.get('source_ms') and 'timeline_in_ms' in layer
            and old.get('timeline_out_ms') == layer['timeline_in_ms'] and old.get('clip_id') in self._players
            for old in self._layers)][:2]
        self._warm_ids = {str(layer['clip_id']) for layer in upcoming}
        for layer in upcoming:
            clip_id = str(layer['clip_id'])
            runtime = self._players.get(clip_id)
            if runtime is None:
                runtime = SecondaryVideoSource(self)
                runtime.frame_updated.connect(self._secondary_frame_arrived)
                self._players[clip_id] = runtime
            runtime.prepare(str(layer['source_path']))
            runtime.request_frame(int(layer['source_ms']), paused=True, seek=True,
                                  seek_token=layer.get('seek_token'),
                                  audio_output_enabled=False, video_output_enabled=True)
        active = {str(layer['clip_id']) for layer in self._layers} | self._warm_ids
        idle = [key for key in self._players if key not in active]
        # Keep a few loaded decoders for backward/forward seeks, bounded by
        # clip count rather than retaining a whole project of native players.
        for key in idle[:-2]:
            runtime = self._players.pop(key)
            runtime.frame_updated.disconnect(self._secondary_frame_arrived)
            runtime.release(); runtime.deleteLater()

    def set_selected_clip(self, clip_id: str) -> None:
        selected = str(clip_id or "") if self._interaction_enabled else ""
        if selected == self._selected_clip_id:
            return
        self._selected_clip_id = selected
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            not bool(self._selected_clip_id),
        )
        self.update()

    def set_interaction_enabled(self, enabled: bool) -> None:
        """Export borrows the canvas for viewing, with no editing handles."""
        self._interaction_enabled = bool(enabled)
        self._drag = None
        if not enabled:
            self.set_selected_clip("")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,
                          not enabled or not bool(self._selected_clip_id))

    def set_preview_scale(self, scale: float) -> None:
        self._preview_scale = max(0.25, min(1.0, float(scale)))

    def retain_clip_ids(self, clip_ids) -> None:
        """Edits retire deleted clips immediately; only live clips are seek-cached."""
        keep = set(clip_ids)
        for key in list(self._players):
            if key not in keep:
                runtime = self._players.pop(key)
                runtime.frame_updated.disconnect(self._secondary_frame_arrived)
                runtime.release()
                runtime.deleteLater()
                self._warm_ids.discard(key)

    def set_video_size(self, width: int, height: int) -> None:
        self._video_aspect = max(1, int(width)) / max(1, int(height))
        self._sync_viewport_geometry()

    def _sync_viewport_geometry(self) -> None:
        owner = self.parentWidget()
        if owner is None:
            return
        width, height = owner.width(), owner.height()
        fitted_w = min(width, height * self._video_aspect)
        fitted_h = fitted_w / self._video_aspect
        target = QRectF((width-fitted_w)/2, (height-fitted_h)/2,
                        fitted_w, fitted_h).toRect()
        if self.geometry() != target:
            self.setGeometry(target)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._sync_viewport_geometry()
            self.update()
        return super().eventFilter(watched, event)

    def set_canvas_background(self, setting) -> None:
        """The project's 画布背景; None or black keeps the plain canvas and every fast path."""
        from .canvas_background import normalized, shows
        setting = normalized(setting)
        setting = setting if shows(setting) else None
        if setting != self._canvas_background:
            self._canvas_background = setting
            self._rendered_frames = None
            self.update()

    def _open_canvas(self, lowest: Mapping[str, Any]) -> bool:
        """The lowest layer leaves part of the canvas showing, as the export's raster decides it."""
        from .canvas_background import covers
        effects = lowest.get("effects") or {}
        if (lowest.get("transition_active") or effects.get("blendMode", "normal") != "normal"
                or (effects.get("chromaKey") or {}).get("enabled")):
            return True
        transform = _transform_dict(lowest.get("transform"))
        local, matrix = self._layer_geometry(
            lowest, float(lowest.get("source_w") or 0.0), float(lowest.get("source_h") or 0.0))
        return not covers(matrix.mapRect(local), self.width(), self.height(), slack=1.,
                          rotation=transform.get("rotation", 0.), opacity=transform.get("opacity", 1.))

    def _native_motion(self, layers, base):
        controller = getattr(self.parentWidget(), 'controller', None)
        post = getattr(controller, 'post_video_geometry', None)
        if not callable(post):
            return False
        effects = (base or {}).get('effects') or {}
        t = (base or {}).get('transform') or {}
        eligible = bool(base and len(layers) == 1 and effects.get('video_keyframes')
            and not base.get('transition_active') and not base.get('transition_fx')
            and not self._canvas_background and t.get('rotation', 0.) == 0.
            and t.get('opacity', 1.) == 1. and t.get('fit_mode', 'contain') == 'contain'
            and effects.get('blendMode', 'normal') == 'normal'
            and not (effects.get('chromaKey') or {}).get('enabled')
            and not any(v for k, v in effects.items() if k not in
                        ('chromaKey', 'blendMode', 'video_keyframes', 'video_keyframe_modifiers')))
        geometry = (1., 1., 0., 0.)
        if eligible:
            w, h = max(1, self.width()), max(1, self.height())
            sw, sh = base.get('source_w') or w, base.get('source_h') or h
            fit = min(w / sw, h / sh)
            sx, sy = max(.01, t.get('scale_x', 1.)), max(.01, t.get('scale_y', 1.))
            geometry = (sx, sy, (.5 - t.get('anchor_x', .5)) + (t.get('position_x', .5)-.5)*w/(fit*sw*sx),
                        (.5 - t.get('anchor_y', .5)) + (t.get('position_y', .5)-.5)*h/(fit*sh*sy))
        return post(geometry) and eligible

    def _raster_plan(self, all_layers, base_layer):
        """(the base picture is painted in this raster, the canvas background under it or None)."""
        base_effects = (base_layer or {}).get("effects") or {}
        base_transform = _transform_dict((base_layer or {}).get("transform"))
        default_transform = dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1.,
                                 rotation=0., opacity=1., anchor_x=.5, anchor_y=.5, fit_mode="contain")
        composes_base = bool(
            any(layer.get("transition_active") for layer in all_layers)
            or any((layer.get("effects") or {}).get("blendMode", "normal") != "normal" for layer in all_layers)
            or (base_effects.get("chromaKey") or {}).get("enabled")
            or any(base_transform.get(key, value) != value for key, value in default_transform.items())
        )
        backdrop = self._canvas_background if (
            self._canvas_background is not None and self._open_canvas(all_layers[0])) else None
        if backdrop is not None:
            # mpv's own picture cannot have anything painted under it: the base joins the raster.
            composes_base = True
        return composes_base, backdrop

    def retransform(self, layers: list[Mapping[str, Any]]) -> bool:
        """Repaint the frames already on screen with new transforms / effects.

        For a value dragged while the playhead stands still (2026-12-04: curve
        handles and influence sliders at 60 fps): nothing is asked of a decoder,
        the pictures decoded for this frame are drawn again where the new
        values put them. False when ``layers`` are not the composition on
        screen (other clips, another frame, the base picture joining or leaving
        the raster); the caller then sets the composition as usual.
        """
        if not self._paused or self._async_video_active or not layers:
            return False
        fresh = [dict(layer) for layer in layers]
        name = lambda layer: str(layer.get("clip_id") or "")
        base_id = name(self._base_layer) if self._base_layer is not None else None
        base = next((layer for layer in fresh if name(layer) == base_id), None)
        if (base is None) != (self._base_layer is None):
            return False
        overlays = fresh if self._composes_base else [layer for layer in fresh if name(layer) != base_id]
        same_frame = lambda new, old: (str(new.get("source_path") or "") == str(old.get("source_path") or "")
                                       and int(new.get("source_ms") or 0) == int(old.get("source_ms") or 0))
        if len(overlays) != len(self._layers) or not all(
                name(new) == name(old) and same_frame(new, old) for new, old in zip(overlays, self._layers)):
            return False
        if base is not None and not same_frame(base, self._base_layer):
            return False
        composes_base, backdrop = self._raster_plan(fresh, base)
        if composes_base != self._composes_base:
            return False
        self._backdrop = backdrop
        self._base_layer = base
        self._layers = overlays
        if self.isVisible():
            self.update()
        return True

    def set_composition(
        self,
        layers: list[Mapping[str, Any]],
        *,
        paused: bool,
        rate: float,
        audio_master_track_id: str,
        base_track_id: str,
        volume: float,
        solo_track_ids: tuple[str, ...] = (),
        audio_decision: AudioPlaybackDecision | None = None,
        audio_layers: list[Mapping[str, Any]] | None = None,
        seeking: bool = False,
        project_ms: int = 0,
        mpv_path: str = "",
        seek_generation: int | None = None,
        mpv_binding: tuple[str, str, str] | None = None,
    ) -> None:
        all_layers = [dict(layer) for layer in layers]
        self._project_ms = int(project_ms)
        self._paused = bool(paused)
        if not all_layers:
            self.suspend()
            return
        base_id = str(base_track_id or all_layers[0].get("track_id") or "")
        self.audio_graph.configure(
            master_track_id=str(audio_master_track_id or ""),
            solo_track_ids=solo_track_ids,
        )
        self.audio_decision = audio_decision or self.audio_graph.decide(
            audio_layers or all_layers,
            base_track_id=base_id,
            volume=volume,
        )
        mpv_source = str(mpv_path or "").strip()
        overlays: list[dict[str, Any]] = []
        self._base_layer = None
        for layer in all_layers:
            source = str(layer.get("source_path") or "")
            # 四十八轮（用户"V2 完全不显示"根因）：旧判定有 `elif track_id ==
            # base_id and mpv_source: served_by_mpv = True` 的启发式——当层列
            # 表里没有主轨层（播放头落在 V1 剪辑空隙 / 主轨 clips 未物化）时，
            # 叠加层顶替成为 base，被误判"mpv 正在承载它"而直接跳过，叠加轨
            # 永不渲染。改为只认显式 primary_media 标记或源路径与 mpv 相等。
            served_by_mpv = bool(layer.get("primary_media"))
            animated = is_frame_image(source)
            if animated:
                served_by_mpv = False
            if mpv_binding is not None:
                track_id, clip_id, bound_path = mpv_binding
                served_by_mpv = bool(bound_path and source and
                    str(layer.get('track_id') or '') == track_id and
                    str(layer.get('clip_id') or '') == clip_id and
                    _resolved(source) == _resolved(bound_path) == _resolved(mpv_source))
            elif "primary_media" not in layer and not served_by_mpv and mpv_source and source:
                try:
                    served_by_mpv = _resolved(source) == _resolved(mpv_source)
                except (OSError, ValueError):
                    served_by_mpv = source == mpv_source
            if animated:
                served_by_mpv = False
            if not served_by_mpv:
                overlays.append(layer)
            elif self._base_layer is None:
                self._base_layer = layer
        # Native mpv pixels are not a QPainter destination. Non-normal blends
        # must include V1 in the same raster; otherwise multiply/screen operate
        # against transparency and differ from the exported composite.
        self._composes_base, self._backdrop = self._raster_plan(all_layers, self._base_layer)
        native = self._native_motion(all_layers, self._base_layer)
        if native:
            self._composes_base = False
        if self._composes_base:
            overlays = all_layers
        base_selected = (
            (paused or not native) and self._base_layer is not None
            and str(self._base_layer.get("clip_id") or "") == self._selected_clip_id
        )
        if not overlays and not base_selected:
            if native:
                # No overlays or editing handles. Release followers without
                # resetting the geometry of the still-visible mpv base.
                self._keeping_native_geometry = True
                try:
                    self.suspend()
                finally:
                    self._keeping_native_geometry = False
            else:
                self.suspend()
            return
        decoder_layers = list(overlays)
        active_ids = {str(layer["clip_id"]) for layer in decoder_layers}
        # A split changes clip identity but not the continuous source stream.
        # Do not steal a concurrently visible or prewarmed layer's decoder.
        for layer in decoder_layers:
            key = str(layer['clip_id'])
            if key in self._players:
                continue
            prior = next((str(old['clip_id']) for old in self._layers
                          if old.get('track_id') == layer.get('track_id')
                          and old.get('source_path') == layer.get('source_path')
                          and old.get('source_out_ms') == layer.get('source_in_ms')
                          and old.get('timeline_out_ms') == layer.get('timeline_in_ms')
                          and str(old['clip_id']) in self._players
                          and str(old['clip_id']) not in active_ids | self._warm_ids), None)
            if prior is not None:
                self._players[key] = self._players.pop(prior)
        for clip_id in tuple(self._players):
            if clip_id not in active_ids and clip_id not in self._warm_ids:
                self._players[clip_id].suspend()
        for layer in decoder_layers:
            clip_id = str(layer["clip_id"])
            runtime = self._players.get(clip_id)
            if runtime is None:
                runtime = SecondaryVideoSource(self)
                runtime.frame_updated.connect(self._secondary_frame_arrived)
                self._players[clip_id] = runtime
            transform = _transform_dict(layer.get('transform'))
            # 1.25x screen sampling retains detail through rotation/resizing
            # without piping two full-HD rasters for tiny picture-in-picture.
            scale = max(abs(float(transform.get('scale_x',1))),abs(float(transform.get('scale_y',1))))
            if not paused and (layer.get('effects') or {}).get('video_keyframes'):
                scale = 1.0
            # The worker paints the composed base in logical canvas pixels;
            # high-DPI upscaling happens on mpv's output quad.
            density = 1. if self._composes_base and not paused else self.devicePixelRatioF()
            has_mask = bool((layer.get('effects') or {}).get('object_masks'))
            sampling = density*scale*(1.0 if has_mask and (not paused or seeking) else 1.25)
            # A reduced preview shrinks what full preview would decode (after
            # the follower's 1920x1080 transport cap), like the main track.
            runtime.set_preview_size(min(1920., self.width()*sampling)*self._preview_scale,
                                     min(1080., self.height()*sampling)*self._preview_scale)
            source_path = str(layer.get("source_path") or "")
            if source_path and runtime.state in {SourceState.IDLE, SourceState.FAILED, SourceState.RELEASED}:
                runtime.prepare(source_path)
            elif source_path and runtime._pending_path != str(Path(source_path)):
                runtime.prepare(source_path)
            runtime.request_frame(
                int(layer.get("source_ms") or 0),
                paused=paused,
                rate=rate * float(layer.get("playback_rate") or 1.0),
                volume=0.0,
                audio_output_enabled=False,
                video_output_enabled=True,
                seek=bool(seeking),
                seek_token=seek_generation,
            )
        self._layers = overlays
        owner = self.parentWidget()
        self._async_video_active = bool(not paused and overlays and callable(getattr(owner,'queue_video_raster',None)))
        if self._async_video_active:
            if self._async_compositor is None:
                from .video_composition_worker import VideoCompositionWorker
                self._async_compositor=VideoCompositionWorker(owner.queue_video_raster)
            owner._ensure_video_overlay_publisher()
            dpr=owner.devicePixelRatioF();rect=self.geometry()
            state=dict(size=(self.width(),self.height()),base=self._composes_base,project_ms=self._project_ms,
                background=self._backdrop,
                publication_epoch=int(owner._video_overlay_epoch),
                display_rect=(round(rect.x()*dpr),round(rect.y()*dpr),round(rect.width()*dpr),round(rect.height()*dpr)),
                layers=[])
            for layer in overlays:
                runtime=self._players.get(str(layer['clip_id']))
                if runtime is None or runtime._pipe is None:continue
                copied=dict(layer)
                copied.update(path=runtime._pending_path,generation=runtime.generation,decode_epoch=runtime._epoch,
                              transform=_transform_dict(layer.get('transform')),effects=dict(layer.get('effects') or {}))
                state['layers'].append(copied)
                runtime._pipe.on_frame=lambda frame,key=str(layer['clip_id']),worker=self._async_compositor:worker.receive(key,frame)
            self._async_compositor.configure(state)
        elif self._async_compositor is not None:
            self._async_compositor.configure(None)
        self.setVisible(bool(overlays) or base_selected)
        # 五十轮：合成决策落 trace（签名变化时一次）——EXE 内叠加层黑盒五轮，
        # 现在从日志直接可见"哪些层进合成/谁被 mpv 服务/选了谁"。
        signature = (
            tuple((str(l.get("track_id")), str(l.get("clip_id"))) for l in overlays),
            str((self._base_layer or {}).get("clip_id") or ""),
            self._selected_clip_id,
            bool(overlays),
            base_selected,
        )
        if signature != getattr(self, "_last_composition_trace", None):
            self._last_composition_trace = signature
            from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE

            GLOBAL_STUDIO_TRACE.emit(
                "COMPOSITION",
                {
                    "overlays": len(overlays),
                    "base_clip": str((self._base_layer or {}).get("clip_id") or ""),
                    "selected": self._selected_clip_id,
                    "visible": bool(overlays) or base_selected,
                    "project_ms": self._project_ms,
                },
            )
        if paused or not overlays:
            self.update()

    def suspend(self) -> None:
        if not getattr(self, '_keeping_native_geometry', False):
            self._native_motion([], None)
        self._async_video_active=False
        if self._async_compositor is not None:self._async_compositor.configure(None)
        for key, runtime in self._players.items():
            if key not in self._warm_ids:
                runtime.suspend()
        self._layers.clear()
        self._layer_polygons.clear()
        self._layer_frames.clear()
        self._base_layer = None
        self._drag = None
        self.hide()

    def clear(self) -> None:
        self._native_motion([], None)
        self._async_video_active=False
        if self._async_compositor is not None:
            self._async_compositor.close();self._async_compositor=None
        probe = self._close_probe
        for runtime in self._players.values():
            probe("clear-before-disconnect")
            try:
                runtime.frame_updated.disconnect(self._secondary_frame_arrived)
            except (RuntimeError, TypeError):
                pass
            probe("clear-before-release")
            runtime.release()
            probe("clear-after-release")
            delete_later = getattr(runtime, "deleteLater", None)
            if callable(delete_later):
                delete_later()
            probe("clear-after-deleteLater")
        self._players.clear()
        self._warm_ids.clear()
        self._layers.clear()
        self._layer_polygons.clear()
        self._layer_frames.clear()
        self._base_layer = None
        self._drag = None
        self._secondary_frame_timestamps_ns.clear()
        probe("clear-before-hide")
        self.hide()
        probe("clear-after-hide")

    def _close_probe(self, step: str) -> None:
        import os

        if os.environ.get("TWOBYTEASR_CLOSE_GIL_PROBE") != "1":
            return
        try:
            from time import perf_counter

            with open(
                os.path.join(os.environ["LOCALAPPDATA"], "close-gil-probe.log"),
                "a", encoding="utf8",
            ) as fh:
                fh.write(f"gui step={step} t={perf_counter():.3f}\n")
        except OSError:
            pass

    def _layer_geometry(self, layer, source_w=0., source_h=0.):
        return layer_geometry(self.width(), self.height(), layer, source_w, source_h)

    def paintEvent(self, event) -> None:
        if self._paused or not self._layers or self._rendered_frames is None:
            self._render_composition()
        owner = self.parentWidget()
        qt_surface_owns_stack = (
            getattr(getattr(owner, 'controller', None), 'backend', '') == 'qt-video-sink'
            and callable(getattr(owner, 'publish_compositor_overlay', None))
        ) or self._async_video_active
        # The Mac surface already paints video slot 0, captions 1 and handles
        # 2/3 in order. Repainting video in this higher sibling QWidget hides
        # those captions even though every raster/publication receipt succeeds.
        # Keep this widget for hit testing and publication, without a second
        # opaque video copy. Windows asynchronous composition likewise owns
        # its pixels in mpv; a second Qt image must not compete with them.
        if self._rendered_frames is not None and not qt_surface_owns_stack:
            painter = QPainter(self)
            for frame in self._rendered_frames:
                if not frame.isNull(): painter.drawImage(self.rect(), frame)
        if not self._native_publish_timer.isActive():
            self._native_publish_timer.start(0)

    def _render_composition(self) -> None:
        render_start = perf_counter()
        # Native --wid video bypasses Qt's backing store. Render once into
        # shared rasters, then mirror them to mpv at a bounded cadence.
        # Do not rasterize a 1080p overlay into a 4K bitmap only to write it to
        # disk sixty times a second. mpv scales the preview to the viewport;
        # editing coordinates and export resolution remain unchanged.
        raster_size = self.size()
        if raster_size.width() > 1920 or raster_size.height() > 1080:
            raster_size = raster_size.scaled(1920, 1080, Qt.AspectRatioMode.KeepAspectRatio)
        raster_scale = QTransform.fromScale(raster_size.width()/max(1, self.width()),
                                           raster_size.height()/max(1, self.height()))
        frame = QImage(raster_size, QImage.Format.Format_ARGB32_Premultiplied)
        frame.fill(Qt.GlobalColor.black if self._composes_base else Qt.GlobalColor.transparent)
        painter = QPainter(frame)
        selected_polygon = None
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self._layer_polygons.clear()
        self._layer_frames.clear()
        now = perf_counter()
        painted_overlays = 0
        backdrop = self._backdrop if self._composes_base else None
        for layer in self._layers:
            clip_id = str(layer.get("clip_id") or "")
            runtime = self._players.get(clip_id)
            requested = int(layer.get("source_ms") or 0)
            fps = float(layer.get("fps") or 30.0)
            tolerance = frame_tolerance_ms(fps)
            visible = False
            pts = -1
            age = 0.0
            generation = 0
            image = getattr(runtime, "image", None) if runtime is not None else None
            if runtime is not None and isinstance(image, QImage) and not image.isNull():
                pts = int(getattr(runtime, "pts_ms", requested))
                generation = int(getattr(runtime, "generation", 0) or 0)
                age = float(getattr(runtime, "frame_age_ms", 0.0) or 0.0)
                delta = abs(pts - requested) if pts >= 0 else 0
                # 四十六轮（用户 1080p60 素材实录"只有声音没有画面"根因）：
                # 播放中解码出帧天然滞后于请求的源时刻（大帧可达数百 ms），
                # 此前 42ms 硬容差把这类帧恒判不可见。帧龄判据区分两态：
                # 播放中帧流恒新鲜（age 小）→ 可见；暂停静止时无新帧、age
                # 增长 → 回落到 pts 精确匹配（冻结帧位置准确）。delta 上限
                # 防止跨剪辑点错帧。
                frame_fresh = 0.0 <= age <= 600.0 and delta <= 1500
                # 五十轮 EXE：暂停收敛帧可能落在 42-500ms 窗（就近暂停保底），
                # 暂停态放宽到 500ms 兜底显示，避免"解出帧却恒不可见"。
                paused_fallback = bool(getattr(self, "_paused", False)) and delta <= 500
                holding_seek = getattr(runtime, "_image_generation", generation) != generation
                within_frame = pts <= requested < int(getattr(runtime, 'frame_end_ms', 0))
                if within_frame or delta <= max(tolerance, 42) or pts < 0 or frame_fresh or paused_fallback or holding_seek:
                    visible = True
                    painted_overlays += 1
                    local, matrix = self._layer_geometry(layer, image.width(), image.height())
                    polygon = matrix.map(QPolygonF(local))
                    self._layer_polygons[clip_id] = polygon
                    self._layer_frames[clip_id] = (QRectF(local), QTransform(matrix))
                    transform = _transform_dict(layer.get("transform"))
                    effects = layer.get("effects") if isinstance(layer.get("effects"), Mapping) else {}
                    chroma = effects.get("chromaKey") if isinstance(effects, Mapping) else None
                    if effects.get("redactions"):
                        image = redacted_frame(image, effects, pts if pts >= 0 else requested,
                                               layer.get("source_w") or 0, layer.get("source_h") or 0)
                    if backdrop is not None:
                        # Same painter as the export, under the lowest layer that has a picture.
                        from .canvas_background import paint as paint_backdrop
                        paint_backdrop(painter, raster_size.width(), raster_size.height(), backdrop, image)
                        backdrop = None
                    if isinstance(chroma, Mapping) and chroma.get("enabled"):
                        image = self._chroma_keyed_image(clip_id, image, chroma, pts)
                    blend = _BLEND_COMPOSITION_MODES.get(
                        str((effects or {}).get("blendMode") or "normal")
                    )
                    transition_fx = layer.get("transition_fx")
                    if transition_fx:
                        # Push/zoom/flash/glitch/stretch: same painter as export.
                        from .transition_looks import paint_with_effects
                        paint_with_effects(
                            painter, (raster_size.width(), raster_size.height()), image, local,
                            matrix * raster_scale, transition_fx,
                            opacity=float(transform.get("opacity", 1.0)),
                            mode=blend or QPainter.CompositionMode.CompositionMode_SourceOver,
                        )
                    else:
                        painter.save()
                        painter.setOpacity(max(0.0, min(1.0, float(transform.get("opacity", 1.0)))))
                        if blend is not None and blend != QPainter.CompositionMode.CompositionMode_SourceOver:
                            painter.setCompositionMode(blend)
                        painter.setTransform(matrix * raster_scale, combine=False)
                        painter.drawImage(local, image)
                        painter.restore()
                    if clip_id == self._selected_clip_id:
                        selected_polygon = polygon
            self._samples.append(
                CompositionSample(
                    project_ms=self._project_ms,
                    track_id=str(layer.get("track_id") or ""),
                    clip_id=clip_id,
                    source_ms=requested,
                    frame_pts_ms=pts,
                    frame_age_ms=round(age or (now * 1000.0), 3),
                    decoder_generation=generation,
                    visible=visible,
                )
            )
        # 五十轮：选中的主轨片段（mpv 承载，不在叠加绘制循环里）也画变换框
        # ——否则只有最上层叠加层能在画布上拖拽/缩放（用户"下层的解锁了
        # 也不能使用"）。几何按层自带的源尺寸 + transform 计算。
        # 每秒至多一条绘制摘要：EXE 侧"有层无帧/有帧不画"从此可从日志分辨。
        if now - getattr(self, "_last_paint_trace", 0.0) >= 1.0:
            self._last_paint_trace = now
            from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE

            GLOBAL_STUDIO_TRACE.emit(
                "COMPOSITION_PAINT",
                {
                    "layers": len(self._layers),
                    "painted": painted_overlays,
                    "players": len(self._players),
                    "visible": self.isVisible(),
                    "w": int(self.width()),
                    "h": int(self.height()),
                    "poly_w": int(self._layer_polygons[self._selected_clip_id].boundingRect().width()) if (self._selected_clip_id and self._selected_clip_id in self._layer_polygons) else -1,
                    "project_ms": self._project_ms,
                },
            )
        base = self._base_layer
        if base is not None and str(base.get("clip_id") or "") == self._selected_clip_id:
            if not bool(base.get("track_locked")):
                local, matrix = self._layer_geometry(
                    base, float(base.get("source_w") or 0.0), float(base.get("source_h") or 0.0)
                )
                polygon = matrix.map(QPolygonF(local))
                self._layer_polygons[self._selected_clip_id] = polygon
                self._layer_frames[self._selected_clip_id] = (QRectF(local), QTransform(matrix))
                selected_polygon = polygon
        painter.end()
        handle_key = (self.width(), self.height(), self._selected_clip_id,
                      tuple((point.x(), point.y()) for point in selected_polygon) if selected_polygon else ())
        if handle_key != getattr(self, '_handle_raster_key', None):
            handles = QImage(self.size(), QImage.Format.Format_ARGB32_Premultiplied) if selected_polygon else QImage()
            if not handles.isNull():
                handles.fill(Qt.GlobalColor.transparent)
                gizmo = QPainter(handles)
                frame_of = self._layer_frames.get(self._selected_clip_id)
                if frame_of is not None:
                    transform_gizmo.paint(gizmo, *frame_of)
                gizmo.end()
            self._handle_raster_key, self._handle_raster = handle_key, handles
        handles = self._handle_raster
        pending = bool(self._layers) and not painted_overlays
        picture = frame if painted_overlays else QImage()
        if pending and self._rendered_frames is not None:
            picture = self._rendered_frames[0]
        self._native_frames = (picture, handles)
        self._rendered_frames = self._native_frames
        self._composition_render_ms.append((perf_counter() - render_start) * 1000)

    def _selected_layer(self) -> dict[str, Any] | None:
        for layer in self._layers:
            if str(layer.get("clip_id")) == self._selected_clip_id:
                return layer
        base = self._base_layer
        if base is not None and str(base.get("clip_id") or "") == self._selected_clip_id:
            return base
        return None

    def _selected_frame(self):
        layer = self._selected_layer()
        frame_of = self._layer_frames.get(self._selected_clip_id)
        if layer is None or frame_of is None or bool(layer.get("track_locked")):
            return None, None
        return layer, frame_of

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._interaction_enabled or event.button() != Qt.MouseButton.LeftButton:
            return
        layer, frame_of = self._selected_frame()
        if layer is None:
            return
        point = event.position()
        hit = transform_gizmo.hit_test(*frame_of, point)
        if hit is None:
            return
        self._drag = {
            "hit": hit,
            "start": QPointF(point),
            "transform": _transform_dict(layer.get("transform")),
            "frame": (QRectF(frame_of[0]), QTransform(frame_of[1])),
            "track_id": str(layer.get("track_id") or ""),
            "clip_id": str(layer.get("clip_id") or ""),
        }
        self.grabMouse()
        event.accept()

    def _hover(self, point: QPointF) -> None:
        layer, frame_of = self._selected_frame() if self._interaction_enabled else (None, None)
        hit = transform_gizmo.hit_test(*frame_of, point) if layer is not None else None
        cursor = transform_gizmo.cursor_for(hit, *frame_of) if hit is not None else None
        if cursor is None:
            if getattr(self, "_gizmo_cursor", False):
                self.unsetCursor()
                self._gizmo_cursor = False
            return
        self.setCursor(cursor)
        self._gizmo_cursor = True

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag is None:
            self._hover(event.position())
            return
        modifiers = event.modifiers()
        local, matrix = self._drag["frame"]
        try:
            linked = bool(self.scale_linked())
        except Exception:
            linked = True
        values = transform_gizmo.drag(
            self._drag["transform"], local, matrix, self._drag["hit"], self._drag["start"], event.position(),
            (self.width(), self.height()),
            shift=bool(modifiers & Qt.KeyboardModifier.ShiftModifier),
            alt=bool(modifiers & Qt.KeyboardModifier.AltModifier), linked=linked)
        layer = self._selected_layer()
        if layer is not None:
            layer["transform"] = values
        self.transform_preview.emit(self._drag["track_id"], self._drag["clip_id"], values)
        self.update()
        event.accept()

    def leaveEvent(self, event) -> None:
        if self._drag is None and getattr(self, "_gizmo_cursor", False):
            self.unsetCursor()
            self._gizmo_cursor = False
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag is None or event.button() != Qt.MouseButton.LeftButton:
            return
        layer = self._selected_layer()
        values = _transform_dict(layer.get("transform")) if layer else dict(self._drag["transform"])
        track_id = self._drag["track_id"]
        clip_id = self._drag["clip_id"]
        unchanged = values == self._drag["transform"]
        self._drag = None
        self.releaseMouse()
        self._hover(event.position())
        if not unchanged:
            self.transform_committed.emit(track_id, clip_id, values)
        event.accept()

    def contextMenuEvent(self, event) -> None:
        layer, frame_of = self._selected_frame() if self._interaction_enabled else (None, None)
        if layer is None or self._drag is not None or transform_gizmo.hit_test(*frame_of, QPointF(event.pos())) is None:
            event.ignore()
            return
        self.context_menu_requested.emit(event.globalPos())
        event.accept()

    def closeEvent(self, event) -> None:
        self.clear()
        super().closeEvent(event)


__all__ = ["CompositionSample", "VideoCompositionScene"]
