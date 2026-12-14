"""The timeline toolbar's zoom slider, between 缩小 and 放大 (2026-10-30, user picked draft B).

Left includes the same overview margin as the zoom buttons, right is one second.
The scale is logarithmic so each step of the handle zooms by the same factor.
Ctrl+wheel, the buttons and 适应窗口 move the handle through ``view_changed``.
"""
from __future__ import annotations

import math
import sys

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QSlider

from ..i18n import bind_text

STEPS = 1000
MIN_VISIBLE_MS = 1000  # WaveformTimeline.set_visible_window never shows less


def overview_span(duration_ms: int) -> int:
    return max(MIN_VISIBLE_MS, round(duration_ms * 1.5))


def wheel_modifier_label() -> str:
    return "⌘" if sys.platform == "darwin" else "Ctrl"


def visible_for(value: int, duration_ms: int) -> int:
    duration = overview_span(duration_ms)
    return round(duration * (MIN_VISIBLE_MS / duration) ** (max(0, min(STEPS, value)) / STEPS))


def value_for(visible_ms: int, duration_ms: int) -> int:
    duration = overview_span(duration_ms)
    if duration <= MIN_VISIBLE_MS:
        return 0
    visible = max(MIN_VISIBLE_MS, min(duration, int(visible_ms)))
    return round(math.log(duration / visible) / math.log(duration / MIN_VISIBLE_MS) * STEPS)


class TimelineZoomSlider(QSlider):
    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setObjectName("timelineZoomSlider")
        self.setRange(0, STEPS)
        self.setPageStep(STEPS // 10)
        self.setFixedWidth(48)                 # 72 until 2026-12-14: 「图层」's buttons need the room
        # Arrow keys and Space stay the Studio's shortcuts, as with the volume slider.
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bind_text(self, '时间轴缩放', property='accessibleName')
        bind_text(self, '时间轴缩放：向右放大，向左缩小（{key}+滚轮）',
                  key=wheel_modifier_label(), property='toolTip')
        self._timeline = None
        self.setEnabled(False)
        self.valueChanged.connect(self._apply)

    def attach(self, timeline) -> None:
        self._timeline = timeline
        timeline.view_changed.connect(self.sync)
        self.sync()

    def sync(self) -> None:
        timeline = self._timeline
        duration = timeline._duration_ms() if timeline is not None else 0
        self.setEnabled(duration > 0 and overview_span(duration) > MIN_VISIBLE_MS)
        value = value_for(timeline.visible_duration_ms, duration) if timeline is not None else 0
        with QSignalBlocker(self):
            self.setValue(value)

    def _apply(self, value: int) -> None:
        timeline = self._timeline
        if timeline is None or timeline._duration_ms() <= 0:
            return
        timeline.hold_manual_view()
        visible = visible_for(value, timeline._duration_ms())
        center = timeline.visible_start_ms + timeline.visible_duration_ms // 2
        timeline.set_visible_window(center - visible // 2, visible)
