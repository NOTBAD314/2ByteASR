"""Premiere-style crop of one picture: four edges in percent, a soft edge, zoom to fill.

``clip.effects['crop'] = {left, right, top, bottom, feather, zoom_to_fill}``; the key is absent
on a clip that was never cropped, so older projects keep their bytes and their fast paths.

The picture keeps its decoded size: a crop only lowers alpha. Object masks, redaction boxes and
tracking all address source pixels, and a cut-down image would shift every one of them. Filling
the canvas is geometry, done once in ``video_compositor.layer_geometry`` for every painter.

Feather goes inwards and only on edges that are cut. Removing letterbox bars therefore leaves
the left and right sides alone, and nothing that was cut away shows through the soft edge.

Since 2026-12-10 the crop may also be an ellipse or a pen path, kept or cut out (optional keys
``shape``, ``path``, ``invert``; ``crop_shape`` draws them). A crop without them is the rectangle
and takes the code below exactly as before.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
import math

import numpy as np

KEY = 'crop'
EDGES = ('left', 'right', 'top', 'bottom')
DEFAULT = dict(left=0., right=0., top=0., bottom=0., feather=0., zoom_to_fill=False)
# Preview only, never stored: the shape is being edited on the canvas, so the whole picture shows
# (no 铺满) and what the shape cuts away is dimmed instead of hidden.
EDITING = 'cropEditing'
# Preview only, never stored: the crop is being dragged, so a shape's soft edge may be worked out
# on a smaller picture and enlarged (a little softer); the value written on release is exact.
DRAFT = 'cropDraft'
_LEAST = .01        # a picture cropped to nothing still needs a size to scale from


def _percent(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.
    return min(100., max(0., number)) if math.isfinite(number) else 0.


def normalized(raw):
    """All values made safe; ``raw`` may be anything a project file can hold. A rectangle gives the
    six values it always gave; ``shape`` / ``path`` / ``invert`` appear only when set."""
    raw = raw if isinstance(raw, dict) else {}
    result = {name: _percent(raw.get(name)) for name in (*EDGES, 'feather')}
    result['zoom_to_fill'] = bool(raw.get('zoom_to_fill'))
    shape = raw.get('shape')
    if shape == 'ellipse':
        result['shape'] = 'ellipse'
    elif shape == 'pen':
        from .crop_shape import clean_path, path_bounds
        path = clean_path(raw.get('path'))
        result.update(shape='pen', path=[list(item) for item in path])
        if len(path) >= 3:          # the four edges are the contour's box: 铺满 and the selection box use them
            left, top, right, bottom = path_bounds(path)
            result.update(left=round(left*100, 4), top=round(top*100, 4),
                          right=round((1-right)*100, 4), bottom=round((1-bottom)*100, 4))
    if raw.get('invert') is True:
        result['invert'] = True
    return result


def stored(raw):
    """What belongs in ``clip.effects``: None when the crop changes nothing."""
    value = normalized(raw)
    if value.get('shape') == 'pen' and len(value['path']) < 3:
        del value['shape'], value['path']           # a path still being drawn cuts nothing yet
    cut = any(value[name] for name in EDGES)
    if value.get('invert') and 'shape' not in value and not cut:
        del value['invert']                         # a hole as large as the picture: not a crop
    if 'shape' in value:
        return value
    return value if value['zoom_to_fill'] or cut else None


@dataclass(frozen=True)
class Crop:
    left: float
    top: float
    right: float        # position of the right cut, 0..1 from the left side
    bottom: float
    feather: float
    zoom: bool
    # 2026-12-10 shapes (crop_shape). left..bottom stay what is left of the picture (what 铺满
    # fills and the selection box hugs); ``outline`` is the shape's own box, the same unless inverted.
    shape: str = 'rect'
    path: tuple = ()
    invert: bool = False
    outline: tuple = ()
    ghost: bool = False     # dimmed instead of cut while it is edited on the canvas (EDITING)
    draft: bool = False     # being dragged (DRAFT): a shape's feather may be worked out smaller

    @property
    def span(self):
        return max(0., self.right - self.left), max(0., self.bottom - self.top)

    @property
    def shaped(self):
        """Not the plain rectangle: ``crop_shape`` draws it."""
        return self.shape != 'rect' or self.invert

    @property
    def cuts(self):
        return self.shaped or self.left > 0 or self.top > 0 or self.right < 1 or self.bottom < 1

    @property
    def soft(self):
        """Some of its pixels are only partly there (the canvas shows through)."""
        return self.cuts and (self.feather > 0 or self.shaped or self.ghost)


@lru_cache(maxsize=256)
def _crop(left, right, top, bottom, feather, zoom, shape='rect', path=(), invert=False):
    box = (left/100, top/100, max(left/100, 1-right/100), max(top/100, 1-bottom/100))
    if invert:
        return Crop(0., 0., 1., 1., feather/100, zoom, shape, path, True, box)
    return Crop(*box, feather/100, zoom, shape, path, False, box)


@lru_cache(maxsize=64)
def _editing(crop):
    return replace(crop, zoom=False, ghost=True)


@lru_cache(maxsize=64)
def _drafted(crop):
    return replace(crop, draft=True)


def of(effects):
    """The clip's crop, or None when it has none that shows."""
    raw = (effects or {}).get(KEY)
    if not raw:
        return None
    value = stored(raw)
    if value is None:
        return None
    crop = _crop(*(value[name] for name in (*EDGES, 'feather', 'zoom_to_fill')), value.get('shape', 'rect'),
                 tuple(map(tuple, value.get('path', ()))), bool(value.get('invert')))
    if effects.get(EDITING):
        crop = _editing(crop)
    return _drafted(crop) if effects.get(DRAFT) else crop


