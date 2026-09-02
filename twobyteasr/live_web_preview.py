"""Live web-theme preview: real-time HTML/CSS frames for the video layer.

Round 19 introduced a per-frame request pump (~10fps ceiling: CDP
captureScreenshot costs 80-135ms per round trip). Round 20 switches to the
compositor-push pipeline: ``live_play`` scrubs to a sync point and lets the
page run its CSS animations at the playback rate while
``Page.startScreencast`` pushes frames (~30fps with everyNthFrame=2, measured
59.9fps at everyNthFrame=1); the pump only polls ``live_latest``. Seek/pause/
rate changes re-sync deterministically; drift beyond ``_RESYNC_DRIFT_MS``
re-scrubs.

Two modes:
- ``time_provider`` callable -> video layer. Returns ``None`` when the cue is
  over (worker emits :attr:`exited` so the page can hide the canvas), or a
  4-tuple ``(cue_ms, stage_ms, playing, rate)``.
- ``loop_seconds`` -> demo strips (wall-clock loop; cue animations restart on
  wrap).
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from typing import Any, Callable, Mapping

from PySide6.QtCore import QObject, Signal

_POLL_SECONDS = 0.015          # pump poll cadence (screencast pushes faster)
_RESYNC_DRIFT_MS = 180.0       # playback clock vs page clock divergence limit
_MAX_CONSECUTIVE_FAILURES = 3


def document_theme_digest(theme: Mapping[str, Any]) -> dict[str, Any]:
    """Theme identity without the cue text (drives the reload-vs-swap choice)."""
    payload = dict(theme)
    payload.pop("debug", None)
    return payload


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
    exited = Signal()
    configured = Signal(str)  # html key

    def __init__(
        self,
        *,
        time_provider: Callable[..., Any] | None = None,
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
        self._theme_key: str = ""
        self._html_dirty = False
        self._loaded_text: str = ""
        self._loaded_speaker: str = ""
        self._pending_text: tuple[str, str] | None = None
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
        text = str(text or "字幕预览ABC123")
        speaker = str(speaker or "")
        html = theme_archive_html(
            dict(theme),
            sample_text=text,
            speaker=speaker,
            duration_seconds=duration,
            auto_replay=False,
        )
        # 二十二轮：主题键与文案分离——主题/说话人/时长变了才整页重载
        # （1-2s）；只是换文案走 live_text 快速路径（~50ms，cue 切换不再
        # 丢入场首帧）。
        theme_key = hashlib.sha1(
            json.dumps(
                [document_theme_digest(dict(theme)), speaker, round(duration, 3)],
                ensure_ascii=False, sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:16]
        with self._html_lock:
            if theme_key != self._theme_key:
                self._html = html
                self._html_key = theme_key
                self._theme_key = theme_key
                self._html_dirty = True
                self._loaded_text = text
                self._loaded_speaker = speaker
                self._pending_text = None  # 重建的页面已带新文案
            elif text != self._loaded_text or speaker != self._loaded_speaker:
                self._pending_text = (text, speaker)
        return theme_key

    def mark_dirty(self) -> None:
        """Force a live_set reload on the next pump cycle (recovery path)."""
        with self._html_lock:
            self._html_dirty = True
            self._pending_text = None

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
        seq = 0
        mode = ""            # "", "play", "pause"
        sync_rate = 1.0
        sync_cue_ms = 0.0
        sync_wall = 0.0
        exited_sent = False
        started = time.monotonic()
        last_new_frame_at = time.monotonic()
        last_cue_seen = 0.0
        last_pause_ms = -1.0
        stall_resyncs = 0
        last_stall_resync_at = 0.0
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
                    seq = 0
                    mode = ""
                elif self._pending_text is not None:
                    # 换字快速路径：同主题新文案——不重载页面，重建 cue DOM 后
                    # 由 mode="" 触发下一次循环重新同步动画。
                    text, speaker = self._pending_text
                    self._pending_text = None
                    GLOBAL_RENDERER_SERVICE.live_text(text=text, speaker=speaker)
                    with self._html_lock:
                        self._loaded_text = text
                        self._loaded_speaker = speaker
                    seq = 0
                    mode = ""
                info = self._resolve_time(started)
                if info is None:
                    if not exited_sent:
                        exited_sent = True
                        self.exited.emit()
                    return
                cue_ms, stage_ms, playing, rate = info
                cue_ms = float(cue_ms)
                stage_ms = float(stage_ms)
                if not playing:
                    # 二十一轮修复：暂停态下目标时间变化（拖动时间轴）也要
                    # 重发 live_pause——此前只在 play→pause 切换时发一次，
                    # 暂停拖动/重播 seek 全部冻在旧帧。
                    if mode != "pause" or abs(cue_ms - last_pause_ms) > 40.0:
                        seed = GLOBAL_RENDERER_SERVICE.live_pause(
                            cue_ms=cue_ms, stage_ms=stage_ms,
                        )
                        mode = "pause"
                        last_pause_ms = cue_ms
                        if seed:
                            # 暂停种子帧：scrub 的唯一一次视觉变化不依赖推帧。
                            seq = max(seq, 0)
                            self.frame_ready.emit(seed, cue_ms, stage_ms)
                else:
                    drifted = (
                        mode != "play"
                        or abs(rate - sync_rate) > 0.01
                        or abs(
                            sync_cue_ms + (time.monotonic() - sync_wall) * 1000.0 * sync_rate
                            - cue_ms
                        ) > _RESYNC_DRIFT_MS
                    )
                    if drifted:
                        GLOBAL_RENDERER_SERVICE.live_play(
                            cue_ms=cue_ms, stage_ms=stage_ms, rate=rate,
                        )
                        mode = "play"
                        sync_rate = rate
                        sync_cue_ms = cue_ms
                        sync_wall = time.monotonic()
                if mode == "play" and abs(cue_ms - last_cue_seen) > 30.0 and (
                    time.monotonic() - last_new_frame_at > 1.2
                ):
                    # 二十一轮停滞看门狗：播放中且播头在走，但 screencast 超过
                    # 1.2s 没有推新帧（页面动画冻住/推帧流断）——强制重同步；
                    # 短时间内二次停滞则整页重载（用户实测重播十几次后静止帧）。
                    if time.monotonic() - last_stall_resync_at < 6.0:
                        self.mark_dirty()
                    stall_resyncs += 1
                    last_stall_resync_at = time.monotonic()
                    GLOBAL_RENDERER_SERVICE.live_play(
                        cue_ms=cue_ms, stage_ms=stage_ms, rate=rate,
                    )
                    mode = "play"
                    sync_rate = rate
                    sync_cue_ms = cue_ms
                    sync_wall = time.monotonic()
                    last_new_frame_at = time.monotonic()
                new_seq, png = GLOBAL_RENDERER_SERVICE.live_latest(since_seq=seq)
                if png:
                    seq = new_seq
                    last_new_frame_at = time.monotonic()
                    last_cue_seen = cue_ms
                    stall_resyncs = 0
                    self.frame_ready.emit(png, cue_ms, stage_ms)
                failures = 0
                time.sleep(_POLL_SECONDS)
            except RendererServiceError as exc:
                failures += 1
                if failures >= _MAX_CONSECUTIVE_FAILURES:
                    self.failed.emit(str(exc))
                    return
                if failures == 1:
                    # First failure of a streak: force a full live_set reload
             
                    # (covers browser restart / page loss after still renders).
                    self.mark_dirty()
                time.sleep(0.12)
            except Exception:  # noqa: BLE001 - pump must never crash the app
                failures += 1
                if failures >= _MAX_CONSECUTIVE_FAILURES:
                    self.failed.emit("live preview pump failed")
                    return
                time.sleep(0.12)

    def _resolve_time(self, started: float):
        """None (exit) | (cue_ms, stage_ms, playing, rate)."""
        if self._time_provider is not None:
            value = self._time_provider()
            if value is None:
                return None
            if len(value) == 4:
                cue_ms, stage_ms, playing, rate = value
            else:
                cue_ms, stage_ms = value
                playing, rate = True, 1.0
            return float(cue_ms), float(stage_ms), bool(playing), float(rate or 1.0)
        loop_ms = max(0.2, float(self._loop_seconds or 2.4)) * 1000.0
        stage_ms = (time.monotonic() - started) * 1000.0
        return stage_ms % loop_ms, stage_ms, True, 1.0
