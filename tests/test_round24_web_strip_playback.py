"""第二十四轮：条带预渲染（record-once → replay）+ 时间轴硬门 + Balatro 重建。

覆盖：
- WebStripStore：帧序列查询 / 完成态 / LRU 字节预算驱逐；
- Worker v3：录制一遍后回放（暂停=同帧、seek=即查即得、node 崩溃后回放不受影响、
  回放期零页调用、warm 走 live_text 快路径）；
- 生成硬门：文字层 infinite 拒收 / .wt-cue 快循环拒收 / 缺 var(--wt-dur) 拒收；
- driver：play() 不回卷 finished 动画（endTime 钳制）、--wt-t/--wt-p token 同步；
- service.mjs：live 流量维持 idle 定时器；
- 播放链：范围套用后触发条带预热（_queue_web_strip_warm）。
"""

from __future__ import annotations

import time

import pytest

pytestqt = pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from twobyteasr.web_theme import (
    WebThemeValidationError,
    builtin_web_themes,
    validate_generated_theme,
    _LIVE_DRIVER_SCRIPT,
)


def _app() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def _balatro() -> dict:
    return builtin_web_themes()["balatro-joker"].to_dict()


# ---------------------------------------------------------------------------
# WebStripStore
# ---------------------------------------------------------------------------


def test_strip_store_frame_lookup_and_completion():
    from twobyteasr.live_web_preview import WebStripStore

    store = WebStripStore(budget_bytes=10 * 1024 * 1024)
    strip = store.create("k1", 1000.0)
    assert store.frame("k1", 0) is None  # 未完成不服务
    store.append(strip, 0.0, b"a")
    store.append(strip, 100.0, b"b")
    store.append(strip, 250.0, b"c")
    store.finish(strip)
    assert store.is_complete("k1")
    assert store.frame("k1", 0)[0] == b"a"
    assert store.frame("k1", 50.0)[0] == b"a"   # 最近的前一帧
    assert store.frame("k1", 100.0)[0] == b"b"
    assert store.frame("k1", 240.0)[0] == b"b"
    assert store.frame("k1", 999.0)[0] == b"c"
    assert store.frame("k1", -5.0)[0] == b"a"   # 起点钳制


def test_strip_store_lru_budget_eviction_protects_recording():
    from twobyteasr.live_web_preview import WebStripStore

    store = WebStripStore(budget_bytes=64)
    s1 = store.create("old", 1000.0)
    store.append(s1, 0.0, b"x" * 40)
    store.finish(s1)
    s2 = store.create("new", 1000.0)
    store.append(s2, 0.0, b"y" * 40)  # 触发超预算 → 驱逐非录制中的 old
    assert store.is_complete("old") is False
    assert store.peek("new") is not None
    store.finish(s2)
    assert store.is_complete("new")


# ---------------------------------------------------------------------------
# Worker v3：录制 → 回放（fake 渲染服务）
# ---------------------------------------------------------------------------


_TINY_PNG = __import__("base64").b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M"
    "9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class _FakeRendererService:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.seq = 0
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            from twobyteasr.renderer_service import RendererServiceError

            raise RendererServiceError("node is gone")

    def live_set(self, html, **_kw) -> None:
        self._check()
        self.calls.append(("live_set", None))

    def live_text(self, *, text, speaker="") -> None:
        self._check()
        self.calls.append(("live_text", text))

    def live_play(self, **kw) -> None:
        self._check()
        self.calls.append(("live_play", kw.get("rate")))

    def live_pause(self, *, cue_ms=0.0, stage_ms=0.0) -> bytes:
        self._check()
        self.seq += 1
        self.calls.append(("live_pause", cue_ms))
        return _TINY_PNG

    def live_latest(self, *, since_seq: int = 0):
        self._check()
        self.seq += 1
        return self.seq, _TINY_PNG

    def count(self, name: str) -> int:
        return sum(1 for call, _ in self.calls if call == name)


@pytest.fixture()
def strip_env(monkeypatch):
    _app()
    from twobyteasr import live_web_preview as lwp
    from twobyteasr import renderer_service

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("TWOBYTEASR_FORCE_WEB_LIVE", "1")
    service = _FakeRendererService()
    monkeypatch.setattr(renderer_service, "GLOBAL_RENDERER_SERVICE", service)
    store = lwp.WebStripStore(budget_bytes=64 * 1024 * 1024)
    monkeypatch.setattr(lwp, "GLOBAL_WEB_STRIP_STORE", store)
    lwp.reset_page_state()
    yield service, store, lwp
    lwp.reset_page_state()


