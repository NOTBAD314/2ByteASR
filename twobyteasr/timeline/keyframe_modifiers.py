"""Non-destructive physics on top of video keyframes: 回弹 (elastic) and 弹跳 (bounce).

2026-12-04 (user): like Motion Tools' inertial bounce, a modifier works with only two keys
and never changes the keys themselves. It lives beside them in
``clip.effects['video_keyframe_modifiers'] = {group: {...}}`` where *group* is ``position``,
``scale``, ``rotation`` or ``opacity`` (older builds keep the unknown key untouched and
simply play the keys without physics).

Where it acts: after a key the animation *arrives* at (it has an incoming segment) and then
rests — the last key, a key whose next segment is 定格 (hold), or a key the next one repeats.
Inside a moving segment the physics would fight the next key, so it stays out.

Incoming velocity is the finite difference over about one frame (33 ms, never longer than the
segment) before the key, as the user asked — not the curve's slope exactly at the key, which a
long ease-out tail would make zero. Both modifiers are linear in that velocity, so the X and Y
of position / scale move together along the arrival direction.

- Elastic: ``offset = v·amp·sin(2π·f·dt) / (e^(decay·dt) · 2π·f)``.
- Bounce: the key is a wall. The value bounces back against the arrival direction: each hop
  starts at ``e^i·|v|`` and falls back under ``gravity·|v|``, so it can touch the target but
  never passes it.

Two more kinds do not wait for an arrival:

- 摆动 (wiggle): smooth random motion around the value, like After Effects' ``wiggle(freq, amp,
  octaves)``. It needs no keys at all. ``frequency`` new random targets a second (hashed lattice
  values joined by a Catmull-Rom spline), so it never passes ``amplitude`` and repeats exactly for
  the same ``seed``. Position X and Y
  shake on their own; scale breathes as one factor so the picture keeps its proportions; opacity
  only flickers darker (at most ``amplitude`` of its value), so it still follows a fade.
- 循环 (loop): after the last key the keys play again — ``cycle`` from the start, ``pingpong``
  back and forth, or ``continue`` on at the last speed (``loopOut``). ``keys`` limits the loop to
  the last few keys (0 = all).

Only the public formulas are used; no third-party code.
"""
from __future__ import annotations

import math
from bisect import bisect_right

KEY = 'video_keyframe_modifiers'
GROUPS = {
    'position': ('position_x', 'position_y'),
    'scale': ('scale_x', 'scale_y'),
    'rotation': ('rotation',),
    'opacity': ('opacity',),
}
GROUP_OF = {field: group for group, fields in GROUPS.items() for field in fields}
KINDS = ('elastic', 'bounce', 'wiggle', 'loop')
# name: (default, minimum, maximum)
PARAMETERS = {
    'elastic': {'amplitude': (1.0, 0.0, 3.0), 'frequency': (2.5, 0.5, 8.0), 'decay': (6.0, 0.5, 20.0)},
    'bounce': {'gravity': (9.0, 2.0, 30.0), 'elasticity': (0.55, 0.05, 0.95), 'jumps': (3, 1, 10)},
    'wiggle': {'amplitude': (0.02, 0.0, 0.5), 'frequency': (2.0, 0.1, 20.0), 'octaves': (1, 1, 6), 'seed': (0, 0, 9999)},
    'loop': {'keys': (0, 0, 32)},
}
# The wiggle's amplitude is in the group's own unit: part of the picture, scale factor, degrees, opacity.
WIGGLE_AMPLITUDE = {'position': (0.02, 0.0, 0.5), 'scale': (0.05, 0.0, 1.0), 'rotation': (3.0, 0.0, 180.0),
                    'opacity': (0.2, 0.0, 1.0)}
# name: allowed words, the first is the default
CHOICES = {'loop': {'mode': ('cycle', 'pingpong', 'continue')}}
NEEDS_KEYS = ('elastic', 'bounce', 'loop')
WINDOW_MS = 33.0          # about one frame at 30 fps
# Arrival speed below 15 % of the segment's average speed counts as "almost stopped": a flat
# arrival (ease-out tail) measured over one frame of a segment longer than about 0.22 s.
WEAK_RATIO = 0.15
_EPSILON = 1e-9


def parameters(kind, group=None):
    """{name: (default, minimum, maximum)} of ``kind`` on ``group``."""
    table = PARAMETERS[kind]
    if kind == 'wiggle':
        table = dict(table, amplitude=WIGGLE_AMPLITUDE.get(group, table['amplitude']))
    return table


