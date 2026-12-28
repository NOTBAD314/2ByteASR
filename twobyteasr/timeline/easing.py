"""Keyframe easing curves: the four legacy names, ``hold`` and ``bezier:x1,y1,x2,y2``.

2026-12-04 (keyframe motion tools). A keyframe is still ``[source_ms, value, curve]``
and the curve belongs to the segment *leaving* that key. Old names keep their exact
quadratic maths, so projects saved before this change sample to the same values.

``bezier`` is a CSS-style unit cubic: P0 = (0, 0), P1 = (x1, y1), P2 = (x2, y2),
P3 = (1, 1). x1 and x2 are clamped to 0..1 (time must move forward); y1 and y2 may
leave 0..1 for overshoot and anticipation. Older builds treat an unknown curve as
linear when playing and refuse to edit that lane; they never crash on it.

Pure Python on purpose: preview, export and tests sample it without Qt.
"""
from __future__ import annotations

import math
from functools import lru_cache

LEGACY = ('linear', 'ease-in', 'ease-out', 'ease-in-out')
HOLD = 'hold'
PREFIX = 'bezier:'
Y_LIMIT = (-2.0, 3.0)
LINEAR_HANDLES = (1 / 3, 1 / 3, 2 / 3, 2 / 3)
_LINEAR_INFLUENCE_HANDLES = (0., 0., 1., 1.)

# Cubic approximations of the legacy curves, used only when the user starts reshaping
# one side of a segment that still has a legacy name (the other side keeps this shape).
LEGACY_HANDLES = {
    'linear': LINEAR_HANDLES,
    'ease-in': (1 / 3, 0.0, 2 / 3, 1 / 3),
    'ease-out': (1 / 3, 2 / 3, 2 / 3, 1.0),
    'ease-in-out': (0.45, 0.0, 0.55, 1.0),
}


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


@lru_cache(maxsize=512)
def handles(curve):
    """(x1, y1, x2, y2) for a bezier or legacy curve, None for hold / unknown."""
    if curve in LEGACY_HANDLES:
        return LEGACY_HANDLES[curve]
    if not isinstance(curve, str) or not curve.startswith(PREFIX):
        return None
    try:
        x1, y1, x2, y2 = (_number(part) for part in curve[len(PREFIX):].split(','))
    except (ValueError, TypeError):
        return None
    if not (0. <= x1 <= 1. and 0. <= x2 <= 1.):
        return None
    if not (Y_LIMIT[0] <= y1 <= Y_LIMIT[1] and Y_LIMIT[0] <= y2 <= Y_LIMIT[1]):
        return None
    return (x1, y1, x2, y2)


def _fmt(value):
    text = f'{float(value):.4f}'.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


def bezier(x1, y1, x2, y2):
    """Canonical curve string; diagonal handles collapse to ``linear``."""
    x1, x2 = min(1., max(0., float(x1))), min(1., max(0., float(x2)))
    y1 = min(Y_LIMIT[1], max(Y_LIMIT[0], float(y1)))
    y2 = min(Y_LIMIT[1], max(Y_LIMIT[0], float(y2)))
    if abs(x1 - y1) < 1e-4 and abs(x2 - y2) < 1e-4:
        return 'linear'
    return PREFIX + ','.join(_fmt(value) for value in (x1, y1, x2, y2))


def is_valid(curve, *, mask=False):
    """Curves a lane may store. Mask outlines keep the four legacy names."""
    if curve in LEGACY:
        return True
    if mask:
        return False
    return curve == HOLD or handles(curve) is not None


def _legacy(fraction, curve):
    if curve == 'ease-in':
        return fraction ** 2
    if curve == 'ease-out':
        return 1 - (1 - fraction) ** 2
    if curve == 'ease-in-out':
        return 2 * fraction ** 2 if fraction < .5 else 1 - 2 * (1 - fraction) ** 2
    return fraction


def _cubic(a, b, s):
    """One coordinate of the unit cubic with inner control values a, b."""
    inv = 1 - s
    return 3 * inv * inv * s * a + 3 * inv * s * s * b + s * s * s


def _cubic_slope(a, b, s):
    inv = 1 - s
    return 3 * inv * inv * a + 6 * inv * s * (b - a) + 3 * s * s * (1 - b)


