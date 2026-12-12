"""Pictures of what each Looks tool does, for the 加工具 page: a vignette is a frame with dark corners, a colour fringe
is a red and a blue edge, and so on, instead of the tool on the user's frame (which hardly shows on a small picture).

Same way as ``looks_icons``: SVG bodies in a 56 x 40 box, drawn by ``QSvgRenderer`` at the size and pixel ratio
asked for; ``{c}`` is the stage's colour, ``{g}`` the dark tile under the drawing (the theme's media colour, so the
light parts read in every theme). Gradients and plain shapes only.
"""
from __future__ import annotations

import colorsys
import math
import random
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap

WIDTH, HEIGHT = 56, 40
_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 56 40" fill="none" stroke-linecap="round" '
        'stroke-linejoin="round">{body}</svg>')
CREAM = '#fff3d6'           # a highlight
LIGHT = '#f1ebdc'           # white light, a line on the dark tile
HUES = ('#e8615a', '#e9b65b', '#69cf9b', '#5cc8d6', '#6f8ff0', '#c77ddb')
SKIN = ('#f6dcc8', '#ebc3a4', '#d9a27c', '#b97f5a', '#8c5a3c')
FRAME = '<rect x="6" y="5" width="44" height="30" rx="4" stroke="{c}" stroke-opacity=".55" stroke-width="1.4"/>'


def _wedges(cx, cy, r, colours, opacity=1., skip=()):
    out, step = [], 360/len(colours)
    for index, colour in enumerate(colours):
        if index in skip:
            continue
        a0, a1 = math.radians(index*step-90), math.radians((index+1)*step-90)
        out.append(f'<path d="M{cx} {cy}L{cx+r*math.cos(a0):.2f} {cy+r*math.sin(a0):.2f}A{r} {r} 0 0 1 '
                   f'{cx+r*math.cos(a1):.2f} {cy+r*math.sin(a1):.2f}Z" fill="{colour}" fill-opacity="{opacity}"/>')
    return ''.join(out)


def _rays(cx, cy, r0, r1, count=8):
    return ''.join(f'M{cx+r0*math.cos(a):.2f} {cy+r0*math.sin(a):.2f}L{cx+r1*math.cos(a):.2f} {cy+r1*math.sin(a):.2f}'
                   for a in (math.tau*i/count for i in range(count)))


def _dots(count, x0, y0, x1, y1, seed=7, big=1.25):
    rng = random.Random(seed)
    return ''.join(f'<circle cx="{rng.uniform(x0, x1):.1f}" cy="{rng.uniform(y0, y1):.1f}" r="{rng.uniform(.55, big):.2f}" '
                   f'fill="{{c}}" fill-opacity="{rng.uniform(.45, 1):.2f}"/>' for _ in range(count))


def _hsl(hue, saturation, lightness):
    red, green, blue = colorsys.hls_to_rgb(hue/360, lightness, saturation)
    return '#{:02x}{:02x}{:02x}'.format(*(round(part*255) for part in (red, green, blue)))


def _bust(cx, top, scale=1.):
    """A head-and-shoulders silhouette: (head centre y, head radius, shoulders path) around ``cx``."""
    r = 6.2*scale
    head_y = top+r
    neck = head_y+r+3.9*scale
    half, drop = 13.5*scale, 11.2*scale
    shoulders = (f'M{cx-half:.2f} {neck+drop:.2f}c{.9*scale:.2f} {-7.2*scale:.2f} {5.6*scale:.2f} {-drop:.2f} {half:.2f} {-drop:.2f}'
                 f's{12.6*scale:.2f} {4*scale:.2f} {half:.2f} {drop:.2f}z')
    return head_y, r, neck, half, drop, shoulders


def _primary_before_after():
    """主体校正: the same subject dim and cold, then corrected."""
    out = []
    for cx, fill, opacity in ((14, '#7d8fb8', .55), (42, '{c}', 1.)):
        head_y, r, _neck, _half, _drop, shoulders = _bust(cx, 10.5, .78)
        out.append(f'<circle cx="{cx}" cy="{head_y:.2f}" r="{r:.2f}" fill="{fill}" fill-opacity="{opacity}"/>'
                   f'<path d="{shoulders}" fill="{fill}" fill-opacity="{opacity}"/>')
    out.append('<path d="M25.5 21h5M28.5 18l2.5 3-2.5 3" stroke="' + LIGHT + '" stroke-opacity=".75" stroke-width="1.5"/>')
    out.append(f'<circle cx="50.5" cy="6.5" r="2.3" fill="{{c}}"/><path d="{_rays(50.5, 6.5, 3.8, 5.4)}" stroke="{{c}}" stroke-width="1.1"/>')
    return ''.join(out)


