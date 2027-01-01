"""Aspect-preserving cover preview for the Project Library.

Fills the available label area with the source pixmap while keeping the
source aspect ratio: the image is scaled up until both dimensions are
covered, centered, and the overflow is cropped vertically (and horizontally
only when unavoidable). This avoids both horizontal stretching and the
letterbox strips a plain scaled-contents QLabel would show.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QLabel


class CoverPreviewLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._cover = QPixmap()
        self._radius = 0
        self._fit = "cover"
        self.setMinimumSize(1, 1)
        self.setSizePolicy(self.sizePolicy().horizontalPolicy(), self.sizePolicy().verticalPolicy())

    def set_corner_radius(self, radius: int) -> None:
        self._radius = max(0, int(radius))
        self.update()

    def set_fit_mode(self, mode: str) -> None:
        """cover = fill and crop; contain = full image, no stretch."""
        self._fit = "contain" if str(mode) == "contain" else "cover"
        self.update()

    def set_cover(self, pixmap: QPixmap) -> None:
        self._cover = QPixmap(pixmap)
        self.update()

    def clear_cover(self) -> None:
        self._cover = QPixmap()
        self.clear()
        self.update()

    def pixmap(self) -> QPixmap:
        return self._cover

    def sizeHint(self) -> QSize:
        return QSize(320, 180)

    def minimumSizeHint(self) -> QSize:
        return QSize(16, 16)

    def paintEvent(self, event) -> None:
        if self._cover.isNull():
            super().paintEvent(event)
            return
        target = self.rect()
        mode = (
            Qt.AspectRatioMode.KeepAspectRatio
            if self._fit == "contain"
            else Qt.AspectRatioMode.KeepAspectRatioByExpanding
        )
        # The decoder can supply a device-scaled pixmap. Draw into an explicit
        # logical rectangle so Qt does not shrink the fitted image by its DPR.
        fitted = self._cover.size().scaled(target.size(), mode)
        destination = QRect(0, 0, fitted.width(), fitted.height())
        destination.moveCenter(target.center())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self._radius > 0:
            path = QPainterPath()
            path.addRoundedRect(QRect(target), self._radius, self._radius)
            painter.setClipPath(path)
        painter.drawPixmap(destination, self._cover, self._cover.rect())
        painter.end()