def _solve_s(x1, x2, x):
    """Bezier parameter whose x equals ``x`` (Newton, bisection fallback)."""
    s = x
    for _ in range(8):
        error = _cubic(x1, x2, s) - x
        if abs(error) < 1e-7:
            return s
        slope = _cubic_slope(x1, x2, s)
        if abs(slope) < 1e-6:
            break
        s -= error / slope
        if not 0. <= s <= 1.:
            break
    low, high = 0., 1.
    s = x
    for _ in range(60):
        value = _cubic(x1, x2, s)
        if abs(value - x) < 1e-7:
            break
        if value < x:
            low = s
        else:
            high = s
        s = (low + high) / 2
    return s


def progress(fraction, curve):
    """Eased progress of a segment at ``fraction`` (0..1). May leave 0..1 for bezier."""
    fraction = min(1., max(0., float(fraction)))
    if curve in LEGACY:
        return _legacy(fraction, curve)
    if curve == HOLD:
        return 1. if fraction >= 1. else 0.
    shape = handles(curve)
    if shape is None:
        return fraction
    if fraction in (0., 1.):
        return fraction
    x1, y1, x2, y2 = shape
    return _cubic(y1, y2, _solve_s(x1, x2, fraction))


def slope(fraction, curve):
    """d progress / d fraction (speed graph, modifiers). Hold reports 0."""
    fraction = min(1., max(0., float(fraction)))
    if curve == HOLD:
        return 0.
    if curve == 'ease-in':
        return 2 * fraction
    if curve == 'ease-out':
        return 2 * (1 - fraction)
    if curve == 'ease-in-out':
        return 4 * fraction if fraction < .5 else 4 * (1 - fraction)
    shape = handles(curve) if curve not in LEGACY else None
    if shape is None:
        return 1.
    x1, y1, x2, y2 = shape
    s = _solve_s(x1, x2, fraction)
    dx = _cubic_slope(x1, x2, s)
    dy = _cubic_slope(y1, y2, s)
    if abs(dx) < 1e-9:
        return 0. if abs(dy) < 1e-9 else math.copysign(1e6, dy)
    return dy / dx


def reversed_curve(curve):
    """The curve that plays this segment backwards in time."""
    if curve == 'ease-in':
        return 'ease-out'
    if curve == 'ease-out':
        return 'ease-in'
    if curve in LEGACY or curve == HOLD:
        return curve
    shape = handles(curve)
    if shape is None:
        return 'linear'
    x1, y1, x2, y2 = shape
    return bezier(1 - x2, 1 - y2, 1 - x1, 1 - y1)


# The legacy curves drawn exactly: ease-in-out is two parabolas and needs two cubics.
_HALVES = {'ease-in-out': (((0., 0.), (1/6, 0.), (1/3, 1/6), (.5, .5)), ((.5, .5), (2/3, 5/6), (5/6, 1.), (1., 1.)))}


def _blossom(points, stops):
    for stop in stops:
        points = [tuple((1 - stop) * u + stop * v for u, v in zip(*pair)) for pair in zip(points, points[1:])]
    return points[0]


def parts(curve, low, high):
    """``[(low, high, curve), ...]``: the stretch ``low..high`` (fractions) of a segment as segments of its own."""
    shape = handles(curve)
    if curve == 'linear' or shape is None or high <= low:
        return [(low, high, curve)]
    found = []
    for cubic in _HALVES.get(curve, (((0., 0.), shape[:2], shape[2:], (1., 1.)),)):
        begin, finish = max(low, cubic[0][0]), min(high, cubic[3][0])
        if finish <= begin:
            continue
        across = cubic[3][0] - cubic[0][0]
        inner = [(point[0] - cubic[0][0]) / across for point in cubic[1:3]]
        first, last = (_solve_s(*inner, (edge - cubic[0][0]) / across) for edge in (begin, finish))
        ends = [_blossom(cubic, stops) for stops in ((first,) * 3, (first, first, last), (first, last, last), (last,) * 3)]
        wide, tall = ends[3][0] - ends[0][0], ends[3][1] - ends[0][1]
        x1, x2 = ((point[0] - ends[0][0]) / wide for point in ends[1:3])
        y1, y2 = ((point[1] - ends[0][1]) / tall if abs(tall) > 1e-9 else math.inf for point in ends[1:3])
        if 0. <= min(x1, x2) and max(x1, x2) <= 1. and all(Y_LIMIT[0] <= y <= Y_LIMIT[1] for y in (y1, y2)):
            found.append((begin, finish, bezier(x1, y1, x2, y2)))
        elif finish - begin < 1 / 64:
            found.append((begin, finish, 'linear'))
        else:                                                              # handles this side cannot hold: two shorter ones
            middle = (begin + finish) / 2
            found += parts(curve, begin, middle) + parts(curve, middle, finish)
    return found


