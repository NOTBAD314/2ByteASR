"""The parts the export page is made of (design round 10, version 一, 2026-12-20).

User: 「照现在的位置，全部摊开：左边设定、右边画面」. Flat frames with a fine line, cells that share the height
of their frame, and a side only on what can be pressed and on what is chosen. The frames, the button and the
chosen one come from ``design/plate_paint``, the colours from ``design/home_colours``; here they become the
page's frame, cell, tile, track and switch. Sizes are plain px: the Studio is left out of the interface zoom.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QRadioButton, QSizePolicy,
                               QSlider, QStyle, QStyleOptionComboBox, QStylePainter, QVBoxLayout, QWidget)

from ..design.elided_label import ElidedLabel
from ..design.home_colours import Face, HomeColours, Plate, home_colours, mix
from ..design.plate_paint import CARD_RADIUS, PlateFrame, ThickButton, brighter, draw_glyph, paint_chosen, paint_focus, plain_font
from ..design.soft_widgets import CaptionField, SegmentedControl
from ..design.studio_theme import StudioComboBox
from ..design.ui_widgets import SwitchControl
from ..i18n import bind_text, current_language, join_text

CELL_LEAST, TILE_LEAST, TRACK_HEIGHT, SIDE = 46, 34, 42, 3


def plate_of(widget: QWidget, home: HomeColours) -> Plate:
    """The plate a part lies on: the right frame is 「work」, every other one 「calm」."""
    parent = widget
    while parent is not None:
        kind = parent.property("plate")
        if kind:
            return home.work if kind == "work" else home.calm
        parent = parent.parentWidget()
    return home.calm


def listed(parts) -> str:
    """Parts of one sentence, with the comma of the interface language."""
    return join_text(parts, "，" if current_language() in ("zh", "zh-Hant", "ja") else ", ")


def quiet_face(home: HomeColours) -> Face:
    """加入队列, 后台导出: a button that does not call for attention."""
    return Face(home.calm.cell, home.ink, home.script.side, home.calm.link)


class ExportButton(ThickButton):
    """A button of the page. ``role``: main, nav (a folder), pill (back) or quiet."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)        # the ring is for the keyboard, not for a click

    def base_face(self, home: HomeColours) -> Face:
        return quiet_face(home) if self.role == "quiet" else super().base_face(home)


def fills_its_row(button: ThickButton) -> ThickButton:
    """A button as tall as the cells beside it (the folder button)."""
    button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    return button


class ExportFrame(PlateFrame):
    """A heading and the rows under it; the rows share whatever height the frame gets."""

    def __init__(self, title: str = "", note: str = "", *, kind: str = "calm", parent=None):
        super().__init__(kind, parent)
        self.setObjectName("exportFrame")
        self.setProperty("plate", kind)
        self.rows = QVBoxLayout(self)
        self.rows.setContentsMargins(12, 10, 12, 12)
        self.rows.setSpacing(9)
        self.title = self.note = self.head = None
        if title:
            holder = QWidget()
            holder.setFixedHeight(34)
            self.head = QHBoxLayout(holder)
            self.head.setContentsMargins(16, 0, 10, 0)
            self.head.setSpacing(12)
            self.title = QLabel()
            self.title.setObjectName("exportFrameTitle")
            bind_text(self.title, title)
            self.note = ElidedLabel("", minimum=0, mode=Qt.TextElideMode.ElideRight)
            self.note.setObjectName("exportFrameNote")
            self.note.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if note:
                bind_text(self.note, note)
            self.head.addWidget(self.title)
            self.head.addWidget(self.note, 1)
            self.rows.addWidget(holder)


class SpareWords(ElidedLabel):
    """Words that are left out when only a letter or two of them would fit."""

    def paintEvent(self, event):  # noqa: N802 - Qt override
        if self.width() >= 56:
            super().paintEvent(event)


