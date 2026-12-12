"""Small, reusable Subtitle Studio widgets."""

from __future__ import annotations

import qtawesome as qta
from PySide6.QtWidgets import QLabel

from ..design.themed_icons import themed_icon, colored_icon
from ..design.ui_theme import MUTED

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QCursor, QMouseEvent, QPainter, QWheelEvent
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QSpinBox

from ..i18n import bind_text, tr


class StudioStatusLabel(QLabel):
    """A single-line status with full localized text available on hover."""
    def __init__(self, text='', parent=None):
        super().__init__(parent)
        self._full_text = ''
        self.setText(text)

    def text(self):
        return self._full_text

    def setText(self, text):
        text = str(text)
        if text == self._full_text:
            return
        self._full_text = text
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.update()

    def sizeHint(self):
        # Reserve the same toolbar slot across short and long statuses.
        # QLabel.setText would invalidate size hints and reflow Studio for
        # each update, even when only these pixels change.
        margins = self.contentsMargins()
        metrics = self.fontMetrics()
        width = metrics.horizontalAdvance(tr('正在打开封面编辑器…')) + margins.left() + margins.right() + 4
        height = metrics.height() + margins.top() + margins.bottom()
        return QSize(width, height)

    def paintEvent(self, event):
        super().paintEvent(event)
        area = self.contentsRect()
        shown = self.fontMetrics().elidedText(self._full_text, Qt.ElideRight, area.width())
        painter = QPainter(self)
        flags = int(self.alignment()) | int(Qt.TextSingleLine)
        self.style().drawItemText(painter, area, flags,
                                  self.palette(), self.isEnabled(), shown, self.foregroundRole())
        painter.end()


