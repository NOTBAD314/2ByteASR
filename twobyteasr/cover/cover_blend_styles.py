"""Cover blend operators and non-destructive glyph mask effects (document pixels)."""
from __future__ import annotations

import math

from PIL import Image, ImageChops, ImageFilter
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QRadialGradient


BLENDS = {'normal': ('正常', 'SourceOver'), 'multiply': ('正片叠底', 'Multiply'),
          'screen': ('滤色', 'Screen'), 'overlay': ('叠加', 'Overlay'),
          'softlight': ('柔光', 'SoftLight'), 'hardlight': ('强光', 'HardLight'),
          'lighten': ('变亮', 'Lighten'), 'darken': ('变暗', 'Darken')}


def blend_mode(style):
    name = BLENDS.get(style.get('blend_mode'), BLENDS['normal'])[1]
    return getattr(QPainter.CompositionMode, 'CompositionMode_' + name)


def number(value, default=0, low=0, high=100):
    try:
        value = float(value)
        return max(low, min(high, value)) if math.isfinite(value) else default
    except (ValueError, TypeError):
        return default


def pil_image(image):
    rgba = image.convertToFormat(QImage.Format_RGBA8888)
    return Image.frombytes('RGBA', (rgba.width(), rgba.height()), bytes(rgba.constBits()))


def qt_image(image):
    rgba = image.convert('RGBA')
    return QImage(rgba.tobytes(), rgba.width, rgba.height, rgba.width * 4,
                  QImage.Format_RGBA8888).convertToFormat(QImage.Format_ARGB32_Premultiplied)


def _strokes(effects):
    return [stroke for stroke in effects.get('strokes', [])[:3] if isinstance(stroke, dict)]


def effect_padding(effects):
    radius = sum(number(stroke.get('width'), high=48) for stroke in _strokes(effects))
    shadow, glow = effects.get('shadow', {}), effects.get('glow', {})
    extent = max(number(glow.get('radius'), high=48)*3,
                 number(shadow.get('distance'), high=128) + number(shadow.get('spread'), high=48)
                 + number(shadow.get('blur'), high=48)*3)
    return math.ceil(radius + extent + abs(number(effects.get('arc'), low=-96, high=96)) + 4)


def _grow(mask, radius, shrink=False):
    """Separable square morphology, logarithmic passes even for a wide title border."""
    import numpy as np
    src = np.asarray(mask)
    op = np.minimum if shrink else np.maximum
    for axis in (0, 1):
        src = np.swapaxes(src, axis, 0)
        remaining, covered = round(radius), 0
        while remaining > 0:
            step = min(remaining, 2*covered + 1, src.shape[0])
            dst = src.copy()
            op(dst[step:], src[:-step], out=dst[step:])
            op(dst[:-step], src[step:], out=dst[:-step])
            src = dst
            covered += step
            remaining -= step
        src = np.swapaxes(src, axis, 0)
    return Image.fromarray(src)


def _warp(mask, effects):
    shear = math.tan(math.radians(number(effects.get('skew'), low=-35, high=35)))
    arc = number(effects.get('arc'), low=-96, high=96)
    bounds = mask.getbbox()
    if not bounds or not (shear or arc):
        return mask
    left, top, right, bottom = bounds
    mid = (left+right)/2
    def source(x, y):
        bend = arc * max(0, 1 - ((x-mid)/max(1, mid-left))**2)
        return x + shear*(y+bend-(top+bottom)/2), y+bend
    mesh = []
    for start in range(0, mask.width, 16):
        stop = min(start+16, mask.width)
        quad = sum((source(x, y) for x, y in ((start, 0), (start, mask.height),
                   (stop, mask.height), (stop, 0))), ())
        mesh.append(((start, 0, stop, mask.height), quad))
    return mask.transform(mask.size, Image.Transform.MESH, mesh, Image.Resampling.BICUBIC)


