"""Live web-theme preview: real-time HTML/CSS frames for the video layer.

Round 20 用 screencast 推帧 + 页面自由播放替代逐帧截图（21fps）。二十四轮再换
范式——**条带预渲染（record-once → replay）**：主题+文案+时长确定后，录制线程
用 live 页以加速率把完整动画（0 → span+400ms，含入场/持住/出场）录成帧序列，
回放泵此后**只按播头查帧**：

- 暂停 = 精确冻结帧；seek/倒放 = 即查即得；任意倍速天然支持；
- 同一条带每次播放逐帧一致（用户要的"预渲染好之后播放起来都一样"）；
- 条带完成后完全不依赖 Chromium/node 存活（长播静止帧根因消除）；
- 回放零页调用——视频层/演示带/AI 面板共用一个 live 页的"页战争"消除
  （模块级 :data:`GLOBAL_PAGE_LOCK` 串行化所有录制，回放不碰页）。

两种消费模式（与 v2 兼容）：

- ``time_provider`` callable -> 视频层。返回 ``None`` 表示 cue 已出界（worker 发
  :attr:`exited` 让画布按 ownership 隐藏），或 4 元组 ``(cue_ms, stage_ms,
  playing, rate)``。
- ``loop_seconds`` -> 演示带（墙钟循环；首圈录制，其后循环回放，不再占页）。
"""

from __future__ import annotations

import bisect
import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Mapping

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

_POLL_SECONDS = 0.015          # 回放泵查询节奏（条带查询是本地内存操作）
_RECORD_POLL_SECONDS = 0.010   # 录制期推帧采样节奏（screencast 60fps，漏帧≈24fps）
_TAIL_MS = 400.0               # 出场尾巴（与 provider 的出界窗口一致）
_MAX_CONSECUTIVE_FAILURES = 3
_WARM_QUEUE_CAP = 8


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


def _strip_budget_bytes() -> int:
    try:
        mb = int(os.environ.get("TWOBYTEASR_WEB_STRIP_MB", "512"))
    except ValueError:
        mb = 512
    return max(32, mb) * 1024 * 1024


# ---------------------------------------------------------------------------
# 条带存储：一个 strip = 某主题在某文案/时长下的完整帧序列（[(t_ms, png)]）。
# ---------------------------------------------------------------------------


class WebStrip:
    """Recorded frame sequence for one (theme, text, speaker, duration)."""

    __slots__ = ("key", "span_ms", "times", "frames", "total_bytes", "done", "recording", "last_touch")

    def __init__(self, key: str, span_ms: float) -> None:
        self.key = str(key)
        self.span_ms = float(span_ms)
        self.times: list[float] = []
        self.frames: list[bytes] = []
        self.total_bytes = 0
        self.done = False
        self.recording = False
        self.last_touch = time.monotonic()

    def frame_at(self, t_ms: float) -> tuple[bytes, float] | None:
        """Nearest recorded frame at or before ``t_ms`` (clamped to [0, last])."""
        if not self.frames:
            return None
        idx = bisect.bisect_right(self.times, float(t_ms)) - 1
        if idx < 0:
            idx = 0
        return self.frames[idx], self.times[idx]


