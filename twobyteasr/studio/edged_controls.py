"""Controls with a fine edge and a darker lower edge, and the 调色 slider and value box (2026-12-20).

User (12-20): the 调色 rows were thin and hard to make out, and white boxes looked flimsy. The
approved draft gives buttons a fine edge with a darker lower edge that the button sinks onto when
pressed; a slider a thick track that fills from its middle mark when its range runs both ways from
zero (filling from the far left made zero look like 50 %), with a round white knob; a value box a
visible edge and the sign of its number.

The classes only change what is drawn and what a number looks like. Values, ranges, steps, keys and
dragging are Qt's own, untouched. Colours are given by the page from the theme.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QDoubleSpinBox, QFrame, QPushButton, QSlider, QStyle, QStyleOptionSlider,
                               QToolButton)

from ..design.tray_colours import TrayColours, tray_colours

LIP = 2                       # how far the darker lower edge shows under a button
TRACK, KNOB = 8, 16           # a slider's track height and knob diameter (the draft drew 20; the user asked for smaller)
RING = 2                      # the accent ring round the knob
MINUS = '\u2212'


# ---------------------------------------------------------------- the lower edge
class _Lipped:
    """Draws the darker lower edge under a control whose style sheet keeps ``LIP`` px free below its
    box (``margin-bottom``). Pressed, the box moves down onto it (``margin-top``), so nothing shows."""
    lip_colour = None
    lip_radius = 10.

    def set_lip(self, colour, radius=None):
        self.lip_colour = QColor(colour)
        if radius is not None:
            self.lip_radius = float(radius)
        self.update()

    def lip_rect(self):
        return QRectF(0, LIP, self.width(), self.height() - LIP)

    def _lip_hidden(self):
        return bool(getattr(self, 'isDown', lambda: False)())

    def paintEvent(self, event):
        if self.lip_colour is not None and not self._lip_hidden():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.lip_colour)
            painter.drawRoundedRect(self.lip_rect(), self.lip_radius, self.lip_radius)
            painter.end()
        super().paintEvent(event)


class EdgedToolButton(_Lipped, QToolButton):
    pass


class EdgedPushButton(_Lipped, QPushButton):
    pass


class EdgedFrame(QFrame):
    """A capsule holding a row of small buttons (a segmented switch): its face, fine line and darker
    lower edge are painted here, so its layout keeps ``LIP`` px free at the bottom."""
    _look = None
    radius = 11.

    def set_look(self, face, line, lip, radius=None):
        self._look = QColor(face), QColor(line), QColor(lip)
        if radius is not None:
            self.radius = float(radius)
        self.update()

    def face_rect(self):
        return QRectF(self.rect()).adjusted(0, 0, 0, -LIP)

    def paintEvent(self, event):
        if self._look is None:
            return
        face, line, lip = self._look
        box = self.face_rect()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(lip)
        painter.drawRoundedRect(box.translated(0, LIP), self.radius, self.radius)
        painter.setBrush(face)
        painter.setPen(QPen(line, 1))
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), self.radius - .5, self.radius - .5)
        painter.end()


def edged_sheet(selector, colours: TrayColours | None = None, *, radius=10) -> str:
    """Style sheet of ``selector`` (an ``Edged…`` button): the box, with ``LIP`` px kept free under it
    for the lower edge; pressed, the box sits down on it."""
    colours = colours or tray_colours()
    return (f'{selector} {{ background: {colours.button}; color: {colours.ink}; border: 1px solid {colours.button_line};'
            f' border-radius: {radius}px; margin: 0 0 {LIP}px 0; }}'
            f' {selector}:hover {{ border-color: {colours.ink_mute}; }}'
            f' {selector}:pressed {{ margin: {LIP}px 0 0 0; }}'
            f' {selector}:checked {{ background: {colours.accent_wash}; border-color: {colours.accent}; }}'
            f' {selector}:disabled {{ color: {colours.ink_mute}; border-color: {colours.card_line}; }}')


def field_sheet(selector, colours: TrayColours | None = None, *, radius=10) -> str:
    """A text field with the same fine edge as the buttons beside it (no lower edge: it is not pressed)."""
    colours = colours or tray_colours()
    return (f'{selector} {{ background: {colours.button}; color: {colours.ink}; border: 1px solid {colours.button_line};'
            f' border-radius: {radius}px; padding: 0 8px; selection-background-color: {colours.accent};'
            f' selection-color: {colours.on_accent}; }}'
            f' {selector}:focus {{ border-color: {colours.accent}; }}')


# ---------------------------------------------------------------- slider
def centred(minimum, maximum):
    """A range that runs the same distance both ways from zero."""
    return maximum > 0 and minimum == -maximum


def fill_span(minimum, maximum, knob, zero, left):
    """Where a slider's fill runs, as (from x, to x). ``knob`` is the knob centre now, ``zero`` the
    knob centre at value 0, ``left`` the track's left end.

    A range symmetric about zero fills from its zero mark to the knob: rightwards for a positive
    value, leftwards for a negative one, nothing at zero. Any other range fills from the left end."""
    if centred(minimum, maximum):
        return (zero, knob) if knob >= zero else (knob, zero)
    return left, knob


class CentreSlider(QSlider):
    """A horizontal slider drawn as a thick track with a round white knob; see ``fill_span`` for its fill."""

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.colours = None
        # Qt places and hit-tests the knob by these sizes; paintEvent draws the same rectangles.
        self.setStyleSheet(f'QSlider::groove:horizontal {{ height: {TRACK}px; background: transparent; border: 0; }}'
                           f' QSlider::handle:horizontal {{ width: {KNOB}px; height: {KNOB}px;'
                           f' margin: -{(KNOB - TRACK) // 2}px 0; background: transparent; border: 0; }}')
        self.setMinimumHeight(KNOB + 6)       # the knob and its soft shadow

    def set_colours(self, colours: TrayColours, tick=None):
        self.colours, self._tick = colours, tick
        self.update()

    _tick = None

    def _parts(self):
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        style = self.style()
        groove = style.subControlRect(QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderGroove, self)
        handle = style.subControlRect(QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, self)
        return QRectF(groove), QRectF(handle)

    def knob_rect(self):
        """The knob's circle, where Qt places and hit-tests it."""
        return self._parts()[1]

    def track_rect(self):
        return self._parts()[0]

    def zero_x(self):
        """The knob centre at value 0 (the middle mark of a centred range), placed as Qt places the knob."""
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        option.sliderPosition = option.sliderValue = min(self.maximum(), max(self.minimum(), 0))
        return QRectF(self.style().subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                                  QStyle.SubControl.SC_SliderHandle, self)).center().x()

    def fill_rect(self):
        """The filled part of the track (empty at zero on a centred range)."""
        track, knob = self._parts()
        start, end = fill_span(self.minimum(), self.maximum(), knob.center().x(), self.zero_x(), track.left())
        return QRectF(start, track.top(), max(0., end - start), track.height())

    def tick_rect(self):
        """The small mark at zero on a centred range; an empty rectangle otherwise."""
        if not centred(self.minimum(), self.maximum()):
            return QRectF()
        track = self.track_rect()
        return QRectF(self.zero_x() - 1, track.center().y() - KNOB / 2, 2, KNOB)

    def paintEvent(self, event):
        colours = self.colours or tray_colours()
        track, knob = self._parts()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        radius = track.height() / 2
        painter.setBrush(QColor(colours.track))
        painter.drawRoundedRect(track, radius, radius)
        tick = self.tick_rect()
        if not tick.isEmpty():
            painter.setBrush(QColor(self._tick or colours.ink_mute))
            painter.drawRoundedRect(tick, 1, 1)
        fill = self.fill_rect()
        accent = QColor(colours.accent if self.isEnabled() else colours.ink_mute)
        if fill.width() > 0:
            painter.setBrush(accent)
            painter.drawRoundedRect(fill, radius, radius)
        centre = knob.center()
        reach = knob.width() / 2
        for spread, alpha in ((2.2, 18), (1.2, 34)):               # a soft shadow under the knob
            painter.setBrush(QColor(40, 20, 0, alpha))
            painter.drawEllipse(QPointF(centre.x(), centre.y() + 1.6), reach + spread - 1, reach + spread - 1)
        painter.setBrush(QColor('#ffffff'))
        painter.setPen(QPen(accent, RING))
        painter.drawEllipse(centre, reach - RING / 2, reach - RING / 2)
        painter.end()


# ---------------------------------------------------------------- value box
class SignedSpinBox(QDoubleSpinBox):
    """A number box that shows the sign when its range goes below zero: +0.36, −0.24, 0.00.

    Only the text differs; ``value()`` and what typing means are QDoubleSpinBox's own."""

    def textFromValue(self, value):
        shown = round(float(value), self.decimals())
        text = super().textFromValue(abs(shown))
        if shown < 0:
            return MINUS + text
        return '+' + text if shown > 0 and self.minimum() < 0 else text

    @staticmethod
    def _plain(text):
        text = text.replace(MINUS, '-')
        return text[1:] if text.startswith('+') and len(text) > 1 else text

    def valueFromText(self, text):
        return super().valueFromText(self._plain(text))

    def validate(self, text, position):
        plain = self._plain(text)
        result = super().validate(plain, max(0, position - (len(text) - len(plain))))
        state = result[0] if isinstance(result, tuple) else result
        return state, text, position
