"""The parts of the two windows that change caption times (2026-12-18, user: draft A with the usage of B).

``TimeField`` is a time in large figures, ``NudgeBar`` moves it by fixed steps, ``RuleSlider`` carries one
rule with its number, ``CompareStrip`` shows the captions before and after. The timeline behind the window
shows the result at the same time (``timeline.rehearse_timing``); nothing is written until the window is
accepted.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..design.theme_manager import theme_key
from ..design.typography import MONO_FONT_STACK
from ..design.ui_theme import theme_definition
from ..i18n import tr


def _theme():
    return theme_definition(theme_key())


class TimeField(QFrame):
    """One time: its name and large figures that can be typed over. The chosen one has the pink edge."""

    chosen = Signal()
    nudged = Signal(int)            # -1 or +1: the wheel and the arrow keys

    def __init__(self, label: str, value: str, name: str, parent=None):
        super().__init__(parent)
        self.setObjectName('timeField')
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 8, 10, 8)
        column.setSpacing(0)
        caption = QLabel(tr(label), self)
        caption.setObjectName('timeFieldLabel')
        self.edit = QLineEdit(value, self)
        self.edit.setObjectName(name)
        self.edit.setAccessibleName(tr(label))
        self.edit.setFrame(False)
        self.edit.installEventFilter(self)
        column.addWidget(caption)
        column.addWidget(self.edit)
        self.setMinimumWidth(158)
        theme = _theme()
        self.setStyleSheet(
            f'QFrame#timeField {{background:{theme.input_surface}; border:2px solid transparent; border-radius:12px;}}'
            f'QFrame#timeField[chosen="true"] {{border-color:{theme.accent};}}'
            f'QLabel#timeFieldLabel {{background:transparent; border:0; color:{theme.text_muted}; font-size:12px;}}'
            f'QLineEdit {{background:transparent; border:0; padding:0; min-height:28px; color:{theme.text};'
            f' font-family:{MONO_FONT_STACK}; font-size:19px; font-weight:600;}}')

    def choose(self, on: bool):
        if bool(self.property('chosen')) == bool(on):
            return
        self.setProperty('chosen', bool(on))
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        self.edit.setFocus(Qt.FocusReason.MouseFocusReason)
        event.accept()

    def wheelEvent(self, event):  # noqa: N802 - Qt override
        turn = event.angleDelta().y()
        if turn:
            self.chosen.emit()
            self.nudged.emit(1 if turn > 0 else -1)
        event.accept()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if kind == QEvent.Type.FocusIn:
            self.chosen.emit()
        elif kind == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.nudged.emit(1 if event.key() == Qt.Key.Key_Up else -1)
            return True
        return False


class NudgeBar(QFrame):
    """Steps back, what they move, steps forward. A held step repeats."""

    moved = Signal(int)
    turned = Signal()               # the middle was pressed: the next thing to move

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('nudgeBar')
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.steps, self.buttons = (), []
        self.subject = QPushButton(self)
        for place in range(7):
            button = self.subject if place == 3 else QPushButton(self)
            button.setAutoDefault(False)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setProperty('place', 'subject' if place == 3 else 'last' if place == 6 else '')
            if place != 3:
                button.setAutoRepeat(True)
                button.setAutoRepeatDelay(320)
                button.setAutoRepeatInterval(50)
                button.clicked.connect(lambda _checked=False, at=len(self.buttons): self.moved.emit(self.steps[at]))
                self.buttons.append(button)
            row.addWidget(button, 10 if place == 3 else 5)
        self.subject.clicked.connect(self.turned)
        self.setFixedHeight(38)
        theme = _theme()
        self.setStyleSheet(
            f'QFrame#nudgeBar {{background:{theme.input_surface}; border:0; border-radius:10px;}}'
            f'QPushButton {{background:transparent; border:0; border-right:1px solid {theme.border}; border-radius:0;'
            f' min-height:38px; max-height:38px; min-width:30px; padding:0 4px; color:{theme.text}; font-size:14px;'
            ' font-weight:600;}'
            f'QPushButton[place="last"] {{border-right:0;}}'
            f'QPushButton:hover {{color:{theme.accent_text};}}'
            f'QPushButton:pressed {{background:{theme.selected};}}'
            f'QPushButton[place="subject"] {{color:{theme.accent_text}; font-weight:700;}}')

    def set_steps(self, steps, unit: str):
        """``steps``: the six amounts; ``unit``: what they are counted in."""
        self.steps = tuple(steps)
        for button, step in zip(self.buttons, self.steps):
            button.setText(f'{"−" if step < 0 else "+"}{abs(step)}')
            button.setAccessibleName(f'{step:+d} {unit}')


@dataclass(frozen=True)
class StripCue:
    """A caption as ``CompareStrip`` draws it. ``after`` None: it does not change."""
    start: int
    end: int
    text: str
    color: str
    after: tuple[int, int] | None = None


class CompareStrip(QWidget):
    """Captions as they are, dashed, and under them as they will be."""

    LABELS = 64

    def __init__(self, height: int, parent=None):
        super().__init__(parent)
        self.setObjectName('timingCompare')
        self._base = height
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cues: list[StripCue] = []
        self.span = (0, 1)

    def show_cues(self, cues, span=None):
        self.cues = list(cues)
        points = [point for cue in self.cues for point in (cue.start, cue.end, *(cue.after or ()))]
        if points:
            first, last = (min(points), max(points)) if span is None else (min(span[0], *points), max(span[1], *points))
            room = max(40, (last - first) * .03)
            self.span = (first - room, last + room)
        self.update()

    def spot(self, start, end, below: bool) -> QRectF:
        scale = self.height() / self._base
        left, right = self.LABELS * scale, self.width() - 10 * scale
        first, last = self.span
        unit = (right - left) / max(1, last - first)
        lane = self.height() * .34
        top = self.height() * (.56 if below else .10)
        return QRectF(left + (start - first) * unit, top, max(3.0, (end - start) * unit), lane)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        theme = _theme()
        scale = self.height() / self._base
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.input_surface))
        painter.drawRoundedRect(QRectF(self.rect()), 12 * scale, 12 * scale)
        font = QFont(self.font())
        font.setPixelSize(max(9, round(12 * scale)))
        painter.setFont(font)
        metrics = QFontMetrics(font)
        for label, below in (('原来', False), ('调整后', True)):
            lane = self.spot(0, 0, below)
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(QRectF(12 * scale, lane.top(), self.LABELS * scale, lane.height()),
                             Qt.AlignmentFlag.AlignVCenter, tr(label))
        for cue in self.cues:
            now = cue.after or (cue.start, cue.end)
            for (start, end), below in (((cue.start, cue.end), False), (now, True)):
                # Half a pixel to each side: neighbours that touch stay two captions.
                box = self.spot(start, end, below).adjusted(.5, 0, -.5, 0)
                fill = QColor(cue.color)
                if below:
                    if cue.after is None:
                        fill.setAlphaF(.4)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(fill)
                    ink = QColor('#1b171e' if fill.lightnessF() > .62 and cue.after is not None else '#ffffff')
                else:
                    painter.setPen(QPen(QColor(theme.text_muted), 1.2, Qt.PenStyle.DashLine))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    ink = QColor(theme.text_muted)
                painter.drawRoundedRect(box, 5 * scale, 5 * scale)
                room = box.width() - 12 * scale
                if room > 16 * scale:
                    painter.setPen(ink)
                    painter.drawText(box.adjusted(6 * scale, 0, -6 * scale, 0), Qt.AlignmentFlag.AlignVCenter,
                                     metrics.elidedText(cue.text, Qt.TextElideMode.ElideRight, int(room)))
        painter.end()


class _Track(QWidget):
    """The line of a ``RuleSlider``. Linear between the everyday ends; a larger number is typed."""

    def __init__(self, slider):
        super().__init__(slider)
        self.slider = slider
        self.setFixedHeight(20)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.dragging = False

    def _ends(self):
        inset = self.height() * .42
        return inset, self.width() - inset

    def _take(self, x, fine):
        left, right = self._ends()
        self.slider.set_share((x - left) / max(1.0, right - left), fine)

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self._take(event.position().x(), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        if self.dragging:
            self._take(event.position().x(), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))

    def mouseReleaseEvent(self, _event):  # noqa: N802 - Qt override
        self.dragging = False
        self.update()

    def mouseDoubleClickEvent(self, _event):  # noqa: N802 - Qt override
        self.slider.spin.setValue(self.slider.home)

    def wheelEvent(self, event):  # noqa: N802 - Qt override
        self.slider.wheelEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        turn = {Qt.Key.Key_Left: -1, Qt.Key.Key_Down: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: 1}.get(event.key())
        if turn is None:
            super().keyPressEvent(event)
            return
        self.slider.step(turn * (1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 10))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        left, right = self._ends()
        middle, thick = self.height() / 2, self.height() * .28
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.input_surface))
        painter.drawRoundedRect(QRectF(left - thick / 2, middle - thick / 2, right - left + thick, thick), thick / 2, thick / 2)
        at, zero = (left + (right - left) * share for share in (self.slider.share(), self.slider.zero()))
        painter.setBrush(QColor(theme.accent_text))
        painter.drawRoundedRect(QRectF(min(at, zero) - thick / 2, middle - thick / 2, abs(at - zero) + thick, thick),
                                thick / 2, thick / 2)
        knob = self.height() * .4
        if self.dragging or self.hasFocus():
            painter.setPen(QPen(QColor(theme.accent), 2))
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(QPointF(at, middle), knob, knob)
        painter.end()


class RuleSlider(QWidget):
    """One rule: its name, its number (typed over like any field) and a line to drag, turn or step."""

    def __init__(self, label: str, spin: QAbstractSpinBox, everyday: tuple[int, int], *, unlimited=False, parent=None):
        super().__init__(parent)
        self.spin, self.home = spin, spin.value()
        self.everyday = everyday
        self.unlimited = unlimited                  # 0 is "no limit" and stands at the far end
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        name = QLabel(tr(label), self)
        name.setObjectName('ruleName')
        spin.setParent(self)
        spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        spin.setAccessibleName(tr(label))
        spin.setFixedWidth(104)
        if unlimited:
            spin.setSpecialValueText(tr('不限'))
        row.addWidget(name, 1)
        row.addWidget(spin)
        self.track = _Track(self)
        self.track.setAccessibleName(tr(label))
        column.addLayout(row)
        column.addWidget(self.track)
        spin.valueChanged.connect(lambda *_args: self.track.update())
        theme = _theme()
        self.setStyleSheet(
            f'QLabel#ruleName {{background:transparent; color:{theme.text_secondary}; font-size:14px;}}'
            'QAbstractSpinBox {background:transparent; border:1px solid transparent; border-radius:7px; padding:0 4px;'
            f' min-height:22px; color:{theme.text}; font-family:{MONO_FONT_STACK}; font-size:14px; font-weight:600;}}'
            f'QAbstractSpinBox:hover {{border-color:{theme.border_strong};}}'
            f'QAbstractSpinBox:focus {{border-color:{theme.accent}; background:{theme.input_surface};}}')

    def share(self) -> float:
        low, high = self.everyday
        value = self.spin.value()
        if self.unlimited and value == 0:
            return 1.0
        return min(1.0, max(0.0, (value - low) / (high - low))) * (.94 if self.unlimited else 1.0)

    def zero(self) -> float:
        low, high = self.everyday
        return -low / (high - low) if low < 0 else 0.0

    def set_share(self, share: float, fine: bool = False):
        low, high = self.everyday
        if self.unlimited:
            if share > .97:
                self.spin.setValue(0)
                return
            share = min(1.0, share / .94)
        grain = 1 if fine else 10
        self.spin.setValue(round((low + min(1.0, max(0.0, share)) * (high - low)) / grain) * grain)

    def step(self, amount: int):
        value = self.spin.value()
        if self.unlimited:
            low, high = self.everyday
            if value == 0:
                value = high + 10 if amount < 0 else 0
            amount = amount if value else 0
            if value and value + amount > high:
                self.spin.setValue(0)
                return
            self.spin.setValue(max(low, value + amount) if value else 0)
            return
        self.spin.setValue(value + amount)

    def wheelEvent(self, event):  # noqa: N802 - Qt override
        turn = event.angleDelta().y()
        if turn:
            self.step((1 if turn > 0 else -1) * (1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 10))
        event.accept()


def above_timeline(timeline, rect: QRectF | None = None) -> QRect:
    """What a timing window belongs to: a caption, or the timeline under the pointer's place. It stands above."""
    if rect is not None and not rect.isEmpty():
        box = rect.toAlignedRect()
        return QRect(timeline.mapToGlobal(box.topLeft()), box.size())
    from ..design.transitions import pressed_spot
    seen = timeline.visibleRegion().boundingRect()
    place = QRect(timeline.mapToGlobal(seen.topLeft()), seen.size())
    spot = pressed_spot()
    left = spot.center().x() if spot is not None else place.left() + 40
    return QRect(min(max(left, place.left()), place.right() - 40) - 20, place.top(), 40, place.height())


__all__ = ['CompareStrip', 'NudgeBar', 'RuleSlider', 'StripCue', 'TimeField', 'above_timeline']
