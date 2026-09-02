"""Live web-theme preview: real-time HTML/CSS frames for the video layer.

Round 19: per-cue Remotion stills cost 0.5-2s each and can never track 1x
playback, so the video layer was stuck on the LIVE mirror (text+stroke only).
This worker drives ONE persistent Chromium page (renderer service `live_set`
/ `live_frame` protocol): every pump cycle scrubs all CSS animations to the
current playhead and screenshots (~100ms/frame ≈ 10fps at 720p) — the user
sees the real theme (plate/particles/entrance/exit) while editing.

Two modes:
- ``time_provider`` callable → video layer (provider returns cue-local ms +
  stage-absolute ms; a static provider naturally idles when paused).
- ``loop_seconds`` → demo strips (wall-clock loop for AI panel / workshop).
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from typing import Any, Callable, Mapping

from PySide6.QtCore import QObject, Signal

# 帧头往返 ~100ms（PNG 720p）；泵按"最新时间"取帧，请求本身节流泵速。
_PUMP_IDLE_SLEEP = 0.03
_MAX_CONSECUTIVE_FAILURES = 2


def live_preview_enabled() -> bool:
    """Live pump gate: offscreen (CI/单测) stays off unless explicitly forced."""
    if os.environ.get("TWOBYTEASR_DISABLE_WEB_LIVE", "") == "1":
        return False
    if os.environ.get("TWOBYTEASR_FORCE_WEB_LIVE", "") == "1":
        return True
    return os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen"


class LiveWebPreviewWorker(QObject):
    """Pump live frames off the GUI thread; signals hop back for publishing."""

    frame_ready = Signal(bytes, float, float)  # png bytes, cue_ms, stage_ms
    failed = Signal(str)
    configured = Signal(str)  # html key

    def __init__(
        self,
        *,
        time_provider: Callable[[], tuple[float, float] | None] | None = None,
        loop_seconds: float | None = None,
        width: int = 1280,
        height: int = 720,
        name: str = "live-web-preview",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._time_provider = time_provider
        self._loop_seconds = loop_seconds
        self._width = int(width)
        self._height = int(height)
        self._name = str(name)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._html: str = ""
        self._html_key: str = ""
        self._html_dirty = False
        self._html_lock = threading.Lock()

    # ------------------------------------------------------------------
    # configuration
    # ------------------------------------------------------------------

    def configure(
        self,
        *,
        theme: Mapping[str, Any],
        text: str,
        speaker: str = "",
        duration_seconds: float | None = None,
    ) -> str:
        """(Re)build the preview page HTML; returns the html cache key."""
        from .web_theme import theme_archive_html

        duration = float(
            duration_seconds if duration_seconds is not None
            else (self._loop_seconds or 2.4)
        )
        html = theme_archive_html(
            dict(theme),
            sample_text=str(text or "字幕预览ABC123"),
            speaker=str(speaker or ""),
            duration_seconds=duration,
            auto_replay=False,
        )
        key = hashlib.sha1(html.encode("utf-8")).hexdigest()[:16]
        with self._html_lock:
            if key == self._html_key:
                return key
            self._html = html
            self._html_key = key
            self._html_dirty = True
        return key

    @property
    def html_key(self) -> str:
        with self._html_lock:
            return self._html_key

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name=self._name,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    # ------------------------------------------------------------------
    # pump
    # ------------------------------------------------------------------

    def _run(self) -> None:
        from .renderer_service import GLOBAL_RENDERER_SERVICE, RendererServiceError

        failures = 0
        last_key: float | None = None
        started = time.monotonic()
        while not self._stop.is_set():
            try:
                with self._html_lock:
                    html, key, dirty = self._html, self._html_key, self._html_dirty
                    if dirty:
                        self._html_dirty = False
                if dirty or not key:
                    GLOBAL_RENDERER_SERVICE.live_set(
                        html, width=self._width, height=self._height, timeout=45.0,
                    )
                    self.configured.emit(key)
                    last_key = None
                cue_ms, stage_ms = self._resolve_time(started)
                if cue_ms is None:
                    break
                snapped = round(float(cue_ms), 1)
                if last_key is not None and snapped == last_key:
                    # Paused / idle: the frame on canvas is already exact.
                    time.sleep(_PUMP_IDLE_SLEEP)
                    continue
                png = GLOBAL_RENDERER_SERVICE.live_frame(
                    cue_ms=float(cue_ms),
                    stage_ms=float(stage_ms),
                    timeout=4.0,
                )
                failures = 0
                last_key = snapped
                self.frame_ready.emit(png, float(cue_ms), float(stage_ms))
                time.sleep(0.005)
            except RendererServiceError as exc:
                failures += 1
                if failures >= _MAX_CONSECUTIVE_FAILURES:
                    self.failed.emit(str(exc))
                    return
                time.sleep(0.12)
            except Exception:  # noqa: BLE001 - pump must never crash the app
                failures += 1
                if failures >= _MAX_CONSECUTIVE_FAILURES:
                    self.failed.emit("live preview pump failed")
                    return
                time.sleep(0.12)
        return

    def _resolve_time(self, started: float) -> tuple[float | None, float]:
        if self._time_provider is not None:
            value = self._time_provider()
            if value is None:
                return None, 0.0
            cue_ms, stage_ms = value
            return float(cue_ms), float(stage_ms)
        loop_ms = max(0.2, float(self._loop_seconds or 2.4)) * 1000.0
        stage_ms = (time.monotonic() - started) * 1000.0
        return stage_ms % loop_ms, stage_ms
