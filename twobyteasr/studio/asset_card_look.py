"""How an asset card on its tray looks: 素材库 and 素材 pages (2026-12-20).

User (12-20): the cards did not stand apart from the ground and the parts of a card were hard to
make out. The approved draft: the grid lies on a tray one step darker than the page; a card is
lighter than the tray, has a fine edge and a darker lower edge and stays a whole rounded shape; the
picture area of a sound or a film is near black so a waveform reads; each kind of asset has its own
tag colour; the chosen card's edge is the accent.

Every colour here comes from the current theme (``design.tray_colours`` and the theme's own role and
zone colours). The two pages share these painters so their cards cannot drift apart.
"""
from __future__ import annotations

import colorsys
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen

from ..design.tray_colours import TrayColours, tray_colours
from ..design.ui_theme import ThemeDefinition, blend_hex, contrast_ratio, theme_definition

CARD_RADIUS, PICTURE_RADIUS = 10, 7
LIP = 2                    # how far a card's darker lower edge shows under it
TRAY_RADIUS, TRAY_PADDING = 12, 3
WHITE, DARK_INK = '#ffffff', '#1a1412'
KINDS = ('sfx', 'bgm', 'video', 'sticker', 'green', 'image')
# The hue a kind falls back to when a theme gives two kinds the same colour (兔白 themes are all
# purples and pinks): the hues of the draft's own palette.
KIND_HUES = {'sfx': 187, 'bgm': 290, 'video': 217, 'sticker': 50, 'green': 125, 'image': 28}
# Kinds whose picture area is the near-black ground: a waveform or a film frame. Stills keep a light
# plate, since a sticker's dark outline would vanish on black.
DARK_PLATE = ('sfx', 'bgm', 'video', 'green', 'audio')


@dataclass(frozen=True)
class KindTint:
    fill: str        # the tag
    text: str        # the tag's words
    wave: str        # a waveform of this kind on the dark picture ground


def _hls(colour):
    value = QColor(colour)
    hue, light, strength = colorsys.rgb_to_hls(value.redF(), value.greenF(), value.blueF())
    return hue * 360, light, strength


def _from_hls(hue, light, strength):
    red, green, blue = colorsys.hls_to_rgb((hue % 360) / 360, light, strength)
    return QColor.fromRgbF(red, green, blue).name()


def _together(first, second):
    """Two tag colours a glance cannot tell apart."""
    (hue_a, light_a, strength_a), (hue_b, light_b, strength_b) = _hls(first), _hls(second)
    if min(strength_a, strength_b) < .12:                      # a grey has no hue to differ by
        return max(strength_a, strength_b) < .12 and abs(light_a - light_b) < .2
    turn = abs(hue_a - hue_b) % 360
    return min(turn, 360 - turn) < 26 and abs(light_a - light_b) < .22


def _tokens(theme):
    # A picture, the plainest kind, takes a quiet ink grey: every warm token sits too near the accent,
    # which already marks 已使用 and the chosen card.
    return {'sfx': theme.zone_colors['content'], 'bgm': theme.zone_colors['ai'],
            'video': theme.role_colors['primary'], 'sticker': theme.role_colors['review'],
            'green': theme.success, 'image': blend_hex(theme.text, theme.app_background, .38)}


def _tints(theme: ThemeDefinition) -> dict:
    chosen = {}
    for kind, token in _tokens(theme).items():
        colour = QColor(token).name()
        if any(_together(colour, other) for other in chosen.values()):
            # The theme's own strength and lightness, on this kind's own hue.
            _, light, strength = _hls(colour)
            hue, strength = KIND_HUES[kind], min(.62, max(.32, strength))
            for _step in range(10):
                colour = _from_hls(hue, light, strength)
                if not any(_together(colour, other) for other in chosen.values()):
                    break
                hue += 36
        chosen[kind] = colour
    tints = {}
    for kind, fill in chosen.items():
        white, dark = contrast_ratio(WHITE, fill), contrast_ratio(DARK_INK, fill)
        text = WHITE if white >= 3.2 and white >= .65 * dark else DARK_INK
        tints[kind] = KindTint(fill, text, blend_hex(fill, WHITE, .45 if theme.is_light else .25))
    tints['audio'] = tints['sfx']            # the 素材 page calls every sound 音频
    return tints


