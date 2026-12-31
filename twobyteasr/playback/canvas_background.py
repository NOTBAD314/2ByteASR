"""What shows where no clip covers the canvas: black, a blurred copy of the picture, colours, or an image.

2026-12-04 (user): a clip that does not fill the canvas -- a vertical video on a 16:9 canvas, or
one left a little off -- showed black beside it. The project now carries one 「画布背景」 setting
(``project.studio_state['canvas_background']``; absent means black, which is what every older
project and older app version means). The preview compositor and the export raster both call
``paint`` here, so what is exported is what was previewed.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter

KEY = 'canvas_background'
MODES = ('black', 'blur', 'color', 'image')
DEFAULT = dict(mode='black', blur=60, dim=38, colors=['#3b4a36', '#1f2a24', '#101512'], image='')


def _level(value, fallback):
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return fallback


def normalized(value) -> dict:
    """A complete setting from whatever a project file holds; anything odd falls back to black."""
    value = value if isinstance(value, dict) else {}
    mode = str(value.get('mode') or 'black')
    colors = [str(colour) for colour in value.get('colors') or () if QColor.isValidColorName(str(colour))][:3]
    return dict(mode=mode if mode in MODES else 'black',
                blur=_level(value.get('blur'), DEFAULT['blur']), dim=_level(value.get('dim'), DEFAULT['dim']),
                colors=colors or list(DEFAULT['colors']), image=str(value.get('image') or ''))


def of_project(project) -> dict:
    state = getattr(project, 'studio_state', None) or {}
    return normalized(state.get(KEY))


def shows(setting) -> bool:
    """False for plain black: callers keep their fast paths and paint nothing extra."""
    return bool(setting) and setting.get('mode', 'black') != 'black'


def covers(layer_rect: QRectF, width: float, height: float, *, rotation=0., opacity=1., slack=.5) -> bool:
    """The bottom layer hides the whole canvas, so no background can show."""
    return (float(rotation) % 360 == 0 and float(opacity) >= 1.
            and layer_rect.adjusted(-slack, -slack, slack, slack).contains(QRectF(0, 0, width, height)))


def _cover(source_w, source_h, width, height, grow=1.):
    scale = max(width / max(1, source_w), height / max(1, source_h)) * grow
    wide, tall = source_w * scale, source_h * scale
    return QRectF((width - wide) / 2, (height - tall) / 2, wide, tall)


def soft_size(source_w, source_h, blur) -> tuple[int, int]:
    """The pixels ``soft`` first reduces a picture to: 256 across at blur 0, 34 at the default 60, 6 at 100."""
    strength = _level(blur, DEFAULT['blur']) / 100
    wide = round(6 + 250 * (1 - strength) ** 2.4)
    return wide, max(4, round(wide * source_h / max(1, source_w)))


def soft(picture: QImage, blur) -> QImage:
    """A small smooth copy that reads as a blur once stretched over the canvas.

    Its size depends on the blur level only, never on how large the picture was decoded, so the
    preview (a reduced frame) and the export (a full one) blur by the same amount.
    """
    wide, tall = soft_size(picture.width(), picture.height(), blur)
    smooth = Qt.TransformationMode.SmoothTransformation
    ignore = Qt.AspectRatioMode.IgnoreAspectRatio
    small = picture.scaled(wide, tall, ignore, smooth)
    # Doubling in steps keeps the enlarged copy round; one big stretch shows the pixel grid.
    while small.width() < 480:
        small = small.scaled(small.width() * 2, small.height() * 2, ignore, smooth)
    return small


def colors_from(picture: QImage) -> list[str]:
    """Three muted colours down the picture, for 「从画面取色」."""
    if picture is None or picture.isNull():
        return list(DEFAULT['colors'])
    tiny = picture.convertToFormat(QImage.Format.Format_RGB32).scaled(
        4, 3, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    result = []
    for row, shade in zip(range(3), (.78, .58, .4)):
        red = green = blue = 0
        for column in range(4):
            pixel = tiny.pixelColor(column, row)
            red, green, blue = red + pixel.red(), green + pixel.green(), blue + pixel.blue()
        result.append(QColor(round(red / 4 * shade), round(green / 4 * shade), round(blue / 4 * shade)).name())
    return result


@lru_cache(maxsize=1)
def _read_image(file, revision):
    image = QImage(str(file)).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    return None if image.isNull() else image


def _image(path) -> QImage | None:
    from ..system.cache_identity import file_revision
    file = Path(path)
    try:
        revision = file_revision(file, allow_scan=False)
    except (OSError, ValueError):
        # No trusted version on this volume. Decode without memoizing.
        return _read_image.__wrapped__(file, None)
    return _read_image(file, revision)


def paint(painter: QPainter, width, height, setting, picture: QImage | None = None) -> None:
    """Fill the canvas ``(0, 0, width, height)`` in the painter's current coordinates.

    ``picture`` is the frame of the lowest visible clip; only the blur uses it.
    """
    canvas = QRectF(0, 0, width, height)
    setting = normalized(setting)
    mode = setting['mode']
    painter.save()
    painter.setClipRect(canvas, Qt.ClipOperation.IntersectClip)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    painter.setOpacity(1.)
    painter.fillRect(canvas, Qt.GlobalColor.black)
    dim = setting['dim'] / 100 * .85
    if mode == 'blur' and picture is not None and not picture.isNull():
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawImage(_cover(picture.width(), picture.height(), width, height, 1.08), soft(picture, setting['blur']))
        painter.fillRect(canvas, QColor(0, 0, 0, round(dim * 255)))
    elif mode == 'color':
        colors = setting['colors']
        gradient = QLinearGradient(QPointF(width * .2, 0), QPointF(width * .8, height))
        for index, colour in enumerate(colors):
            gradient.setColorAt(index / max(1, len(colors) - 1) if len(colors) > 1 else 0, QColor(colour))
        painter.fillRect(canvas, gradient)
    elif mode == 'image':
        image = _image(setting['image'])
        if image is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(_cover(image.width(), image.height(), width, height), image)
            painter.fillRect(canvas, QColor(0, 0, 0, round(dim * 255)))
    painter.restore()


class Backdrop:
    """One export or preview pass's background: ``frame()`` per output frame, ``lay`` before its first layer."""

    def __init__(self, setting):
        self.setting = normalized(setting)

    def frame(self):
        return _Under(self.setting)


class _Under:
    def __init__(self, setting):
        self.setting, self.laid = setting, False

    def lay(self, painter, width, height, picture=None):
        """Paint the background once, under the first layer about to be drawn."""
        if picture is not None and (picture.width() < 4 or picture.height() < 4):
            return                      # an adjustment layer's placeholder, not a picture
        if not self.laid:
            self.laid = True
            paint(painter, width, height, self.setting, picture)


def for_graph(graph):
    """The pass's ``Backdrop``, or None when the project keeps the plain black canvas."""
    setting = normalized((graph or {}).get(KEY))
    return Backdrop(setting) if shows(setting) else None
