"""Where 万能秒搜 stands, and the click that closes it (2026-12-16).

``place`` is arithmetic in Qt's own (scaled) coordinates, so 100 % and 200 % screens need no case of their own.
The line to type in always stands at the edge nearest to what was asked about: below it the results run down, and
where the screen ends below (a timeline sits there) the panel stands above it, the line at the bottom and the best
match right on top of that line.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

from ..design.app_events import listen, unlisten

MARGIN, GAP = 8, 10


@dataclass(frozen=True)
class Spot:
    rect: QRect
    upward: bool


def place(item, x, width, height, area, *, least=220) -> Spot:
    """A panel of at most ``height`` beside ``item`` (a screen rectangle), its left third at ``x``, inside ``area``."""
    room = area.adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
    below = room.bottom() + 1 - (item.bottom() + 1 + GAP)
    above = item.top() - GAP - room.top()
    upward = below < min(least, height) and above > below
    width = min(width, room.width())
    height = min(height, room.height(), max(above if upward else below, min(least, height)))
    left = max(room.left(), min(x - width // 3, room.right() + 1 - width))
    top = item.top() - GAP - height if upward else item.bottom() + 1 + GAP
    top = max(room.top(), min(top, room.bottom() + 1 - height))
    return Spot(QRect(left, top, width, height), upward)


def above_timeline(item, x, width, height, area, shadow=0) -> Spot:
    # Keep the input at the bottom, next to the selected material. Constrain
    # both the visible panel and its transparent window to Studio and screen.
    room = area.adjusted(shadow + MARGIN, shadow + MARGIN, -shadow - MARGIN, -shadow - MARGIN)
    if room.isEmpty():
        room = area
    width = max(1, min(width, room.width()))
    left = max(room.left(), min(x - width // 2, room.right() + 1 - width))
    bottom = min(room.bottom() + 1, item.top() - GAP)
    if bottom - room.top() < min(160, height):
        return place(item, x, width, height, area.adjusted(shadow, shadow, -shadow, -shadow), least=160)
    height = min(height, bottom - room.top())
    return Spot(QRect(left, bottom - height, width, height), True)


def screen_area(point: QPoint) -> QRect:
    """The usable part of the screen under ``point``, or of the one nearest to it."""
    screen = QGuiApplication.screenAt(point)
    if screen is None:
        def far(candidate):
            box = candidate.geometry()
            return (max(box.left() - point.x(), 0, point.x() - box.right())
                    + max(box.top() - point.y(), 0, point.y() - box.bottom()))
        screen = min(QGuiApplication.screens(), key=far)
    return screen.availableGeometry()


class ClickAway(QObject):
    """Closes ``panel`` when anything else is clicked or comes to the front, and keeps that click from doing work.

    A click on the main window first takes the activation away from the panel and only then arrives as a press, so
    the press may find the panel closed already; for a moment after closing it is still swallowed.
    """
    MOMENT_MS = 250
    TYPES = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease,
             QEvent.Type.MouseMove, QEvent.Type.ContextMenu, QEvent.Type.WindowDeactivate)

    def __init__(self, panel):
        super().__init__(QApplication.instance())
        self.panel = panel
        self.closing = self.holding = False
        listen(self, self.TYPES)

    def _inside(self, widget):
        while widget is not None:
            if widget is self.panel:
                return True
            widget = widget.parentWidget()
        return False

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.WindowDeactivate:
            if watched is self.panel and not self.closing and QApplication.activePopupWidget() is None:
                self._close()
                QTimer.singleShot(self.MOMENT_MS, self._moment_over)
            return False
        if not isinstance(watched, QWidget) or not self.closing and self._inside(watched):
            return False
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if self.holding:             # the release of the last one went to another program: this is a new click
                self.finish()
                return False
            self.holding = True
            self._close()
            return True
        if kind == QEvent.Type.MouseButtonRelease and self.holding:
            QTimer.singleShot(0, self.finish)        # a context menu event follows the release of the right button
            return True
        return self.holding and kind in (QEvent.Type.MouseMove, QEvent.Type.ContextMenu)

    def _close(self):
        if not self.closing:
            self.closing = True
            self.panel.reject()

    def _moment_over(self):
        if not self.holding:
            self.finish()

    def closed(self):
        """The panel closed by itself (Enter, Esc): nothing is left to wait for."""
        if not self.closing:
            self.finish()

    def finish(self):
        if self.panel is not None:
            self.panel = None
            self.closing = True
            unlisten(self)
            self.deleteLater()