class ExportChoiceBox(StudioComboBox):
    """The list in a cell. A long word is written smaller, down to 12 px, before it is cut with dots."""

    # The first screen has 16 choices. Their native popup windows and
    # delegates only need to exist when a list is actually opened.
    _defer_popup = True

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter, option = QStylePainter(self), QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        room = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                           QStyle.SubControl.SC_ComboBoxEditField, self).width()
        font = self.font()
        while font.pixelSize() > 12 and QFontMetricsF(font).horizontalAdvance(option.currentText) > room:
            font.setPixelSize(font.pixelSize() - 1)
        painter.setFont(font)
        option.currentText = QFontMetricsF(font).elidedText(option.currentText, Qt.TextElideMode.ElideRight, room)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


class ExportCell(CaptionField):
    """A name over a value. The whole plate opens the list, when the button is released."""

    def __init__(self, caption: str, field: QWidget, parent: QWidget | None = None):
        super().__init__(caption, field, parent)
        self._pressed = False
        listed = isinstance(field, QComboBox)
        lines = self.layout()
        lines.setContentsMargins(16, 3, 26 if listed else 14, 4)
        lines.insertStretch(0, 1)
        lines.addStretch(1)
        field.setMaximumWidth(16777215)
        self.setMinimumHeight(CELL_LEAST)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        if listed:
            field.popup_anchor = self

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(92, super().minimumSizeHint().height())        # three of them in the narrowest column

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.field.isEnabled() and isinstance(self.field, QComboBox):
            self._pressed = True        # opened on the press, the same click's release closed it again
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        pressed, self._pressed = self._pressed, False
        if pressed and event.button() == Qt.MouseButton.LeftButton:
            if self.rect().contains(event.position().toPoint()):
                self.field.showPopup()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        super().paintEvent(event)
        if isinstance(self.field, QComboBox):
            plate = plate_of(self, home_colours())
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.field.isEnabled():
                painter.setOpacity(0.4)
            draw_glyph(painter, "fa5s.chevron-down", plate.link, QPointF(self.width() - 18, self.height() / 2), 11)
            painter.end()


# ---- choices --------------------------------------------------------------------------
def _fitted(text: str, size: int, least: int, room: float, heavy: bool):
    """(font, the words that fit): a long word steps down a little before it ends in 「…」."""
    while True:
        font = plain_font(size, heavy=heavy)
        metrics = QFontMetricsF(font)
        if size <= least or metrics.horizontalAdvance(text) <= room:
            return font, metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(8.0, room)), metrics
        size -= 1


class _Choice:
    """Painting shared by everything that can be chosen: cell ground, chosen face, focus ring."""

    radius = 12

    def set_up_choice(self) -> None:
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setProperty("flexibleWidth", True)
        self.setProperty("pressMotion", False)
        self.setMinimumWidth(0)

    def hitButton(self, position):  # noqa: N802 - Qt override
        return self.rect().contains(position)       # a check box takes clicks on its box and words only

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def _begin(self, *, flat: bool = False):
        """(painter, home, ink, soft ink, rect the words may use)"""
        home = home_colours()
        plate = plate_of(self, home)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.42)
        rect = QRectF(self.rect())
        hovered = self.underMouse() and self.isEnabled()
        if self.isChecked():
            face = home.chosen
            if hovered and not self.isDown():
                face = Face(brighter(face.face), face.ink, face.side, face.icon)
            paint_chosen(painter, rect, face, self.radius, SIDE)
            ink, soft = face.ink, home.chosen_soft
            rect = rect.adjusted(0, 0, 0, -SIDE)
        else:
            ink, soft = home.ink, plate.cell_soft
            amount = 0.12 if self.isDown() else 0.06 if hovered else 0.0
            if amount or not flat:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(mix(plate.cell, home.ink, amount)))
                painter.drawRoundedRect(rect, self.radius, self.radius)
        if self.hasFocus():
            paint_focus(painter, rect, ink, self.radius)
        return painter, home, ink, soft, rect

    def _words(self) -> str:
        return self.text().replace("&", "")


