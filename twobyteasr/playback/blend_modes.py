"""Blend modes: the ones Studio offers, in which groups and under which names, and how they are drawn.

The names are what a clip stores in ``effects['blendMode']``. The first six (normal, screen,
multiply, overlay, softLight, addition) are the ones every project saved before 2026-12-10 can hold;
the others were added then (user, 12-10: 「不透明度的这些叠加模式有点太少了」). They are a backward
compatible extension: an old project opens unchanged, and a mode this build does not know is read
as normal (``studio_project.normalize_clip_effects``), as before. ``screen`` keeps its stored name;
only its label became 「滤色」 (Photoshop's word).

How each painter draws them:

- QPainter has its own composition mode for normal, screen, multiply, overlay, soft light,
  addition (Plus), darken, lighten, colour dodge, colour burn, hard light, difference and
  exclusion. The paused preview, the playback thread, the colour snapshot and the export all paint
  with QPainter, so those modes are drawn by Qt, as the six always were.
- The rest (``COMPUTED``) Qt does not have. ``draw`` paints the layer alone into a picture the size of
  the area it covers, reads the frame under it, and blends the two with ``blend_arrays`` below:
  the W3C Compositing formulas on premultiplied 8-bit colour in display space, the layer's opacity
  applied the way Qt applies it (cut to 1/256 steps, then a fade between the frame and the blend).
  Every QPainter painter calls ``draw``, so preview and export cannot part ways.
- The 3D engine (``native/twobyte_engine``, ``shaders/layer.wgsl``) has every mode: Qt's integer
  formulas for Qt's modes, these same formulas for the rest. ``tests/test_gpu_engine.py`` compares it
  with ``draw`` mode by mode.

The formulas, with Cb the colour underneath and Cs the layer's (both 0–1, not premultiplied):

  darken min(Cb, Cs) · multiply Cb·Cs · colour burn 1 − min(1, (1 − Cb)/Cs) · linear burn
  max(0, Cb + Cs − 1) · darker colour: whichever of Cb, Cs has the lower Lum · lighten, screen,
  colour dodge min(1, Cb/(1 − Cs)), linear dodge (addition) min(1, Cb + Cs), lighter colour ·
  overlay, soft light, hard light · vivid light: burn with 2Cs below ½, dodge with 2Cs − 1 above ·
  linear light Cb + 2Cs − 1 · pin light: min(Cb, 2Cs) below ½, max(Cb, 2Cs − 1) above · hard mix:
  1 where Cb + Cs ≥ 1, else 0 · difference |Cb − Cs| · exclusion Cb + Cs − 2CbCs · subtract
  max(0, Cb − Cs) · divide min(1, Cb/Cs) · hue, saturation, colour, luminosity: W3C's SetLum /
  SetSat with Lum = 0.3 R + 0.59 G + 0.11 B.

Nothing here imports Qt or NumPy at import time: ``projects.studio_project`` reads the names.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

GROUPS = (
    ('normal',),
    ('darken', 'multiply', 'colorBurn', 'linearBurn', 'darkerColor'),
    ('lighten', 'screen', 'colorDodge', 'addition', 'lighterColor'),
    ('overlay', 'softLight', 'hardLight', 'vividLight', 'linearLight', 'pinLight', 'hardMix'),
    ('difference', 'exclusion', 'subtract', 'divide'),
    ('hue', 'saturation', 'color', 'luminosity'),
)
MODES = tuple(mode for group in GROUPS for mode in group)
LEGACY = ('normal', 'screen', 'multiply', 'overlay', 'softLight', 'addition')
LABELS = {
    'normal': '正常',
    'darken': '变暗', 'multiply': '正片叠底', 'colorBurn': '颜色加深', 'linearBurn': '线性加深', 'darkerColor': '深色',
    'lighten': '变亮', 'screen': '滤色', 'colorDodge': '颜色减淡', 'addition': '线性减淡（添加）', 'lighterColor': '浅色',
    'overlay': '叠加', 'softLight': '柔光', 'hardLight': '强光', 'vividLight': '亮光', 'linearLight': '线性光',
    'pinLight': '点光', 'hardMix': '实色混合',
    'difference': '差值', 'exclusion': '排除', 'subtract': '减去', 'divide': '划分',
    'hue': '色相', 'saturation': '饱和度', 'color': '颜色', 'luminosity': '明度',
}
# QPainter::CompositionMode_<name> for the modes Qt draws itself.
QT_COMPOSITION = {
    'normal': 'SourceOver', 'screen': 'Screen', 'multiply': 'Multiply', 'overlay': 'Overlay',
    'softLight': 'SoftLight', 'addition': 'Plus', 'darken': 'Darken', 'lighten': 'Lighten',
    'colorDodge': 'ColorDodge', 'colorBurn': 'ColorBurn', 'hardLight': 'HardLight',
    'difference': 'Difference', 'exclusion': 'Exclusion',
}
COMPUTED = tuple(mode for mode in MODES if mode not in QT_COMPOSITION)
_LUM_BGR = (0.11, 0.59, 0.3)        # W3C's Lum weights, for pixels in QImage's B, G, R order
_HARD_MIX_EDGE = 1 - 0.5 / 255      # Cb + Cs ≥ 1 for 8-bit values, safe from rounding either side
_TIE = 1e-5                         # darker / lighter colour: a closer Lum is a tie (keeps the frame)


def known(mode) -> str:
    """``mode`` when Studio knows it, else normal (what an unknown stored value has always meant)."""
    mode = str(mode or 'normal')
    return mode if mode in LABELS else 'normal'


_painter_modes = None


def painter_modes() -> dict:
    """{name: what ``draw`` takes}: a ``QPainter.CompositionMode`` for Qt's modes, the name for the others."""
    global _painter_modes
    if _painter_modes is None:
        from PySide6.QtGui import QPainter
        _painter_modes = {mode: getattr(QPainter.CompositionMode, 'CompositionMode_' + QT_COMPOSITION[mode])
                          if mode in QT_COMPOSITION else mode for mode in MODES}
    return dict(_painter_modes)


