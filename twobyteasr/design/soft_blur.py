"""Bounded soft focus and aspect-preserving cover crops for loading backdrops."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene

MAX_BACKDROP_EDGE = 640


def blurred_image(source: QImage | QPixmap, size: QSize, *, radius: float) -> QImage:
    """``source`` cropped to fill ``size`` (KeepAspectRatioByExpanding) and blurred by ``radius`` px
    at that size. Edges keep their colour (the blur runs on a margin that is then cut away)."""
    width, height = max(1, size.width()), max(1, size.height())
    margin = max(2, int(radius * 2.5))
    pixmap = source if isinstance(source, QPixmap) else QPixmap.fromImage(source)
    fill = pixmap.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                         Qt.TransformationMode.SmoothTransformation)
    fill = fill.copy((fill.width() - width) // 2, (fill.height() - height) // 2, width, height)
    # The margin repeats the picture's own edges (a stretched copy under the exact one), so the
    # blur near the edges mixes in its colours instead of transparency.
    padded = QPixmap(width + 2 * margin, height + 2 * margin)
    padded.fill(QColor(0, 0, 0, 0))
    canvas = QPainter(padded)
    canvas.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    canvas.drawPixmap(padded.rect(), fill)
    canvas.drawPixmap(margin, margin, fill)
    canvas.end()
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(padded)
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(float(radius))
    effect.setBlurHints(QGraphicsBlurEffect.BlurHint.QualityHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)
    # The padded picture is centred on the result; its margin is cut away.
    left = (padded.width() - width) / 2
    top = (padded.height() - height) / 2
    result = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(QColor(0, 0, 0, 0))
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawPixmap(0, 0, fill)        # an opaque floor: the blur's last edge pixels never show through
    scene.render(painter, QRectF(0, 0, width, height), QRectF(QPointF(left, top), QSize(width, height).toSizeF()))
    painter.end()
    scene.clear()
    return result


def gaussian_backdrop(source: QImage | QPixmap) -> QPixmap:
    """Soften the original cover once, without upscaling or allocating a window-sized raster."""
    if source is None or source.isNull():
        return QPixmap()
    longest = max(source.width(), source.height())
    scale = min(1.0, MAX_BACKDROP_EDGE / longest)
    size = QSize(max(1, round(source.width() * scale)), max(1, round(source.height() * scale)))
    radius = min(3.0, min(size.width(), size.height()) / 120)
    return QPixmap.fromImage(blurred_image(source, size, radius=radius))


def ambient_glow(source: QImage | QPixmap, background: QColor | str | None = None) -> QPixmap:
    """2026-12-04 (user: the blurred cover behind the opening card looked muddy and odd, not
    refined): the cover's own colours as soft light rising from the four corners, already
    eased toward the theme's ``background`` so the middle, where the card sits, stays clean.
    No shapes from the picture. Same size as ``gaussian_backdrop`` (at most 640 px long)."""
    from PySide6.QtGui import QRadialGradient
    if source is None or source.isNull():
        return QPixmap()
    image = source.toImage() if isinstance(source, QPixmap) else QImage(source)
    longest = max(image.width(), image.height())
    scale = min(1.0, MAX_BACKDROP_EDGE / longest)
    width, height = max(1, round(image.width() * scale)), max(1, round(image.height() * scale))
    tiny = image.scaled(2, 2, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    base = QColor(background) if background is not None else QColor('#808080')
    light = base.lightnessF() > .5

    def tint(color):
        hue, saturation, value, _ = color.getHsvF()
        vivid = QColor.fromHsvF(max(0.0, hue), min(1.0, saturation * 1.2 + .12), min(.92, max(.5, value)))
        mix = .5 if light else .3                 # toward the background: pastel on light, deep on dark
        return QColor(round(vivid.red() + (base.red() - vivid.red()) * mix),
                      round(vivid.green() + (base.green() - vivid.green()) * mix),
                      round(vivid.blue() + (base.blue() - vivid.blue()) * mix))
    corners = ((0.0, 0.0, tiny.pixel(0, 0), .9), (1.0, 0.0, tiny.pixel(1, 0), .75),
               (0.0, 1.0, tiny.pixel(0, 1), .75), (1.0, 1.0, tiny.pixel(1, 1), .9))
    result = QPixmap(width, height)
    result.fill(QColor(0, 0, 0, 0))
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    reach = max(width, height)
    for x, y, pixel, size in corners:
        colour = tint(QColor(pixel))
        gradient = QRadialGradient(QPointF(x * width, y * height), size * reach)
        for stop, alpha in ((0.0, 210 if light else 170), (.5, 70 if light else 60), (1.0, 0)):
            shade = QColor(colour)
            shade.setAlpha(alpha)
            gradient.setColorAt(stop, shade)
        painter.fillRect(QRectF(0, 0, width, height), gradient)
    painter.end()
    return result


def grain_tile(size: int = 96) -> QPixmap:
    """A small tile of fine neutral grain: laid very faintly over large gradients, it keeps them
    from banding and gives the surface a printed feel."""
    import random
    rng = random.Random(7)
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    for y in range(size):
        for x in range(size):
            level = rng.randrange(256)
            image.setPixel(x, y, QColor(level, level, level, 255).rgba())
    return QPixmap.fromImage(image)


def cover_crop(source: QSize, viewport: QSize) -> QRectF:
    """Return the centered region of a nonempty source that fills a nonempty viewport."""
    scale = max(viewport.width() / source.width(), viewport.height() / source.height())
    width, height = viewport.width() / scale, viewport.height() / scale
    return QRectF((source.width() - width) / 2, (source.height() - height) / 2, width, height)
