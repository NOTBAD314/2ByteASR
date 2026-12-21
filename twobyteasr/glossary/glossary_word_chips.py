"""The words the term library's box understood, as chips with a tick (2026-12-21).

One widget however many words there are: a pasted table has thousands.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QScrollArea, QSizePolicy, QToolTip, QWidget

from ..design.page_paint import body_font, brighter, draw_glyph
from ..design.home_colours import home_colours
from ..i18n import tr
from .glossary_plates import field_colour, px
from .glossary_words import Word

CHIP_HEIGHT, CHIP_GAP = 38, 8


class WordChips(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words: list[Word] = []
        self._rects: list[QRectF] = []
        self._laid = (-1, 0)
        self._over = -1
        self.current = 0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_words(self, words: list[Word]) -> None:
        self.words, self._laid, self._over = words, (-1, 0), -1
        self.current = min(self.current, max(0, len(words) - 1))
        self._place()
        self.update()

    def apply_ui_zoom(self, _factor) -> None:
        self._laid = (-1, 0)
        self._place()
        self.update()

    # -- places
    @staticmethod
    def _note(word: Word) -> str:
        if word.state == 'known':
            return str(tr('已经有了'))
        if word.state == 'clash':
            return str(tr('和别的词撞了'))
        if word.state == 'risky' and not word.on:
            return str(tr('太常见，容易改错'))
        return str(tr('常听成 {words}', words='、'.join(word.heard))) if word.heard else ''

    def _place(self) -> None:
        width = max(1, self.width())
        if self._laid == (width, px(100)):
            return
        self._laid = (width, px(100))
        name, note = QFontMetricsF(body_font(16, heavy=True)), QFontMetricsF(body_font(15))
        x = y = 0.0
        height, gap, self._rects = px(CHIP_HEIGHT), px(CHIP_GAP), []
        for word in self.words:
            text = self._note(word)
            wide = px(10) + px(20) + px(9) + name.horizontalAdvance(word.target) + px(14)
            wide += px(9) + note.horizontalAdvance(text) if text else 0
            wide = min(float(width), wide)
            if x and x + wide > width:
                x, y = 0.0, y + height + gap
            self._rects.append(QRectF(x, y, wide, height))
            x += wide + gap
        self.setFixedHeight(round(y + height) if self.words else 0)

    def rows_height(self, rows: int) -> int:
        """The height of the first ``rows`` rows, or of all of them when there are fewer."""
        self._place()
        return min(self.height(), rows * px(CHIP_HEIGHT) + (rows - 1) * px(CHIP_GAP))

    def chip_rect(self, index: int) -> QRectF:
        self._place()
        return self._rects[index]

    def _at(self, point) -> int:
        return next((index for index, rect in enumerate(self._rects) if rect.contains(QPointF(point))), -1)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place()

    # -- pressing
    def toggle(self, index: int) -> None:
        if 0 <= index < len(self.words) and self.words[index].can_turn_on:
            self.words[index].on = not self.words[index].on
            if self.words[index].state == 'risky':      # its note changes with it
                self._laid = (-1, 0)
                self._place()
            self.update()
            self.changed.emit()

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._at(event.position())
            if index >= 0:
                self.current = index
                self.toggle(index)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        index = self._at(event.position())
        if index != self._over:
            self._over = index
            can = index >= 0 and self.words[index].can_turn_on
            self.setCursor(Qt.CursorShape.PointingHandCursor if can else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self._over = -1
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1}.get(event.key())
        if step and self.words:
            self.current = max(0, min(len(self.words) - 1, self.current + step))
            area = self.parentWidget().parentWidget() if self.parentWidget() else None
            if isinstance(area, QScrollArea):
                centre = self.chip_rect(self.current).center()
                area.ensureVisible(round(centre.x()), round(centre.y()), 0, px(CHIP_HEIGHT))
            self.update()
        elif event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.words:
            self.toggle(self.current)
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().focusOutEvent(event)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            index = self._at(event.pos())
            parts = []
            if index >= 0:
                word = self.words[index]
                heard = str(tr('常听成 {words}', words='、'.join(word.heard))) if word.heard else ''
                parts = [part for part in (word.note, heard) if part]
            QToolTip.showText(event.globalPos(), '\n'.join(parts), self)
            return True
        return super().event(event)

    # -- painting
    def paintEvent(self, event):  # noqa: N802 - Qt override
        home, shown = home_colours(), QRectF(event.rect())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fonts = body_font(16, heavy=True), body_font(15)
        metrics = QFontMetricsF(fonts[0]), QFontMetricsF(fonts[1])
        for index, (word, rect) in enumerate(zip(self.words, self._rects)):
            if rect.intersects(shown):
                self._paint_chip(painter, home, index, word, rect, fonts, metrics)
        painter.end()

    def _paint_chip(self, painter, home, index, word, rect, fonts, metrics) -> None:
        painter.setOpacity(1 if word.on else 0.66)
        painter.setPen(Qt.PenStyle.NoPen)
        face = home.calm.cell
        painter.setBrush(QColor(brighter(face) if index == self._over and word.can_turn_on else face))
        painter.drawRoundedRect(rect, px(12), px(12))
        tick = QRectF(rect.left() + px(10), rect.center().y() - px(10), px(20), px(20))
        if word.on:
            painter.setBrush(QColor(home.main.face))
            painter.drawRoundedRect(tick, px(6), px(6))
            draw_glyph(painter, "fa5s.check", home.main.ink, tick.center(), px(11))
        else:
            painter.setPen(QPen(QColor(home.script.side), px(15) / 10))
            painter.setBrush(QColor(field_colour(home)))
            painter.drawRoundedRect(tick.adjusted(1, 1, -1, -1), px(5), px(5))
        left, right = tick.right() + px(9), rect.right() - px(14)
        middle = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        text = metrics[0].elidedText(word.target, Qt.TextElideMode.ElideRight, right - left + 1)
        painter.setFont(fonts[0])
        painter.setPen(QColor(home.ink))
        painter.drawText(QRectF(left, rect.top(), right - left + 2, rect.height()), middle, text)
        left += metrics[0].horizontalAdvance(text) + px(9)
        note = self._note(word)
        if note and right - left > px(24):
            painter.setFont(fonts[1])
            painter.setPen(QColor(home.calm.soft))
            painter.drawText(QRectF(left, rect.top(), right - left + 2, rect.height()), middle,
                             metrics[1].elidedText(note, Qt.TextElideMode.ElideRight, right - left + 1))
        if self.hasFocus() and index == self.current:
            painter.setOpacity(1)
            painter.setPen(QPen(QColor(home.calm.link), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), px(11), px(11))


__all__ = ['CHIP_GAP', 'CHIP_HEIGHT', 'WordChips']