def qt_opacity(opacity: float) -> float:
    """A layer opacity as QPainter applies it: cut to whole 1/256 steps, then to 0–255, cutting again
    (0.37 is drawn at 93/255). The 3D engine does the same (``reference::quantised_opacity``)."""
    try:
        opacity = float(opacity)
    except (TypeError, ValueError):
        return 0.0
    if opacity != opacity:
        return 0.0
    steps = int(max(0.0, min(1.0, opacity)) * 256)
    return ((steps * 255) >> 8) / 255


# ---------------------------------------------------------------- the formulas (NumPy, 0–1 floats)

SEPARABLE = tuple(mode for mode in MODES if mode not in ('darkerColor', 'lighterColor', 'hue', 'saturation', 'color',
                                                          'luminosity'))
_LUT_CACHE: dict = {}               # (mode, opacity byte) -> 65536 results for opaque pixels, B·256 + S
_CHUNK_ROWS = 32
_PARALLEL_PIXELS = 160_000
_pool = None


def _lum(c):
    return c[..., 0:1] * _LUM_BGR[0] + c[..., 1:2] * _LUM_BGR[1] + c[..., 2:3] * _LUM_BGR[2]


def _divide(top, bottom, where_zero):
    import numpy as np
    safe = np.where(bottom > 0, bottom, 1)
    return np.where(bottom > 0, top / safe, where_zero)


def _low(c):
    import numpy as np
    return np.minimum(np.minimum(c[..., 0:1], c[..., 1:2]), c[..., 2:3])


def _high(c):
    import numpy as np
    return np.maximum(np.maximum(c[..., 0:1], c[..., 1:2]), c[..., 2:3])


def _burn(b, s):
    import numpy as np
    return np.where(b >= 1, 1, np.where(s <= 0, 0, 1 - np.minimum(1, _divide(1 - b, s, 1))))


def _dodge(b, s):
    import numpy as np
    return np.where(b <= 0, 0, np.where(s >= 1, 1, np.minimum(1, _divide(b, 1 - s, 1))))


