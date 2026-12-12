"""Line icons of the Looks studio: one per tool, one per stage of the chain, and the few buttons that have no words.

24x24 SVG bodies drawn with ``{c}`` strokes, like ``design/app_icons``; a few keep their own colours (the colour
fringe is red and blue whatever the theme).
"""
from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="1.8" '
        'stroke-linecap="round" stroke-linejoin="round">{body}</svg>')

TOOLS = {
    'primary': '<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>',
    'skin': '<circle cx="12" cy="12" r="8"/><path d="M9 14.5c1.6 1.4 4.4 1.4 6 0"/><path d="M9.5 10h.01M14.5 10h.01"/>',
    'object': '<circle cx="12" cy="8" r="3"/><path d="M6 20c.6-3.6 3-5.5 6-5.5s5.4 1.9 6 5.5"/><path d="M3 3h3M18 3h3M3 3v3M21 3v3"/>',
    'radial': '<ellipse cx="12" cy="12" rx="8" ry="5.5" stroke-dasharray="2.5 2.5"/><circle cx="12" cy="12" r="1.2"/>',
    'gradient': '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 8h16M4 11.5h16" opacity=".55"/>',
    'qualifier': '<path d="M14.5 5.5l4 4M7 17l-2 2M6 13l7.5-7.5 4 4L10 17l-4 1z"/>',
    'aberration': '<circle cx="10" cy="12" r="5.5" stroke="#ff6b6b"/><circle cx="14" cy="12" r="5.5" stroke="#6bc7ff"/>',
    'diffusion': '<circle cx="12" cy="12" r="3"/><circle cx="12" cy="12" r="6" opacity=".55"/><circle cx="12" cy="12" r="9" opacity=".25"/>',
    'bloom': ('<circle cx="12" cy="12" r="3.5"/><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8'
              'M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"/>'),
    'anamorphic': '<path d="M2 12h20" opacity=".6"/><circle cx="12" cy="12" r="2.5"/><path d="M6 12h12" stroke-width="3" opacity=".35"/>',
    'vignette': '<rect x="3" y="5" width="18" height="14" rx="2"/><ellipse cx="12" cy="12" rx="6" ry="4"/>',
    'grade': '<circle cx="12" cy="12" r="8"/><path d="M12 12V4M12 12l7 4M12 12l-7 4"/>',
    'print': '<rect x="4" y="3" width="16" height="18" rx="1.5"/><path d="M8 3v18M16 3v18M4 7h4M4 11h4M4 15h4M16 7h4M16 11h4M16 15h4"/>',
    'lut': '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
    'halation': '<circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="7.5" stroke="#ff7a59" opacity=".9"/>',
    'clarity': '<path d="M12 3l8 9-8 9-8-9z"/><path d="M12 7v10"/>',
    'leak': '<path d="M3 3l9 9M3 9l6 6M9 3l6 6"/><path d="M14 20h6v-6" opacity=".5"/>',
    'fade': '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 20L20 4"/><path d="M8 20l12-12M12 20l8-8M16 20l4-4" opacity=".45"/>',
    'grain': ('<path d="M6 6h.01M11 5h.01M17 7h.01M7 11h.01M13 10h.01M18 12h.01M5 16h.01M10 15h.01M15 16h.01M19 18h.01'
              'M8 19h.01M13 19h.01" stroke-width="2.6"/>'),
}
STAGES = {
    'subject': '<circle cx="12" cy="8" r="3.2"/><path d="M5.5 20c.7-3.8 3.3-6 6.5-6s5.8 2.2 6.5 6"/>',
    'matte': '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="{c}" stroke="none"/>',
    'lens': '<circle cx="12" cy="12" r="8"/><path d="M12 4l3 6.5M20 12l-7 .5M16 19l-4-6M6 18l4.5-5.5M4.5 9l6.5 2"/>',
    'camera': '<rect x="3" y="6" width="18" height="13" rx="2"/><circle cx="12" cy="12.5" r="3.5"/><path d="M8 6l1.5-2h5L16 6"/>',
    'post': ('<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>'
             '<path d="M18.5 16l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>'),
}
BUTTONS = {
    'pin': '<path d="M9 3.5h6l-.8 5.5 3.3 3.5h-11L9.8 9z"/><path d="M12 12.5V21"/>',
    'eye': '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
    'eye_off': ('<path d="M3 3l18 18"/><path d="M10.6 6.1A9.6 9.6 0 0 1 12 6c6 0 9.5 6 9.5 6a17 17 0 0 1-3 3.7'
                'M6.3 7.6A16.7 16.7 0 0 0 2.5 12s3.5 6 9.5 6a9 9 0 0 0 4-.9"/>'),
    'split': '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M12 3v18"/>',
    'save': '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4M8 20v-6h8v6"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'back': '<path d="M15 6l-6 6 6 6"/>',
    'grid': ('<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/>'
             '<rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>'),
    'check': '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    'search': '<circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/>',
    'star': '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9 6.8 19.6l1-5.8-4.3-4.1 5.9-.9z"/>',
    'clock': '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    'folder': '<path d="M3.5 7a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    'chevron_down': '<path d="M6 9l6 6 6-6"/>',
}
# One colour per stage of the chain, the same in every theme: the stages are told apart by colour and icon.
STAGE_COLOURS = {'subject': '#e9b65b', 'matte': '#86b4f7', 'lens': '#69cf9b', 'camera': '#e07aa3', 'post': '#b59cf2'}


def stage_ink(stage, theme, contrast=4.5):
    """The stage's colour as text or a mark on ``theme``'s cards: the same hue, darker (on a light card) or lighter
    until it reads; the colours above are pale on a light card."""
    return _ink(stage, theme.surface, contrast)


@lru_cache(maxsize=64)
def _ink(stage, surface, contrast):
    from ..design.ui_theme import contrast_ratio, hex_luminance
    colour = QColor(STAGE_COLOURS[stage])
    hue, saturation, lightness, _alpha = colour.getHslF()
    step = -.025 if hex_luminance(surface) > .35 else .025
    while contrast_ratio(colour.name(), surface) < contrast and 0. < lightness < 1.:
        lightness = min(1., max(0., lightness+step))
        colour = QColor.fromHslF(hue, saturation, lightness)
    return colour.name()


def _body(name):
    for table in (TOOLS, STAGES, BUTTONS):
        if name in table:
            return table[name]
    raise KeyError(name)


@lru_cache(maxsize=512)
def _raster(name, colour, side):
    from PySide6.QtSvg import QSvgRenderer
    pixmap = QPixmap(max(1, side), max(1, side))
    pixmap.fill(Qt.GlobalColor.transparent)
    svg = _SVG.format(c=colour, body=_body(name).replace('{c}', colour))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode('utf-8'))).render(painter, QRectF(0, 0, side, side))
    painter.end()
    return pixmap


def look_pixmap(name, colour, size, ratio=1.):
    """``name`` drawn ``size`` logical pixels square in ``colour``."""
    ratio = max(1., float(ratio))
    pixmap = QPixmap(_raster(name, str(colour), round(size*ratio)))
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def look_icon(name, colour, disabled=''):
    icon = QIcon()
    for side in (16, 20, 24, 32, 48):
        icon.addPixmap(_raster(name, str(colour), side), QIcon.Mode.Normal)
        icon.addPixmap(_raster(name, str(disabled or colour), side), QIcon.Mode.Disabled)
    return icon


def icon_size(side):
    return QSize(side, side)