class WebStripStore:
    """Thread-safe LRU strip cache with a byte budget."""

    def __init__(self, budget_bytes: int | None = None) -> None:
        self._budget = int(budget_bytes if budget_bytes is not None else _strip_budget_bytes())
        self._strips: OrderedDict[str, WebStrip] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def budget_bytes(self) -> int:
        return self._budget

    @property
    def total_bytes(self) -> int:
        with self._lock:
            return sum(strip.total_bytes for strip in self._strips.values())

    def peek(self, key: str, *, touch: bool = True) -> WebStrip | None:
        with self._lock:
            strip = self._strips.get(str(key))
            if strip is not None and touch:
                strip.last_touch = time.monotonic()
                self._strips.move_to_end(strip.key)
            return strip

    def is_complete(self, key: str) -> bool:
        strip = self.peek(key, touch=False)
        return bool(strip is not None and strip.done)

    def frame(self, key: str, t_ms: float) -> tuple[bytes, float] | None:
        strip = self.peek(key)
        if strip is None or not strip.done:
            return None
        return strip.frame_at(t_ms)

    def create(self, key: str, span_ms: float) -> WebStrip:
        with self._lock:
            strip = WebStrip(str(key), span_ms)
            strip.recording = True
            self._strips[strip.key] = strip
            self._evict_locked(protect=strip.key)
            return strip

    def append(self, strip: WebStrip, t_ms: float, png: bytes) -> None:
        with self._lock:
            strip.times.append(float(t_ms))
            strip.frames.append(bytes(png))
            strip.total_bytes += len(png)
            strip.last_touch = time.monotonic()
            self._evict_locked(protect=strip.key)

    def finish(self, strip: WebStrip) -> None:
        with self._lock:
            strip.done = True
            strip.recording = False
            strip.last_touch = time.monotonic()

    def abandon(self, strip: WebStrip) -> None:
        """中断录制：保留已录帧（下次续录），标记不在录制态。"""
        with self._lock:
            strip.recording = False

    def discard(self, key: str) -> None:
        with self._lock:
            self._strips.pop(str(key), None)

    def _evict_locked(self, *, protect: str) -> None:
        total = sum(strip.total_bytes for strip in self._strips.values())
        while total > self._budget:
            victim: WebStrip | None = None
            for strip in self._strips.values():  # OrderedDict: LRU first
                if strip.key == protect or strip.recording:
                    continue
                victim = strip
                break
            if victim is None:
                return
            total -= victim.total_bytes
            self._strips.pop(victim.key, None)


GLOBAL_WEB_STRIP_STORE = WebStripStore()

# 进程级 live 页互斥：任何时刻只有一个录制者使用 node 的 live 页；回放不碰页。
GLOBAL_PAGE_LOCK = threading.Lock()
_PAGE_STATE: dict[str, str | None] = {"strip": None, "theme": None}


def reset_page_state() -> None:
    """Live 页状态未知（服务重启/浏览器死亡）时作废登记，强制下次重载。"""
    _PAGE_STATE["strip"] = None
    _PAGE_STATE["theme"] = None
    _PAGE_STATE["text"] = None
    _PAGE_STATE["speaker"] = None


def _strip_key_for(theme_key: str, text: str) -> str:
    return hashlib.sha1(f"{theme_key}|{text}".encode("utf-8")).hexdigest()[:20]


# ---------------------------------------------------------------------------
# Worker v3
# ---------------------------------------------------------------------------


def _content_bounds(image: QImage):
    """帧的不透明内容包围盒（numpy 扫描，~1-2ms）。

    overlay 发布用它裁掉大面积透明区（1280x720 全帧 3.7MB RGBA → 字幕带
    ~1.2MB），发布线程的写盘与 mpv 投递都随之变小。numpy 不可用时返回 None
    （回退全帧发布，语义不变）。二十七轮终版：在发布线程内调用（worker 只
    发原始 PNG 字节——同步解码曾把 worker 发射周期拖到 ~47ms=22fps）。
    """
    try:
        import numpy as np
    except ImportError:
        return None
    height, width = image.height(), image.width()
    if width <= 0 or height <= 0 or image.format() != QImage.Format.Format_ARGB32:
        return None
    try:
        buffer = np.frombuffer(
            image.constBits(), dtype=np.uint8, count=image.sizeInBytes(),
        ).reshape(height, image.bytesPerLine())
        alpha = buffer[:, : width * 4][:, 3::4]
        mask = alpha > 8
        rows = np.flatnonzero(mask.any(axis=1))
        cols = np.flatnonzero(mask.any(axis=0))
    except (ValueError, RuntimeError):
        return None
    if rows.size == 0 or cols.size == 0:
        return None
    from PySide6.QtCore import QRect

    left = max(0, int(cols[0]) - 6)
    top = max(0, int(rows[0]) - 6)
    right = min(width - 1, int(cols[-1]) + 6)
    bottom = min(height - 1, int(rows[-1]) + 6)
    return QRect(left, top, right - left + 1, bottom - top + 1)


