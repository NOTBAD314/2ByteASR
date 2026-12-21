"""The painted parts the home page, the window header and the term library share (2026-12-20).

The frames, the button with a side and the chosen one are ``plate_paint``; here they take the interface
zoom (all sizes are logical px), and the home page's own words, links and small switch are added. The colours
come from ``home_colours``.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy

from ..i18n import tr
from . import plate_paint as plates
from .home_colours import Face, HomeColours, home_colours, mix
from .interface_zoom import px
from .plate_paint import (CARD_RADIUS, FRAME_LINE, FRAME_RADIUS, brighter, draw_glyph, glyph, plain_font,
                          seen_through)
from .ui_widgets import AnimatedButton, SwitchControl


# ---- small helpers ------------------------------------------------------------
def body_font(size: float, *, heavy: bool = False, playful: bool = False) -> QFont:
    """The interface face at ``size`` logical px; heavy = the bundled 思源黑体 Heavy."""
    return plain_font(px(size), heavy=heavy, playful=playful)


def name_font(size: float) -> QFont:
    """A model's name: without hinting, which closes the dot of an i at these sizes (Qwen-Audio read as Audlo)."""
    font = body_font(size, heavy=True)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return font


def fitted_size(text: str, largest: float, least: float, room: float, *, heavy: bool = True) -> float:
    """The largest size (100% px) at which ``text`` fits ``room`` real px; ``least`` when none does."""
    size = largest
    while size > least and QFontMetricsF(body_font(size, heavy=heavy)).horizontalAdvance(text) > room:
        size -= 0.5
    return max(size, least)


def paint_plate(painter: QPainter, rect: QRectF, ground: QColor | str, line: str, radius: float = FRAME_RADIUS) -> None:
    """A flat frame: one ground, one fine line."""
    plates.paint_plate(painter, rect, ground, line, px(radius), FRAME_LINE * px(100) / 100)


def paint_chosen(painter: QPainter, rect: QRectF, face: Face, radius: float, depth: float = 3) -> None:
    """The chosen one of a row: its face with a 3 px side inside the same rectangle."""
    plates.paint_chosen(painter, rect, face, radius, px(depth))


def paint_focus(painter: QPainter, rect: QRectF, colour: str, radius: float) -> None:
    plates.paint_focus(painter, rect, colour, radius, px(3))


# ---- frames and buttons, with the interface zoom ----------------------------------
class PlateMixin(plates.PlateMixin):
    px = staticmethod(px)


class PlateFrame(PlateMixin, QFrame):
    def __init__(self, kind: str = "calm", parent=None):
        super().__init__(parent)
        self.plate_kind = kind


class ThickButton(plates.ThickButton):
    px = staticmethod(px)


class MiniSwitch(SwitchControl):
    """The small switch of the home page: a 30 x 18 track and its words. ``SwitchControl``'s API."""

    def __init__(self, text: str = "", parent=None, *, on_card: bool = False):
        self.on_card = on_card      # on a pale model card: the pale set's own accent
        self.text_size = 14.5
        super().__init__(text, parent)
        self.setMinimumHeight(0)
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def _words_font(self) -> QFont:
        return body_font(self.text_size)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        words = QFontMetricsF(self._words_font()).horizontalAdvance(self.text()) if self.text() else 0
        return QSize(round(px(30) + (px(10) + words if words else 0)) + px(4), px(26))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(min(self.sizeHint().width(), px(96)), px(26))

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def colours(self, home: HomeColours) -> tuple[str, str, str, str]:
        """(track when on, knob when on, track when off, knob when off)"""
        if self.on_card:
            third, ink = home.third
            return home.pale_accent if home.third[0] == home.pale else home.main.face, third, mix(third, ink, 0.34), third
        ground, ink = home.calm.ground, home.ink
        return home.main.face, home.main.ink, mix(ground, ink, 0.34 if home.light else 0.4), ground if home.light else home.ink

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        on, on_knob, off, off_knob = self.colours(home)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.68)
        track = QRectF(px(2), (self.height() - px(18)) / 2, px(30), px(18))
        fill = mix(off, on, self._progress)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(brighter(fill) if self._hovered and self.isEnabled() else fill))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        knob = px(12)
        left = track.left() + px(3) + self._progress * (track.width() - knob - 2 * px(3))
        painter.setBrush(QColor(mix(off_knob, on_knob, self._progress)))
        painter.drawEllipse(QRectF(left, track.center().y() - knob / 2, knob, knob))
        ink = home.third[1] if self.on_card else home.ink
        if self.hasFocus():
            painter.setPen(QPen(QColor(ink), 1.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), track.height() / 2 + 2, track.height() / 2 + 2)
        if self.text():
            font = self._words_font()
            painter.setFont(font)
            painter.setPen(QColor(ink))
            rect = QRectF(track.right() + px(10), 0, self.width() - track.right() - px(10), self.height())
            painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width()))
        painter.end()


