"""Studio's audio interface for the opt-in canvas. No second output owner."""

from __future__ import annotations

import math
import time
import weakref

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from .audio_readiness import AudioReadiness


class TrackLevels(QWidget):
    """Each lane shows its RMS bar and a peak tick. Scale is -60 ... 0 dB."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("nativeTrackLevels")
        self.setAccessibleName("音轨峰值和均方根电平")
        self.setFixedSize(94, 28)
        self._levels = {}
        self._labels = {}

    def bind(self, project):
        self._labels = {t.id: t.name or t.id for t in project.audio_tracks} if project else {}
        self.observe({})

    def observe(self, levels):
        self._levels = levels
        self.update()

    @staticmethod
    def db(value):
        return max(-60.0, 20 * math.log10(max(float(value), 1.0e-4)))

    def event(self, event):
        if event.type() == event.Type.ToolTip:
            self.setToolTip(
                "\n".join(
                    f"{self._labels.get(track, track)}  峰值 {self.db(m['peak']):.1f} dBFS  RMS {self.db(m['rms']):.1f} dBFS"
                    for track, m in self._levels.items()
                )
                or "各音轨实时电平"
            )
        return super().event(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        lanes = list(self._levels or self._labels)[:4] or ["A1"]
        step = self.height() / len(lanes)
        font = p.font()
        font.setPixelSize(max(7, min(10, round(step - 2))))
        p.setFont(font)
        p.setPen(self.palette().text().color())
        for index, track in enumerate(lanes):
            m = self._levels.get(track, {})
            label = self._labels.get(track, track)
            box = QRectF(0, step * index, 25, step)
            p.drawText(box, Qt.AlignVCenter, str(label)[:3])
            y = step * (index + 0.5)
            h = max(2, min(7, step - 3))
            region = QRectF(26, y - h / 2, 66, h)
            p.fillRect(region, QColor(90, 108, 125, 88))
            for key in ("rms", "peak"):
                if m.get(key, 0.0) > 0.001:
                    n = (60 + self.db(m[key])) / 60
                    left = 26 if key == "rms" else 26 + min(64.0, n * 66)
                    p.fillRect(
                        QRectF(left, y - h / 2, n * 66 if key == "rms" else 2.0, h),
                        QColor("#ec6962" if n >= 1 else "#4cb590" if key == "rms" else "#e3af48"),
                    )
        p.end()


class NativeAudio(QObject):
    telemetry_changed = Signal(object)
    meter_changed = Signal(object)
    track_levels_changed = Signal(object)
    _sync_inflight = False
    _av_sync_map_payload = None
    _dual_cut = None
    _output_suppressed = False
    _shutdown_requested = False
    _session_generation = 0
    _last_levels = 0.0
    _level_widget = None

    def __init__(self, parent):
        super().__init__(parent)
        self._canvas = weakref.ref(parent.video)
        self._telemetry = {"state": "IDLE", "windows_sink_count": 0}
        self._last_payload = {}
        self._volume = None

    def bind(self, project):
        page = self.parent()
        slider = getattr(page, "volume_slider", None)
        if slider is not None:
            if self._level_widget is None:
                parent = slider.parentWidget()
                layout = parent.layout() if parent else None
                if layout is not None and hasattr(layout, "insertWidget") and layout.indexOf(slider) >= 0:
                    self._level_widget = TrackLevels(parent)
                    layout.insertWidget(layout.indexOf(slider) + 1, self._level_widget)
                    self.track_levels_changed.connect(self._level_widget.observe)
            if self._level_widget is not None:
                self._level_widget.bind(project)
            self._volume = None
            self._volume_to(slider.value() / 100.0)

    def _volume_to(self, volume):
        volume = 0.0 if self._output_suppressed else max(0.0, min(2.0, float(volume)))
        canvas = self._canvas()
        if canvas is not None and canvas.controller and canvas.controller.started and volume != self._volume:
            canvas.controller.engine.set_volume(volume)
            self._volume = volume

    def synchronize(
        self, layer=None, *, audible=False, paused=True, transport_rate=1.0, volume=1.0, **_options
    ):
        self._last_payload = dict(layer or {}, paused=paused, audible=audible, transport_rate=transport_rate)
        self._volume_to(volume)

    def synchronize_mix(self, layers, *, paused, transport_rate, volume):
        self.synchronize(
            {"mix_layers": layers},
            audible=bool(layers),
            paused=paused,
            transport_rate=transport_rate,
            volume=volume,
        )

    def observe(self, state):
        now = time.perf_counter()
        audio = state["audio"]
        error = audio.get("error")
        playing = state["playing"]
        status = (
            "DECODER_FAILED"
            if error
            else "BUFFERING"
            if state["buffering"]
            else "PLAYING"
            if playing
            else "PAUSED"
        )
        old = self._telemetry
        self._telemetry = dict(
            audio,
            state=status,
            estimated_source_ms=state["position_ms"],
            clock_perf_counter_ts=now,
            processed_us=audio["played_frames"] * 1.0e6 / 48000,
            effective_rate=state["rate"],
            transport_generation=(state["epoch"],),
            session_generation=self._session_generation,
            windows_sink_count=int(audio["backend"].startswith("WASAPI")),
            sink_state="ActiveState" if playing and not state["buffering"] else "IdleState",
            sink_consumed_bytes=audio["played_frames"] * 8,
            buffer_bytes=max(0, audio["submitted_frames"] - audio["played_frames"]) * 8,
        )
        if old.get("state") != status:
            self.telemetry_changed.emit(self.telemetry_snapshot())
        if now - self._last_levels >= 0.05 or status != old.get("state"):
            self._last_levels = now
            self.meter_changed.emit({"peaks": audio.get("peaks", [0, 0])})
            self.track_levels_changed.emit(audio["meters"])

    def playback_readiness(self):
        error = self._telemetry.get("error") or ""
        return AudioReadiness(
            not error and self._telemetry["state"] != "BUFFERING",
            bool(error),
            error or self._telemetry["state"],
        )

    def ready_for_playback(self):
        return self.playback_readiness().ready

    def telemetry_snapshot(self):
        return dict(self._telemetry)

    clock_observation = telemetry_snapshot

    def set_output_suppressed(self, selected):
        self._output_suppressed = bool(selected)
        self._volume_to(self.parent().volume_slider.value() / 100.0)

    def unload(self):
        self._output_suppressed = False
        self._volume = None
        self._last_payload = {}
        self._session_generation += 1
        self._telemetry = {"state": "IDLE", "windows_sink_count": 0}
        self.track_levels_changed.emit({})
        return self._session_generation

    def request_shutdown(self):
        self._shutdown_requested = True
        self.unload()

    def wait_for_shutdown(self, timeout=2.0):
        # The canvas owns the only endpoint. Its close joins all workers.
        return True

    def retry_playback_output(self):
        self.set_output_suppressed(False)
        canvas = self._canvas()
        if canvas is not None and canvas.controller:
            canvas.seek(canvas.visual_position())

    def set_av_sync_map(self, sync_map):
        self._av_sync_map_payload = sync_map

    def cold_output_pending(self):
        return self._telemetry["state"] == "BUFFERING"

    def cancel_pending_recovery(self):
        # Recovery is keyed to the transport epoch in the Rust owner.
        return None

    def release_video_wait(self, **_options):
        return False

    def finish_playback(self):
        canvas = self._canvas()
        if canvas and canvas.controller and not canvas._paused:
            canvas.set_paused(True)


def audio_type(original):
    class StudioAudioEngine(original):
        def __new__(cls, parent=None, **options):
            if getattr(getattr(parent, "video", None), "native_playback", False):
                return NativeAudio(parent)
            return super().__new__(cls)

    return StudioAudioEngine
