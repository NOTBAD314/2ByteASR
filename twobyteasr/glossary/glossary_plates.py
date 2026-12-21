"""The painted parts of the term library page (2026-12-21, draft 甲「一个框」).

Flat frames with a fine line, a side only on what can be pressed or is chosen, fields a step lighter than
the frame they lie on. The frames and buttons are ``design/page_paint`` (they follow the interface zoom), the
colours come from ``design/home_colours``.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLineEdit, QSizePolicy

from ..design import page_paint as paint
from ..design.page_paint import InkLabel, LinkButton, MiniSwitch, body_font, draw_glyph
from ..design.interface_zoom import px
from ..design.home_colours import Face, HomeColours, home_colours, mix
from ..design.plate_paint import seen_through
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text

WHITE = "#ffffff"
CARD_RADIUS, BOX_RADIUS, STRIP_RADIUS, FIELD_RADIUS = 24, 20, 18, 14


def field_colour(home: HomeColours) -> str:
    """What is written into: lighter than its frame on light themes, between frame and window on dark ones."""
    return mix(home.calm.ground, WHITE, 0.6) if home.light else mix(home.window, home.calm.ground, 0.5)


def quiet_ground(home: HomeColours) -> str:
    """An area inside the frame that only groups things: between the frame and its cells."""
    return mix(home.calm.ground, home.calm.cell, 0.5)


def badge_face(home: HomeColours) -> Face:
    """A number on the pale strip: the chosen colour, or another one where that is as pale as the strip."""
    def apart(face: Face) -> int:
        pairs = zip(QColor(face.face).getRgb()[:3], QColor(home.pale).getRgb()[:3])
        return max(abs(a - b) for a, b in pairs)
    faces = home.chosen, home.main, Face(home.calm.ground, home.ink, ""), Face(home.pale_accent, home.pale, "")
    return next((face for face in faces if apart(face) >= 40), max(faces, key=apart))


def quiet_face(home: HomeColours) -> Face:
    """A button that does not call for attention."""
    return Face(home.calm.cell, home.ink, home.script.side, home.calm.link)


class Plate(QFrame):
    """A rounded flat frame; ``colours(home)`` gives its ground and its line."""

    def __init__(self, radius: float = CARD_RADIUS, colours: Callable | None = None, parent=None):
        super().__init__(parent)
        self.radius = radius
        self._colours = colours or (lambda home: (home.calm.ground, home.calm.line))
        self.setProperty("uiZoomOwnSize", True)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        ground, line = self._colours(home)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint.paint_plate(painter, QRectF(self.rect()), seen_through(ground, home.ink), line, self.radius)
        painter.end()


class PageDim(QFrame):
    """The layer under a sheet of the page. Its cards go quiet and the ground round them stays as it is:
    a dark rectangle over the whole page drew a second frame inside the window."""

    pressed = Signal()

    def __init__(self, page, *, clear: bool = False):
        super().__init__(page)
        self.page, self.clear = page, clear
        self.setGeometry(page.rect())

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        self.pressed.emit()
        event.accept()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if self.clear:
            return
        from ..design.theme_manager import theme_definition, theme_key
        from ..design.timeline_theme import rgba_color
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(rgba_color(theme_definition(theme_key()).overlay_scrim))
        for card in self.page.cards():
            if card.isVisible():
                place = QRectF(card.rect()).translated(QPointF(card.mapTo(self.page, card.rect().topLeft())))
                painter.drawRoundedRect(place, px(card.radius), px(card.radius))
        painter.end()


class PlateButton(paint.ThickButton):
    """A button of the page. ``role``: main, nav (pale), quiet, or any face of ``HomeColours``."""

    def __init__(self, text: str = "", icon: str = "", *, role: str = "quiet", height: int = 42, size: float = 15,
                 radius: float = 14, depth: int = 3, pad: int = 18, width: int = 0, ground: str = "calm", parent=None):
        super().__init__("", parent, role=role, height=height, depth=depth, radius=radius, size=size, pad=pad,
                         width=width, ground=ground)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)        # the ring is for the keyboard, not for a click
        if text:
            bind_text(self, text)
        if icon:
            install_themed_icon(self, icon)

    def base_face(self, home: HomeColours) -> Face:
        return quiet_face(home) if self.role == "quiet" else super().base_face(home)

    def set_role(self, role: str) -> None:
        if role != self.role:
            self.role = role
            self.update()


class SearchField(QLineEdit):
    """A field with a magnifier (or no icon) in front."""

    def __init__(self, placeholder: str = "", *, icon: str = "fa5s.search", height: int = 42, size: float = 15,
                 heavy: bool = False, parent=None):
        super().__init__(parent)
        self.icon, self.field_height, self.text_size, self.heavy = icon, height, size, heavy
        self.setObjectName("glossaryField")
        self.setProperty("uiZoomOwnSize", True)
        self.setProperty("big", heavy)              # the style sheet's letters follow (glossary_page_qss)
        self.setFrame(False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.apply_ui_zoom(1)
        if placeholder:
            bind_text(self, placeholder, property="placeholderText")

    def apply_ui_zoom(self, _factor) -> None:
        self.setFixedHeight(px(self.field_height))
        self.setTextMargins(px(38 if self.icon else 16), 0, px(12), 0)
        self.setFont(body_font(self.text_size, heavy=self.heavy))

    def sizeHint(self) -> QSize:  # noqa: N802 - the style sheet takes the fixed height back
        return QSize(super().sizeHint().width(), px(self.field_height))

    minimumSizeHint = lambda self: QSize(px(90), px(self.field_height))  # noqa: E731, N815

    def paintEvent(self, event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        paint.paint_plate(painter, rect, field_colour(home), home.calm.line, FIELD_RADIUS)
        if self.hasFocus():
            painter.setPen(QPen(QColor(home.calm.link), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), px(FIELD_RADIUS) - 1, px(FIELD_RADIUS) - 1)
        if self.icon:
            draw_glyph(painter, self.icon, home.calm.soft, QPointF(px(22), rect.center().y()), px(self.text_size))
        painter.end()
        super().paintEvent(event)


class CountBadge(QFrame):
    """A small number on the chosen colour."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = 0
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def setValue(self, value: int) -> None:  # noqa: N802 - Qt-style setter
        if value != self.value:
            self.value = int(value)
            self.updateGeometry()
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = QFontMetricsF(body_font(15, heavy=True)).horizontalAdvance(str(self.value))
        return QSize(max(px(32), round(width) + px(16)), px(28))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        face = badge_face(home_colours())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(face.face))
        painter.drawRoundedRect(QRectF(self.rect()), px(10), px(10))
        painter.setPen(QColor(face.ink))
        painter.setFont(body_font(15, heavy=True))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(self.value))
        painter.end()


__all__ = ['BOX_RADIUS', 'CARD_RADIUS', 'CountBadge', 'FIELD_RADIUS', 'InkLabel', 'LinkButton', 'MiniSwitch', 'PageDim', 'Plate',
           'PlateButton', 'STRIP_RADIUS', 'SearchField', 'badge_face', 'field_colour', 'px', 'quiet_face', 'quiet_ground']