class _ScrubMixin:
    """Wheel-safe numeric field with horizontal scrub preview.

    2026-12-10 (user): the pointer says what a drag does. Over the number it is ↔; while the
    number is dragged it is hidden and held where the drag began (the value moves, not the
    arrow), and it shows again there on release. The text cursor appears only after a double
    click starts typing, until Enter or leaving the field.
    """

    def _init_scrub(self):
        self._scrubbing = False
        self._scrub_pending = False
        self._scrub_origin = QPoint()
        self._scrub_last = QPoint()
        self._scrub_value = 0
        self._scrub_exact = 0.
        self._scrub_hidden = False
        self._scrub_warps = True
        self._typing = False
        self.setMouseTracking(True)
        self.lineEdit().setMouseTracking(True)
        self.lineEdit().installEventFilter(self)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.lineEdit().setCursor(Qt.CursorShape.SizeHorCursor)
        self.editingFinished.connect(lambda: self._set_typing(False))
        bind_text(self, '左右拖动调整数值；双击可直接输入', property='toolTip')

    def _set_typing(self, typing: bool) -> None:
        self._typing = bool(typing)
        self.lineEdit().setCursor(Qt.CursorShape.IBeamCursor if typing else Qt.CursorShape.SizeHorCursor)

    def eventFilter(self, watched, event) -> bool:
        if watched is self.lineEdit():
            if event.type() == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                self._cancel_scrub()
                self._set_typing(True)
                return False
            if event.type() == QEvent.Type.FocusOut:
                self._set_typing(False)
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._begin_scrub_pointer(event.globalPosition().toPoint())
                return False
            if event.type() == QEvent.Type.MouseMove:
                return self._move_scrub_pointer(event.globalPosition().toPoint(), event.modifiers())
            if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                return self._end_scrub_pointer()
        return super().eventFilter(watched, event)

    def _begin_scrub_pointer(self, point: QPoint) -> None:
        self._scrub_pending = not self._typing          # typing: a press places the caret or selects
        self._scrub_origin = QPoint(point)
        self._scrub_last = QPoint(point)
        self._scrub_warps = True                        # until a put-back is seen not to work
        self._scrub_value = self.value()
        self._scrub_exact = float(self.value())

    def _hide_scrub_pointer(self, hidden: bool) -> None:
        if hidden and not self._scrub_hidden:
            QApplication.setOverrideCursor(Qt.CursorShape.BlankCursor)
        elif not hidden and self._scrub_hidden:
            QApplication.restoreOverrideCursor()
        self._scrub_hidden = bool(hidden)

    def _move_scrub_pointer(self, point: QPoint, modifiers) -> bool:
        if self._scrub_pending and not self._scrubbing:
            if abs(point.x() - self._scrub_origin.x()) >= 4:
                self._scrubbing = True
                self.lineEdit().grabMouse()
                self._hide_scrub_pointer(True)
                self.scrubStarted.emit()
        if not self._scrubbing:
            return False
        # Each move counts from where the pointer was put back (the press point), so the value
        # keeps changing while the hidden pointer never reaches the edge of the screen; where the
        # system does not put it back, from the last move (see below).
        delta = point.x() - self._scrub_last.x()
        step = float(self.singleStep())
        if getattr(self, 'scrub_shift_fast', False):
            # 2026-12-05 视频 page numbers (user's draft): Shift fast, Alt fine; Ctrl stays fast.
            multiplier = 0.25 if modifiers & Qt.KeyboardModifier.AltModifier else 1.0
            if modifiers & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier):
                multiplier = 5.0
        else:
            multiplier = 0.25 if modifiers & Qt.KeyboardModifier.ShiftModifier else 1.0
            if modifiers & Qt.KeyboardModifier.ControlModifier:
                multiplier = 5.0
        # Past either end the value waits at the end: turning back changes it at once.
        self._scrub_exact = min(float(self.maximum()), max(float(self.minimum()),
                                                           self._scrub_exact + delta * step * multiplier / 4.0))
        value = self._scrub_exact
        if isinstance(self, QSpinBox):
            value = round(value)
        self.setValue(value)
        if self._scrub_warps and point != self._scrub_origin:
            QCursor.setPos(self._scrub_origin)
            back = QCursor.pos()
            if (back - self._scrub_origin).manhattanLength() <= 1:
                self._scrub_last = QPoint(back)
                return True
            # Not put back (remote desktop, a VM's mouse integration, some pen or touchpad drivers
            # ignore it): from here on each move counts from the last one and the pointer is only
            # hidden, so the value follows the real movement (it stops if the pointer meets the
            # screen's edge) instead of adding the whole way from the press point again each time.
            self._scrub_warps = False
        self._scrub_last = QPoint(point)
        return True

    def _end_scrub_pointer(self) -> bool:
        was_scrubbing = self._scrubbing
        self._scrub_pending = False
        if was_scrubbing:
            self._scrubbing = False
            self.lineEdit().releaseMouse()
            self._hide_scrub_pointer(False)         # it shows again where the drag began
            self.scrubFinished.emit()
        return was_scrubbing

    def _cancel_scrub(self) -> None:
        self._scrub_pending = False
        if self._scrubbing:
            self._scrubbing = False
            self.lineEdit().releaseMouse()
            self._hide_scrub_pointer(False)
            self.scrubFinished.emit()

    def focusOutEvent(self, event) -> None:
        self._cancel_scrub()
        self._set_typing(False)
        super().focusOutEvent(event)

    def event(self, event) -> bool:
        if event.type() in {QEvent.Type.WindowDeactivate, QEvent.Type.Hide}:
            self._cancel_scrub()
        return super().event(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._begin_scrub_pointer(self.mapToGlobal(event.position().toPoint()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._move_scrub_pointer(self.mapToGlobal(event.position().toPoint()), event.modifiers()):
            event.accept()
            return
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._end_scrub_pointer():
            event.accept()
            return
        super().mouseReleaseEvent(event)


class ScrubSpinBox(_ScrubMixin, QSpinBox):
    scrubStarted = Signal()
    scrubFinished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_scrub()


class ScrubDoubleSpinBox(_ScrubMixin, QDoubleSpinBox):
    scrubStarted = Signal()
    scrubFinished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_scrub()


def _icon(name: str, color: str | None = None):
    # No explicit color means "follow the active theme's primary icon color".
    if color is None:
        return themed_icon(name, "primary")
    return colored_icon(name, color)


def _time_spinbox() -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(0, 24 * 60 * 60 * 1000)
    spin.setSuffix(" ms")
    spin.setSingleStep(50)
    spin.setMinimumWidth(112)
    return spin


def _icon_label(name: str) -> QLabel:
    label = QLabel()
    label.setPixmap(_icon(name, MUTED).pixmap(16, 16))
    return label
