"""A disposable picture while mpv seeks. Does not change the transport."""

from __future__ import annotations

import os
import time
from collections import deque

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QMenu, QToolButton

from ..playback.playback_plan import own_raster, playback_plan
from ..rendering.caption_scene import active_cues
from ..i18n import tr
from .proxy_engine import Engine


def target(page, ms):
    if (
        not page.project
        or ms < 0
        or not page.video._paused
        or page.video._frame_step_pending
    ):
        return None
    plan = playback_plan(page.project)
    layers = plan.video_at(ms)
    if len(layers) != 1 or active_cues(page, ms):
        return None
    track, clip = layers[0]
    if (
        track.id != plan.primary_track_id
        or own_raster(clip)
        or clip.effects.get("video_keyframes")
        or clip.id in plan.window_clips
        or not clip.timeline_in_ms <= ms < clip.timeline_out_ms
    ):
        return None
    asset = plan.assets[clip.asset_id]
    meta = asset.video_metadata or {}
    if asset.offline or meta.get("rotation") or not asset.canonical_source:
        return None
    from fractions import Fraction
    from ..timeline.clip_time_mapper import project_to_source, project_to_source_exact

    # Keep the plan authoritative. A custom mapping needs its own exact clock.
    if plan.video_source_ms(track, clip, ms) != project_to_source(clip, ms):
        return None
    source = project_to_source_exact(clip, Fraction(str(ms)) / 1000)
    if source is None or not clip.source_in_ms <= source * 1000 < clip.source_out_ms:
        return None
    us = int(source * 1_000_000)
    return (
        id(page.project),
        plan.revision,
        id(page.video.controller),
        clip.id,
        str(asset.canonical_source),
        us,
        clip.source_in_ms * 1000,
        clip.source_out_ms * 1000,
    )


