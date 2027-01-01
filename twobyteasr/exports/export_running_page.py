"""The page shown while a video or audio export runs (2026-12-07 redesign, second pass 12-08).

A landscape video sits on the left at its own aspect ratio, so a 16:9 export has no
bars above and below; the percentage, the speed card and the subtitle roll are in a
column on the right, and the stages run along the bottom as one bar cut into segments.
A portrait video gets its own arrangement: the picture takes the page's full height on
the left and everything else is laid out to its right. Nothing on the page changes
size while the numbers move.

The workspace keeps the attribute names its export code, tests and acceptance
scripts already use (``progress``, ``render_percent``, ``render_stage_labels``,
``processing_info`` ...); this module only builds and lays them out.
"""
from __future__ import annotations

import bisect
import math
import time
from collections import deque

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QTextEdit, QToolButton,
    QVBoxLayout, QWidget,
)

from ..design.typography import MONO_FONT_FAMILIES, TITLE_FONT_FAMILIES, UI_FONT_FAMILIES
from ..design.ui_motion import reduced_motion
from ..i18n import bind_text, tr
from .studio_render import (
    STAGE_ADVANCED_RENDER, STAGE_COMPOSE_VIDEO, STAGE_ENCODE, STAGE_MUX, STAGE_PREPARE_PROJECT,
    STAGE_PREPARE_SUBTITLES, STAGE_VALIDATE,
)

STAGE_SPECS = [
    (STAGE_PREPARE_PROJECT, "准备工程"),
    (STAGE_COMPOSE_VIDEO, "视频轨合成"),
    (STAGE_PREPARE_SUBTITLES, "准备字幕"),
    (STAGE_ADVANCED_RENDER, "高级样式"),
    (STAGE_ENCODE, "视频编码"),
    (STAGE_MUX, "封装收尾"),
    (STAGE_VALIDATE, "检查成片"),
]


def _clock(milliseconds: float) -> str:
    seconds = max(0, int(milliseconds // 1000))
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def _font(families, pixels: float, *, heavy: bool = False) -> QFont:
    font = QFont()
    font.setFamilies(list(families))
    font.setPixelSize(round(pixels))
    font.setWeight(QFont.Weight.Black if heavy else QFont.Weight.Medium)
    return font


class PercentLabel(QLabel):
    """Large digits with a small accent-coloured percent sign. ``text()`` stays "56%"."""

    def __init__(self, text: str = "…"):
        super().__init__(text)
        self._ink, self._accent, self._muted = QColor("#292a27"), QColor("#4f8557"), QColor("#87837a")
        self._stamp = None
        self._number = _font(TITLE_FONT_FAMILIES, 84, heavy=True)
        self._waiting = _font(TITLE_FONT_FAMILIES, 44, heavy=True)
        self._unit = _font(TITLE_FONT_FAMILIES, 26, heavy=True)
        for font in (self._number, self._waiting):
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -2.)
        self.setFixedSize(186, 82)

    def set_colors(self, ink: str, accent: str, muted: str) -> None:
        self._ink, self._accent, self._muted = QColor(ink), QColor(accent), QColor(muted)
        self._stamp = None
        self.update()

    def paintEvent(self, _event) -> None:
        # The animated bar and video can expose this label many times between
        # integer percentages. Keep only the last native-resolution glyphs.
        scale = self.devicePixelRatioF()
        key = self.text(), self.width(), self.height(), scale
        if key != self._stamp:
            self._image = self._render_value(key[0], scale)
            self._stamp = key
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._image)
        painter.end()

    def _render_value(self, text, scale):
        image = QPixmap(math.ceil(self.width()*scale), math.ceil(self.height()*scale))
        image.setDevicePixelRatio(scale)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        digits = text[:-1] if text.endswith("%") else text
        big = self._number if text.endswith("%") else self._waiting
        baseline = self.height() - 8.0
        painter.setFont(big)
        painter.setPen(self._ink if text.endswith("%") else self._muted)
        painter.drawText(0, round(baseline), digits)
        if text.endswith("%"):
            painter.setFont(self._unit)
            painter.setPen(self._accent)
            painter.drawText(round(QFontMetricsF(big).horizontalAdvance(digits) + 4), round(baseline), "%")
        painter.end()
        return image


class MiddleElidedLabel(QLabel):
    """One line that keeps both ends of a long path: the drive and the file name. Full text in the tooltip."""

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, rect.width())
        self.style().drawItemText(painter, rect, int(self.alignment()), self.palette(), self.isEnabled(), text,
                                  self.foregroundRole())
        painter.end()


class ThinBar(QWidget):
    """A few-pixel progress line. QProgressBar cannot be this thin under the application style."""

    def __init__(self, parent=None, *, thickness: int = 3):
        super().__init__(parent)
        self._low, self._high, self._value = 0, 1000, 0
        self._track, self._fill = QColor("#e1d7c8"), QColor("#4f8557")
        self.setFixedHeight(thickness)

    def set_colors(self, track: str, fill: str) -> None:
        self._track, self._fill = QColor(track), QColor(fill)
        self.update()

    def setRange(self, low: int, high: int) -> None:
        self._low, self._high = int(low), int(high)
        self.update()

    def setValue(self, value: int) -> None:
        if int(value) != self._value:
            self._value = int(value)
            self.update()

    def value(self) -> int:
        return self._value

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        radius = self.height() / 2
        painter.setBrush(self._track)
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        span = self._high - self._low
        if span > 0 and self._value > self._low:
            done = min(1.0, (self._value - self._low) / span)
            painter.setBrush(self._fill)
            painter.drawRoundedRect(QRectF(0, 0, self.width() * done, self.height()), radius, radius)
        painter.end()


