"""A layer in space: the values a 3D layer has beyond a flat one, and where they put its picture.

``clip.effects['layer3d']`` (2026-12-09), absent for a flat layer::

    {enabled: true,
     position_z: 0.0,              # canvas heights; positive is away from the viewer
     rotation_x: 0.0,              # degrees, may exceed a full turn
     rotation_y: 0.0,
     orientation: [x, y, z, w],    # a quaternion: which way the layer faces before the rotations
     keys: {position_z: [[source ms, value, easing], ...],
            rotation_x: [...], rotation_y: [...],
            orientation: [[source ms, [x, y, z, w], easing], ...]}}

Position X and Y, scale, the anchor, opacity and the turn about Z stay where they always were
(``clip.transform`` and ``effects['video_keyframes']``), so switching 3D on changes nothing on
screen until one of the values above moves: a layer at depth 0 facing the viewer is drawn exactly
where the flat layer was. Keys are source time like every other key, so trimming, splitting and
retiming a clip need no bookkeeping here. Rotations interpolate as numbers (two whole turns are
two whole turns); the orientation interpolates the short way round (SLERP).

``video_keyframes.sampled_transform`` adds the values of the moment to the transform it returns,
under ``'space'``; every painter and the parent solver read them from there. Programs that do not
know the key (older versions of this one) ignore it and show the layer flat.
"""
from __future__ import annotations

from bisect import bisect_right
import math

from . import space_math
from .layer_placement import picture_box
from .object_masks import eased

KEY = 'layer3d'
SPACE = 'space'                 # in a sampled transform: dict(z, rx, ry, q)
CAMERA = 'camera'               # in a carried transform: (cameras, project ms), see camera3d
SCALARS = dict(position_z=(-100., 100.), rotation_x=(-36000., 36000.), rotation_y=(-36000., 36000.))
ORIENTATION = 'orientation'
FLAT = dict(z=0., rx=0., ry=0., q=space_math.NO_TURN)


def _number(value, limits, fallback=0.):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    return max(limits[0], min(limits[1], number)) if math.isfinite(number) else fallback


def _points(raw, value_of):
    """Keys made safe and ordered; the later of two keys at one time wins."""
    points = {}
    for item in raw if isinstance(raw, (list, tuple)) else ():
        try:
            ms = float(item[0])
            value = value_of(item[1])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if math.isfinite(ms) and value is not None:
            points[ms] = [ms, value, str(item[2]) if len(item) > 2 and item[2] else 'linear']
    return [points[ms] for ms in sorted(points)]


def _turn(value):
    quaternion = space_math.normalised(value)
    # ``normalised`` answers "no turn" for rubbish; a key must not be invented from rubbish.
    try:
        usable = len(value) == 4 and all(math.isfinite(float(item)) for item in value) and any(float(item) for item in value)
    except (TypeError, ValueError):
        usable = False
    return list(quaternion) if usable else None


def cleaned(raw):
    """Stored values made safe, or None when the layer is flat."""
    if not isinstance(raw, dict) or not raw.get('enabled'):
        return None
    result = dict(enabled=True)
    for name, limits in SCALARS.items():
        result[name] = _number(raw.get(name), limits)
    result[ORIENTATION] = list(space_math.normalised(raw.get(ORIENTATION) or space_math.NO_TURN))
    keys, given = {}, raw.get('keys') if isinstance(raw.get('keys'), dict) else {}
    for name, limits in SCALARS.items():
        def scalar(value, limits=limits):
            number = float(value)
            return max(limits[0], min(limits[1], number)) if math.isfinite(number) else None
        if points := _points(given.get(name), scalar):
            keys[name] = points
    if points := _points(given.get(ORIENTATION), _turn):
        keys[ORIENTATION] = points
    if keys:
        result['keys'] = keys
    return result


def enabled(effects):
    raw = effects.get(KEY) if effects else None
    return bool(raw) and isinstance(raw, dict) and bool(raw.get('enabled'))