def clean(record, group=None):
    """A stored modifier made safe, or None when it is unusable / switched off."""
    if not isinstance(record, dict) or record.get('kind') not in KINDS or record.get('enabled') is False:
        return None
    kind = record['kind']
    result = {'kind': kind}
    for name, words in CHOICES.get(kind, {}).items():
        result[name] = record.get(name) if record.get(name) in words else words[0]
    for name, (default, low, high) in parameters(kind, group).items():
        try:
            value = float(record.get(name, default))
        except (TypeError, ValueError):
            value = float(default)
        if not math.isfinite(value):
            value = float(default)
        value = min(high, max(low, value))
        result[name] = int(round(value)) if isinstance(default, int) else value
    return result


def default(kind, group=None):
    return {'kind': kind, **{name: words[0] for name, words in CHOICES.get(kind, {}).items()},
            **{name: spec[0] for name, spec in parameters(kind, group).items()}}


def modifiers_of(effects):
    """{group: cleaned record} of a clip's effects."""
    stored = (effects or {}).get(KEY)
    if not isinstance(stored, dict):
        return {}
    return {group: record for group in GROUPS if (record := clean(stored.get(group), group)) is not None}


def moves_without_keys(effects):
    """True when a modifier moves the layer even where it has no keys (a wiggle)."""
    return any(record['kind'] == 'wiggle' for record in modifiers_of(effects).values())


def _rest_end(points, index):
    """End of the resting stretch after key ``index``, or None when the value moves on."""
    if index == len(points) - 1:
        return math.inf
    if points[index][2] == 'hold' or abs(float(points[index + 1][1]) - float(points[index][1])) < _EPSILON:
        return float(points[index + 1][0])
    return None


def arrival_velocity(points, index, sample):
    """Units per second arriving at key ``index`` (finite difference over ~1 frame)."""
    if index <= 0 or points[index - 1][2] == 'hold':
        return 0.0
    start, end = float(points[index - 1][0]), float(points[index][0])
    window = min(WINDOW_MS, end - start)
    if window <= 0:
        return 0.0
    before = float(sample(points, end - window, points[index][1]))
    return (float(points[index][1]) - before) / (window / 1000.0)


def elastic(dt, record):
    frequency = record['frequency']
    omega = 2 * math.pi * frequency
    return record['amplitude'] * math.sin(omega * dt) / (math.exp(record['decay'] * dt) * omega)


def bounce(dt, record):
    """Height (seconds × unit speed) above the wall ``dt`` seconds after the arrival; always ≥ 0."""
    gravity, restitution = record['gravity'], record['elasticity']
    speed = 1.0
    for _ in range(int(record['jumps'])):
        speed *= restitution
        duration = 2 * speed / gravity
        if dt < duration:
            return max(0.0, speed * dt - gravity * dt * dt / 2)
        dt -= duration
    return 0.0


def duration(record):
    """Seconds after which the modifier has no visible effect."""
    if record['kind'] == 'bounce':
        total, speed = 0.0, 1.0
        for _ in range(int(record['jumps'])):
            speed *= record['elasticity']
            total += 2 * speed / record['gravity']
        return total
    return 7.0 / record['decay']        # e^-7 ≈ 0.1 % of the first swing


def profile(dt, record):
    """Offset per unit of arrival velocity: ``value = key + velocity · profile(dt)``."""
    if dt <= 0:
        return 0.0
    if record['kind'] == 'bounce':
        return -bounce(dt, record)
    return elastic(dt, record)


def _active_arrival(points, ms, record):
    """(key index, dt seconds) of the arrival whose rest covers ``ms``, else None."""
    index = bisect_right(points, ms, key=lambda point: point[0]) - 1
    if index < 1:
        return None
    end = _rest_end(points, index)
    if end is None or ms >= end:
        return None
    dt = (ms - float(points[index][0])) / 1000.0
    if dt >= duration(record):
        return None
    return index, dt


def _lattice(seed, channel, octave, index):
    """A fixed random number in [-1, 1] for one lattice point (integer hash, the same everywhere)."""
    x = (index * 0x9E3779B1 + seed * 0x85EBCA77 + channel * 0xC2B2AE3D + octave * 0x27D4EB2F + 0x165667B1) & 0xFFFFFFFF
    x ^= x >> 15
    x = (x * 0x2C1B3C6D) & 0xFFFFFFFF
    x ^= x >> 12
    x = (x * 0x297A2D39) & 0xFFFFFFFF
    x ^= x >> 15
    return x / 2147483647.5 - 1.0