class SegmentedProgress(QProgressBar):
    """The whole run as one bar cut into its stages: done ones solid, the running one filling with moving
    stripes, the rest empty. Still a QProgressBar, so the export code sets its value and range as before
    and 兔白 can ride it (bunny_scenes looks for ``progress``); ``head_share`` tells her where the fill ends."""

    # 12 px until 2026-12-08 (user: too thin next to the draft); blocks with soft corners, round only at the two ends.
    HEIGHT, GAP, STRIPE, CORNER = 18, 5, 22.0, 5.0

    def __init__(self):
        super().__init__()
        self.setRange(0, 100)
        self.setTextVisible(False)
        # The application style sheet gives every QProgressBar its own height; this one keeps its own.
        self.setStyleSheet(f"QProgressBar {{ min-height: {self.HEIGHT}px; max-height: {self.HEIGHT}px; border: 0; background: transparent; }}")
        self.setFixedHeight(self.HEIGHT)
        self._segments: list[tuple[float, float, str, float | None]] = []
        self._geometry_key = None
        self._stripe_key = None
        self._track, self._fill = QColor("#e1d7c8"), QColor("#4f8557")
        self._phase = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(40)
        self._clock.timeout.connect(self._advance)

    def set_colors(self, track: str, fill: str) -> None:
        self._track, self._fill = QColor(track), QColor(fill)
        self.update()

    def set_segments(self, segments) -> None:
        """(left, right, state, fraction) per visible stage; fraction is None while a stage cannot say how far it is."""
        self._segments = [(float(left), float(right), str(state), fraction) for left, right, state, fraction in segments]
        self._run_clock()
        self.update()

    def segments(self) -> list:
        return list(self._segments)

    def head_share(self) -> float | None:
        """Where the filled part ends, as a share of the bar's width."""
        head = None
        for left, right, state, fraction in self._segments:
            if state == "complete":
                head = right
            elif state == "running":
                head = left + (right - left) * (0.5 if fraction is None else fraction)
                break
        return None if head is None or self.width() <= 0 else head / self.width()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._run_clock()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._clock.stop()

    def _run_clock(self) -> None:
        moving = self.isVisible() and not reduced_motion() and any(state == "running" for _l, _r, state, _f in self._segments)
        if moving and not self._clock.isActive():
            self._clock.start()
        elif not moving:
            self._clock.stop()

    def _advance(self) -> None:
        self._phase = (self._phase + 0.9) % self.STRIPE
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        height = float(self.height())
        segments = self._segments or [(0.0, float(self.width()), "waiting", None)]
        key = height, tuple((left, right) for left, right, *_ in segments)
        if key != self._geometry_key:
            self._blocks = []
            for index, (left, right) in enumerate(key[1]):
                box = QRectF(left, 0, max(0.0, right-left), height)
                self._blocks.append((box, self._block(box, index == 0, index == len(segments)-1)))
            self._geometry_key = key
        for (box, shape), (_, _, state, fraction) in zip(self._blocks, segments):
            painter.setBrush(self._track)
            painter.drawPath(shape)
            if state == "complete":
                painter.setBrush(self._fill)
                painter.drawPath(shape)
            elif state == "running":
                self._paint_running(painter, box, shape, fraction)
        painter.end()

    def _block(self, box: QRectF, first: bool, last: bool) -> QPainterPath:
        """One stage's block: the bar's two outer ends are round, the cuts between stages only softened."""
        end = box.height() / 2
        near = min(end if first else self.CORNER, box.width() / 2)
        far = min(end if last else self.CORNER, box.width() / 2)
        path = QPainterPath()
        path.moveTo(box.left() + near, box.top())
        path.lineTo(box.right() - far, box.top())
        path.quadTo(box.right(), box.top(), box.right(), box.top() + far)
        path.lineTo(box.right(), box.bottom() - far)
        path.quadTo(box.right(), box.bottom(), box.right() - far, box.bottom())
        path.lineTo(box.left() + near, box.bottom())
        path.quadTo(box.left(), box.bottom(), box.left(), box.bottom() - near)
        path.lineTo(box.left(), box.top() + near)
        path.quadTo(box.left(), box.top(), box.left() + near, box.top())
        path.closeSubpath()
        return path

    def _paint_running(self, painter: QPainter, box: QRectF, whole: QPainterPath, fraction: float | None) -> None:
        known = fraction is not None
        filled = QRectF(box.left(), box.top(), box.width() * max(0.0, min(1.0, fraction)), box.height()) if known else QRectF(box)
        if filled.width() < 1:
            return
        painter.save()
        painter.setClipPath(whole)
        fill = QColor(self._fill)
        if not known:
            fill.setAlpha(70)                      # still working out how far it is: a faint moving band, no length
        painter.fillRect(filled, fill)
        stripe = QColor(255, 255, 255, 64 if known else 110)
        painter.setBrush(stripe)
        painter.setClipRect(filled, Qt.ClipOperation.IntersectClip)
        key = box.width(), box.height()
        if key != self._stripe_key:
            lean = box.height()
            x = -self.STRIPE * 2
            band = QPainterPath()
            while x < box.width():
                band.moveTo(x, lean)
                band.lineTo(x + lean, 0)
                band.lineTo(x + lean + self.STRIPE/2, 0)
                band.lineTo(x + self.STRIPE/2, lean)
                band.closeSubpath()
                x += self.STRIPE
            self._stripes, self._stripe_key = band, key
        painter.translate(filled.left() + self._phase, box.top())
        painter.drawPath(self._stripes)
        painter.restore()