class Preview(QObject):
    picture = Signal(object, object, object, float)
    status = Signal(str)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.serial = 0
        self._watched_runtime = None
        self.current = None
        self._presented_token = None
        self.stats = deque(maxlen=1024)
        self.events = deque(maxlen=256)
        self.button = QToolButton(page)
        self.button.setText(tr("代理"))
        self.button.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self.button)
        self.button.setMenu(self.menu)
        self.cover = None
        self.picture.connect(self.show_picture, Qt.QueuedConnection)
        self.status.connect(self.note, Qt.QueuedConnection)
        self.engine = Engine(
            os.environ["TUBAI_PROXY_EXE"],
            os.environ["TUBAI_PROXY_CACHE"],
            self.picture.emit,
            self.status.emit,
            int(os.environ.get("TUBAI_PROXY_CAP", str(8 << 30))),
            os.environ.get("TUBAI_PROXY_MODE", "auto"),
        )
        for label, op in (
            ("智慧代理", "auto"),
            ("禁止使用", "off"),
            ("优先建立当前区段", "fast"),
            ("重建当前区段", "rebuild"),
            ("切换背景补全", "fill"),
            ("检查缓存", "list"),
            ("清除代理并停用", "clear"),
        ):
            self.menu.addAction(tr(label), lambda checked=False, k=op: self.control(k))
        self.watch = QTimer(self)
        self.watch.setInterval(12)
        self.watch.setTimerType(Qt.PreciseTimer)
        self.watch.timeout.connect(self.tick)
        page.navigation_preview.connect(self.request)
        page.destroyed.connect(lambda *_: self._unwatch())
        page.destroyed.connect(lambda *_: self.engine.close())
        self.note(tr("智慧代理"))
        self.idle = QTimer(self)
        self.idle.setInterval(250)
        self.idle.timeout.connect(self.prepare)
        self.idle.start()
        self.warmed = None
        self.presented_at = 0.0

    def prepare(self):
        page = self.page
        self.engine.paused = bool(
            page.video._paused and page.isVisible() and not page._timeline_scrub_active
        )
        if page.project is None:
            if self.warmed is not None:
                self.reset()
                self.warmed = None
            return
        if not self.engine.paused or self.engine.mode == "off":
            return
        if self.warmed == id(page.project) or not getattr(
            getattr(page, "_readiness", None), "ready", True
        ):
            return
        self.ensure_cover(page.video)
        self.warmed = id(page.project)
        if self.current is None:
            row = target(page, int(page.timeline.playhead_ms))
            if row:
                self.engine.request(None, *row[-4:], False)

    def note(self, text):
        self.button.setToolTip(f"{self.engine.mode} · {text}")
        self.last_note = text

    def control(self, op):
        if op in ("off", "clear"):
            self.reset()
        if op == "rebuild":
            self.reset()
        self.engine.control(op)
        background = tr("后台补全已开启") if self.engine.fill else tr("后台补全已关闭")
        self.note(f"{op} · {background}")
        if op in ("auto", "fast", "rebuild"):
            self.request(int(self.page.timeline.playhead_ms), "seek")

    def _unwatch(self):
        runtime = self._watched_runtime
        if runtime is not None:
            self._watched_runtime = None
            runtime.unsubscribe(self._committed)

    def _committed(self, delta):
        # A visible picture can outlive its request until the next timer tick.
        # Retire it at playback publication, without cancelling selection-only edits.
        runtime = self._watched_runtime
        token = self.current
        if runtime is not None and token and (
            runtime is not getattr(self.page.project, "_studio_state_runtime", None)
            or token[3][0] != id(self.page.project)
            or token[3][1] != runtime.playback_revision
        ):
            self.reset()

    def reset(self):
        self._unwatch()
        self.serial += 1
        self.current = None
        self._presented_token = None
        self.engine.cancel()
        if self.cover is not None:
            self.cover.hide()
        self.watch.stop()

    def request(self, ms, kind):
        row = (
            None
            if kind in ("cut", "cancel") or self.engine.mode == "off"
            else target(self.page, ms)
        )
        if not row:
            self.reset()
            return
        if (
            kind == "drag"
            and self.current
            and self.current[2] == "drag"
            and self.current[3][:5] == row[:5]
        ):
            # A previous presentation cannot satisfy this pointer intent.
            if self.current[1] == ms and self.current[3] == row and self.owns_scrub():
                return
            self.serial += 1
            self._presented_token = None
            if self.cover is not None:
                self.cover.hide()
        else:
            self.reset()
        token = (self.serial, ms, kind, row)
        self.current = token
        runtime = getattr(self.page.project, "_studio_state_runtime", None)
        if runtime is not self._watched_runtime:
            self._unwatch()
            if runtime is not None:
                runtime.subscribe(self._committed)
                self._watched_runtime = runtime
        self.start = time.perf_counter()
        self.events.append(("begin", ms, self.serial))
        self.observed = False
        self.engine.paused = kind != "drag"
        self.engine.request(token, *row[-4:], kind == "drag")
        self.watch.start()

    def owns_scrub(self):
        return (
            self.current
            and self.current[2] == "drag"
            and self._presented_token == self.current
            and self.valid(self.current)
            and self.cover is not None
            and self.cover.isVisible()
            and time.perf_counter() - self.presented_at < 0.09
        )

    def valid(self, token):
        if (
            not token
            or token != self.current
            or not self.page.isVisible()
            or self.page.window().isMinimized()
            or self.engine.mode == "off"
        ):
            return False
        if token[2] == "drag" and not self.page._timeline_scrub_active:
            return False
        return token[3] == target(self.page, token[1])

    def ensure_cover(self, video):
        if self.cover is None:
            self.cover = QLabel(
                video,
                Qt.Tool
                | Qt.FramelessWindowHint
                | Qt.WindowDoesNotAcceptFocus
                | Qt.WindowTransparentForInput
                | (video.window().windowFlags() & Qt.WindowStaysOnTopHint),
            )
            self.cover.setAttribute(Qt.WA_ShowWithoutActivating)
            self.cover.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.cover.setAlignment(Qt.AlignCenter)
            self.cover.setStyleSheet("background:black;border:0")
            self.cover.winId()

    def show_picture(self, token, rgb, pts, sent):
        if not token:
            return
        if not self.valid(token) or time.perf_counter() - sent > 1.2:
            return
        video = self.page.video
        self.ensure_cover(video)
        w, h, stride, data = rgb
        image = QImage(data, w, h, stride, QImage.Format_RGB888)
        self.cover.setGeometry(video.rect().translated(video.mapToGlobal(QPoint())))
        self.cover.setPixmap(
            QPixmap.fromImage(image).scaled(
                video.size(), Qt.KeepAspectRatio, Qt.FastTransformation
            )
        )
        if not self.cover.isVisible():
            self.cover.show()
            self.cover.raise_()
        self.cover.update()
        self._presented_token = token
        self.presented_at = time.perf_counter()
        self.stats.append((token[1], pts, (time.perf_counter() - sent) * 1000))

    def tick(self):
        token = self.current
        self.engine.paused = bool(
            self.page.video._paused and not self.page._timeline_scrub_active
        )
        if not self.valid(token):
            self.events.append(
                (
                    "reject",
                    token and token[1],
                    self.page.video._paused,
                    round((time.perf_counter() - self.start) * 1000, 1),
                )
            )
            self.reset()
            return
        elapsed = time.perf_counter() - self.start
        if token[2] == "drag":
            # A matching paused picture remains correct while the pointer rests.
            if self._presented_token != token and elapsed > 0.25 and self.cover is not None:
                self.cover.hide()
            return
        trace = self.page.video._active_seek_trace
        if not trace and self.page.video._seek_trace_history:
            trace = self.page.video._seek_trace_history[-1]
        marks = trace["markers"] if trace else {}
        if trace and not self.observed:
            began = marks["T0_user_input"]
            if began >= self.start and "T5_first_target_frame" in marks:
                self.observed = True
                self.events.append(
                    (
                        "reported",
                        token[1],
                        round((marks["T5_first_target_frame"] - began) * 1000, 1),
                    )
                )
        if elapsed > 1.2 or (
            self.observed
            and not self.page.video._playback_clock.exact_seek_pending
            and "T6_seeking_false" in marks
        ):
            if self.observed or self.page.video._playback_clock.exact_seek_pending:
                self.engine.observe(token[3][-4], elapsed * 1000)
            self.events.append(("settled", token[1], round(elapsed * 1000, 1)))
            if self.cover is not None:
                self.cover.hide()
            # Leave the last source in the build queue, retire only presentation.
            self._unwatch()
            self.current = None
            self._presented_token = None
            self.watch.stop()