def fitted_size(crop, width, height, source_w, source_h, fit_mode):
    """Size of the whole picture on the canvas when what the crop leaves has to fill it."""
    span_x, span_y = (max(_LEAST, side) for side in crop.span)
    if fit_mode == 'stretch':
        return width/span_x, height/span_y
    factor = max(width/(source_w*span_x), height/(source_h*span_y))
    return source_w*factor, source_h*factor


def visible(local, effects):
    """The part of a layer's local rectangle the crop leaves (the box on the canvas hugs it)."""
    crop = of(effects)
    if crop is None or not crop.cuts:
        return local
    from PySide6.QtCore import QRectF
    span_x, span_y = (max(_LEAST, side) for side in crop.span)
    return QRectF(local.x()+crop.left*local.width(), local.y()+crop.top*local.height(),
                  span_x*local.width(), span_y*local.height())


def magnification(effects, width, height, source_w, source_h):
    """How much larger than its normal fit the whole picture is drawn (decode size follows)."""
    crop = of(effects)
    if crop is None or not crop.zoom or not all((width, height, source_w, source_h)):
        return 1.
    wide, _ = fitted_size(crop, width, height, source_w, source_h, 'contain')
    return max(1., wide/(source_w*min(width/source_w, height/source_h)))


def _ramp(size, low, high, reach, cut_low, cut_high):
    """Alpha of each pixel along one axis: exact coverage of the cut, then an inward soft edge."""
    position = np.arange(size, dtype=np.float64)
    level = np.clip(np.minimum(position+1, high*size)-np.maximum(position, low*size), 0., 1.)
    if reach > 0:
        centre = position+.5
        for edge, distance in ((cut_low, centre-low*size), (cut_high, high*size-centre)):
            if edge:
                part = np.clip(distance/reach, 0., 1.)
                level = np.minimum(level, part*part*(3-2*part))
    return np.rint(level*255).astype(np.uint8)


@lru_cache(maxsize=64)
def ramps(crop, width, height):
    """(alpha per column, alpha per row) for a picture of this size."""
    span_x, span_y = crop.span
    reach = crop.feather*.5*min(span_x*width, span_y*height)
    columns = _ramp(width, crop.left, crop.right, reach, crop.left > 0, crop.right < 1)
    rows = _ramp(height, crop.top, crop.bottom, reach, crop.top > 0, crop.bottom < 1)
    columns.flags.writeable = rows.flags.writeable = False
    return columns, rows


def _scale(target, factor):
    target[:] = (target.astype(np.uint16)*factor+127)//255


def cut_alpha(alpha, crop):
    """Apply the crop to an alpha plane in place. Only the touched border is visited."""
    height, width = alpha.shape
    columns, rows = ramps(crop, width, height)
    whole_x, whole_y = np.flatnonzero(columns == 255), np.flatnonzero(rows == 255)
    if not len(whole_x) or not len(whole_y):
        _scale(alpha, (columns.astype(np.uint16)*rows[:, None]+127)//255)
        return alpha
    top, bottom = int(whole_y[0]), int(whole_y[-1])+1
    left, right = int(whole_x[0]), int(whole_x[-1])+1
    for part, factor in ((alpha[:top], rows[:top, None]), (alpha[bottom:], rows[bottom:, None]),
                         (alpha[:, :left], columns[:left]), (alpha[:, right:], columns[right:])):
        if part.size:
            if factor.any():
                _scale(part, factor)
            else:
                part[:] = 0
    return alpha


def picture(image, layer, source_ms=None):
    """``image`` with the layer's crop in its alpha. The decoder's own pixels are never written."""
    if (layer.get('effects') or {}).get('dual_view') and not image.isNull():
        from ..caption_style.dual_view import render
        return render(image,layer,source_ms)
    crop = None if layer.get('crop_applied') else of(layer.get('effects'))
    if crop is None or not crop.cuts or image.isNull():
        return image
    from PySide6.QtGui import QImage
    result = image.convertToFormat(QImage.Format_ARGB32)
    if result.cacheKey() == image.cacheKey():
        result = image.copy()
    pixels = np.ndarray((result.height(), result.width(), 4), np.uint8, buffer=result.bits(),
                        strides=(result.bytesPerLine(), 4, 1))
    if crop.shaped or crop.ghost:
        from .crop_shape import cut_pixels
        cut_pixels(pixels, crop)
    else:
        cut_alpha(pixels[..., 3], crop)
    return result


def detect_bars(rgb, *, level=18, limit=.45):
    """Black bars of one frame as a crop (percent per edge), zeros when there are none.

    A line belongs to a bar while nearly all of it is darker than ``level``; a few bright specks
    (compression noise, a channel logo's edge) do not end the bar. A frame that is black almost
    everywhere says nothing about bars, so it gives none.
    """
    plane = np.asarray(rgb)[..., :3].max(axis=-1)
    dark_rows = (plane <= level).mean(axis=1) >= .985
    dark_columns = (plane <= level).mean(axis=0) >= .985
    result = dict(DEFAULT)
    if dark_rows.mean() > .9 or dark_columns.mean() > .9:
        return result

    def run(flags):
        lit = np.flatnonzero(~flags)
        return int(lit[0])/len(flags)

    for low, high, flags in (('top', 'bottom', dark_rows), ('left', 'right', dark_columns)):
        for name, line in ((low, flags), (high, flags[::-1])):
            part = run(line)
            # One more line than measured: the bar's own edge is usually blended.
            result[name] = round(min(limit, part+1/len(flags))*100, 2) if part*len(flags) >= 2 else 0.
    return result
