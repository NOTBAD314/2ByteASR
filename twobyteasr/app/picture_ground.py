"""The user's own picture behind a page (the picture theme, 2026-12-20): Home, 识别记录 and 设置.

The picture belongs to an anchor (the window's content, the settings window). Every widget that has a ground of
its own inside it shows its part of the same picture, so margins, a scroll area's viewport and a native page
join without a seam. On every other theme nothing is painted here.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, QTimer
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from ..design import picture_theme
from ..design.theme_manager import theme_key


class PictureGround(QObject):
    def __init__(self, anchor: QWidget, shows=lambda: True):
        super().__init__(anchor)
        self.anchor, self.shows = anchor, shows
        self._widgets: list[QWidget] = []
        self._made_for = None       # (choice, size in device px)
        self._pixmap = QPixmap()
        self._settle = QTimer(self)         # a resize stretches the last picture; a sharp one follows
        self._settle.setSingleShot(True)
        self._settle.setInterval(140)
        self._settle.timeout.connect(self._sharpen)
        self.watch(anchor)

    def watch(self, *widgets: QWidget) -> None:
        for widget in widgets:
            self._widgets.append(widget)
            widget.installEventFilter(self)
            widget.destroyed.connect(lambda *_, gone=widget: self._widgets.remove(gone) if gone in self._widgets else None)

    def refresh(self, *_args) -> None:
        for widget in self._widgets:
            widget.update()

    def _size(self) -> QSize:
        return (self.anchor.size() * self.anchor.devicePixelRatioF()).expandedTo(QSize(1, 1))

    def _sharpen(self) -> None:
        self._made_for = None
        self.refresh()

    def picture(self) -> QPixmap | None:
        choice = picture_theme.choice_of(theme_key())
        if choice is None:
            if self._made_for is not None:
                self._made_for, self._pixmap = None, QPixmap()
            return None
        wanted = choice, self._size().toTuple()
        if self._made_for != wanted:
            if self._made_for is not None and self._made_for[0] == choice and not self._pixmap.isNull():
                self._settle.start()
            else:
                self._pixmap = QPixmap.fromImage(picture_theme.backdrop(choice, self._size()))
                self._made_for = wanted
        return self._pixmap

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        # Above the widget's own ground and below what it and its children paint.
        if event.type() == QEvent.Type.Paint and self.shows():
            picture = self.picture()
            if picture is not None:
                painter = QPainter(watched)
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.setClipRegion(event.region())
                corner = watched.mapFrom(self.anchor, QPoint(0, 0)) if watched is not self.anchor else QPoint(0, 0)
                painter.drawPixmap(QRect(corner, self.anchor.size()), picture)
                painter.end()
        return False


__all__ = ["PictureGround"]