def _soft_light(b, s):
    import numpy as np
    d = np.where(b <= 0.25, ((16 * b - 12) * b + 4) * b, np.sqrt(b))
    return np.where(s <= 0.5, b - (1 - 2 * s) * b * (1 - b), b + (2 * s - 1) * (d - b))


def _separable(mode, b, s):
    """B(Cb, Cs) channel by channel."""
    import numpy as np
    if mode == 'normal':
        return s
    if mode == 'darken':
        return np.minimum(b, s)
    if mode == 'multiply':
        return b * s
    if mode == 'colorBurn':
        return _burn(b, s)
    if mode == 'linearBurn':
        return np.maximum(0, b + s - 1)
    if mode == 'lighten':
        return np.maximum(b, s)
    if mode == 'screen':
        return b + s - b * s
    if mode == 'colorDodge':
        return _dodge(b, s)
    if mode == 'addition':
        return np.minimum(1, b + s)
    if mode == 'overlay':
        return np.where(b <= 0.5, 2 * s * b, 1 - 2 * (1 - s) * (1 - b))
    if mode == 'softLight':
        return _soft_light(b, s)
    if mode == 'hardLight':
        return np.where(s <= 0.5, 2 * s * b, 1 - 2 * (1 - s) * (1 - b))
    if mode == 'vividLight':
        return np.where(s <= 0.5, _burn(b, 2 * s), _dodge(b, 2 * s - 1))
    if mode == 'linearLight':
        return np.clip(b + 2 * s - 1, 0, 1)
    if mode == 'pinLight':
        return np.where(s <= 0.5, np.minimum(b, 2 * s), np.maximum(b, 2 * s - 1))
    if mode == 'hardMix':
        return np.where(b + s >= _HARD_MIX_EDGE, 1.0, 0.0).astype(b.dtype)
    if mode == 'difference':
        return np.abs(b - s)
    if mode == 'exclusion':
        return b + s - 2 * b * s
    if mode == 'subtract':
        return np.maximum(0, b - s)
    if mode == 'divide':
        return np.where(s <= 0, np.where(b > 0, 1.0, 0.0), np.minimum(1, _divide(b, s, 1))).astype(b.dtype)
    raise ValueError(f'unknown blend mode {mode!r}')


def _whole_colour(mode, b, s):
    """B(Cb, Cs) for the modes that work on the colour as a whole (``b``, ``s``: (..., 3), B, G, R).

    Hue, saturation, colour and luminosity are W3C's SetLum(SetSat(...)) and ClipColor, written as
    ``target + (X − Lum(X))·g`` with one number ``g`` a pixel: SetSat scales X − min(X), SetLum moves
    it to the target Lum, and ClipColor scales it about that Lum until it fits in 0–1."""
    import numpy as np
    lum_b, lum_s = _lum(b), _lum(s)
    if mode == 'darkerColor':
        return np.where(lum_s < lum_b - _TIE, s, b)
    if mode == 'lighterColor':
        return np.where(lum_s > lum_b + _TIE, s, b)
    if mode == 'color':
        x, lum_x, target, scale = s, lum_s, lum_b, 1
    elif mode == 'luminosity':
        x, lum_x, target, scale = b, lum_b, lum_s, 1
    elif mode == 'hue':
        x, lum_x, target = s, lum_s, lum_b
        scale = _divide(_high(b) - _low(b), _high(s) - _low(s), 0)
    elif mode == 'saturation':
        x, lum_x, target = b, lum_b, lum_b
        scale = _divide(_high(s) - _low(s), _high(b) - _low(b), 0)
    else:
        raise ValueError(f'unknown blend mode {mode!r}')
    low = target + (_low(x) - lum_x) * scale
    high = target + (_high(x) - lum_x) * scale
    first = np.where(low < 0, _divide(target, target - low, 1), 1)
    high = target + (high - target) * first
    second = np.where(high > 1, _divide(1 - target, high - target, 1), 1)
    return target + (x - lum_x) * (scale * first * second)


