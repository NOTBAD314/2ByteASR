"""Qt video-frame compositor for overlapping Studio video tracks.

The lowest visible layer is the mpv base. This widget paints only overlays.
Each overlay is a SecondaryVideoSource that follows Project PlaybackClock via
ClipTimeMapper source timestamps. Overlay players never write the clock.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from time import perf_counter, perf_counter_ns
from typing import Any, Mapping

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from .clip_time_mapper import frame_tolerance_ms
from .audio_playback_graph import AudioPlaybackDecision, AudioPlaybackGraph
from .secondary_video import SecondaryVideoSource, SourceState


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


class VideoCompositionScene(QWidget):
    """Paint overlay video clips above the dynamic mpv base and edit transforms."""

    transform_preview = Signal(str, str, object)
    transform_committed = Signal(str, str, object)

    HANDLE_SIZE = 14.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("studioVideoCompositionScene")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self._players: dict[str, SecondaryVideoSource] = {}
        self._layers: list[dict[str, Any]] = []
        self._selected_clip_id = ""
        self._layer_polygons: dict[str, QPolygonF] = {}
        self._drag: dict[str, Any] | None = None
        self._secondary_frame_timestamps_ns: list[int] = []
        self._samples: deque[CompositionSample] = deque(maxlen=512)
        self._project_ms = 0
        self.audio_graph = AudioPlaybackGraph()
        self.audio_decision = AudioPlaybackDecision("")
        self.hide()

    def _secondary_frame_arrived(self) -> None:
        self._secondary_frame_timestamps_ns.append(perf_counter_ns())
        if len(self._secondary_frame_timestamps_ns) > 1_200:
            del self._secondary_frame_timestamps_ns[:200]
        self.update()

    def reset_performance_samples(self) -> None:
        self._secondary_frame_timestamps_ns.clear()

    def performance_snapshot(self) -> dict[str, object]:
        timestamps = self._secondary_frame_timestamps_ns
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
        return {
            "frame_count": len(timestamps),
            "duration_seconds": round(duration_seconds, 3),
            "fps": round(fps, 3),
            "interval_p95_ms": round(p95, 3) if p95 is not None else None,
            "players": len(self._players),
            "layers": len(self._layers),
        }

    def telemetry(self) -> list[dict[str, object]]:
        return [asdict(item) for item in self._samples]

    def set_selected_clip(self, clip_id: str) -> None:
        self._selected_clip_id = str(clip_id or "")
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            not bool(self._selected_clip_id),
        )
        self.update()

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
    ) -> None:
        all_layers = [dict(layer) for layer in layers]
        self._project_ms = int(project_ms)
        if not all_layers:
            self.suspend()
            return
        base_id = str(base_track_id or all_layers[0].get("track_id") or "")
        self.audio_graph.configure(
            master_track_id=str(audio_master_track_id or ""),
            solo_track_ids=solo_track_ids,
        )
        routing_layers = [dict(layer) for layer in (audio_layers or all_layers)]
        self.audio_decision = audio_decision or self.audio_graph.decide(
            routing_layers,
            base_track_id=base_id,
            volume=volume,
        )
        mpv_source = str(mpv_path or "").strip()
        overlays: list[dict[str, Any]] = []
        for layer in all_layers:
            source = str(layer.get("source_path") or "")
            served_by_mpv = False
            if mpv_source and source:
                try:
                    served_by_mpv = Path(source).resolve() == Path(mpv_source).resolve()
                except (OSError, ValueError):
                    served_by_mpv = source == mpv_source
            elif str(layer.get("track_id") or "") == base_id and mpv_source:
                served_by_mpv = True
            if not served_by_mpv:
                overlays.append(layer)
        if not overlays:
            self.suspend()
            return
        decoder_layers = list(overlays)
        active_ids = {str(layer["clip_id"]) for layer in decoder_layers}
        for clip_id in tuple(self._players):
            if clip_id not in active_ids:
                runtime = self._players.pop(clip_id)
                runtime.frame_updated.disconnect(self._secondary_frame_arrived)
                runtime.release()
                delete_later = getattr(runtime, "deleteLater", None)
                if callable(delete_later):
                    delete_later()
        for layer in decoder_layers:
            clip_id = str(layer["clip_id"])
            runtime = self._players.get(clip_id)
            if runtime is None:
                runtime = SecondaryVideoSource(self)
                runtime.frame_updated.connect(self._secondary_frame_arrived)
                self._players[clip_id] = runtime
            source_path = str(layer.get("source_path") or "")
            if source_path and runtime.state in {SourceState.IDLE, SourceState.FAILED, SourceState.RELEASED}:
                runtime.prepare(source_path)
            elif source_path and runtime._pending_path != str(Path(source_path)):
                runtime.prepare(source_path)
            runtime.request_frame(
                int(layer.get("source_ms") or 0),
                paused=paused,
                rate=rate,
                volume=0.0,
                audio_output_enabled=False,
                video_output_enabled=True,
                seek=bool(seeking or paused),
            )
        self._layers = overlays
        self.setVisible(bool(overlays))
        self.update()

    def suspend(self) -> None:
        for runtime in self._players.values():
            runtime.suspend()
        self._layers.clear()
        self._layer_polygons.clear()
        self._drag = None
        self.hide()

    def clear(self) -> None:
        for runtime in self._players.values():
            try:
                runtime.frame_updated.disconnect(self._secondary_frame_arrived)
            except (RuntimeError, TypeError):
                pass
            runtime.release()
            delete_later = getattr(runtime, "deleteLater", None)
            if callable(delete_later):
                delete_later()
        self._players.clear()
        self._layers.clear()
        self._layer_polygons.clear()
        self._drag = None
        self._secondary_frame_timestamps_ns.clear()
        self.hide()

    def _layer_geometry(self, layer: Mapping[str, Any], image: QImage) -> tuple[QRectF, QTransform]:
        transform = _transform_dict(layer.get("transform"))
        width = max(1.0, float(self.width()))
        height = max(1.0, float(self.height()))
        source_w = max(1.0, float(image.width() or width))
        source_h = max(1.0, float(image.height() or height))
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

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self._layer_polygons.clear()
        now = perf_counter()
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
                if delta <= max(tolerance, 42) or pts < 0:
                    visible = True
                    local, matrix = self._layer_geometry(layer, image)
                    polygon = matrix.map(QPolygonF(local))
                    self._layer_polygons[clip_id] = polygon
                    transform = _transform_dict(layer.get("transform"))
                    painter.save()
                    painter.setOpacity(max(0.0, min(1.0, float(transform.get("opacity", 1.0)))))
                    painter.setTransform(matrix, combine=False)
                    painter.drawImage(local, image)
                    painter.restore()
                    if clip_id == self._selected_clip_id:
                        painter.setPen(QPen(QColor("#50E3A4"), 2.0))
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawPolygon(polygon)
                        handle = polygon.boundingRect().bottomRight()
                        painter.fillRect(
                            QRectF(
                                handle.x() - self.HANDLE_SIZE / 2,
                                handle.y() - self.HANDLE_SIZE / 2,
                                self.HANDLE_SIZE,
                                self.HANDLE_SIZE,
                            ),
                            QColor("#50E3A4"),
                        )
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
        painter.end()

    def _selected_layer(self) -> dict[str, Any] | None:
        return next(
            (layer for layer in self._layers if str(layer.get("clip_id")) == self._selected_clip_id),
            None,
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        layer = self._selected_layer()
        polygon = self._layer_polygons.get(self._selected_clip_id)
        if layer is None or polygon is None:
            return
        point = event.position()
        bounds = polygon.boundingRect()
        handle = bounds.bottomRight()
        handle_rect = QRectF(
            handle.x() - self.HANDLE_SIZE,
            handle.y() - self.HANDLE_SIZE,
            self.HANDLE_SIZE * 2,
            self.HANDLE_SIZE * 2,
        )
        if handle_rect.contains(point):
            mode = "resize"
        elif polygon.containsPoint(point, Qt.FillRule.WindingFill):
            mode = "move"
        else:
            return
        self._drag = {
            "mode": mode,
            "start": QPointF(point),
            "transform": _transform_dict(layer.get("transform")),
            "bounds": QRectF(bounds),
            "track_id": str(layer.get("track_id") or ""),
            "clip_id": str(layer.get("clip_id") or ""),
        }
        self.grabMouse()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag is None:
            return
        values = dict(self._drag["transform"])
        delta = event.position() - self._drag["start"]
        if self._drag["mode"] == "move":
            values["position_x"] = float(values.get("position_x", 0.5)) + delta.x() / max(1, self.width())
            values["position_y"] = float(values.get("position_y", 0.5)) + delta.y() / max(1, self.height())
        else:
            bounds = self._drag["bounds"]
            values["scale_x"] = max(0.01, float(values.get("scale_x", 1.0)) * (bounds.width() + delta.x()) / max(1.0, bounds.width()))
            values["scale_y"] = max(0.01, float(values.get("scale_y", 1.0)) * (bounds.height() + delta.y()) / max(1.0, bounds.height()))
        layer = self._selected_layer()
        if layer is not None:
            layer["transform"] = values
        self.transform_preview.emit(self._drag["track_id"], self._drag["clip_id"], values)
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag is None or event.button() != Qt.MouseButton.LeftButton:
            return
        layer = self._selected_layer()
        values = _transform_dict(layer.get("transform")) if layer else dict(self._drag["transform"])
        track_id = self._drag["track_id"]
        clip_id = self._drag["clip_id"]
        self._drag = None
        self.releaseMouse()
        self.transform_committed.emit(track_id, clip_id, values)
        event.accept()

    def closeEvent(self, event) -> None:
        self.clear()
        super().closeEvent(event)


__all__ = ["CompositionSample", "VideoCompositionScene"]
