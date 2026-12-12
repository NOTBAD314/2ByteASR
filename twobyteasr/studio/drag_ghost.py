"""The picture that follows the pointer while something is dragged to the timeline.

2026-12-09 (user): dragging a card from the 素材 pool showed nothing under the pointer, so it was
not clear that a drag had begun.
"""
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap

WIDTH = 132     # logical px: large enough to recognise, small enough to see where it will land


def ghost(picture: QPixmap, ratio: float = 1.) -> QPixmap:
    """``picture`` scaled to the ghost's width, rounded and see-through."""
    if picture.isNull():
        return picture
    ratio = max(1., float(ratio))
    scaled = picture.scaledToWidth(round(WIDTH * ratio), Qt.TransformationMode.SmoothTransformation)
    result = QPixmap(scaled.size())
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    shape = QPainterPath()
    shape.addRoundedRect(QRectF(result.rect()).adjusted(.5, .5, -.5, -.5), 8 * ratio, 8 * ratio)
    painter.setClipPath(shape)
    painter.setOpacity(.82)
    painter.drawPixmap(0, 0, scaled)
    painter.setOpacity(1.)
    painter.setClipping(False)
    painter.setPen(QColor(255, 255, 255, 150))
    painter.drawPath(shape)
    painter.end()
    result.setDevicePixelRatio(ratio)
    return result


def dress(drag, picture: QPixmap, ratio: float = 1.) -> None:
    """Give ``drag`` its ghost; the pointer stays at the ghost's top-left so the landing spot is visible."""
    shown = ghost(picture, ratio)
    if not shown.isNull():
        drag.setPixmap(shown)
        drag.setHotSpot(QPoint(10, 10))