def is_space(transform):
    """Whether a sampled transform belongs to a 3D layer."""
    return bool(transform) and transform.get(SPACE) is not None


def _turn_at(points, ms, fallback):
    if not points:
        return fallback
    index = bisect_right(points, ms, key=lambda item: item[0])
    if not index or index == len(points):
        return tuple(points[max(0, index-1)][1])
    left, right = points[index-1], points[index]
    return space_math.slerp(left[1], right[1], eased((ms-left[0])/(right[0]-left[0]), left[2]))


def sampled(effects, source_ms, sample):
    """dict(z, rx, ry, q) at ``source_ms``, or None for a flat layer. ``sample`` is the scalar sampler."""
    raw = effects.get(KEY) if effects else None
    if not raw or not isinstance(raw, dict) or not raw.get('enabled'):
        return None
    keys = raw.get('keys') or {}
    try:
        return dict(
            z=float(sample(keys.get('position_z'), source_ms, raw.get('position_z', 0.))),
            rx=float(sample(keys.get('rotation_x'), source_ms, raw.get('rotation_x', 0.))),
            ry=float(sample(keys.get('rotation_y'), source_ms, raw.get('rotation_y', 0.))),
            q=_turn_at(keys.get(ORIENTATION), source_ms, space_math.normalised(raw.get(ORIENTATION) or space_math.NO_TURN)))
    except (TypeError, ValueError, IndexError):
        return dict(FLAT)       # a damaged file shows the layer flat rather than stopping playback


def space_of(transform):
    """The 3D values in a sampled transform; a flat layer lies at depth 0 facing the viewer."""
    return (transform.get(SPACE) if transform else None) or FLAT


def turn(transform):
    """A layer's whole rotation as a matrix: orientation, then X, Y and Z."""
    space = space_of(transform)
    return space_math.multiply(space_math.from_quaternion(space['q']), space_math.rotation_x(space['rx']),
                               space_math.rotation_y(space['ry']),
                               space_math.rotation_z(float(transform.get('rotation', 0.))))


def placement(aspect, transform, effects, source_w=0., source_h=0.):
    """The picture's unit square -> canvas units (``aspect`` wide, 1 high, depth in the same unit).

    For a flat layer this is ``layer_placement.placement`` written as a 4x4. Depth is measured
    with the mean of the picture's two sizes, so a parent that shrinks evenly brings a child
    that floats in front of it nearer by the same factor instead of shearing it.
    """
    left, top, wide, high = picture_box(aspect, 1., transform, effects, source_w, source_h)
    space = space_of(transform)
    return space_math.multiply(
        space_math.translation(float(transform.get('position_x', .5))*aspect, float(transform.get('position_y', .5)), space['z']),
        turn(transform), space_math.translation(left, top), space_math.scaling(wide, high, math.sqrt(wide*high)))


def card(width, height, transform, effects, source_w=0., source_h=0.):
    """What the engine needs to draw the layer on a canvas of ``width`` x ``height`` pixels.

    (rectangle of the picture around its anchor, position, rotation in degrees, orientation).
    """
    space = space_of(transform)
    return (list(picture_box(width, height, transform, effects, source_w, source_h)),
            [float(transform.get('position_x', .5))*width, float(transform.get('position_y', .5))*height, space['z']*height],
            [space['rx'], space['ry'], float(transform.get('rotation', 0.))], list(space['q']))


def corners(width, height, transform, effects, source_w=0., source_h=0., carry=None):
    """The picture's four corners in canvas pixels and depth, clockwise from the top left."""
    left, top, wide, high = picture_box(width, height, transform, effects, source_w, source_h)
    space = space_of(transform)
    matrix = space_math.multiply(
        space_math.translation(float(transform.get('position_x', .5))*width, float(transform.get('position_y', .5))*height,
                               space['z']*height), turn(transform))
    if carry is not None:
        matrix = space_math.multiply(carry, matrix)
    return [space_math.point(matrix, x, y) for x, y in
            ((left, top), (left+wide, top), (left+wide, top+high), (left, top+high))]