class StageCell(QLabel):
    """One stage under its segment of the bar: the name, and below it how long it took or how far it is."""

    HEIGHT = 38

    def __init__(self, text: str):
        super().__init__(text)
        self.setProperty("exportStage", True)
        self.setProperty("stageState", "waiting")
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setFixedHeight(self.HEIGHT)
        self._detail = QLabel(self)
        self._detail.setObjectName("exportStageDetail")
        self._detail.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.changed = None                       # the strip repaints its bar when a cell changes
        self._state, self._began, self._fraction = "", None, None
        self.note_state("waiting")

    def reset(self) -> None:
        self._state, self._began = "", None
        self.note_state("waiting")

    def state(self) -> str:
        return self._state

    def detail(self) -> str:
        return self._detail.text()

    def fraction(self) -> float | None:
        return self._fraction

    def note_state(self, state: str) -> None:
        if state == self._state:
            return
        now = time.monotonic()
        self._fraction = None
        if state == "running":
            self._began = self._began or now
            self._detail.setText("")
        elif state == "complete":
            self._detail.setText(_clock((now - self._began) * 1000) if self._began else "")
        else:
            bind_text(self._detail, "等待")
        self._state = state
        self._detail.style().unpolish(self._detail)   # its colour follows the cell's state
        self._detail.style().polish(self._detail)
        self._notify()

    def set_percent(self, percent: float | None) -> None:
        if self._state != "running":
            return
        if percent is None:
            self._detail.setText(tr("计算中"))
            self._fraction = None
        else:
            self._detail.setText(f"{percent:.2f}%")
            self._fraction = max(0.0, min(1.0, percent / 100))
        self._notify()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._detail.setGeometry(0, 19, self.width(), 17)

    def _notify(self) -> None:
        if callable(self.changed):
            self.changed()


class StageStrip(QWidget):
    """The segmented bar with each stage's name and time under its own segment. Long stages (encoding,
    track composition, animated styles) share the width; the short ones each get a small fixed piece."""

    FLEX = {STAGE_ENCODE: 7.0, STAGE_COMPOSE_VIDEO: 5.0, STAGE_ADVANCED_RENDER: 2.4}
    SMALL_MIN, SMALL_MAX, LABEL_GAP = 76, 128, 9

    def __init__(self, bar: SegmentedProgress, cells: list[StageCell], keys: list[str]):
        super().__init__()
        self.bar, self._cells, self._keys = bar, list(cells), list(keys)
        bar.setParent(self)
        for cell in self._cells:
            cell.setParent(self)
            cell.changed = self.sync
            cell.installEventFilter(self)
        self.setFixedHeight(bar.HEIGHT + self.LABEL_GAP + StageCell.HEIGHT)
        self._spans: list[tuple[int, int, StageCell]] = []

    def eventFilter(self, watched, event) -> bool:
        if event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            self._relayout()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        shown = [(key, cell) for key, cell in zip(self._keys, self._cells) if not cell.isHidden()]
        width, gap = self.width(), self.bar.GAP
        self.bar.setGeometry(0, 0, width, self.bar.HEIGHT)
        self._spans = []
        if not shown or width <= 0:
            self.bar.set_segments([])
            return
        room = width - gap * (len(shown) - 1)
        weights = [self.FLEX.get(key, 0.0) for key, _cell in shown]
        total = sum(weights)
        small = max(self.SMALL_MIN, min(self.SMALL_MAX, room * 0.085)) if total else room / len(shown)
        shared = max(0.0, room - small * weights.count(0.0))
        left = 0.0
        for (_key, cell), weight in zip(shown, weights):
            piece = shared * weight / total if weight else small
            start, end = round(left), round(left + piece)
            cell.setGeometry(start, self.bar.HEIGHT + self.LABEL_GAP, max(0, end - start), StageCell.HEIGHT)
            self._spans.append((start, end, cell))
            left += piece + gap
        self.sync()

    def sync(self) -> None:
        self.bar.set_segments([(start, end, cell.state(), cell.fraction()) for start, end, cell in self._spans])


