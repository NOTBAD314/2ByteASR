"""An adjustment layer's own transform, applied to the picture below it.

One layer does the work of Premiere's adjustment layer and After Effects' null object
(2026-12-09): ``clip.effects['affectBelow']`` is absent or True for a layer that changes what is
below it, and False for a control layer. A control layer draws nothing; its box, keyframes and
children stay.

The layer is treated as a picture the size of the canvas. ``layer_geometry`` gives it a rectangle
and a matrix like any clip, and those two map every canvas pixel to its new place. An untouched
transform is the identity, and the painters then keep their former code and pixels.

``clip.effects['adjustmentTransform'] = {edge_mode, shutter_angle}``:

* ``edge_mode`` says what lies beyond the canvas edge once the picture moves: ``black``,
  ``mirror`` (a shake or a punch-in shows no border), ``tile`` or ``clamp``.
* ``shutter_angle`` 0–360: the keyframed movement during that part of one project frame is
  averaged. The number of samples follows the distance travelled relative to the canvas, so the
  preview and the export use the same samples at different sizes.

Every monitor and the export call ``apply``; nothing else resamples the canvas.
"""
from __future__ import annotations

import math

import numpy as np

from ..timeline.layer_placement import GEOMETRY, is_adjustment

KEY = 'adjustmentTransform'
BELOW = 'affectBelow'
EDGES = ('black', 'mirror', 'tile', 'clamp')
DEFAULT = dict(edge_mode='black', shutter_angle=0.)
MOST_SAMPLES = 16
STEP = .004             # one sample per 0.4 % of the canvas height travelled (about 4 px at 1080p)
STILL = .0015           # less than this during the shutter is not a movement
_PROBES = 9


def is_control(effects):
    """A null: kept for its box, keyframes and children, never drawn."""
    return is_adjustment(effects) and effects.get(BELOW) is False


def layer_title(effects, name):
    """What a layer is called on screen: a camera by its lens; an adjustment layer that only controls others is a 控制层."""
    from ..timeline import camera3d
    if camera3d.enabled(effects):
        return camera3d.title(effects)
    return '控制层' if is_control(effects) else str(name or '')


def settings(effects):
    raw = (effects or {}).get(KEY)
    raw = raw if isinstance(raw, dict) else {}
    try:
        angle = float(raw.get('shutter_angle') or 0.)
    except (TypeError, ValueError):
        angle = 0.
    return dict(edge_mode=raw.get('edge_mode') if raw.get('edge_mode') in EDGES else 'black',
                shutter_angle=min(360., max(0., angle)) if math.isfinite(angle) else 0.)


def stored(raw):
    """What belongs in ``clip.effects``: None for the defaults."""
    value = settings({KEY: raw})
    return value if value != DEFAULT else None


def may_move(clip):
    """Whether this layer can ever place the canvas elsewhere (frozen clip dict of the export)."""
    effects = clip.get('effects') or {}
    transform = clip.get('transform') or {}
    if any(transform.get(name, value) != value for name, value in GEOMETRY.items()):
        return True
    curves = effects.get('video_keyframes') or {}
    return bool(effects.get('parentRef') or effects.get('video_keyframe_modifiers')
                or any(curves.get(name) for name in GEOMETRY))


def canvas_matrix(local, matrix, width, height):
    """Canvas pixel -> canvas pixel for a layer whose picture is the canvas."""
    from PySide6.QtGui import QTransform
    return QTransform(local.width()/width, 0, 0, local.height()/height, local.x(), local.y())*matrix


def _corners(matrix, width, height):
    return [matrix.map(float(x), float(y)) for x, y in ((0, 0), (width, 0), (width, height), (0, height))]


def moves(matrix, width, height):
    return any(math.hypot(x-right, y-down) > .02 for (x, y), (right, down) in
               zip(_corners(matrix, width, height), ((0, 0), (width, 0), (width, height), (0, height))))


def motion_samples(pose, effects, frame_ms, aspect):
    """Layers along the open shutter, or None when one is enough.

    ``pose(offset_ms)`` gives the layer at an offset on the project clock, parents included. The
    shutter is centred on the frame, as in After Effects.
    """
    angle = settings(effects)['shutter_angle']
    if angle <= 0 or frame_ms <= 0:
        return None
    from .video_compositor import layer_geometry
    width, height = max(.01, float(aspect)), 1.

    def corners(layer):
        local, matrix = layer_geometry(width*1000, height*1000, layer, width*1000, height*1000)
        return _corners(canvas_matrix(local, matrix, width*1000, height*1000), width*1000, height*1000)
    return spread(pose, frame_ms*angle/360, corners)