def _spline(t, seed, channel, octave):
    """Catmull-Rom spline through the lattice values: it passes through each random target.

    Its weights add up to at most 1.25 in absolute value, so targets in [-0.8, 0.8] keep the curve
    inside [-1, 1] without clamping."""
    index = math.floor(t)
    f = t - index
    f2, f3 = f * f, f * f * f
    weights = ((-f3 + 2 * f2 - f) / 2, (3 * f3 - 5 * f2 + 2) / 2, (-3 * f3 + 4 * f2 + f) / 2, (f3 - f2) / 2)
    return 0.8 * sum(weight * _lattice(seed, channel, octave, index + step - 1) for step, weight in enumerate(weights))


def wiggle_noise(seconds, record, channel=0):
    """The wiggle in [-1, 1] at ``seconds``: octaves at double speed and half weight, then normalized."""
    t = seconds * record['frequency']
    total = weight = 0.0
    for octave in range(int(record['octaves'])):
        share = 0.5 ** octave
        total += share * _spline(t * 2 ** octave, int(record['seed']), channel, octave)
        weight += share
    return total / weight


def wiggled(group, key, value, source_ms, record):
    """``value`` of field ``key`` with the wiggle of its group at ``source_ms``."""
    amplitude = record['amplitude']
    channel = list(GROUPS).index(group) * 2 + (GROUPS[group].index(key) if group == 'position' else 0)
    noise = wiggle_noise(source_ms / 1000.0, record, channel)
    if group == 'scale':
        return value * (1 + amplitude * noise)
    if group == 'opacity':
        return value * (1 - amplitude * (0.5 + 0.5 * noise))
    return value + amplitude * noise


def looped(points, ms, record, sample):
    """The value after the last key when the keys loop, or None inside the keys."""
    count = int(record['keys'])
    first = 0 if count < 2 or count >= len(points) else len(points) - count
    start, end = float(points[first][0]), float(points[-1][0])
    if ms <= end or end <= start:
        return None
    if record['mode'] == 'continue':
        window = min(WINDOW_MS, end - float(points[-2][0]))
        if points[-2][2] == 'hold' or window <= 0:
            return float(points[-1][1])
        before = float(sample(points, end - window, points[-1][1]))
        return float(points[-1][1]) + (float(points[-1][1]) - before) / window * (ms - end)
    period = end - start
    turn, offset = divmod(ms - start, period)
    if record['mode'] == 'pingpong' and int(turn) % 2:
        offset = period - offset
    return float(sample(points, start + offset, points[-1][1]))


def apply(values, curves, modifiers, source_ms, sample, fields):
    """Add the modifiers to sampled ``values`` (in place) and return them.

    ``fields`` maps a field key to its ``Parameter`` (for clamping); ``sample`` is the keyframe
    sampler of ``video_keyframe_editor``. A wiggle also moves fields without keys, from the value
    ``values`` already holds (the field's default when it holds none).
    """
    for group, record in modifiers.items():
        kind = record['kind']
        for key in GROUPS[group]:
            points = curves.get(key)
            field = fields.get(key)
            if kind == 'wiggle':
                value = wiggled(group, key, float(values.get(key, field.default if field else 0.)), source_ms, record)
                values[key] = field.clean(value) if field is not None else value
                continue
            if not points or len(points) < 2:
                continue
            if kind == 'loop':
                value = looped(points, source_ms, record, sample)
                if value is not None:
                    values[key] = field.clean(value) if field is not None else value
                continue
            hit = _active_arrival(points, source_ms, record)
            if hit is None:
                continue
            index, dt = hit
            velocity = arrival_velocity(points, index, sample)
            if abs(velocity) < _EPSILON:
                continue
            value = float(points[index][1]) + velocity * profile(dt, record)
            values[key] = field.clean(value) if field is not None else value
    return values


def weak_arrivals(curves, group, sample):
    """Key times whose arrival is so slow (a long ease-out tail) that the physics barely shows."""
    weak = []
    keys = GROUPS[group]
    times = sorted({point[0] for key in keys for point in curves.get(key) or ()})
    for stamp in times:
        speed = average = 0.0
        resting = False
        for key in keys:
            points = curves.get(key) or ()
            index = next((i for i, point in enumerate(points) if point[0] == stamp), None)
            if index is None or index < 1 or _rest_end(points, index) is None:
                continue
            resting = True
            span = (float(points[index][0]) - float(points[index - 1][0])) / 1000.0
            if span > 0 and points[index - 1][2] != 'hold':
                average += ((float(points[index][1]) - float(points[index - 1][1])) / span) ** 2
                speed += arrival_velocity(points, index, sample) ** 2
        if resting and average > _EPSILON and math.sqrt(speed) < WEAK_RATIO * math.sqrt(average):
            weak.append(stamp)
    return weak