class SpeedCard(QWidget):
    """How fast the export is going, in a bordered card: the speed as a large figure, frames per second,
    frame count and written size as small tags, and the recent speed as a line with 兔白 herself at its tip
    (the app's own picture of her; she hops when a new reading arrives)."""

    HEIGHT, HISTORY, MASCOT = 124, 64, 44

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._colors = dict(surface="#fffefa", border="#e1d7c8", text="#292a27", secondary="#494943",
                            muted="#87837a", accent="#4f8557", tint="#e6efe2")
        self._samples: deque[float] = deque(maxlen=self.HISTORY)
        self._sampled_at = 0.0
        self._speed: float | None = None
        self._fps = self._frame = self._size = ""
        self._hop = 0.0
        self._jump = QVariantAnimation(self)
        self._jump.setDuration(320)
        self._jump.setStartValue(0.0)
        self._jump.setEndValue(1.0)
        self._jump.valueChanged.connect(self._jumped)

    def set_colors(self, **colors: str) -> None:
        self._colors.update(colors)
        self.update()

    def reset(self) -> None:
        self._samples.clear()
        self._speed, self._fps, self._frame, self._size, self._hop = None, "", "", "", 0.0
        self._jump.stop()
        self.update()

    def set_reading(self, speed: float | None, fps: str = "", frame: str = "", size: str = "") -> None:
        """A progress line from the encoder. ``speed`` is how many times faster than playback."""
        try:
            fps = f"{float(fps):.0f} FPS"
        except (TypeError, ValueError):
            fps = ""
        frame = str(frame or "").strip()
        self._fps, self._frame = fps, frame if frame.isdigit() and int(frame) > 0 else ""
        self._size = size if size and size != "--" else ""
        if speed and speed > 0:
            self._speed = float(speed)
            now = time.monotonic()
            if now - self._sampled_at >= 0.5 or not self._samples:      # one point every half second at most
                self._sampled_at = now
                self._samples.append(self._speed)
                if self.isVisible() and not reduced_motion():
                    self._jump.stop()
                    self._jump.start()
        self.update()

    def reading(self) -> dict:
        return dict(speed=self._speed, tags=self._tags(), points=len(self._samples))

    def _tags(self) -> list[str]:
        frame = tr("帧 {count}", count=self._frame) if self._frame else ""
        return [tag for tag in (self._fps, frame, self._size) if tag]

    def _jumped(self, value) -> None:
        self._hop = math.sin(math.pi * float(value)) * 7.0
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        colors = {name: QColor(value) for name, value in self._colors.items()}
        width, height = float(self.width()), float(self.height())
        live = self._speed is not None
        edge = QColor(colors["accent"] if live else colors["border"])
        if live:
            edge.setAlpha(150)
        painter.setPen(Qt.PenStyle.NoPen)           # a flat shadow a few pixels down: the card sits on the page like a sticker
        painter.setBrush(colors["tint"] if live else colors["border"])
        painter.drawRoundedRect(QRectF(0.75, 4.75, width - 1.5, height - 5.5), 13, 13)
        painter.setPen(QPen(edge, 1.5))
        painter.setBrush(colors["surface"])
        painter.drawRoundedRect(QRectF(0.75, 0.75, width - 1.5, height - 5.5), 13, 13)

        painter.setFont(_font(UI_FONT_FAMILIES, 12.5))
        painter.setPen(colors["muted"])
        title = tr("处理速度")
        painter.drawText(QRectF(16, 10, width - 32, 22), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title)
        stop = 16 + QFontMetricsF(painter.font()).horizontalAdvance(title) + 12
        tag_font = _font(MONO_FONT_FAMILIES, 11.5)
        metrics = QFontMetricsF(tag_font)
        painter.setFont(tag_font)
        right = width - 13
        for tag in reversed(self._tags()):           # right-aligned; the leftmost ones give way on a narrow card
            box = QRectF(right - metrics.horizontalAdvance(tag) - 18, 10, metrics.horizontalAdvance(tag) + 18, 22)
            if box.left() < stop:
                break
            painter.setPen(QPen(colors["border"], 1))
            painter.setBrush(colors["tint"])
            painter.drawRoundedRect(box, 11, 11)
            painter.setPen(colors["secondary"])
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, tag)
            right = box.left() - 6

        baseline = height - 22
        figure = _font(TITLE_FONT_FAMILIES, 42, heavy=True)
        figure.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -1.0)
        painter.setFont(figure)
        if live:
            digits = f"{self._speed:.2f}" if self._speed < 10 else f"{self._speed:.1f}" if self._speed < 100 else f"{self._speed:.0f}"
            painter.setPen(colors["text"])
            painter.drawText(QPointF(16, baseline), digits)
            end = 16 + QFontMetricsF(figure).horizontalAdvance(digits)
            painter.setFont(_font(TITLE_FONT_FAMILIES, 22, heavy=True))
            painter.setPen(colors["accent"])
            painter.drawText(QPointF(end + 4, baseline), "×")
            end += 26
        else:                                         # nothing measured yet: a quiet dash, not a heavy bar
            quiet = _font(TITLE_FONT_FAMILIES, 26)
            painter.setFont(quiet)
            painter.setPen(colors["muted"])
            painter.drawText(QPointF(16, baseline - 6), "– –")
            end = 16 + QFontMetricsF(quiet).horizontalAdvance("– –")
        self._paint_line(painter, colors, max(end + 22, 150.0), width - 34, 72.0, height - 20)
        painter.end()

    def _paint_line(self, painter: QPainter, colors: dict, left: float, right: float, top: float, bottom: float) -> None:
        if right - left < 60:
            return
        painter.setPen(QPen(colors["border"], 1, Qt.PenStyle.DotLine))
        painter.drawLine(QPointF(left, bottom), QPointF(right, bottom))
        samples = list(self._samples)
        if not samples:                               # nothing measured yet: she waits at the start of the line
            self._paint_mascot(painter, colors, left + 16, bottom + 3)
            return
        low, high = min(samples), max(samples)
        span = max(high - low, high * 0.08, 0.01)
        low, high = low - span * 0.7, high + span * 0.45
        step = (right - left) / (self.HISTORY - 1)   # she runs from the left end to the right, then the line scrolls under her
        points = [QPointF(left + step * index, bottom - (value - low) / (high - low) * (bottom - top))
                  for index, value in enumerate(samples)]
        line = QPainterPath(points[0])
        for before, after in zip(points, points[1:]):
            middle = QPointF((before.x() + after.x()) / 2, (before.y() + after.y()) / 2)
            line.quadTo(before, middle)
        line.lineTo(points[-1])
        area = QPainterPath(line)
        area.lineTo(points[-1].x(), bottom)
        area.lineTo(points[0].x(), bottom)
        area.closeSubpath()
        wash = QLinearGradient(0, top, 0, bottom)
        strong, clear = QColor(colors["accent"]), QColor(colors["accent"])
        strong.setAlpha(90)
        clear.setAlpha(0)
        wash.setColorAt(0, strong)
        wash.setColorAt(1, clear)
        painter.fillPath(area, wash)
        painter.setPen(QPen(colors["accent"], 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line)
        tip = points[-1]
        self._paint_mascot(painter, colors, tip.x(), tip.y() + 5 - self._hop)

    def _paint_mascot(self, painter: QPainter, colors: dict, x: float, feet: float) -> None:
        """兔白 standing on (x, feet). Without her picture (assets not installed) a plain dot marks the tip."""
        from ..design.bunny_mascot import bunny_head_pixmap
        picture = bunny_head_pixmap(self.MASCOT, self.devicePixelRatioF())
        if picture.isNull():
            painter.setPen(QPen(colors["accent"], 2))
            painter.setBrush(colors["surface"])
            painter.drawEllipse(QPointF(x, feet - 9), 5, 5)
            return
        width = picture.width() / picture.devicePixelRatio()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QPointF(x - width / 2, feet - self.MASCOT), picture)


