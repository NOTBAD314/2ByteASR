"""Local model artwork shared by recognition, task settings, the workshop and picker.

All calls that build an icon or pixmap are made on the GUI thread. Returned
pixmaps are implicit-sharing copies so a caller can draw on its own tile.
"""
from functools import lru_cache

from ..runtime_paths import detect_install_root


@lru_cache(maxsize=32)
def _asset(filename):
    from PySide6.QtGui import QIcon
    path = detect_install_root() / "assets" / "model_logos" / filename
    if path.is_file():
        return QIcon(str(path))
    return QIcon()


def model_icon(model):
    from PySide6.QtGui import QIcon
    if model.logo_asset:
        icon = _asset(model.logo_asset)
        if not icon.isNull():
            return QIcon(icon)
    from ..design.themed_icons import colored_icon
    return colored_icon(model.icon_name, model.icon_color)


def model_tile_pixmap(model, size: int, ratio: float = 1.):
    from PySide6.QtGui import QPixmap
    from ..design.theme_manager import theme_key
    return QPixmap(_tile(model.logo_asset, model.icon_name, model.icon_color,
                         model.icon_background, theme_key(), size, ratio))


def component_tile_pixmap(component_id, size, ratio):
    from PySide6.QtGui import QPixmap
    from ..design.theme_manager import theme_key
    glyph = {
        "puppet-core-pack": "fa5s.cube",
        "puppet-ai-decompose": "fa5s.layer-group",
        "puppet-ai-autorig": "fa5s.project-diagram",
    }.get(component_id, "fa5s.puzzle-piece")
    return QPixmap(_tile(None, glyph, None, None, theme_key(), size, ratio))


@lru_cache(maxsize=128)
def _tile(asset, glyph, ink, background, theme, size, ratio):
    from PySide6.QtCore import QRect, QRectF, QSize, Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
    from ..design.ui_theme import theme_definition
    pixels = max(1, round(size * ratio))
    logo = _asset(asset) if asset else QIcon()
    image = QPixmap()
    if not logo.isNull():
        inner = max(1, round(pixels * .78))
        # Render SVG at native target resolution. Keep the source proportions
        # even for non-square marks, including Montreal Forced Aligner.
        image = logo.pixmap(QSize(inner, inner), 1.)
        if not image.isNull():
            image = image.scaled(inner, inner, Qt.AspectRatioMode.KeepAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
            image.setDevicePixelRatio(1.)
    if image.isNull() and (asset or not background or background == "#e4ebdd"):
        palette = theme_definition(theme)
        ink, background = palette.accent_text, palette.surface_elevated
    tile = QPixmap(pixels, pixels)
    tile.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tile)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, pixels, pixels), pixels * .26, pixels * .26)
        painter.fillPath(path, QColor(background if image.isNull() else "#ffffff"))
        painter.setClipPath(path)
        if not image.isNull():
            painter.drawPixmap((pixels-image.width()) // 2, (pixels-image.height()) // 2, image)
        else:
            from ..design.themed_icons import colored_icon
            edge = max(1, round(pixels * .52))
            offset = (pixels-edge) // 2
            if edge < 24:       # the font's own small size loses fine gaps, such as the cross in Microsoft's window
                painter.drawPixmap(offset, offset, colored_icon(glyph, ink).pixmap(QSize(edge * 4, edge * 4), 1.).scaled(
                    edge, edge, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            else:
                colored_icon(glyph, ink).paint(painter, QRect(offset, offset, edge, edge))
    finally:
        painter.end()
    tile.setDevicePixelRatio(ratio)
    return tile
