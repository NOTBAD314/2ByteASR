"""字幕语言与输出 on the home page (2026-12-20, 丙2): the title and two rows of choices on one grid.

User (rounds 6 - 8): the translation and tone choices were too small, with empty space beside them, and
the title should weigh as much as the rest. Six equal places now: the title, what the subtitles show and
the punctuation in the first row; the spoken language, the target and the tone under them. A choice of
three is three segments (one click, all of them readable); a long list stays a dropdown.

The dropdowns remain the data: ``SegmentedChoice`` mirrors one, so everything that reads or sets
``subtitle_output`` / ``subtitle_punctuation`` keeps working.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QSizePolicy, QWidget

from ..design.home_colours import home_colours, mix
from ..design.main_ui_popup import FramelessPopupCombo
from ..design.ui_motion import reduced_motion
from ..i18n import bind_text, tr
from .home_paint import (CARD_RADIUS, InkLabel, PlateFrame, body_font, columns, draw_glyph, fitted_size, paint_chosen,
                         paint_focus)
from .ui_zoom import px


class PlainCombo(FramelessPopupCombo):
    """A dropdown whose field is drawn by the ``LanguageField`` it covers; its list is the app's own."""

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        return


def refilled_combo(refill):
    """A dropdown that calls ``refill`` just before its list opens: its choices live in a file
    that another window also edits (the translation styles, 2026-12-08)."""

    class RefilledCombo(PlainCombo):
        def showPopup(self):  # noqa: N802 - Qt override
            refill()
            super().showPopup()

    return RefilledCombo()