class SubtitleRoll(QWidget):
    """The export's subtitles as a list that scrolls with the encoder: done, current, still to come."""

    ROW, LEAD_ROWS = 44, 2

    def __init__(self):
        super().__init__()
        self._starts: list[int] = []
        self._ends: list[int] = []
        self._texts: list[str] = []
        self._position = -1
        self._offset = 0.0
        self._colors = dict(surface="#fffefa", text="#292a27", secondary="#494943", muted="#87837a",
                            accent="#4f8557", tint="#e6efe2")
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(320)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(self._slide_to)
        self.setMinimumHeight(self.ROW * 2)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_colors(self, **colors: str) -> None:
        self._colors.update(colors)
        self.update()

    def set_cues(self, cues) -> None:
        rows = sorted(((int(cue.start_ms), int(cue.end_ms), " ".join(str(cue.text).replace("\\N", " ").split()))
                       for cue in cues), key=lambda row: row[0])
        self._starts = [row[0] for row in rows]
        self._ends = [row[1] for row in rows]
        self._texts = [row[2] for row in rows]
        self._slide.stop()
        self._position, self._offset = -1, 0.0
        self.update()

    def count(self) -> int:
        return len(self._starts)

    def started_count(self) -> int:
        """How many subtitles the encoder has reached."""
        return bisect.bisect_right(self._starts, self._position)

    def current_index(self) -> int:
        """The subtitle on screen at the encoder's position, or -1 between subtitles."""
        index = self.started_count() - 1
        return index if index >= 0 and self._ends[index] > self._position else -1

    def scroll_offset(self) -> float:
        return float(self._slide.endValue()) if self._slide.state() == QVariantAnimation.State.Running else self._offset

    def set_position(self, milliseconds: int) -> None:
        self._position = int(milliseconds)
        lead = self.current_index()
        if lead < 0:
            lead = min(self.started_count(), max(0, self.count() - 1))
        target = float(max(0, lead - self.LEAD_ROWS) * self.ROW)
        if target != self.scroll_offset():
            self._slide.stop()
            if reduced_motion() or not self.isVisible():
                self._offset = target
            else:
                self._slide.setStartValue(self._offset)
                self._slide.setEndValue(target)
                self._slide.start()
        self.update()

    def _slide_to(self, value) -> None:
        self._offset = float(value)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        colors = {name: QColor(value) for name, value in self._colors.items()}
        width, height, row = self.width(), self.height(), self.ROW
        started, current = self.started_count(), self.current_index()
        time_font, body, strong = _font(MONO_FONT_FAMILIES, 11.5), _font(UI_FONT_FAMILIES, 14.5), _font(TITLE_FONT_FAMILIES, 16, heavy=True)
        first = int(self._offset // row)
        top = -(self._offset - first * row)
        for index in range(first, min(self.count(), first + height // row + 2)):
            y = top + (index - first) * row
            now, done = index == current, index < started and index != current
            if now:
                painter.fillRect(QRectF(0, y, width, row), colors["tint"])
                painter.fillRect(QRectF(0, y, 3, row), colors["accent"])
            painter.setFont(time_font)
            painter.setPen(colors["accent"] if now else colors["muted"])
            stamp = f"{_clock(self._starts[index])}.{self._starts[index] % 1000 // 100}"
            painter.drawText(QRectF(16, y, 72, row), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, stamp)
            painter.setFont(strong if now else body)
            painter.setPen(colors["text"] if now else colors["muted"] if done else colors["secondary"])
            room = max(0.0, width - 96 - 38)
            text = QFontMetricsF(painter.font()).elidedText(self._texts[index], Qt.TextElideMode.ElideRight, room)
            painter.drawText(QRectF(96, y, room, row), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            if done:
                painter.setFont(body)
                painter.setPen(colors["accent"])
                painter.drawText(QRectF(width - 34, y, 20, row), Qt.AlignmentFlag.AlignCenter, "✓")
        fade = QLinearGradient(0, height - 64, 0, height)
        clear = QColor(colors["surface"])
        clear.setAlpha(0)
        fade.setColorAt(0, clear)
        fade.setColorAt(1, colors["surface"])
        painter.fillRect(QRectF(0, height - 64, width, 64), fade)
        painter.end()


class RunningBody(QWidget):
    """Places every part of the page by hand, so the picture box always has the video's aspect ratio and
    spare room never turns into bars. Four arrangements, see ``arrangement``:

    wide    landscape picture left, summary / speed / roll in a column right, stages across the bottom
    tall    portrait picture at full height left; summary and speed side by side, roll, stages to its right
    narrow  small window: everything stacked
    audio   no picture: one centred column
    """

    GAP, POSITION_ROW, SIDE_MIN, SIDE_MAX = 28, 18, 380, 520
    SUMMARY, FOOTER, ROW_GAP, BAND_GAP = 82, 40, 12, 18

    def __init__(self, host: QWidget, position_row: QWidget, summary: QWidget, speed: QWidget, lower: QWidget,
                 strip: QWidget, footer: QWidget):
        super().__init__()
        self.host, self.position_row, self.summary, self.speed = host, position_row, summary, speed
        self.lower, self.strip, self.footer = lower, strip, footer
        self._aspect = 16 / 9
        self._columns = [0, 0]
        self._arrangement = "wide"
        for child in (host, position_row, summary, speed, lower, strip, footer):
            child.setParent(self)
        host.installEventFilter(self)

    def minimumSizeHint(self) -> QSize:
        return QSize(420, 420)

    def sizeHint(self) -> QSize:
        return QSize(1120, 680)

    def aspect(self) -> float:
        return self._aspect

    def set_aspect(self, aspect: float) -> None:
        if aspect > 0 and abs(aspect - self._aspect) > 0.004:
            self._aspect = float(aspect)
            self._relayout()

    def sizes(self) -> list[int]:
        """Width of the picture column and of the column beside it."""
        return list(self._columns)

    def arrangement(self) -> str:
        return self._arrangement

    def eventFilter(self, watched, event) -> bool:
        if watched is self.host and event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            self._relayout()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        width, height = self.width(), self.height()
        if self.host.isHidden():
            self._arrangement = "audio"
            self._audio(width, height)
        elif width < 760:
            self._arrangement = "narrow"
            self._narrow(width, height)
        elif self._aspect < 0.9:
            self._arrangement = "tall"
            self._tall(width, height)
        else:
            self._arrangement = "wide"
            self._wide(width, height)

    def _column(self, left: int, top: int, width: int, bottom: int) -> None:
        """Summary, speed card, then the roll down to ``bottom``."""
        self.summary.setGeometry(left, top, width, self.SUMMARY)
        top += self.SUMMARY + self.ROW_GAP
        self.speed.setGeometry(left, top, width, self.speed.height())
        top += self.speed.height() + self.ROW_GAP
        self.lower.setGeometry(left, top, width, max(0, bottom - top))

    def _band(self, left: int, width: int, height: int) -> int:
        """Stages and the footer line at the bottom; returns where the band starts."""
        strip = self.strip.height()
        self.footer.setGeometry(left, height - self.FOOTER, width, self.FOOTER)
        self.strip.setGeometry(left, height - self.FOOTER - 8 - strip, width, strip)
        return height - self.FOOTER - 8 - strip

    def _wide(self, width: int, height: int) -> None:
        self.position_row.show()
        upper = self._band(0, width, height) - self.BAND_GAP
        # The picture grows until it meets the stages or leaves the side column its minimum.
        column = width - self.SIDE_MIN - self.GAP
        picture_height = max(90, min(upper - 8 - self.POSITION_ROW, round(column / self._aspect)))
        picture_width = min(column, round(picture_height * self._aspect))
        side_width = min(self.SIDE_MAX, width - self.GAP - picture_width)
        column = width - side_width - self.GAP
        rows_width = max(picture_width, min(column, 420))
        self.host.setGeometry((column - picture_width) // 2, 0, picture_width, picture_height)
        self.position_row.setGeometry((column - rows_width) // 2, picture_height + 8, rows_width, self.POSITION_ROW)
        self._column(width - side_width, 0, side_width, upper)
        self._columns = [column, side_width]

    def _tall(self, width: int, height: int) -> None:
        self.position_row.show()
        picture_height = max(90, height - 8 - self.POSITION_ROW)
        picture_width = round(picture_height * self._aspect)
        limit = int(width * 0.42)
        if picture_width > limit:
            picture_width, picture_height = limit, round(limit / self._aspect)
        self.host.setGeometry(0, 0, picture_width, picture_height)
        self.position_row.setGeometry(0, picture_height + 8, picture_width, self.POSITION_ROW)
        left = picture_width + self.GAP
        room = width - left
        upper = self._band(left, room, height) - self.BAND_GAP
        card = self.speed.height()
        if room >= 700:                               # summary and speed card share one row
            self.summary.setGeometry(left, (card - self.SUMMARY) // 2, 330, self.SUMMARY)
            self.speed.setGeometry(left + 346, 0, room - 346, card)
            top = card + 14
            self.lower.setGeometry(left, top, room, max(0, upper - top))
        else:
            self._column(left, 0, room, upper)
        self._columns = [picture_width, room]

    def _narrow(self, width: int, height: int) -> None:
        self.position_row.show()
        picture_height = max(90, min(round(width / self._aspect), int(height * 0.3)))
        picture_width = min(width, round(picture_height * self._aspect))
        self.host.setGeometry((width - picture_width) // 2, 0, picture_width, picture_height)
        self.position_row.setGeometry(0, picture_height + 8, width, self.POSITION_ROW)
        upper = self._band(0, width, height) - self.BAND_GAP
        self._column(0, picture_height + 8 + self.POSITION_ROW + 12, width, upper)
        self._columns = [width, width]

    def _audio(self, width: int, height: int) -> None:
        self.position_row.hide()
        side_width = min(width, 640)
        left = (width - side_width) // 2
        upper = self._band(left, side_width, height) - self.BAND_GAP
        self._column(left, 0, side_width, upper)
        self._columns = [0, side_width]


class RunningPage(QWidget):
    """Builds the running page and hands its widgets to the export workspace under their usual names."""

    def __init__(self, workspace, frame_view_class):
        super().__init__()
        w = self._workspace = workspace
        self.setObjectName("exportingPage")
        self._range_start_ms, self._range_ms = 0, 1
        page = QVBoxLayout(self)
        page.setContentsMargins(28, 12, 28, 14)
        page.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        w.processing_title = QLabel("正在压制字幕视频")
        w.processing_title.setObjectName("exportRunningTitle")
        header.addWidget(w.processing_title)
        w.current_stage_title = QLabel("当前步骤  ·  准备工程")
        w.current_stage_title.setObjectName("exportCurrentStage")
        header.addWidget(w.current_stage_title)
        header.addStretch(1)
        # Both buttons sit up here: the bottom of the page belongs to the stage bar, which 兔白 rides.
        w.running_details_button = QToolButton()
        bind_text(w.running_details_button, "▸ 运行详情")
        w.running_details_button.setObjectName("exportRunningDetails")
        w.running_details_button.setCheckable(True)
        w.running_details_button.setMinimumHeight(34)
        header.addWidget(w.running_details_button)
        # 2026-12-09 (user): keep exporting in the background and go back to editing.
        self.background_button = QPushButton("转到后台")
        self.background_button.setMinimumSize(116, 34)
        bind_text(self.background_button, "导出继续进行，回到编辑，可以接着打开下一个工程", property="toolTip")
        self.background_button.clicked.connect(w._send_to_background)
        header.addWidget(self.background_button)
        self.cancel_button = QPushButton("安全取消")
        self.cancel_button.setMinimumSize(116, 34)
        self.cancel_button.clicked.connect(w._cancel_export)
        header.addWidget(self.cancel_button)
        page.addLayout(header)

        # Picture, at the video's own aspect ratio.
        host = w.render_preview_host = QFrame()
        host.setObjectName("renderPreviewHost")
        w.render_preview_layout = QVBoxLayout(host)
        w.render_preview_layout.setContentsMargins(1, 1, 1, 1)
        w.render_preview = frame_view_class("正在准备当前处理画面")
        w.render_preview.setObjectName("renderPreviewFallback")
        w.render_preview.corner_radius = 9
        w.render_preview.on_frame = self._frame_arrived
        w.render_preview_layout.addWidget(w.render_preview, 1)

        position_row = QWidget()
        position = QHBoxLayout(position_row)
        position.setContentsMargins(0, 0, 0, 0)
        position.setSpacing(12)
        w.render_preview_time = QLabel("等待首个处理帧")
        w.render_preview_time.setObjectName("exportPositionTime")
        position.addWidget(w.render_preview_time)
        self.position_rail = w.position_rail = ThinBar(thickness=4)
        position.addWidget(self.position_rail, 1)
        self.total_time = QLabel("00:00")
        self.total_time.setObjectName("exportPositionTime")
        position.addWidget(self.total_time)

        # How far and how long.
        summary_row = QWidget()
        summary = QHBoxLayout(summary_row)
        summary.setContentsMargins(0, 0, 0, 0)
        summary.setSpacing(16)
        w.render_percent = PercentLabel("…")
        summary.addWidget(w.render_percent, 0, Qt.AlignmentFlag.AlignBottom)
        times = QVBoxLayout()
        times.setSpacing(2)
        times.setContentsMargins(0, 0, 0, 9)
        times.addStretch(1)
        w.eta_label = QLabel("")
        w.eta_label.setObjectName("exportEta")
        times.addWidget(w.eta_label)
        w.elapsed_label = QLabel("已用时 00:00")
        w.elapsed_label.setObjectName("exportElapsed")
        times.addWidget(w.elapsed_label)
        summary.addLayout(times, 1)

        self.speed = w.speed_card = SpeedCard()

        # Below the speed card: the subtitles rolling past, or the log when details are open.
        lower_box = QWidget()
        lower = QVBoxLayout(lower_box)
        lower.setContentsMargins(0, 0, 0, 0)
        lower.setSpacing(0)
        self.roll_panel = QFrame()
        self.roll_panel.setObjectName("exportRollPanel")
        roll_layout = QVBoxLayout(self.roll_panel)
        roll_layout.setContentsMargins(1, 1, 1, 1)
        roll_layout.setSpacing(0)
        roll_head = QHBoxLayout()
        roll_head.setContentsMargins(16, 0, 16, 0)
        title = self.roll_title = QLabel()
        bind_text(title, "要压入的字幕")
        title.setObjectName("exportRollTitle")
        roll_head.addWidget(title)
        roll_head.addStretch(1)
        self.roll_count = QLabel("")
        self.roll_count.setObjectName("exportRollCount")
        roll_head.addWidget(self.roll_count)
        head = QWidget()
        head.setObjectName("exportRollHead")
        head.setFixedHeight(44)
        head.setLayout(roll_head)
        roll_layout.addWidget(head)
        self.roll = w.subtitle_roll = SubtitleRoll()
        roll_layout.addWidget(self.roll, 1)
        lower.addWidget(self.roll_panel, 1)
        w.running_log = QTextEdit()
        w.running_log.setObjectName("exportRunningLog")
        w.running_log.setReadOnly(True)
        w.running_log.setStyleSheet("font-size:13px")
        w.running_log.document().setMaximumBlockCount(3000)
        w.running_log.hide()
        lower.addWidget(w.running_log, 1)
        self._filler = QWidget()
        self._filler.hide()
        lower.addWidget(self._filler, 1)
        w.running_details_button.toggled.connect(self._show_details)

        # The stages, as one bar across the bottom.
        w.progress = SegmentedProgress()
        w._stage_specs = list(STAGE_SPECS)
        w.render_stage_labels = [StageCell(label) for _key, label in w._stage_specs]
        self.strip = StageStrip(w.progress, w.render_stage_labels, [key for key, _label in w._stage_specs])
        w.render_stage_labels[1].hide()
        w.render_stage_labels[3].hide()
        w._pipeline_stage_states = None

        footer_row = QWidget()
        footer = QHBoxLayout(footer_row)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(24)
        w.processing_info = QLabel("正在解析工程、检查输入文件并准备字幕。编码器尚未开始。")
        w.processing_info.setWordWrap(True)
        w.processing_info.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        w.processing_info.setObjectName("exportProcessingInfo")
        w.processing_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(w.processing_info, 3, Qt.AlignmentFlag.AlignTop)
        w.processing_output = MiddleElidedLabel()
        w.processing_output.setObjectName("exportRunningOutput")
        w.processing_output.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        w.processing_output.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(w.processing_output, 2, Qt.AlignmentFlag.AlignTop)

        self.body = w.render_body = RunningBody(host, position_row, summary_row, self.speed, lower_box, self.strip, footer_row)
        page.addWidget(self.body, 1)
        self._sync_lower()

    # -- run state ---------------------------------------------------------------------------

    def begin_run(self) -> None:
        """A new export starts: clear the stage times and the speed, load its subtitles, size the picture box."""
        from .audio_export_ui import is_audio
        w = self._workspace
        audio = is_audio(w)
        self.background_button.setVisible(not audio)  # audio exports run on their own short path
        start, _duration, effective = w._range_seconds()
        self._range_start_ms, self._range_ms = round((start or 0) * 1000), max(1, round(effective * 1000))
        w._pipeline_stage_states = None
        for cell in w.render_stage_labels:
            cell.reset()
        self.speed.reset()
        self.fit_picture(getattr(getattr(w, "_last_job", None), "settings", None))
        cues = [] if audio else list(getattr(getattr(w, "_export_project", None), "cues", None) or ())
        self.roll.set_cues(cues)
        self.total_time.setText(_clock(self._range_start_ms + self._range_ms))
        w.eta_label.setText("")
        self.position_rail.setValue(0)
        self.roll.set_position(self._range_start_ms)
        bind_text(self.roll_title, "要压入的字幕")      # nothing is burned in before the first encoded picture
        bind_text(self.roll_count, "共 {count} 条", count=self.roll.count())
        self._sync_lower()

    def fit_picture(self, settings) -> None:
        """The picture box in the shape of the finished film."""
        media = self._workspace.project.media
        width = getattr(settings, "width", 0) or getattr(media, "width", 0)
        height = getattr(settings, "height", 0) or getattr(media, "height", 0)
        self.body.set_aspect(width / height if width > 0 and height > 0 else 16 / 9)

    def set_position(self, milliseconds: int) -> None:
        """Where the encoder is on the project timeline."""
        bind_text(self.roll_title, "正在压入字幕")
        done = (int(milliseconds) - self._range_start_ms) / self._range_ms
        self.position_rail.setValue(max(0, min(1000, round(done * 1000))))
        self.roll.set_position(int(milliseconds))
        self.roll_count.setText(f"{self.roll.started_count()} / {self.roll.count()}")

    def finish_position(self) -> None:
        self.set_position(self._range_start_ms + self._range_ms)

    def set_stage_percent(self, percent: float | None) -> None:
        for cell in self._workspace.render_stage_labels:
            cell.set_percent(percent)

    def set_speed(self, speed: float | None, fps: str = "", frame: str = "", size: str = "") -> None:
        self.speed.set_reading(speed, fps, frame, size)

    def set_theme(self, theme) -> None:
        w = self._workspace
        w.render_percent.set_colors(theme.text, theme.accent_text, theme.text_muted)
        self.position_rail.set_colors(theme.border, theme.accent)
        w.progress.set_colors(theme.border, theme.accent)
        self.speed.set_colors(surface=theme.surface, border=theme.border, text=theme.text, secondary=theme.text_secondary,
                              muted=theme.text_muted, accent=theme.accent, tint=theme.accent_tint)
        self.roll.set_colors(surface=theme.surface, text=theme.text, secondary=theme.text_secondary,
                             muted=theme.text_muted, accent=theme.accent_text, tint=theme.accent_tint)

    # -- internals ---------------------------------------------------------------------------

    def _frame_arrived(self, pixmap) -> None:
        if not pixmap.isNull() and pixmap.height() > 0:
            self.body.set_aspect(pixmap.width() / pixmap.height())

    def _show_details(self, checked: bool) -> None:
        bind_text(self._workspace.running_details_button, "▾ 运行详情" if checked else "▸ 运行详情")
        self._sync_lower()

    def _sync_lower(self) -> None:
        """Under the speed card: the log when details are open, otherwise the subtitle roll if there is one."""
        details = self._workspace.running_details_button.isChecked()
        roll = not details and self.roll.count() > 0
        self._workspace.running_log.setVisible(details)
        self.roll_panel.setVisible(roll)
        self._filler.setVisible(not details and not roll)