def _decode_frame(data: bytes):
    """解码 + ARGB32 归一 + 内容 bbox——发布快速通道的重活半成品。

    只应在**非 GUI**线程调用（发布线程/测试）；worker 发射的是原始 PNG
    字节，不在发射路径上同步解码（解码 ~15-20ms 会把发射周期拖到 47ms
    ≈22fps，二十七轮实测）。
    """
    try:
        image = QImage.fromData(bytes(data))
        if image.isNull():
            return None
        if image.format() != QImage.Format.Format_ARGB32:
            image = image.convertToFormat(QImage.Format.Format_ARGB32)
        return image, _content_bounds(image)
    except Exception:
        return None


class LiveWebPreviewWorker(QObject):
    """Record once in a background thread; replay frames from the strip store.

    Signals hop to the GUI thread for publishing (:attr:`frame_ready` from
    either the replay pump or the recorder while it streams the first pass).
    """

    frame_ready = Signal(object, float, float)  # 原始 PNG bytes（发布线程再解码），cue_ms, stage_ms
    failed = Signal(str)
    exited = Signal()
    configured = Signal(str)   # html/strip key（live_set 完成后）
    recorded = Signal(str)     # strip key（条带录制完成）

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
        self._recorder: threading.Thread | None = None
        self._html: str = ""
        self._html_key: str = ""
        self._theme_key: str = ""
        self._strip_key: str = ""
        self._strip_text: str = ""
        self._strip_speaker: str = ""
        self._strip_span_ms: float = 0.0
        self._html_dirty = False
        self._loaded_text: str = ""
        self._loaded_speaker: str = ""
        self._pending_text: tuple[str, str] | None = None
        self._warm_queue: list[dict[str, Any]] = []
        self._record_failures = 0
        self._last_emit_t: float | None = None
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
        """(Re)build the preview page HTML; returns the theme (html) key."""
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
        # 二十二轮契约保留：主题键与文案分离（同主题换文案不整页重载）。
        theme_key = hashlib.sha1(
            json.dumps(
                [document_theme_digest(dict(theme)), speaker, round(duration, 3)],
                ensure_ascii=False, sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:16]
        # 二十四轮：条带身份 = 主题键 + 文案（换文案=新条带）。
        strip_key = _strip_key_for(theme_key, text)
        with self._html_lock:
            self._html = html
            self._strip_span_ms = max(200.0, duration * 1000.0)
            self._strip_key = strip_key
            self._strip_text = text
            self._strip_speaker = speaker
            if theme_key != self._theme_key:
                self._html_key = theme_key
                self._theme_key = theme_key
                self._html_dirty = True
                self._loaded_text = text
                self._loaded_speaker = speaker
                self._pending_text = None
            elif text != self._loaded_text or speaker != self._loaded_speaker:
                self._pending_text = (text, speaker)
        return theme_key

    def warm(
        self,
        *,
        theme: Mapping[str, Any],
        text: str,
        speaker: str = "",
        duration_seconds: float | None = None,
    ) -> None:
        """Queue a background strip record for an upcoming cue (dedup, capped).

        不经 :meth:`configure`——那是活跃 cue 的身份切换入口；warm 只登记
        后台录制任务（同 key 去重、已录完跳过、队列有上限）。
        """
        spec = self._build_spec(
            theme=theme, text=text, speaker=speaker,
            duration_seconds=duration_seconds, is_active=False,
        )
        if spec is None:
            return
        with self._html_lock:
            if any(item["key"] == spec["key"] for item in self._warm_queue):
                return
            if len(self._warm_queue) >= _WARM_QUEUE_CAP:
                return
        if GLOBAL_WEB_STRIP_STORE.is_complete(spec["key"]):
            return
        with self._html_lock:
            self._warm_queue.append(spec)

    def _build_spec(
        self,
        *,
        theme: Mapping[str, Any],
        text: str,
        speaker: str = "",
        duration_seconds: float | None = None,
        is_active: bool,
    ) -> dict[str, Any] | None:
        from .web_theme import theme_archive_html

        duration = float(
            duration_seconds if duration_seconds is not None
            else (self._loop_seconds or 2.4)
        )
        text = str(text or "字幕预览ABC123")
        speaker = str(speaker or "")
        theme_key = hashlib.sha1(
            json.dumps(
                [document_theme_digest(dict(theme)), speaker, round(duration, 3)],
                ensure_ascii=False, sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:16]
        strip_key = _strip_key_for(theme_key, text)
        html = theme_archive_html(
            dict(theme), sample_text=text, speaker=speaker,
            duration_seconds=duration, auto_replay=False,
        )
        return {
            "key": strip_key,
            "theme_key": theme_key,
            "html": html,
            "text": text,
            "speaker": speaker,
            "span_ms": max(200.0, duration * 1000.0),
            "is_active": bool(is_active),
        }

    def mark_dirty(self) -> None:
        """Recovery path: drop the active strip and force a page reload."""
        with self._html_lock:
            self._html_dirty = True
            self._pending_text = None
            key = self._strip_key
        if key:
            GLOBAL_WEB_STRIP_STORE.discard(key)
        reset_page_state()

    @property
    def html_key(self) -> str:
        with self._html_lock:
            return self._html_key

    @property
    def strip_key(self) -> str:
        with self._html_lock:
            return self._strip_key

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
        self._recorder = threading.Thread(
            target=self._record_loop, daemon=True, name=f"{self._name}-recorder",
        )
        self._recorder.start()

    def stop(self) -> None:
        self._stop.set()

    @property
    def running(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    # ------------------------------------------------------------------
    # replay pump（零页调用）
    # ------------------------------------------------------------------

    def _run(self) -> None:
        started = time.monotonic()
        exited_sent = False
        while not self._stop.is_set():
            info = self._resolve_time(started)
            if info is None:
                if not exited_sent:
                    exited_sent = True
                    self.exited.emit()
                return
            cue_ms, stage_ms, _playing, _rate = info
            cue_ms = float(cue_ms)
            stage_ms = float(stage_ms)
            with self._html_lock:
                key = self._strip_key
            if key:
                frame = GLOBAL_WEB_STRIP_STORE.frame(key, cue_ms)
                if frame is not None and frame[1] != self._last_emit_t:
                    self._last_emit_t = frame[1]
                    self.frame_ready.emit(frame[0], cue_ms, stage_ms)
            time.sleep(_POLL_SECONDS)

    # ------------------------------------------------------------------
    # recorder（唯一触碰 live 页的路径）
    # ------------------------------------------------------------------

    def _record_loop(self) -> None:
        from .renderer_service import GLOBAL_RENDERER_SERVICE, RendererServiceError

        while not self._stop.is_set():
            target = self._pick_target()
            if target is None:
                time.sleep(0.15)
                continue
            try:
                completed = self._record_strip(GLOBAL_RENDERER_SERVICE, target)
                self._record_failures = 0
                if completed:
                    self.recorded.emit(target["key"])
            except RendererServiceError as exc:
                reset_page_state()
                self._record_failures += 1
                if self._record_failures >= _MAX_CONSECUTIVE_FAILURES:
                    self.failed.emit(str(exc))
                    return
                time.sleep(0.5)
            except Exception:  # noqa: BLE001 - recorder must never crash the app
                self._record_failures += 1
                if self._record_failures >= _MAX_CONSECUTIVE_FAILURES:
                    self.failed.emit("live preview recorder failed")
                    return
                time.sleep(0.5)

    def _pick_target(self) -> dict[str, Any] | None:
        """活跃条带优先（每次重判——播头切到冷 cue 时抢占 warm 录制）。"""
        with self._html_lock:
            key, span = self._strip_key, self._strip_span_ms
            html, theme_key = self._html, self._theme_key
            spec_text, spec_speaker = self._strip_text, self._strip_speaker
        if key and not GLOBAL_WEB_STRIP_STORE.is_complete(key):
            # 活跃 spec 从最新 configure 状态重建（html 与 span 始终同源）。
            return {
                "key": key, "theme_key": theme_key, "html": html,
                "span_ms": span, "is_active": True,
                "text": spec_text, "speaker": spec_speaker,
            }
        warm = None
        with self._html_lock:
            if self._warm_queue:
                warm = self._warm_queue.pop(0)
        if warm is not None and GLOBAL_WEB_STRIP_STORE.is_complete(warm["key"]):
            return None  # 已录完：下一轮再挑
        return warm

    def _active_strip_missing(self, recording_key: str) -> bool:
        """True = 播头处的活跃条带换了且未录好（当前录制应让位）。"""
        with self._html_lock:
            key = self._strip_key
        return bool(key and key != recording_key and not GLOBAL_WEB_STRIP_STORE.is_complete(key))

    def _record_strip(self, service, spec: dict[str, Any]) -> bool:
        """Record one strip (resumable). Returns True when the strip completed."""
        strip = GLOBAL_WEB_STRIP_STORE.peek(spec["key"])
        if strip is not None and strip.done:
            return False
        if strip is None:
            strip = GLOBAL_WEB_STRIP_STORE.create(spec["key"], spec["span_ms"])
        start_t = strip.times[-1] if strip.times else 0.0
        rate_hint = 1.0
        if spec["is_active"]:
            info = self._resolve_time(time.monotonic())
            if info is not None:
                rate_hint = max(0.25, float(info[3] or 1.0))
        # 录制率：1x 播放用 1.0x 录——帧密度 ~30fps（everyNth=1），且录制流
        # 恰好按播头速度推进（冷 cue 首遍=直播体验，录完即得完整条带）。
        # 加速只在播放本身加速时使用（密度换追进度）。
        if rate_hint > 1.5:
            record_rate = min(4.0, max(1.0, rate_hint * 2.0))
        else:
            record_rate = 1.0
        completed = False
        # 拿锁前先查停机（worker.stop() 后不得再进入长 live_set——被停 worker
        # 持锁卡在冷启动 live_set 里，会把后续 worker 的录制堵到超时为止，
        # 用户实测"刚打开全程镜像"的机制链之一）。
        if self._stop.is_set():
            GLOBAL_WEB_STRIP_STORE.abandon(strip)
            return False
        with GLOBAL_PAGE_LOCK:
            if self._stop.is_set():
                # 等锁期间被停：立刻让位，不发起任何页调用。
                GLOBAL_WEB_STRIP_STORE.abandon(strip)
                return False
            try:
                self._ensure_page(service, spec)
                if start_t <= 0.0 and spec["is_active"]:
                    # 即时反馈：先在当前播头位置播一帧种子（scrub+截图）。
                    info = self._resolve_time(time.monotonic())
                    if info is not None:
                        seed = service.live_pause(cue_ms=float(info[0]), stage_ms=float(info[1]))
                        if seed:
                            self.frame_ready.emit(seed, float(info[0]), float(info[1]))
                # everyNthFrame=1（60fps 捕获）：加速录制下仍保住 ≥24 动画fps
                # 的条带密度（everyNthFrame=2 时 2.5x 录制只有 ~12 动画fps，回放
                # 会跳帧）。
                service.live_play(
                    cue_ms=start_t, stage_ms=start_t, rate=record_rate,
                    every_nth_frame=1,
                )
                t0 = time.monotonic() - start_t / (1000.0 * record_rate)
                seq = 0
                window_started = time.monotonic()
                pngs_in_window = 0
                last_kick_at = 0.0
                kicks = 0
                while not self._stop.is_set():
                    frontier = (time.monotonic() - t0) * 1000.0 * record_rate
                    if frontier >= spec["span_ms"] + _TAIL_MS:
                        completed = True
                        break
                    if self._active_strip_missing(spec["key"]):
                        break  # 播头切到别的冷 cue：让位（保留断点，稍后续录）
                    # 吞吐看门狗（二十五轮）：worker 线程内 screencast 推流可能
                    # 退化为"极慢"（40s 零星 1-2 帧，把无帧阈值一直续命；同序列
                    # 主线程健康，管道/GIL 层怪象未定位）——按 2s 窗口吞吐判定：
                    # <2 帧即 kick live_play；连续两个病态窗口切换确定性 live_frame
                    # 逐帧拉取（scrub+截图，~8fps 密度但必然完整）。
                    now_wall = time.monotonic()
                    if now_wall - window_started >= 2.0:
                        if pngs_in_window < 2:
                            kicks += 1
                            if kicks >= 2:
                                self._record_by_frame_pull(service, spec, strip, frontier)
                                completed = True
                                break
                            t0 = now_wall - frontier / (1000.0 * record_rate)
                            service.live_play(
                                cue_ms=frontier, stage_ms=frontier, rate=record_rate,
                                every_nth_frame=1,
                            )
                        else:
                            kicks = 0
                        window_started = now_wall
                        pngs_in_window = 0
                    new_seq, png = service.live_latest(since_seq=seq)
                    if png:
                        seq = new_seq
                        pngs_in_window += 1
                        GLOBAL_WEB_STRIP_STORE.append(strip, frontier, png)
                        if spec["is_active"]:
                            # 录制期上屏=服务"≤播头的最新已录帧"（跟随播头、
                            # 不超前）；暂停时种子帧已就位、录制静默进行——
                            # "暂停=冻结"不被录制流打破。
                            info = self._resolve_time(time.monotonic())
                            if info is not None and info[2]:
                                cached = strip.frame_at(min(float(info[0]), frontier))
                                if cached is not None and cached[1] != self._last_emit_t:
                                    self._last_emit_t = cached[1]
                                    self.frame_ready.emit(
                                        cached[0], float(info[0]), float(info[1]),
                                    )
                    time.sleep(_RECORD_POLL_SECONDS)
            finally:
                if completed:
                    GLOBAL_WEB_STRIP_STORE.finish(strip)
                    self.configured.emit(spec["key"])
                else:
                    GLOBAL_WEB_STRIP_STORE.abandon(strip)
                    if not spec["is_active"]:
                        # warm 被抢占：回队首，等活跃条带录完再来。
                        with self._html_lock:
                            self._warm_queue.insert(0, spec)
        return completed

    def _record_by_frame_pull(self, service, spec: dict[str, Any], strip, from_ms: float) -> None:
        """降级录制通道：live_frame（scrub+captureScreenshot）逐帧拉取。

        screencast 推流在 worker 线程内可能静默断流（kick 两次仍断）——本通道
        每帧确定性截图（~100-200ms/帧）。二十七轮：step 从 120ms 收紧到 40ms
        ——scrub 是确定性的，请求的时间点密度=条带密度（120ms 时回放恒定
        8.3fps"一卡一卡"；40ms≈25fps，录制墙钟变慢 3 倍但只在推流已病的
        降级路径上发生）。
        """
        step_ms = 40.0
        t_ms = max(from_ms, strip.times[-1] + step_ms if strip.times else from_ms)
        end_ms = spec["span_ms"] + _TAIL_MS
        while not self._stop.is_set() and t_ms < end_ms:
            if self._active_strip_missing(spec["key"]):
                return
            try:
                png = service.live_frame(cue_ms=t_ms, stage_ms=t_ms, timeout=8.0)
            except Exception:
                return
            if png:
                GLOBAL_WEB_STRIP_STORE.append(strip, t_ms, png)
            t_ms += step_ms

    def _ensure_page(self, service, spec: dict[str, Any]) -> None:
        """Make the live page show this strip's content (fast text swap if possible)."""
        if _PAGE_STATE["strip"] == spec["key"]:
            return
        if (
            spec.get("text")
            and _PAGE_STATE["theme"] == spec["theme_key"]
            and _PAGE_STATE.get("text") not in (None, spec["text"])
        ):
            # 同主题换文案：live_text 快路径（~50ms）不整页重载。
            service.live_text(text=spec["text"], speaker=spec.get("speaker") or "")
        else:
            # 45s：冷启动（首次 bundle + 浏览器拉起）可达数十秒——启动预热
            # （studio 打开 2.5s 后后台 warm）让冷启动常态下不再发生；90s 会
            # 让被停 worker 持锁过久（二十五轮用户实测卡全程镜像）。
            service.live_set(
                spec["html"], width=self._width, height=self._height, timeout=45.0,
            )
        _PAGE_STATE["strip"] = spec["key"]
        _PAGE_STATE["theme"] = spec["theme_key"]
        _PAGE_STATE["text"] = spec.get("text")
        _PAGE_STATE["speaker"] = spec.get("speaker")

    # ------------------------------------------------------------------
    # time resolution
    # ------------------------------------------------------------------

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