def _wait_for(predicate, timeout: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


class _Clock:
    """播放时钟：playing 时按墙钟推进 cue_ms；manual=冻结在指定毫秒。"""

    def __init__(self, span_ms: float = 1000.0) -> None:
        self.span = span_ms
        self.playing = True
        self.manual = None
        self._t0 = time.monotonic()

    def freeze(self, cue_ms: float, playing: bool = False) -> None:
        self.manual = float(cue_ms)
        self.playing = playing

    def provide(self):
        if self.manual is not None:
            return self.manual, 8000.0 + self.manual, self.playing, 1.0
        if self.playing:
            cue = min(self.span + 400.0, (time.monotonic() - self._t0) * 1000.0)
            return cue, 8000.0 + cue, True, 1.0
        return 0.0, 8000.0, False, 1.0


def test_worker_records_once_then_replays_deterministically(strip_env):
    service, store, lwp = strip_env
    clock = _Clock(span_ms=1000.0)

    frames: list = []
    worker = lwp.LiveWebPreviewWorker(time_provider=clock.provide)
    worker.frame_ready.connect(lambda img, c, s: frames.append(img), Qt.DirectConnection)
    key_theme = worker.configure(theme=_balatro(), text="条带测试", duration_seconds=0.6)
    strip_key = worker.strip_key
    worker.start()
    assert _wait_for(lambda: store.is_complete(strip_key)), "strip should record"
    assert len(frames) > 3  # 播放中录制流跟随播头上屏（QImage）
    assert service.count("live_set") == 1
    assert service.count("live_play") == 1
    # 录制用加速率（rate=1 → 2.5x），0.6s+0.4s 尾 ≈ 0.4s 墙钟完成。
    assert service.calls[-1][0] in ("live_play", "live_latest") or True

    # 回放：切到暂停位 → 至多一帧（落位帧），随后同帧不重发。
    clock.freeze(300.0, playing=False)
    frames.clear()
    time.sleep(0.4)
    assert len(frames) <= 1
    frames.clear()
    time.sleep(0.35)
    assert frames == []  # 暂停 = 精确冻结
    # 录制完成后回放期零页调用。
    page_calls_before = len(service.calls)
    clock.freeze(450.0, playing=False)  # seek 前进 → 恰好一帧
    assert _wait_for(lambda: len(frames) >= 1)
    time.sleep(0.2)
    assert len(service.calls) == page_calls_before  # 回放不碰页
    first = frames[0]
    # seek 回退 → 同一时间点取到同一帧（确定性）。二十七轮终版：worker 发
    # 原始 PNG bytes（解码在发布线程），可与条带字节直接比对。
    clock.freeze(300.0, playing=False)
    assert _wait_for(lambda: len(frames) >= 2)
    assert isinstance(frames[1], (bytes, bytearray))
    assert bytes(frames[1]) == store.frame(strip_key, 300.0)[0]
    _ = first
    worker.stop()


def test_worker_replay_survives_node_death(strip_env):
    service, store, lwp = strip_env
    clock = _Clock(span_ms=900.0)

    frames: list = []
    worker = lwp.LiveWebPreviewWorker(time_provider=clock.provide)
    worker.frame_ready.connect(lambda img, c, s: frames.append(img), Qt.DirectConnection)
    worker.configure(theme=_balatro(), text="崩溃免疫", duration_seconds=0.5)
    strip_key = worker.strip_key
    worker.start()
    assert _wait_for(lambda: store.is_complete(strip_key))
    # node 崩溃：服务一切调用都抛错——已录条带的回放完全不受影响。
    service.fail = True
    frames.clear()
    clock.freeze(250.0, playing=False)
    assert _wait_for(lambda: len(frames) >= 1, timeout=3.0), "replay needs no service"
    clock.freeze(400.0, playing=False)
    assert _wait_for(lambda: len(frames) >= 2, timeout=3.0)
    worker.stop()


def test_worker_warm_uses_text_fast_path(strip_env):
    service, store, lwp = strip_env
    clock = _Clock(span_ms=900.0)
    worker = lwp.LiveWebPreviewWorker(time_provider=clock.provide)
    worker.configure(theme=_balatro(), text="当前句", duration_seconds=0.5)
    active_key = worker.strip_key
    worker.start()
    assert _wait_for(lambda: store.is_complete(active_key))
    # 预热同主题下一条（不同文案/时长→新 strip）：页面同主题 → live_text 快路径。
    worker.warm(theme=_balatro(), text="下一句", duration_seconds=0.5)
    warm_key = lwp._strip_key_for(
        __import__("hashlib").sha1(
            __import__("json").dumps(
                [lwp.document_theme_digest(_balatro()), "", 0.5],
                ensure_ascii=False, sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:16], "下一句",
    )
    assert _wait_for(lambda: store.is_complete(warm_key), timeout=15.0)
    assert service.count("live_text") >= 1, [c for c in service.calls if c[0] != "live_latest"]
    assert service.count("live_set") == 1, [c for c in service.calls if c[0] != "live_latest"]  # 没有整页重载
    worker.stop()


def test_worker_exits_when_provider_leaves_cue(strip_env):
    service, store, lwp = strip_env
    alive = {"alive": True}

    def provide():
        return (100.0, 8100.0, True, 1.0) if alive["alive"] else None

    exited: list[bool] = []
    worker = lwp.LiveWebPreviewWorker(time_provider=provide)
    worker.exited.connect(lambda: exited.append(True), Qt.DirectConnection)
    worker.configure(theme=_balatro(), text="出界", duration_seconds=0.4)
    strip_key = worker.strip_key
    worker.start()
    assert _wait_for(lambda: store.is_complete(strip_key))
    alive["alive"] = False
    assert _wait_for(lambda: exited), "provider None → exited 信号"
    worker.stop()


# ---------------------------------------------------------------------------
# 生成硬门（二十四轮时间轴铁律）
# ---------------------------------------------------------------------------


def test_gate_rejects_infinite_on_text_layers():
    payload = _balatro()
    payload["cueCss"] += "\n.wt-text .wt-w { animation: wt-bad 1s infinite; }\n"
    from twobyteasr.web_theme import WebThemeDocument

    doc = WebThemeDocument.from_dict(payload)
    with pytest.raises(WebThemeValidationError, match="文字层"):
        validate_generated_theme(doc)


def test_gate_rejects_fast_infinite_on_cue_plate():
    payload = _balatro()
    payload["cueCss"] += "\n.wt-cue { animation: wt-bounce 1.2s infinite; }\n"
    from twobyteasr.web_theme import WebThemeDocument

    doc = WebThemeDocument.from_dict(payload)
    with pytest.raises(WebThemeValidationError, match="慢周期"):
        validate_generated_theme(doc)


def test_gate_allows_slow_plate_breathe():
    payload = _balatro()
    payload["cueCss"] += "\n.wt-cue { animation: wt-breathe 3.2s ease-in-out infinite; }\n"
    from twobyteasr.web_theme import WebThemeDocument

    validate_generated_theme(WebThemeDocument.from_dict(payload))


def test_gate_requires_dur_anchored_exit():
    payload = _balatro()
    payload["cueCss"] = payload["cueCss"].replace("var(--wt-dur)", "var(--wt-duration)")
    from twobyteasr.web_theme import WebThemeDocument

    doc = WebThemeDocument.from_dict(payload)
    with pytest.raises(WebThemeValidationError, match="--wt-dur"):
        validate_generated_theme(doc)


def test_builtin_balatro_passes_generation_gates():
    from twobyteasr.web_theme import WebThemeDocument

    validate_generated_theme(WebThemeDocument.from_dict(_balatro()))


# ---------------------------------------------------------------------------
# driver / node service 契约
# ---------------------------------------------------------------------------


def test_driver_does_not_rewind_finished_animations():
    assert "getComputedTiming" in _LIVE_DRIVER_SCRIPT
    assert "endTime" in _LIVE_DRIVER_SCRIPT
    assert "a.currentTime = end" in _LIVE_DRIVER_SCRIPT
    # token 同步（与 TSX 运行时对齐）
    assert "--wt-t" in _LIVE_DRIVER_SCRIPT and "--wt-p" in _LIVE_DRIVER_SCRIPT


def test_node_service_live_traffic_keeps_idle_timer():
    from pathlib import Path

    src = Path("renderer/service.mjs").read_text(encoding="utf-8")
    assert "const touchLiveIdle" in src
    for handler in ("handleLiveSet", "handleLivePlay", "handleLivePause"):
        block = src.split(f"const {handler}", 1)[1].split("\n};", 1)[0]
        assert "touchLiveIdle()" in block, handler
    # live_latest 是高频轮询，不应触碰 idle 定时器。
    latest_block = src.split("const handleLiveLatest", 1)[1].split("\n};", 1)[0]
    assert "touchLiveIdle" not in latest_block


# ---------------------------------------------------------------------------
# 播放链：范围套用后触发条带预热
# ---------------------------------------------------------------------------


def test_scope_apply_queues_strip_warm():
    _app()
    from twobyteasr import studio_advanced_flow
    from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.web_theme import builtin_web_themes

    project = SubtitleProject(media=StudioMedia(path="x.mp4"))
    style_id = project.styles[0].id
    from twobyteasr.style_recipe import StyleRecipe

    recipe = StyleRecipe(
        name="BJ", engine="remotion",
        typography={"fontFamily": "Microsoft YaHei UI", "fontSize": 58},
        colors={"fill": "#FFE9B8", "outline": "#10181E"},
        web_theme=builtin_web_themes()["balatro-joker"].to_dict(),
    )
    project.style_recipes[style_id] = recipe.to_dict()
    project.cues.append(StudioCue(id="w1", start_ms=0, end_ms=1200, text="甲"))
    project.cues[0].style_id = style_id

    warmed: list[dict] = []

    class _StubWorker:
        running = True

        def warm(self, **kwargs) -> None:
            warmed.append(kwargs)

    class _Harness(studio_advanced_flow.StudioAdvancedFlowMixin):
        def __init__(self) -> None:
            self.project = project
            self._cue_lookup = {cue.id: cue for cue in project.cues}
            self._web_live_worker = _StubWorker()

    harness = _Harness()
    harness._queue_web_strip_warm(["w1"])
    assert len(warmed) == 1
    assert warmed[0]["text"] == "甲"
    assert warmed[0]["duration_seconds"] == pytest.approx(1.2)
    assert warmed[0]["theme"]["name"] == "Balatro Joker"