def _formula(mode, b, s):
    return (_separable if mode in SEPARABLE else _whole_colour)(mode, b, s)


def _general(under, over, mode, amount):
    """The compositing formula on any pixels: (..., 4) premultiplied B, G, R, A bytes in, the same out."""
    import numpy as np
    d = under.astype(np.float32) * np.float32(1 / 255)
    s = over.astype(np.float32) * np.float32(1 / 255)
    da, sa = d[..., 3:], s[..., 3:]
    b = np.clip(_divide(d[..., :3], da, 0), 0, 1)
    c = np.clip(_divide(s[..., :3], sa, 0), 0, 1)
    mixed = np.clip(_formula(mode, b, c), 0, 1)
    colour = s[..., :3] * (1 - da) + d[..., :3] * (1 - sa) + sa * da * mixed
    out = np.concatenate([colour, sa + da - sa * da], -1)
    if amount < 1:
        out = d + (out - d) * np.float32(max(0.0, amount))
    return np.clip(np.rint(out * 255), 0, 255).astype(np.uint8)


def _table(mode, amount):
    """``_general`` for every pair of opaque channel values: [B·256 + S] -> result byte."""
    import numpy as np
    key = (mode, round(amount * 255))
    found = _LUT_CACHE.get(key)
    if found is None:
        values = np.arange(256, dtype=np.uint8)
        grid = np.full((256, 256, 4), 255, np.uint8)
        under, over = grid.copy(), grid.copy()
        under[..., :3] = values[:, None, None]
        over[..., :3] = values[None, :, None]
        found = np.ascontiguousarray(_general(under, over, mode, amount)[..., 0]).reshape(-1)
        if len(_LUT_CACHE) > 64:
            _LUT_CACHE.clear()
        _LUT_CACHE[key] = found
    return found


def _opaque(under, over, mode, amount):
    """``_general`` where both pixels are opaque (the usual case: video over video), faster."""
    import numpy as np
    if mode in SEPARABLE:
        # All four bytes at once (contiguous is faster than skipping alpha); alpha is set after.
        index = under.astype(np.uint16)
        index <<= 8
        index |= over
        out = _table(mode, amount).take(index)
        out[..., 3] = 255
        return out
    d = under[..., :3].astype(np.float32) * np.float32(1 / 255)
    s = over[..., :3].astype(np.float32) * np.float32(1 / 255)
    mixed = np.clip(_whole_colour(mode, d, s), 0, 1)
    if amount < 1:
        mixed = d + (mixed - d) * np.float32(max(0.0, amount))
    out = np.empty_like(under)
    out[..., :3] = np.clip(np.rint(mixed * 255), 0, 255)
    out[..., 3] = 255
    return out


def _blend_rows(under, over, mode, amount):
    import numpy as np
    shown = over[..., 3] > 0
    if not shown.any():
        return under.copy()
    opaque = shown & (over[..., 3] == 255) & (under[..., 3] == 255)
    if opaque.all():
        return _opaque(under, over, mode, amount)
    out = under.copy()
    if opaque.any():
        out[opaque] = _opaque(under[opaque], over[opaque], mode, amount)
    rest = shown & ~opaque
    if rest.any():
        out[rest] = _general(under[rest], over[rest], mode, amount)
    return out


def blend_arrays(under, over, mode: str, amount: float = 1.0):
    """``over`` blended onto ``under`` with ``mode``; both premultiplied 8-bit B, G, R, A arrays of one
    shape (rows, columns, 4) (``QImage.Format_ARGB32_Premultiplied`` bytes). ``amount`` (0–1) fades
    between ``under`` and the blend: the layer's opacity, already cut as QPainter cuts it
    (``qt_opacity``). Large pictures are done in bands of rows on a few threads (NumPy lets go of
    the interpreter lock while it computes); each band gives the same bytes as the whole would."""
    import os
    import numpy as np
    if mode not in LABELS:
        raise ValueError(f'unknown blend mode {mode!r}')
    rows = under.shape[0]
    if under.ndim != 3 or under.shape[0] * under.shape[1] < _PARALLEL_PIXELS or rows <= _CHUNK_ROWS:
        return _blend_rows(under, over, mode, amount)
    global _pool
    if _pool is None:
        from ..system.idle_pool import IdlePool
        _pool = IdlePool(max(1, min(8, (os.cpu_count() or 2) - 1)), thread_name_prefix='blend-mode')
    out = np.empty_like(under)

    def band(start):
        stop = min(rows, start + _CHUNK_ROWS)
        out[start:stop] = _blend_rows(under[start:stop], over[start:stop], mode, amount)
    list(_pool.map(band, range(0, rows, _CHUNK_ROWS)))
    return out