class LanguageField(QFrame):
    """One dropdown as a filled field: its name, its value, a chevron; a click anywhere opens it.

    Idle (the dropdown is switched off), it is a paler field with a line round it, and ``idle`` says in the
    same heavy words when it counts (user, 2026-12-21: an outline with light words looked too thin).
    """

    def __init__(self, caption: str, combo: PlainCombo, parent=None, *, idle: str = ""):
        super().__init__(parent)
        self.setObjectName("homeLanguageField")
        self.combo, self.idle, self.grow = combo, idle, 1.0
        self.caption = InkLabel("", 14, self._quiet, heavy=True, parent=self)
        bind_text(self.caption, caption)
        self.caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        combo.setParent(self)
        combo.setProperty("uiZoomOwnSize", True)
        combo.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(combo, caption, property="accessibleName")
        combo.installEventFilter(self)
        combo.currentTextChanged.connect(lambda _text: self.update())
        self.setProperty("uiZoomOwnSize", True)

    def is_idle(self) -> bool:
        return not self.combo.isEnabled()

    def _quiet(self, home) -> str:
        return self._idle_ink(home) if self.is_idle() else home.calm.cell_soft

    @staticmethod
    def _idle_ink(home) -> str:
        return mix(home.ink, home.calm.ground, 0.22)

    def refresh_theme(self) -> None:
        self.caption.update()
        self.update()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.combo and event.type() in (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.FocusIn,
                                                      QEvent.Type.FocusOut, QEvent.Type.EnabledChange):
            self.refresh_theme()
        return False

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        self.combo.setGeometry(self.rect())
        left = px(16)
        self.caption.setGeometry(left, 0, min(self.caption.text_width(), round(self.width() * 0.45)), self.height())
        self.caption.raise_()

    def apply_ui_zoom(self, _factor) -> None:
        self._arrange()
        self.update()

    def event(self, event):
        # The caption's words change with the interface language.
        if event.type() == QEvent.Type.LayoutRequest:
            self._arrange()
        return super().event(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        plate, idle = home.calm, self.is_idle()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect, radius = QRectF(self.rect()), px(CARD_RADIUS)
        if idle:
            line = px(15) / 10
            painter.setPen(QPen(QColor(mix(plate.cell, home.ink, 0.14)), line))
            painter.setBrush(QColor(mix(plate.ground, plate.cell, 0.5)))
            painter.drawRoundedRect(rect.adjusted(line / 2, line / 2, -line / 2, -line / 2), radius, radius)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            hovered = self.combo.underMouse()
            painter.setBrush(QColor(mix(plate.cell, home.ink, 0.06) if hovered else plate.cell))
            painter.drawRoundedRect(rect, radius, radius)
        start = self.caption.geometry().right() + px(11)
        end = self.width() - px(16 + 12 + 10)
        font = body_font((15 if idle else 16) * self.grow, heavy=True)
        painter.setFont(font)
        painter.setPen(QColor(self._idle_ink(home) if idle else home.ink))
        text = tr(self.idle) if idle and self.idle else self.combo.currentText()
        painter.drawText(QRectF(start, 0, max(0, end - start), self.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, max(0, end - start)))
        if not idle:
            draw_glyph(painter, "fa5s.chevron-down", plate.link, QPointF(self.width() - px(16 + 6), self.height() / 2), px(12))
        if self.combo.hasFocus():
            paint_focus(painter, rect, home.ink, radius)
        painter.end()


class _Segment(QAbstractButton):
    """One choice of a ``SegmentedChoice``: only its words; the track and the moving piece are the parent's."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setProperty("uiZoomOwnSize", True)
        self.setProperty("pressMotion", False)
        self.locked = False

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        plate = home.calm
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        if self.underMouse() and not self.isChecked() and not self.locked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(mix(plate.cell, home.ink, 0.08)))
            painter.drawRoundedRect(rect, px(10), px(10))
        ink = home.chosen.ink if self.isChecked() else mix(home.ink, plate.cell, 0.34) if self.locked else home.ink
        font = body_font(self.parentWidget().words_size(), heavy=True)
        metrics = QFontMetricsF(font)
        lock = px(11) if self.locked and not self.isChecked() else 0
        room = rect.width() - px(6) - (lock + px(6) if lock else 0)
        text = metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, room)
        width = metrics.horizontalAdvance(text) + (lock + px(6) if lock else 0)
        left = rect.center().x() - width / 2
        middle = rect.center().y() - (px(3) / 2 if self.isChecked() else 0)
        if lock:
            draw_glyph(painter, "fa5s.lock", ink, QPointF(left + lock / 2, middle), lock)
            left += lock + px(6)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(left, middle - rect.height() / 2, metrics.horizontalAdvance(text) + 4, rect.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.end()


class SegmentedChoice(QWidget):
    """A dropdown with a few choices as segments on one track; the chosen piece slides.

    ``labels`` maps the dropdown's data to the short words on the segments; the dropdown's own texts are
    the tooltips. While its ``aiLock`` property is set, choices other than the first are locked and a
    click on one sends ``blocked``.
    """

    blocked = Signal()

    def __init__(self, combo, labels: dict[str, str], parent=None, *, name: str = ""):
        super().__init__(parent)
        self.setObjectName("homeSegments")
        self.setProperty("uiZoomOwnSize", True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo, self.grow = combo, 1.0
        combo.setParent(self)
        combo.hide()
        self.segments: list[_Segment] = []
        for index in range(combo.count()):
            segment = _Segment(self)
            bind_text(segment, labels[str(combo.itemData(index))])
            segment.clicked.connect(lambda _checked=False, place=index: self._choose(place))
            self.segments.append(segment)
        if name:
            bind_text(self, name, property="accessibleName")
        self._place = float(max(0, combo.currentIndex()))
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(160)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(self._move_to)
        combo.currentIndexChanged.connect(lambda _index: self._follow())
        combo.installEventFilter(self)
        self.refresh_theme()

    # -- the dropdown decides
    def locked(self) -> bool:
        return bool(self.combo.property("aiLock")) or not self.combo.isEnabled()

    def _choose(self, index: int) -> None:
        if self.locked() and index != self.combo.currentIndex():
            self._show_choice()
            self.blocked.emit()
            return
        self.combo.setCurrentIndex(index)
        self._show_choice()

    def _show_choice(self) -> None:
        for index, segment in enumerate(self.segments):
            segment.setChecked(index == self.combo.currentIndex())
            segment.locked = self.locked() and index != self.combo.currentIndex()
            segment.setToolTip(self.combo.toolTip() if segment.locked else self.combo.itemText(index))
            segment.update()

    def _follow(self) -> None:
        self._show_choice()
        end = float(max(0, self.combo.currentIndex()))
        self._slide.stop()
        if reduced_motion() or not self.isVisible():
            self._move_to(end)
            return
        self._slide.setStartValue(self._place)
        self._slide.setEndValue(end)
        self._slide.start()

    def _move_to(self, value) -> None:
        self._place = float(value)
        self.update()

    def refresh_theme(self) -> None:
        """The lock, the chosen piece or the theme changed. A dropdown changed under blocked signals
        (the AI lock) is followed here."""
        self._place = float(max(0, self.combo.currentIndex()))
        self._show_choice()
        self.update()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.combo and event.type() in (QEvent.Type.EnabledChange, QEvent.Type.ToolTipChange):
            self._show_choice()
        return False

    # -- places
    def words_size(self) -> float:
        """One size for all the segments: what the longest words need (other interface languages)."""
        locks = px(17) if self.locked() else 0
        rooms = [self._track(index).width() - px(6) - locks for index in range(len(self.segments))]
        return min((fitted_size(segment.text(), 15 * self.grow, 12, room) for segment, room in zip(self.segments, rooms)),
                   default=15)

    def _edges(self) -> list[float]:
        """Where the segments begin, and the end: all the same width, unless the longest words need more."""
        inset, count = px(3), max(1, len(self.segments))
        whole = self.width() - 2 * inset
        metrics = QFontMetricsF(body_font(12, heavy=True))
        wants = [metrics.horizontalAdvance(segment.text()) + px(6) for segment in self.segments]
        if not wants or max(wants) <= whole / count:
            return [inset + index * whole / count for index in range(count + 1)]
        spare, edges = (whole - sum(wants)) / count, [float(inset)]
        for want in wants:
            edges.append(edges[-1] + (want + spare if spare > 0 else want * whole / sum(wants)))
        return edges

    def _track(self, index: float) -> QRectF:
        edges = self._edges()
        low = min(int(index), len(edges) - 2)
        part = index - low                  # between two places while the chosen piece slides
        high = min(low + 1, len(edges) - 2)
        left = edges[low] + (edges[high] - edges[low]) * part
        right = edges[low + 1] + (edges[high + 1] - edges[low + 1]) * part
        return QRectF(left, px(3), right - left, self.height() - 2 * px(3))

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.apply_ui_zoom(0)

    def apply_ui_zoom(self, _factor) -> None:
        for index, segment in enumerate(self.segments):
            segment.setGeometry(self._track(index).toRect())
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), px(40))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(120), px(30))

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
            return
        index = self.combo.currentIndex() + step
        if 0 <= index < len(self.segments):
            self._choose(index)

    def focusInEvent(self, event):  # noqa: N802 - Qt override
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):  # noqa: N802 - Qt override
        super().focusOutEvent(event)
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(home.calm.cell))
        painter.drawRoundedRect(QRectF(self.rect()), px(CARD_RADIUS), px(CARD_RADIUS))
        paint_chosen(painter, self._track(self._place), home.chosen, px(10))
        if self.hasFocus():
            piece = self._track(self._place)
            paint_focus(painter, piece.adjusted(0, 0, 0, -px(3)), home.chosen.ink, px(10))
        painter.end()


class TitleTile(QWidget):
    """The icon square beside a big title."""

    def __init__(self, icon: str, parent=None):
        super().__init__(parent)
        self.icon = icon
        self.setProperty("uiZoomOwnSize", True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        ground, ink = (home.chosen.face, home.chosen.ink) if home.light else (home.pale, home.pale_accent)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ground))
        painter.drawRoundedRect(QRectF(self.rect()), px(CARD_RADIUS), px(CARD_RADIUS))
        draw_glyph(painter, self.icon, ink, QRectF(self.rect()).center(), self.height() * 0.5)
        painter.end()


class LanguagePanel(PlateFrame):
    """The frame: title | 原文 双语 只要翻译 | 不加标点 加标点 纯文字, and the three fields under them."""

    def __init__(self, output: SegmentedChoice, punctuation: SegmentedChoice, fields, parent=None):
        super().__init__("calm", parent)
        self.setObjectName("homeLanguagePanel")
        self.setProperty("uiZoomOwnSize", True)
        self.icon = TitleTile("fa5s.language", self)
        self.title = InkLabel("", 24, heavy=True, parent=self)
        bind_text(self.title, "字幕语言与输出")
        self.output, self.punctuation, self.fields = output, punctuation, tuple(fields)
        for part in (output, punctuation, *self.fields):
            part.setParent(self)
        self.row, self.gap, self.pad, self.grow = 40, 10, 12, 1.0

    def set_rows(self, row: float, gap: float, pad: float) -> None:
        self.row, self.gap, self.pad = row, gap, pad
        for part in (self.output, self.punctuation, *self.fields):
            part.grow = self.grow
        for field in self.fields:
            field.caption.set_size(14 * self.grow)
        self._arrange()

    def rows_height(self) -> int:
        return 2 * px(self.row) + px(self.gap) + 2 * px(self.pad)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(700), self.rows_height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(420), self.rows_height())

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def apply_ui_zoom(self, _factor) -> None:
        self._arrange()
        self.updateGeometry()

    def _arrange(self) -> None:
        thirds, row = columns(self.width(), 3), px(self.row)
        top = (self.height() - 2 * row - px(self.gap)) // 2
        second = top + row + px(self.gap)
        left, width = thirds[0]
        side = row
        self.icon.setGeometry(left, top, side, side)
        start, room = left + side + px(12), width - side - px(12)
        # The title gives way before it is cut: other languages are longer.
        self.title.set_size(fitted_size(self.title.text(), 24 * self.grow if self.row >= 38 else 21, 13, room))
        self.title.setGeometry(start, top, room, row)
        for part, (x, w) in zip((self.output, self.punctuation), thirds[1:]):
            part.setGeometry(x, top, w, row)
        for part, (x, w) in zip(self.fields, thirds):
            part.setGeometry(x, second, w, row)

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._arrange()     # the words changed (interface language)
        return super().event(event)


__all__ = ["LanguageField", "LanguagePanel", "PlainCombo", "SegmentedChoice", "TitleTile", "refilled_combo"]