def _paint(mask, spec, bounds):
    color = QColor(spec.get('color', '#ffffff'))
    if spec.get('type') not in ('linear', 'radial'):
        plane = Image.new('RGBA', mask.size, color.getRgb())
    else:
        box = QRectF(bounds[0], bounds[1], max(1, bounds[2]-bounds[0]), max(1, bounds[3]-bounds[1]))
        if spec['type'] == 'radial':
            gradient = QRadialGradient(box.center(), max(1., math.hypot(box.width(), box.height())/2))
        else:
            angle = math.radians(number(spec.get('angle'), low=-360, high=360))
            unit = QPointF(math.cos(angle), math.sin(angle))
            half = (abs(unit.x()) * box.width() + abs(unit.y()) * box.height())/2
            gradient = QLinearGradient(box.center()-unit*half, box.center()+unit*half)
        gradient.setColorAt(0, color)
        gradient.setColorAt(1, QColor(spec.get('end', '#ffffff')))
        image = QImage(*mask.size, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        with QPainter(image) as painter:
            painter.fillRect(image.rect(), gradient)
        plane = pil_image(image)
    plane.putalpha(ImageChops.multiply(mask, plane.getchannel('A')))
    return plane


def style_glyphs(image, style, *, preserve_color=False):
    effects = style['effects']
    mask = _warp(pil_image(image).getchannel('A'), effects)
    box = mask.getbbox() or (0, 0, mask.width, mask.height)
    result = Image.new('RGBA', mask.size)
    shadow, glow = effects.get('shadow', {}), effects.get('glow', {})
    if shadow:
        alpha = _grow(mask, number(shadow.get('spread'), high=48))
        blur = number(shadow.get('blur'), high=48)
        if blur:
            alpha = alpha.filter(ImageFilter.GaussianBlur(blur))
        opacity = number(shadow.get('opacity', 1), 1, 0, 1)
        angle = math.radians(number(shadow.get('angle', 45), low=-360, high=360))
        distance = number(shadow.get('distance'), high=128)
        result.alpha_composite(_paint(alpha.point(lambda v: round(v*opacity)), shadow, box),
                               (round(math.cos(angle)*distance), round(math.sin(angle)*distance)))
    if glow:
        alpha = mask.filter(ImageFilter.GaussianBlur(number(glow.get('radius'), high=48)))
        strength = number(glow.get('strength', 1), 1, 0, 4)
        result.alpha_composite(_paint(alpha.point(lambda v: min(255, round(v*strength))), glow, box))
    outside = inside = 0
    outer_shells, inner_shells = [], []
    for stroke in _strokes(effects):
        width = round(number(stroke.get('width'), high=48))
        align = stroke.get('align', 'outer')
        inward = width if align == 'inner' else width//2 if align == 'center' else 0
        if width > inward:
            outside += width-inward
            outer_shells.append((_grow(mask, outside), stroke))
        if inward:
            inner_shells.append((ImageChops.subtract(_grow(mask, inside, True),
                                 _grow(mask, inside+inward, True)), stroke))
            inside += inward
    for shell, stroke in reversed(outer_shells):
        result.alpha_composite(_paint(shell, stroke, box))
    result.alpha_composite(pil_image(image) if preserve_color else
                           _paint(mask, effects.get('fill') or {'color': style.get('color', '#ffffff')}, box))
    for shell, stroke in inner_shells:
        result.alpha_composite(_paint(shell, stroke, box))
    return qt_image(result)


def style_photo(image,recipe,scale=1):
    from copy import deepcopy
    from .cover_document import MAX_PIXELS
    effects = deepcopy(recipe)
    for spec in [*effects.get('strokes',[]),effects.get('glow',{}),effects.get('shadow',{})]:
        for key in ('width','radius','distance','spread','blur'):
            if key in spec:
                spec[key] *= scale
    pad = effect_padding(effects)
    width,height = image.width()+2*pad,image.height()+2*pad
    if width*height>MAX_PIXELS:
        raise ValueError('图层样式超出画布内存限制，请缩小素材或样式半径。')
    padded = QImage(width,height,QImage.Format_ARGB32_Premultiplied)
    padded.fill(Qt.transparent)
    with QPainter(padded) as painter:
        painter.drawImage(pad,pad,image)
    styled = style_glyphs(padded,{'effects':effects},preserve_color=True)
    styled.setText('cover-effect-pad',str(pad))
    return styled