# ---------------------------------------------------------------- drawing through a QPainter

def draw(painter, target, image, mode) -> None:
    """``painter.drawImage(target, image)`` under ``mode``: a ``QPainter.CompositionMode`` or a name
    from ``MODES``. Uses the painter's transform, opacity and render hints, as ``drawImage`` would;
    callers keep wrapping it in ``save`` / ``restore`` as they did around ``setCompositionMode``."""
    from PySide6.QtGui import QPainter
    if isinstance(mode, str):
        name = mode
        painter_modes()
        mode = _painter_modes.get(name, QPainter.CompositionMode.CompositionMode_SourceOver)
        if isinstance(mode, str):
            _draw_computed(painter, target, image, name)
            return
    painter.setCompositionMode(mode)
    painter.drawImage(target, image)


_warned = set()


def _draw_computed(painter, target, image, mode) -> None:
    """A mode Qt has not got: the layer alone into a picture of the area it covers, the frame under it
    read back, the two blended (``blend_arrays``) and the result put back with ``Source``."""
    import numpy as np
    from PySide6.QtCore import QPoint, QRectF
    from PySide6.QtGui import QImage, QPainter, QTransform
    device = painter.device()
    premultiplied = QImage.Format.Format_ARGB32_Premultiplied
    if not isinstance(device, QImage):
        # Every Studio painter draws into a QImage; anything else gets the layer drawn plainly, once said.
        if mode not in _warned:
            _warned.add(mode)
            log.warning('blend mode %s needs a picture to read under it; drawn as normal on %s', mode,
                        type(device).__name__)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.drawImage(target, image)
        return
    transform = painter.transform()
    rect = target if isinstance(target, QRectF) else QRectF(target)
    area = transform.mapRect(rect).toAlignedRect().intersected(device.rect())
    if painter.hasClipping():
        area = area.intersected(transform.mapRect(painter.clipBoundingRect()).toAlignedRect())
    amount = qt_opacity(painter.opacity())
    if area.isEmpty() or amount <= 0 or image.isNull():
        return
    layer = QImage(area.size(), premultiplied)
    layer.fill(0)
    brush = QPainter(layer)
    brush.setRenderHints(painter.renderHints())
    brush.setTransform(transform * QTransform.fromTranslate(-area.x(), -area.y()))
    brush.drawImage(rect, image)
    brush.end()
    under = device.copy(area)
    if under.format() != premultiplied:
        under = under.convertToFormat(premultiplied)
    width, height = area.width(), area.height()

    def pixels(picture):
        return np.frombuffer(picture.constBits(), np.uint8).reshape(height, picture.bytesPerLine())[:, :width * 4] \
            .reshape(height, width, 4)
    over = pixels(layer)
    drawn = over[..., 3] > 0
    if not drawn.any():
        return
    result = pixels(under).copy()
    rows = np.flatnonzero(drawn.any(1))
    columns = np.flatnonzero(drawn.any(0))
    top, bottom, left, right = rows[0], rows[-1] + 1, columns[0], columns[-1] + 1
    result[top:bottom, left:right] = blend_arrays(result[top:bottom, left:right], over[top:bottom, left:right],
                                                  mode, amount)
    blended = QImage(result.data, width, height, width * 4, premultiplied)
    painter.save()
    try:
        painter.resetTransform()
        painter.setOpacity(1.0)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.drawImage(QPoint(area.x(), area.y()), blended)
    finally:
        painter.restore()