# ---- words ------------------------------------------------------------------------
class InkLabel(QLabel):
    """One line of words in an ink of the page: looked up while painting, so a new theme needs no restyling.

    ``ink`` is a function of ``HomeColours``. Too long for its place, it ends in "…" and the whole text
    is its tooltip. With ``parts`` (what stands between its facts) it leaves out the last facts instead;
    with ``short`` (a text of the catalogue) it says that.
    """

    parts = short = ""

    def __init__(self, text: str = "", size: float = 14, ink=None, *, heavy: bool = False,
                 elide: Qt.TextElideMode = Qt.TextElideMode.ElideRight, parent=None):
        super().__init__(text, parent)
        self.text_size, self.heavy, self.elide = size, heavy, elide
        self._ink = ink or (lambda home: home.ink)
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def set_size(self, size: float) -> None:
        if size != self.text_size:
            self.text_size = size
            self.updateGeometry()
            self.update()

    def set_ink(self, ink) -> None:
        self._ink = ink
        self.update()

    def text_font(self) -> QFont:
        return name_font(self.text_size) if self.heavy and self.text().isascii() else body_font(self.text_size, heavy=self.heavy)

    def text_width(self) -> int:
        return round(QFontMetricsF(self.text_font()).horizontalAdvance(self.text())) + 2

    def is_elided(self) -> bool:
        return bool(self.text()) and self.text_width() > self.width() + 1

    def shown(self) -> str:
        """The words that fit."""
        metrics, words, room = QFontMetricsF(self.text_font()), self.text(), self.width() + 1 - max(0, self.indent())
        while self.parts and self.parts in words and metrics.horizontalAdvance(words) > room:
            words = words.rpartition(self.parts)[0]
        if self.short and metrics.horizontalAdvance(words) > room:
            words = tr(self.short)
        return metrics.elidedText(words, self.elide, room)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self.text_width(), round(QFontMetricsF(self.text_font()).height()) + 2)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(0, self.sizeHint().height())

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and not self.toolTip() and self.is_elided():
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(event.globalPos(), self.text(), self)
            return True
        return super().event(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if not self.text():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setFont(self.text_font())
        painter.setPen(QColor(self._ink(home_colours())))
        painter.drawText(QRectF(self.rect()).adjusted(max(0, self.indent()), 0, 0, 0), int(self.alignment()), self.shown())
        painter.end()


class LinkButton(AnimatedButton):
    """Words to press on a frame: an icon and the link colour, a line under them on hover."""

    def __init__(self, text: str = "", parent=None, *, size: float = 14.5, ink=None):
        super().__init__(text, parent)
        self.text_size = size
        self._ink = ink or (lambda home: home.calm.link)
        self.setProperty("uiZoomOwnSize", True)
        self.setProperty("flexibleWidth", True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    icon_name = ThickButton.icon_name

    def text_font(self) -> QFont:
        return body_font(self.text_size, heavy=True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = QFontMetricsF(self.text_font()).horizontalAdvance(self.text())
        if self.icon_name():
            width += px(self.text_size) + px(7)
        return QSize(round(width) + px(8), px(30))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(30), px(30))

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        super().setText(text)
        self.updateGeometry()

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ink, font, name = self._ink(home_colours()), self.text_font(), self.icon_name()
        if not self.isEnabled():
            painter.setOpacity(0.68)
        painter.setFont(font)
        side = px(self.text_size) if name else 0
        gap = px(7) if name else 0
        metrics = QFontMetricsF(font)
        text = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - side - gap)
        width = side + gap + metrics.horizontalAdvance(text)
        left = self.width() - width - px(2)
        middle = self.height() / 2 + (1 if self.isDown() else 0)
        if name:
            draw_glyph(painter, name, ink, QPointF(left + side / 2, middle), side)
        painter.setPen(QColor(ink))
        words = QRectF(left + side + gap, middle - self.height() / 2, metrics.horizontalAdvance(text) + 4, self.height())
        painter.drawText(words, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        if (self.underMouse() or self.hasFocus()) and self.isEnabled():
            line = middle + metrics.ascent() * 0.62
            painter.setPen(QPen(QColor(ink), 1.4))
            painter.drawLine(QPointF(words.left(), line), QPointF(words.right() - 4, line))
        painter.end()


# ---- columns ------------------------------------------------------------------------
def columns(width: float, count: int, margin: float = 12, gap: float = 12) -> list[tuple[int, int]]:
    """(left, width) in real px of ``count`` equal columns inside a frame ``width`` real px wide.

    Every row of the right side uses these, so the model cards, the ticks of the AI block, the glossary
    tiles and the language fields all start and end on the same lines.
    """
    margin, gap = px(margin), px(gap)
    one = (width - 2 * margin - (count - 1) * gap) / count
    edges = [(round(margin + index * (one + gap)), round(margin + index * (one + gap) + one)) for index in range(count)]
    return [(left, right - left) for left, right in edges]


__all__ = ["CARD_RADIUS", "FRAME_RADIUS", "InkLabel", "LinkButton", "MiniSwitch", "PlateFrame", "PlateMixin",
           "ThickButton", "body_font", "brighter", "columns", "draw_glyph", "fitted_size", "glyph",
           "paint_chosen", "paint_focus", "paint_plate", "seen_through"]