class ChoiceTile(_Choice, QPushButton):
    """One of a row of choices: a preset, or with ``note`` a file format."""

    def __init__(self, text: str, note: str = "", parent=None):
        super().__init__(text, parent)
        self.note = note
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.set_up_choice()
        self.setMinimumHeight(58 if note else TILE_LEAST)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def words_width(self) -> float:
        return QFontMetricsF(plain_font(15, heavy=True)).horizontalAdvance(self._words())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(round(self.words_width()) + 24, self.minimumHeight())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(40, self.minimumHeight())

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        from ..i18n import tr
        painter, _home, ink, soft, rect = self._begin()
        if not self.note:
            font, words, _metrics = _fitted(self._words(), 15, 12, rect.width() - 12, True)
            painter.setFont(font)
            painter.setPen(QColor(ink))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, words)
        else:
            room = QRectF(16, rect.center().y() - 22, rect.width() - 28, 44)
            font, words, _metrics = _fitted(self._words(), 18, 13, room.width(), True)
            painter.setFont(font)
            painter.setPen(QColor(ink))
            painter.drawText(QRectF(room.left(), room.top(), room.width(), 25), int(Qt.AlignmentFlag.AlignVCenter), words)
            font, words, _metrics = _fitted(tr(self.note), 13, 11, room.width(), False)
            painter.setFont(font)
            painter.setPen(QColor(soft))
            painter.drawText(QRectF(room.left(), room.top() + 25, room.width(), 19), int(Qt.AlignmentFlag.AlignVCenter), words)
        painter.end()