_FACE = ('<defs><radialGradient id="f" cx=".4" cy=".36" r=".72"><stop offset="0" stop-color="#f6d9c2"/>'
         '<stop offset="1" stop-color="#d49a73"/></radialGradient></defs>')


def _skin_below():
    """肤色: a plain face over a row of five skin tones, the middle one chosen."""
    swatches = ''.join(f'<circle cx="{x}" cy="33.5" r="2.9" fill="{colour}"/>' for x, colour in zip((11, 19.5, 28, 36.5, 45), SKIN))
    return (_FACE+'<ellipse cx="28" cy="14" rx="8" ry="10" fill="url(#f)" stroke="{c}" stroke-width="1.4"/>'
            + swatches+'<circle cx="28" cy="33.5" r="4.9" stroke="{c}" stroke-width="1.4"/>')


_PEN = ('<g transform="translate(31 3) scale(1.02)"><path d="M14.5 5.5l4 4M7 17l-2 2M6 13l7.5-7.5 4 4L10 17l-4 1z" '
        'stroke="{c}" stroke-width="1.7" fill="{g}"/></g>')

BODIES = {
    'object': ('<path d="M6 11V5h6M44 5h6v6M50 29v6h-6M12 35H6v-6" stroke="{c}" stroke-opacity=".6" stroke-width="1.4"/>'
               '<circle cx="28" cy="14.5" r="5.5" fill="{c}" fill-opacity=".5" stroke="{c}" stroke-width="1.5" stroke-dasharray="2.4 2.2"/>'
               '<path d="M15.5 35c1-7.5 5.5-11 12.5-11s11.5 3.5 12.5 11z" fill="{c}" fill-opacity=".5" stroke="{c}" stroke-width="1.5" '
               'stroke-dasharray="2.4 2.2"/>'),
    'radial': ('<rect x="6" y="5" width="44" height="30" rx="4" fill="{c}" fill-opacity=".1" stroke="{c}" stroke-opacity=".55" '
               'stroke-width="1.4"/><ellipse cx="28" cy="20" rx="15" ry="10" fill="{c}" fill-opacity=".55" stroke="{c}" stroke-width="1.5" '
               'stroke-dasharray="3 2.4"/><circle cx="28" cy="20" r="1.7" fill="{g}"/>'),
    'gradient': ('<defs><linearGradient id="a" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{c}" stop-opacity=".9"/>'
                 '<stop offset=".72" stop-color="{c}" stop-opacity="0"/></linearGradient></defs>'
                 '<rect x="6" y="5" width="44" height="30" rx="4" fill="url(#a)" stroke="{c}" stroke-opacity=".55" stroke-width="1.4"/>'
                 '<path d="M6 26h44" stroke="{c}" stroke-width="1.2" stroke-dasharray="3 3"/>'),
    'qualifier': _wedges(21, 21, 14, HUES, .3, skip=(4,))+_wedges(22.2, 19.3, 16, HUES, 1., skip=(0, 1, 2, 3, 5))+_PEN,
    'aberration': ('<rect x="4.5" y="6" width="41" height="28" rx="4" stroke="#ff6b6b" stroke-width="1.5"/>'
                   '<rect x="10.5" y="6" width="41" height="28" rx="4" stroke="#6bc7ff" stroke-width="1.5"/>'
                   f'<rect x="7.5" y="6" width="41" height="28" rx="4" stroke="{LIGHT}" stroke-width="1.5"/>'
                   '<circle cx="26.8" cy="20" r="6" stroke="#ff6b6b" stroke-width="1.4"/>'
                   '<circle cx="29.2" cy="20" r="6" stroke="#6bc7ff" stroke-width="1.4"/>'
                   f'<circle cx="28" cy="20" r="6" stroke="{LIGHT}" stroke-width="1.4"/>'),
    'diffusion': ('<defs><radialGradient id="a"><stop offset="0" stop-color="{c}" stop-opacity=".95"/>'
                  '<stop offset=".3" stop-color="{c}" stop-opacity=".6"/><stop offset="1" stop-color="{c}" stop-opacity="0"/>'
                  '</radialGradient></defs><circle cx="28" cy="20" r="18" fill="url(#a)"/>'
                  '<circle cx="28" cy="20" r="17" stroke="{c}" stroke-opacity=".5" stroke-width="1.2" stroke-dasharray="1.5 3"/>'
                  f'<circle cx="28" cy="20" r="4.5" fill="{CREAM}"/>'),
    'bloom': ('<defs><radialGradient id="a"><stop offset="0" stop-color="{c}" stop-opacity=".9"/>'
              '<stop offset="1" stop-color="{c}" stop-opacity="0"/></radialGradient></defs><circle cx="28" cy="20" r="13" fill="url(#a)"/>'
              f'<path d="{_rays(28, 20, 10.5, 15.5)}" stroke="{{c}}" stroke-width="1.6"/><circle cx="28" cy="20" r="4.5" fill="{CREAM}"/>'),
    'anamorphic': ('<defs><linearGradient id="a" x1="0" x2="1"><stop offset="0" stop-color="#7fb6ff" stop-opacity="0"/>'
                   '<stop offset=".5" stop-color="#cfe6ff"/><stop offset="1" stop-color="#7fb6ff" stop-opacity="0"/></linearGradient>'
                   '<radialGradient id="b"><stop offset="0" stop-color="#9fcaff" stop-opacity=".8"/>'
                   '<stop offset="1" stop-color="#9fcaff" stop-opacity="0"/></radialGradient></defs>'
                   + FRAME+'<circle cx="28" cy="20" r="8" fill="url(#b)"/>'
                   f'<rect x="1" y="18.2" width="54" height="3.6" rx="1.8" fill="url(#a)"/><circle cx="28" cy="20" r="3.2" fill="{CREAM}"/>'),
    'vignette': ('<defs><radialGradient id="a" cx=".5" cy=".5" r=".68"><stop offset=".3" stop-color="{c}" stop-opacity=".9"/>'
                 '<stop offset="1" stop-color="#0b0a09"/></radialGradient></defs>'
                 '<rect x="6" y="5" width="44" height="30" rx="4" fill="url(#a)" stroke="{c}" stroke-opacity=".6" stroke-width="1.4"/>'),
    'grade': (_wedges(28, 20, 14, [_hsl(index*30, .72, .62) for index in range(12)])
              + '<circle cx="28" cy="20" r="14" stroke="{g}" stroke-width="1.2"/>'
              '<circle cx="28" cy="20" r="4.2" fill="#f4efe2" fill-opacity=".9"/><path d="M28 20l5.5-4.5" stroke="{g}" stroke-width="1.3"/>'
              '<circle cx="34" cy="15" r="2.6" fill="#ffffff" stroke="{g}" stroke-width="1.3"/>'),
    'print': ('<rect x="5" y="5" width="46" height="30" rx="3" stroke="{c}" stroke-width="1.5" fill="{c}" fill-opacity=".1"/>'
              + ''.join(f'<rect x="{9+index*6.2:.1f}" y="{y}" width="3.4" height="2.4" rx=".7" fill="{{c}}"/>'
                        for y in (7.2, 30.4) for index in range(7))
              + '<path d="M12 26.5c9 0 12-13 32-13" stroke="{c}" stroke-width="2"/>'
              '<path d="M12 26.5L44 13.5" stroke="{c}" stroke-opacity=".4" stroke-width="1" stroke-dasharray="2 2.5"/>'),
    'lut': ('<path d="M28 4l14 7.5-14 7.5-14-7.5z" fill="#69cf9b" fill-opacity=".6"/>'
            '<path d="M14 11.5l14 7.5v17l-14-7.5z" fill="#e8615a" fill-opacity=".6"/>'
            '<path d="M42 11.5l-14 7.5v17l14-7.5z" fill="#6f8ff0" fill-opacity=".6"/>'
            '<path d="M28 4l14 7.5v17L28 36l-14-7.5v-17zM14 11.5l14 7.5 14-7.5M28 19v17" stroke="{c}" stroke-width="1.5"/>'
            '<path d="M21 7.8l14 7.5M35 7.8l-14 7.5M14 20l14 7.5 14-7.5M21 15.3v17M35 15.3v17" stroke="{c}" stroke-opacity=".4" '
            'stroke-width=".9"/>'),
    'halation': ('<rect x="20" y="9" width="16" height="22" rx="3" stroke="#ff7a59" stroke-opacity=".22" stroke-width="11"/>'
                 '<rect x="20" y="9" width="16" height="22" rx="3" stroke="#ff7a59" stroke-opacity=".5" stroke-width="5.5"/>'
                 f'<rect x="20" y="9" width="16" height="22" rx="3" fill="{CREAM}" stroke="#ff8f6b" stroke-width="1.6"/>'),
    'clarity': ('<defs><radialGradient id="a" gradientUnits="userSpaceOnUse" cx="28" cy="20" r="16">'
                '<stop offset=".25" stop-color="{c}" stop-opacity=".85"/><stop offset="1" stop-color="{c}" stop-opacity="0"/>'
                '</radialGradient></defs><path d="M28 4A16 16 0 0 0 28 36Z" fill="url(#a)"/>'
                f'<path d="M28 8.5A11.5 11.5 0 0 1 28 31.5Z" fill="{{c}}" stroke="{LIGHT}" stroke-width="1.4"/>'
                f'<path d="M28 3v34" stroke="{LIGHT}" stroke-opacity=".75" stroke-width="1.1" stroke-dasharray="2.2 2.2"/>'),
    'leak': ('<defs><linearGradient id="a" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffc15a"/>'
             '<stop offset=".4" stop-color="#ff7a3a" stop-opacity=".55"/><stop offset=".78" stop-color="#ff7a3a" stop-opacity="0"/>'
             '</linearGradient></defs>'
             '<rect x="6" y="5" width="44" height="30" rx="4" fill="url(#a)" stroke="{c}" stroke-opacity=".6" stroke-width="1.4"/>'),
    'fade': ('<path d="M10 5v29.5h38" stroke="{c}" stroke-opacity=".5" stroke-width="1.4"/>'
             '<path d="M10 34.5L46 7" stroke="{c}" stroke-opacity=".45" stroke-width="1.1" stroke-dasharray="2.2 2.6"/>'
             '<path d="M10 25c12-1.5 22-8 36-12" stroke="{c}" stroke-width="2.1"/>'
             f'<path d="M10 33v-5.5M8 29.5l2-2.2 2 2.2" stroke="{LIGHT}" stroke-width="1.3"/><circle cx="10" cy="25" r="2.2" fill="{{c}}"/>'),
    'grain': ('<rect x="6" y="5" width="44" height="30" rx="4" fill="{c}" fill-opacity=".1" stroke="{c}" stroke-opacity=".55" '
              'stroke-width="1.4"/>'+_dots(58, 9, 8, 47, 32)),
}
BODIES = {'primary': _primary_before_after(), 'skin': _skin_below(), **BODIES}
TOOLS = tuple(BODIES)


def pictogram_svg(tool, colour, ground):
    """The SVG document of ``tool``'s drawing in ``colour`` over a tile of ``ground``."""
    return _SVG.format(body=BODIES[tool].replace('{c}', colour).replace('{g}', ground))


@lru_cache(maxsize=256)
def _raster(tool, colour, ground, width, height):
    from PySide6.QtSvg import QSvgRenderer
    pixmap = QPixmap(max(1, width), max(1, height))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(pictogram_svg(tool, colour, ground).encode('utf-8'))).render(painter, QRectF(0, 0, width, height))
    painter.end()
    return pixmap


def pictogram(tool, colour, ground, width=WIDTH, height=HEIGHT, ratio=1.):
    """``tool``'s drawing, ``width`` x ``height`` logical pixels at ``ratio`` device pixels each."""
    ratio = max(1., float(ratio))
    pixmap = QPixmap(_raster(tool, str(colour), str(ground), round(width*ratio), round(height*ratio)))
    pixmap.setDevicePixelRatio(ratio)
    return pixmap
