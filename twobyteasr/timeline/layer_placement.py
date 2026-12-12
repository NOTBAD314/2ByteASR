"""Where a layer's picture lies on the canvas, as numbers.

``picture_box`` is the one formula for fit, crop zoom, scale and anchor. ``layer_geometry``
(every painter) and the parent solver both use it, so a child is carried by exactly the picture
the user sees.

Matrices here are six numbers ``(a, b, c, d, e, f)`` in Qt's order: ``x' = a*x + c*y + e`` and
``y' = b*x + d*y + f``. Canvas units: the canvas is ``aspect`` wide and 1 high.
"""
from __future__ import annotations

import math

from ..playback import layer_crop

IDENTITY = (1., 0., 0., 1., 0., 0.)
GEOMETRY = dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., anchor_x=.5, anchor_y=.5)


def is_adjustment(effects):
    """An adjustment layer is a picture the size of the canvas, whatever media carries it."""
    return bool(effects) and (effects.get('fxLayer') == 'adjustment' or bool(effects.get('colorAdjustmentV1')))


def picture_box(width, height, transform, effects, source_w=0., source_h=0.):
    """(left, top, width, height) of the whole picture around its anchor, before rotation and position."""
    width, height = max(.01, float(width)), max(.01, float(height))
    adjusts = is_adjustment(effects)
    source_w = width if adjusts else float(source_w or width)
    source_h = height if adjusts else float(source_h or height)
    fit_mode = str(transform.get('fit_mode') or 'contain')
    crop = None if adjusts else layer_crop.of(effects)
    if crop is not None and crop.zoom:
        fitted_w, fitted_h = layer_crop.fitted_size(crop, width, height, source_w, source_h, fit_mode)
    elif fit_mode == 'stretch':
        fitted_w, fitted_h = width, height
    else:
        choose = max if fit_mode == 'cover' else min
        factor = choose(width/source_w, height/source_h)
        fitted_w, fitted_h = source_w*factor, source_h*factor
    fitted_w *= max(.01, float(transform.get('scale_x', 1.)))
    fitted_h *= max(.01, float(transform.get('scale_y', 1.)))
    anchor_x = max(0., min(1., float(transform.get('anchor_x', .5))))
    anchor_y = max(0., min(1., float(transform.get('anchor_y', .5))))
    if crop is not None and crop.zoom:
        # The anchor belongs to what is left of the picture, which now fills the canvas.
        span_x, span_y = crop.span
        anchor_x, anchor_y = crop.left+anchor_x*span_x, crop.top+anchor_y*span_y
    return -anchor_x*fitted_w, -anchor_y*fitted_h, fitted_w, fitted_h


def then(first, second):
    """The matrix that applies ``first``, then ``second``."""
    a, b, c, d, e, f = first
    p, q, r, s, t, u = second
    return a*p+b*r, a*q+b*s, c*p+d*r, c*q+d*s, e*p+f*r+t, e*q+f*s+u


def inverse(matrix):
    a, b, c, d, e, f = matrix
    size = a*d-b*c
    if not math.isfinite(size) or abs(size) < 1e-15:
        raise ValueError('a flat picture has no inverse')
    return d/size, -b/size, -c/size, a/size, (c*f-d*e)/size, (b*e-a*f)/size


def point(matrix, x, y):
    a, b, c, d, e, f = matrix
    return a*x+c*y+e, b*x+d*y+f


def placement(aspect, transform, effects, source_w=0., source_h=0.):
    """The picture's unit square -> canvas units."""
    left, top, wide, high = picture_box(aspect, 1., transform, effects, source_w, source_h)
    angle = math.radians(float(transform.get('rotation', 0.)))
    cos, sin = math.cos(angle), math.sin(angle)
    return then((wide, 0., 0., high, left, top),
                (cos, sin, -sin, cos, float(transform.get('position_x', .5))*aspect, float(transform.get('position_y', .5))))


def own_size_scale(canvas_w, canvas_h, source_w, source_h, fit_mode='contain', most=.5):
    """The scale that shows a picture at its own pixel size on the canvas, at most ``most``.

    A picture dropped onto a point of the canvas (2026-12-10) is placed there at its own size: as
    fitted it would cover the canvas and the point would mean nothing. Bigger ones are made smaller,
    so the point is still where it is."""
    canvas_w, canvas_h = max(1., float(canvas_w or 1920)), max(1., float(canvas_h or 1080))
    source_w, source_h = float(source_w or 0), float(source_h or 0)
    if source_w <= 0 or source_h <= 0:
        return most
    _, _, fitted_w, _ = picture_box(canvas_w / canvas_h, 1., dict(fit_mode=fit_mode), None, source_w, source_h)
    own_w = source_w / canvas_h          # canvas units: the canvas is 1 high
    return max(.01, min(float(most), own_w / max(1e-6, fitted_w)))