class FormatTile(_Choice, QCheckBox):
    """One file format: its name, what it is good for, and a tick."""

    radius = CARD_RADIUS

    def __init__(self, note: str, parent=None):
        super().__init__(parent)
        self.set_up_choice()
        self.note = QLabel(self)        # the words live in a label so a new language reaches them
        self.note.hide()
        bind_text(self.note, note)
        bind_text(self, note, property="toolTip")
        self.setMinimumHeight(62)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(150, 62)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(96, 62)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter, home, ink, soft, rect = self._begin()
        top = rect.center().y() - 23
        room = rect.width() - 16 - 14
        font, words, _metrics = _fitted(self._words(), 19, 13, room - 28, True)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(16, top, room - 28, 27), int(Qt.AlignmentFlag.AlignVCenter), words)
        font, words, _metrics = _fitted(self.note.text(), 14, 11, room, False)
        painter.setFont(font)
        painter.setPen(QColor(soft))
        painter.drawText(QRectF(16, top + 27, room, 20), int(Qt.AlignmentFlag.AlignVCenter), words)
        box = QRectF(rect.width() - 14 - 20, top + 3.5, 20, 20)
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.main.face))
            painter.drawRoundedRect(box, 7, 7)
            draw_glyph(painter, "fa5s.check", home.main.ink, box.center(), 11)
        else:
            painter.setPen(QPen(QColor(mix(plate_of(self, home).cell, ink, 0.5)), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 6, 6)
        painter.end()


class _TrackItem(_Choice):
    """A choice inside a ``ChoiceTrack``: no ground of its own until it is chosen."""

    radius = 10

    def set_up_item(self) -> None:
        self.set_up_choice()
        self.setFixedHeight(TRACK_HEIGHT - 6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        words = QFontMetricsF(plain_font(15, heavy=True)).horizontalAdvance(self._words())
        return QSize(round(words) + 24, TRACK_HEIGHT - 6)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(36, TRACK_HEIGHT - 6)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter, _home, ink, _soft, rect = self._begin(flat=True)
        font, words, _metrics = _fitted(self._words(), 15, 11, rect.width() - 10, True)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, words)
        painter.end()


class TrackCheck(_TrackItem, QCheckBox):
    """One of several that may be chosen together (原文 and 译文 each in a file)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.set_up_item()


class TrackRadio(_TrackItem, QRadioButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.set_up_item()


def paint_track(widget: QWidget, ground: str) -> None:
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(ground))
    painter.drawRoundedRect(QRectF(widget.rect()), CARD_RADIUS, CARD_RADIUS)
    painter.end()


class ChoiceTrack(QFrame):
    """The trough the choices of one question lie in."""

    def __init__(self, *items: QWidget, parent=None):
        super().__init__(parent)
        self.setObjectName("exportChoiceTrack")
        self.setFixedHeight(TRACK_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        for item in items:
            row.addWidget(item, 1)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        paint_track(self, plate_of(self, home_colours()).cell)


class ExportSegments(SegmentedControl):
    """``SegmentedControl`` with the page's chosen face under the chosen word."""

    def __init__(self, combo: QComboBox, parent=None, *, on_window: bool = False, small: bool = False):
        """``small`` fits into the heading row of a frame."""
        super().__init__(combo, parent)
        self.on_window = on_window
        self.setProperty("small", small)
        self.setFixedHeight(34 if small else TRACK_HEIGHT)

    def sync(self, *args):
        super().sync(*args)
        self.update()

    def paintEvent(self, event):  # noqa: N802 - Qt override
        home = home_colours()
        paint_track(self, home.calm.ground if self.on_window else plate_of(self, home).cell)
        if self._collapsed:
            return
        for button in self.buttons:
            if button.isChecked():
                painter = QPainter(self)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                face = home.chosen
                paint_chosen(painter, QRectF(button.geometry()), face, 10, SIDE)
                if button.hasFocus():
                    paint_focus(painter, QRectF(button.geometry()), face.ink, 10)
                painter.end()


# ---- switches --------------------------------------------------------------------------
class ExportSwitch(SwitchControl):
    """A switch and its words. ``cell=True`` is a plate of its own with the switch at the right end."""

    TRACK = QSize(32, 19)

    def __init__(self, text: str = "", parent=None, *, cell: bool = False):
        self.cell = cell
        super().__init__(text, parent)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setProperty("flexibleWidth", True)
        self.setMinimumHeight(CELL_LEAST if cell else 28)
        self.setSizePolicy(QSizePolicy.Policy.Expanding if cell else QSizePolicy.Policy.Preferred,
                           QSizePolicy.Policy.Expanding if cell else QSizePolicy.Policy.Fixed)

    def _font_px(self) -> int:
        return 15 if self.cell else 14

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        words = QFontMetricsF(plain_font(self._font_px(), heavy=True)).horizontalAdvance(self.text())
        return QSize(round(words) + self.TRACK.width() + (46 if self.cell else 14), CELL_LEAST if self.cell else 28)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(min(self.sizeHint().width(), 96), self.minimumHeight())

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        super().setText(text)
        self.updateGeometry()
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        plate = plate_of(self, home)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hovered = self._hovered and self.isEnabled()
        ground = plate.ground
        if self.cell:
            ground = mix(plate.cell, home.ink, 0.06 if hovered else 0.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ground))
            painter.drawRoundedRect(QRectF(self.rect()), CARD_RADIUS, CARD_RADIUS)
        if not self.isEnabled():
            painter.setOpacity(0.42)
        wide, high = self.TRACK.width(), self.TRACK.height()
        left = self.width() - 14 - wide if self.cell else 1
        track = QRectF(left, (self.height() - high) / 2, wide, high)
        off = mix(ground, home.ink, 0.34 if home.light else 0.4)
        fill = mix(off, home.main.face, self._progress)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(brighter(fill) if hovered else fill))
        painter.drawRoundedRect(track, high / 2, high / 2)
        knob = high - 6
        painter.setBrush(QColor(mix(ground if home.light else home.ink, home.main.ink, self._progress)))
        painter.drawEllipse(QRectF(track.left() + 3 + self._progress * (wide - knob - 6), track.top() + 3, knob, knob))
        words = (QRectF(16, 0, track.left() - 24, self.height()) if self.cell
                 else QRectF(track.right() + 9, 0, self.width() - track.right() - 9, self.height()))
        font, shown, _metrics = _fitted(self.text(), self._font_px(), 11, words.width() + 1, True)
        painter.setFont(font)
        painter.setPen(QColor(home.ink))
        painter.drawText(words, int(Qt.AlignmentFlag.AlignVCenter), shown)
        if self.hasFocus():
            paint_focus(painter, QRectF(self.rect()), home.ink, CARD_RADIUS if self.cell else 9, 1)
        painter.end()


