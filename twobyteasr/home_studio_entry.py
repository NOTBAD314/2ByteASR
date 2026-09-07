"""A quiet, cached project-cover backdrop for the Home Studio entrance."""
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame

from .theme_manager import theme_key
from .ui_theme import theme_definition


class StudioEntryCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._cover = QImage()
        self._cover_key = None

    def set_cover_path(self, path: str) -> None:
        target = Path(path) if path else None
        try:
            key = (str(target), target.stat().st_mtime_ns) if target and target.is_file() else None
        except OSError:
            key = None
        if key == self._cover_key:
            return
        self._cover_key = key
        self._cover = QImage()
        if key:
            reader = QImageReader(str(target))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(960, 540, Qt.AspectRatioMode.KeepAspectRatio))
            self._cover = reader.read()
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        theme = theme_definition(theme_key())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        clip = QPainterPath(); clip.addRoundedRect(rect, 18, 18)
        p.setClipPath(clip)
        if not self._cover.isNull():
            factor = max(rect.width()/self._cover.width(), rect.height()/self._cover.height())
            w, h = self._cover.width()*factor, self._cover.height()*factor
            p.setOpacity(.17)
            p.drawImage(QRectF(rect.center().x()-w/2, rect.center().y()-h/2, w, h), self._cover)
            p.setOpacity(1)
            fade = QLinearGradient(rect.topLeft(), rect.bottomRight())
            start = QColor(theme.accent_soft); start.setAlpha(200)
            end = QColor(theme.accent_soft); end.setAlpha(0)
            fade.setColorAt(0, start); fade.setColorAt(1, end)
            p.fillRect(rect, fade)
        # A restrained timeline motif also gives empty libraries a visual identity.
        if self.height() > 260:
            p.setOpacity(.18)
            p.setPen(QPen(QColor(theme.accent), 2))
            p.setBrush(QColor(theme.surface))
            x, y = self.width()*.52, self.height()*.32
            w, h = self.width()*.6, self.height()*.46
            p.drawRoundedRect(QRectF(x, y, w, h), 16, 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.accent))
            for index, length in enumerate((.65, .82)):
                p.drawRoundedRect(QRectF(x+18+index*9, y+h*.45+index*22, w*length, 14), 5, 5)
            for index in range(20):
                amplitude = (5, 10, 17, 9, 23, 13, 6)[index % 7]
                p.drawRoundedRect(QRectF(x+20+index*8, y+h*.45+57-amplitude/2, 3, amplitude), 1.5, 1.5)
            triangle = QPainterPath()
            triangle.moveTo(x+20, y+16); triangle.lineTo(x+20, y+32)
            triangle.lineTo(x+34, y+24); triangle.closeSubpath()
            p.drawPath(triangle)
            p.setPen(QPen(QColor(theme.warning), 2))
            p.drawLine(int(x+w*.38), int(y+15), int(x+w*.38), int(y+h-12))
        p.end()