# ---- influence (AE style): out = how long the curve lingers leaving a key,
# in = how long it lingers arriving at the next one. Both as 0..100 percent.

def _influence_handles(curve):
    # The 2D graph needs visible tangent handles for a straight line. A
    # horizontal influence edit instead starts with both handles at their keys.
    return _LINEAR_INFLUENCE_HANDLES if curve == 'linear' else handles(curve)


def out_influence(curve):
    shape = _influence_handles(curve)
    return None if shape is None else round(shape[0] * 100, 1)


def in_influence(curve):
    shape = _influence_handles(curve)
    return None if shape is None else round((1 - shape[2]) * 100, 1)


def with_out(curve, percent):
    """Same segment with its leaving handle set to a flat ``percent`` influence."""
    shape = _influence_handles(curve) or _LINEAR_INFLUENCE_HANDLES
    x1 = min(1., max(0., float(percent) / 100))
    if x1 == 0. and shape[2] == 1.:
        return 'linear'
    return bezier(x1, 0., shape[2], shape[3])


def with_in(curve, percent):
    """Same segment with its arriving handle set to a flat ``percent`` influence."""
    shape = _influence_handles(curve) or _LINEAR_INFLUENCE_HANDLES
    x2 = 1 - min(1., max(0., float(percent) / 100))
    if shape[0] == 0. and x2 == 1.:
        return 'linear'
    return bezier(shape[0], shape[1], x2, 1.)


def with_out_handle(curve, x1, y1):
    shape = handles(curve) or LINEAR_HANDLES
    return bezier(x1, y1, shape[2], shape[3])


def with_in_handle(curve, x2, y2):
    shape = handles(curve) or LINEAR_HANDLES
    return bezier(shape[0], shape[1], x2, y2)


def from_influence(out_percent, in_percent):
    return bezier(out_percent / 100, 0., 1 - in_percent / 100, 1.)


# ---- presets (published cubic-bezier numbers, written out here as data)

PRESETS = (
    ('ease', '平滑', 'bezier:0.25,0.1,0.25,1'),
    ('sine-inout', 'Sine 缓入出', 'bezier:0.37,0,0.63,1'),
    ('quart-out', 'Quart 缓出', 'bezier:0.25,1,0.5,1'),
    ('quart-inout', 'Quart 缓入出', 'bezier:0.76,0,0.24,1'),
    ('expo-in', 'Expo 缓入', 'bezier:0.7,0,0.84,0'),
    ('expo-out', 'Expo 缓出', 'bezier:0.16,1,0.3,1'),
    ('expo-inout', 'Expo 缓入出', 'bezier:0.87,0,0.13,1'),
    ('circ-out', 'Circ 缓出', 'bezier:0,0.55,0.45,1'),
    ('back-out', 'Back 过冲', 'bezier:0.34,1.56,0.64,1'),
    ('back-inout', 'Back 双向', 'bezier:0.68,-0.6,0.32,1.6'),
    ('anticipation', '蓄力', 'bezier:0.36,0,0.66,-0.56'),
    ('snap', '急停', 'bezier:0.1,0.9,0.2,1'),
)
PRESET_TIPS = {
    'ease': '平滑（Ease）：轻微起步、柔和收尾，最常用',
    'sine-inout': 'Sine In-Out：两端都很轻的缓动',
    'quart-out': 'Quart Out：快速出发，长长地减速停下',
    'quart-inout': 'Quart In-Out：慢起、中段快、慢停',
    'expo-in': 'Expo In：几乎不动地蓄势，最后猛冲',
    'expo-out': 'Expo Out：瞬间弹出，极长的减速尾巴（标题弹入常用）',
    'expo-inout': 'Expo In-Out：两端几乎静止，中间一闪而过',
    'circ-out': 'Circ Out：圆弧形减速',
    'back-out': 'Back Out：冲过目标一点再回来（过冲）',
    'back-inout': 'Back In-Out：先往回退，冲过目标再回来',
    'anticipation': '蓄力（Anticipation / Back In）：先往反方向退一点再出发',
    'snap': '急停（Snap）：几乎瞬间到位，最后轻轻落定',
}


def sample_points(curve, count=48):
    """(fraction, progress) samples for thumbnails and plots."""
    count = max(2, int(count))
    return [(index / (count - 1), progress(index / (count - 1), curve)) for index in range(count)]