class LinkWords(QPushButton):
    """Words to press on a frame (清除范围, 更多): the link colour, a line under them on hover."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("exportLink")
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setProperty("flexibleWidth", True)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        if text:
            bind_text(self, text)


# ---- the timeline ----------------------------------------------------------------------
def clock(milliseconds: int, millis: bool = False) -> str:
    value = max(0, int(milliseconds))
    hours, value = divmod(value, 3_600_000)
    minutes, value = divmod(value, 60_000)
    seconds, ms = divmod(value, 1000)
    if millis:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{ms:03d}"
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


class ExportTimelineSlider(QSlider):
    """Absolute click/drag timeline with an explicit In/Out range overlay."""

    seek_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._range_start = self.minimum()
        self._range_end = self.maximum()

    def set_range_points(self, start: int, end: int) -> None:
        self._range_start, self._range_end = int(start), int(end)
        self.update()

    def _value_at(self, x: float) -> int:
        # The painted track leaves 7 px at each end for the range handles.
        ratio = max(0.0, min(1.0, (float(x) - 7) / max(1, self.width() - 15)))
        return self.minimum() + round(ratio * (self.maximum() - self.minimum()))

    def _seek_mouse(self, event: QMouseEvent) -> None:
        value = self._value_at(event.position().x())
        self.setValue(value)
        self.setToolTip(clock(value, True))
        self.seek_requested.emit(value)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._seek_mouse(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._seek_mouse(event)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def set_theme(self, theme) -> None:
        """A trough in the cell colour, the export range in the link colour with a handle at each end."""
        home = home_colours(theme)
        plate = home.work
        self._colors = {"track": QColor(plate.cell), "range": QColor(mix(plate.cell, plate.link, 0.55)),
                        "handle": QColor(plate.link), "head": QColor(home.ink), "edge": QColor(plate.ground)}
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        colors = getattr(self, "_colors", None)
        if colors is None:
            self.set_theme(None)
            colors = self._colors
        span = max(1, self.maximum() - self.minimum())
        inset = 7
        usable = max(1, self.width() - 1 - inset * 2)
        x_of = lambda value: inset + round((value - self.minimum()) / span * usable)
        middle = self.height() / 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colors["track"])
        painter.drawRoundedRect(QRectF(0, middle - 6, self.width(), 12), 6, 6)
        whole = self._range_start <= self.minimum() and self._range_end >= self.maximum()
        if not whole:
            left, right = x_of(self._range_start), x_of(self._range_end)
            painter.setBrush(colors["range"])
            painter.drawRect(QRectF(left, middle - 6, max(2, right - left), 12))
            painter.setBrush(colors["handle"])
            for x in (left, right):
                painter.drawRoundedRect(QRectF(x - 3, middle - 11, 6, 22), 3, 3)
        head = x_of(self.value())
        painter.setBrush(colors["edge"])            # a gap round the playhead keeps it apart from a handle
        painter.drawRoundedRect(QRectF(head - 4, middle - 17, 8, 34), 4, 4)
        painter.setBrush(colors["head"])
        painter.drawRoundedRect(QRectF(head - 2, middle - 15, 4, 30), 2, 2)
        painter.end()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(super().sizeHint().width(), 36)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(super().minimumSizeHint().width(), 36)


__all__ = ["CELL_LEAST", "ChoiceTile", "ChoiceTrack", "ExportButton", "ExportCell", "ExportChoiceBox", "ExportFrame", "ExportSegments",
           "ExportSwitch", "ExportTimelineSlider", "FormatTile", "LinkWords", "SpareWords", "TILE_LEAST", "TRACK_HEIGHT", "TrackCheck",
           "TrackRadio", "clock", "fills_its_row", "listed", "plate_of"]