def spread(pose, reach, corners):
    """``pose`` at evenly spaced moments of ``reach`` ms round the frame, or None when nothing moves. ``corners(layer)``:
    the four corners of what is seen, in thousandths of the canvas height; the furthest one sets how many."""
    path = [corners(pose(reach*(step/(_PROBES-1)-.5))) for step in range(_PROBES)]
    travelled = max(sum(math.dist(a[corner], b[corner]) for a, b in zip(path, path[1:])) for corner in range(4))/1000
    if travelled < STILL:
        return None
    count = min(MOST_SAMPLES, max(2, math.ceil(travelled/STEP)))
    return [pose(reach*((index+.5)/count-.5)) for index in range(count)]


def layer_motion(layer, base, effects, source_ms):
    """``motion_samples`` of a preview layer, or a shape or text layer's (``layer_shutter``); ``frame_ms`` is only set
    where a shutter is open."""
    frame_ms = layer.get('frame_ms')
    if not frame_ms:
        return None
    from ..timeline.parenting import later
    from ..timeline.video_keyframes import sampled_transform
    from .layer_shutter import samples
    rate = float(layer.get('playback_rate') or 1.)
    return (motion_samples if is_adjustment(effects) else samples)(
        lambda offset: dict(transform=later(sampled_transform(base, effects, source_ms+offset*rate), offset)),
        effects, frame_ms, layer.get('canvas_aspect') or 16/9)


def _view(image):
    return np.ndarray((image.height(), image.width(), 4), np.uint8, buffer=image.bits(),
                      strides=(image.bytesPerLine(), 4, 1))


def _warp(source, matrix, edge, *, opaque=True, size=None):
    """``source`` (premultiplied BGRA) placed by ``matrix`` on a canvas of the same size, or of ``size`` (width, height)."""
    import cv2
    height, width = source.shape[:2]
    canvas = size or (width, height)
    a, b, c, d = matrix.m11(), matrix.m21(), matrix.m12(), matrix.m22()
    border = (0, 0, 0, 255 if opaque else 0)
    if abs(a*d-b*c) < 1e-9:
        return np.full((canvas[1], canvas[0], 4), border, np.uint8)
    # Shrinking far below the pixel grid would skip pixels; average first, then place.
    share = max(math.hypot(a, c), math.hypot(b, d))
    ratio_x = ratio_y = 1.
    if share < .75:
        small = max(2, round(width*share)), max(2, round(height*share))
        source = cv2.resize(source, small, interpolation=cv2.INTER_AREA)
        ratio_x, ratio_y = width/small[0], height/small[1]
    a, c, b, d = a*ratio_x, c*ratio_x, b*ratio_y, d*ratio_y
    # Qt addresses pixel corners, OpenCV pixel centres.
    forward = np.array([[a, b, matrix.dx()+(a+b)/2-.5], [c, d, matrix.dy()+(c+d)/2-.5]], np.float64)
    modes = dict(black=cv2.BORDER_CONSTANT, mirror=cv2.BORDER_REFLECT, tile=cv2.BORDER_WRAP, clamp=cv2.BORDER_REPLICATE)
    return cv2.warpAffine(source, forward, canvas, flags=cv2.INTER_LINEAR,
                          borderMode=modes[edge], borderValue=border)


def warp(image, matrices, edge='black', *, opaque=True):
    """The canvas moved by one matrix, or the mean of several. Opaque unless told otherwise."""
    from PySide6.QtGui import QImage
    result = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    if result.cacheKey() == image.cacheKey():
        result = image.copy()
    target = _view(result)
    if len(matrices) == 1:
        target[:] = _warp(target, matrices[0], edge, opaque=opaque)
    else:
        import cv2
        total = np.zeros((target.shape[0], target.shape[1]*4), np.float32)
        for matrix in matrices:
            placed = _warp(target, matrix, edge, opaque=opaque)
            cv2.accumulate(placed.reshape(total.shape), total)
        target[:] = cv2.convertScaleAbs(total, alpha=1/len(matrices)).reshape(target.shape)
    if opaque:
        target[..., 3] = 255
    return result


def placements(geometry, motion, width, height):
    """The matrices ``warp`` needs, or None when the canvas stays where it is."""
    from .video_compositor import layer_geometry
    if motion:
        return [canvas_matrix(*layer_geometry(width, height, layer, width, height), width, height) for layer in motion]
    if geometry is None:
        return None
    matrix = canvas_matrix(*geometry, width, height)
    return [matrix] if moves(matrix, width, height) else None


def apply(image, effects, geometry, motion=None):
    """(canvas picture after the layer's transform, whether it changed)."""
    matrices = placements(geometry, motion, image.width(), image.height())
    if matrices is None:
        return image, False
    return warp(image, matrices, settings(effects)['edge_mode']), True