@lru_cache(maxsize=64)
def _cached_tints(key, _tokens_now):
    return _tints(theme_definition(key))


def kind_tints(theme: ThemeDefinition | None = None) -> dict:
    """Tag, text and waveform colour of each kind of asset in ``theme`` (the current one when omitted)."""
    if theme is None:
        from ..design.theme_manager import theme_key
        theme = theme_definition(theme_key())
    return _cached_tints(theme.key, (tuple(_tokens(theme).values()), theme.is_light))


def plate_colour(kind, colours: TrayColours, theme: ThemeDefinition) -> str:
    """The ground of a card's picture area."""
    return colours.picture if kind in DARK_PLATE else theme.input_surface


def plate_ink(kind, colours: TrayColours, theme: ThemeDefinition) -> str:
    """Quiet words on the picture area (加载中, 文件缺失)."""
    return blend_hex(colours.picture, WHITE, .6) if kind in DARK_PLATE else theme.text_muted


def paint_card(painter, rect, colours: TrayColours, *, selected=False, hovered=False, radius=CARD_RADIUS):
    """The card under its picture and words: the darker lower edge, the face, the fine line round it.

    ``rect`` is the face. The lower edge shows ``LIP`` px under it and the chosen card's accent edge
    1.5 px round it, so a caller keeps 3 px free on every side."""
    face = QRectF(rect)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    if selected:
        painter.setBrush(QColor(colours.accent_deep))
        painter.drawRoundedRect(face.adjusted(-1.5, 0, 1.5, 1.5).translated(0, 1.5), radius + 1.5, radius + 1.5)
        painter.setBrush(QColor(colours.card))
        painter.setPen(QPen(QColor(colours.accent), 2))
        painter.drawRoundedRect(face.adjusted(-.5, -.5, .5, .5), radius + .5, radius + .5)
    else:
        painter.setBrush(QColor(colours.lip))
        painter.drawRoundedRect(face.translated(0, LIP), radius, radius)
        painter.setBrush(QColor(colours.card))
        painter.setPen(QPen(QColor(colours.button_line if hovered else colours.card_line), 1))
        painter.drawRoundedRect(face.adjusted(.5, .5, -.5, -.5), radius - .5, radius - .5)
    painter.restore()


def card_edge(colours: TrayColours, *, selected=False, hovered=False) -> str:
    """The colour ``paint_card`` draws the card's edge in."""
    return colours.accent if selected else colours.button_line if hovered else colours.card_line


def picture_clip(thumb, radius=PICTURE_RADIUS):
    plate = QPainterPath()
    plate.addRoundedRect(QRectF(thumb), radius, radius)
    return plate


def name_font(base: QFont) -> QFont:
    """A card's name: the view's face, bold."""
    font = QFont(base)
    font.setBold(True)
    return font


def detail_font(base: QFont) -> QFont:
    """The grey line under the name, a little smaller than it."""
    font = QFont(base)
    size = base.pixelSize()
    if size > 0:
        font.setPixelSize(max(10, size - 1))
    elif base.pointSizeF() > 0:
        font.setPointSizeF(max(7., base.pointSizeF() - .75))
    font.setBold(False)
    return font


def tray_sheet(selector, colours: TrayColours | None = None) -> str:
    """Style sheet of a list view that is a tray: its floor one step darker than the page, a fine
    line round it, its cards painted by the delegate."""
    colours = colours or tray_colours()
    return (f'{selector} {{ background: {colours.ground}; border: 1px solid {colours.tray_line};'
            f' border-radius: {TRAY_RADIUS}px; padding: {TRAY_PADDING}px; outline: 0; }}'
            f' {selector}::item, {selector}::item:hover, {selector}::item:selected'
            ' { background: transparent; border: 0; }')
