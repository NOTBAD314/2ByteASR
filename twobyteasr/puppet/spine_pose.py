"""Where the bones of a Spine skeleton are: at rest, and at a moment of one of its animations (no engine, no Qt).

Written from the published description of the format. Everything here is in Spine's own space: y up, degrees
counter-clockwise. A matrix is ``(a, b, c, d, x, y)``: a point goes to ``(a px + c py + x, b px + d py + y)``, so
``(a, b)`` is where the bone's own x axis points. ``spine_import`` takes it to the canvas.

``Skeleton(data)``: ``data`` is the skeleton's JSON (``spine_binary`` and ``dragonbones_import`` make the same).
``worlds(moved, settings, skip)``: every bone's world matrix with the changes ``moved`` (``{bone: {field: value}}``,
rotation / x / y / shear_x / shear_y added to the setup pose, scale_x / scale_y multiplied with it), with the IK and
transform constraints, in their order, except the ones named in ``skip``. ``settings``: ``{(kind, name): {field:
value}}`` of constraints an animation changes.

``tracks(animation, old)``: an animation's timelines as keyframes of the app, ``{what: [[ms, value, curve], ...]}``,
``what`` being ``('bone', name, field)``, ``('slot', name, 'attachment' | 'alpha')``, ``('ik' | 'transform', name,
field)`` or ``('deform', skin, slot, attachment)`` (its values are the numbers of the keys in ``deforms``). ``old``:
the curves are written as up to 3.8 (normalised; a turn goes the short way round). A curve that the app has no name
for is sampled 30 times a second.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping

from ..timeline import easing, video_keyframes
from .skeleton import product as times

FPS = 30
FIELDS = {'rotation': 0., 'x': 0., 'y': 0., 'scale_x': 1., 'scale_y': 1., 'shear_x': 0., 'shear_y': 0.}
IDENTITY = (1., 0., 0., 1., 0., 0.)


# ---------------------------------------------------------------- matrices

def turned_area(m) -> float:
    return m[0] * m[3] - m[1] * m[2]


def inverse(m):
    """Of a matrix that flattens everything: of the same with a hair's breadth left."""
    a, b, c, d, x, y = m
    area = turned_area(m)
    if abs(area) < 1e-12:
        size = max(math.hypot(a, b), math.hypot(c, d), 1e-3)
        angle = math.atan2(b, a) if math.hypot(a, b) > 1e-9 else math.atan2(d, c) - math.pi / 2
        a, b = size * math.cos(angle), size * math.sin(angle)
        c, d = -b, a
        area = a * d - b * c
    e, f, g, h = d / area, -b / area, -c / area, a / area
    return e, f, g, h, -(e * x + g * y), -(f * x + h * y)


def point(m, x, y) -> tuple[float, float]:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def local(x, y, rotation, scale_x, scale_y, shear_x=0., shear_y=0.):
    along, across = math.radians(rotation + shear_x), math.radians(rotation + 90 + shear_y)
    return (math.cos(along) * scale_x, math.sin(along) * scale_x, math.cos(across) * scale_y, math.sin(across) * scale_y, x, y)


def wrapped(degrees: float) -> float:
    """The same direction in -180..180."""
    return (degrees + 180.) % 360. - 180.


def _angle(x, y) -> float:
    return math.degrees(math.atan2(y, x))


# ---------------------------------------------------------------- the skeleton

def number(item: Mapping, key: str, default: float = 0.) -> float:
    value = item.get(key, default)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default


class Skeleton:
    def __init__(self, data: Mapping):
        bones = [bone for bone in data.get('bones') or () if isinstance(bone, Mapping)]
        self.names = [str(bone.get('name', '')) for bone in bones]
        self.index = {name: n for n, name in enumerate(self.names)}
        self.parents = [self.index.get(bone.get('parent'), -1) for bone in bones]
        if any(parent >= n for n, parent in enumerate(self.parents)):
            raise ValueError('a bone comes before its parent')
        self.setup = [dict(rotation=number(bone, 'rotation'), x=number(bone, 'x'), y=number(bone, 'y'),
                           scale_x=number(bone, 'scaleX', 1.), scale_y=number(bone, 'scaleY', 1.),
                           shear_x=number(bone, 'shearX'), shear_y=number(bone, 'shearY')) for bone in bones]
        self.lengths = [number(bone, 'length') for bone in bones]
        self.inherit = [str(bone.get('inherit', bone.get('transform', 'normal'))) for bone in bones]
        found = [(number(item, 'order'), kind, item) for kind in ('ik', 'transform') for item in data.get(kind) or ()
                 if isinstance(item, Mapping)]
        self.constraints = [(kind, item) for _order, kind, item in sorted(found, key=lambda row: row[0])
                            if item.get('target') in self.index and item.get('bones')
                            and all(name in self.index for name in item['bones'])]

    def moved_by(self, kind, item) -> set[int]:
        """The bones a constraint itself moves (what hangs on them goes along)."""
        return {self.index[name] for name in item['bones']}

    def children(self, bones: Iterable[int]) -> set[int]:
        """These bones and everything that hangs on them."""
        out = set(bones)
        for n, parent in enumerate(self.parents):
            if parent in out:
                out.add(n)
        return out

    def worlds(self, moved: Mapping | None = None, settings: Mapping | None = None, skip=()) -> list[tuple]:
        pose = [dict(own) for own in self.setup]
        for name, change in (moved or {}).items():
            if name not in self.index:
                continue
            own = pose[self.index[name]]
            for field, value in change.items():
                own[field] = own[field] * value if field.startswith('scale') else own[field] + value
        fixed: dict[int, tuple] = {}                # bones a transform constraint has placed, below their parents
        worlds = self._all(pose, fixed)
        for kind, item in self.constraints:
            if item.get('name') in skip:
                continue
            said = {**item, **((settings or {}).get((kind, item.get('name'))) or {})}
            if kind == 'ik':
                self._reach(pose, worlds, said)
            else:
                self._copy(worlds, fixed, said)
            worlds = self._all(pose, fixed)
        return worlds

    def _all(self, pose, fixed) -> list[tuple]:
        out = []
        for n, parent in enumerate(self.parents):
            above = out[parent] if parent >= 0 else IDENTITY
            out.append(times(above, fixed[n]) if n in fixed else _below(above, pose[n], self.inherit[n] if parent >= 0 else 'normal'))
        return out

    # ---- constraints

    def _reach(self, pose, worlds, said) -> None:
        mix = number(said, 'mix', 1.)
        bones = [self.index[name] for name in said['bones']][:2]
        target = worlds[self.index[said['target']]][4:]
        above = worlds[self.parents[bones[0]]] if self.parents[bones[0]] >= 0 else IDENTITY
        upper = pose[bones[0]]
        if len(bones) == 1:
            if self.inherit[bones[0]] == 'onlyTranslation':
                place = worlds[bones[0]]
                dx, dy = target[0] - place[4], target[1] - place[5]
            else:
                tx, ty = point(inverse(above), *target)
                dx, dy = tx - upper['x'], ty - upper['y']
            if math.hypot(dx, dy) > 1e-6:
                wanted = _angle(dx, dy) - upper['shear_x'] + (180 if upper['scale_x'] < 0 else 0)
                upper['rotation'] += wrapped(wanted - upper['rotation']) * mix
            return
        lower = pose[bones[1]]
        tx, ty = point(inverse(above), *target)
        dx, dy = tx - upper['x'], ty - upper['y']
        joint = lower['x'] * upper['scale_x'], lower['y'] * upper['scale_y']
        first = math.hypot(*joint)
        last = abs(self.lengths[bones[1]] * lower['scale_x'] * upper['scale_x'])
        far = math.hypot(dx, dy)
        if first < 1e-6 or last < 1e-6 or far < 1e-6:
            return
        bend = math.degrees(math.acos(min(1., max(-1., (far * far - first * first - last * last) / (2 * first * last)))))
        if not said.get('bendPositive', True):
            bend = -bend
        start = _angle(dx, dy) - _angle(first + last * math.cos(math.radians(bend)), last * math.sin(math.radians(bend)))
        turn = start - _angle(*joint)
        # The direction of the lower bone, seen from inside the upper one.
        inside = inverse(local(0, 0, turn, upper['scale_x'], upper['scale_y']))
        way = math.radians(start + bend)
        back = _angle(*point(inside, math.cos(way), math.sin(way))) + (180 if lower['scale_x'] < 0 else 0)
        upper['rotation'] += wrapped(turn - upper['shear_x'] - upper['rotation']) * mix
        lower['rotation'] += wrapped(back - lower['shear_x'] - lower['rotation']) * mix

    def _copy(self, worlds, fixed, said) -> None:
        """A transform constraint between world places. One that is ``local`` or ``relative`` is left out."""
        if said.get('local') or said.get('relative'):
            return
        turn = number(said, 'mixRotate', number(said, 'rotateMix', 1.))
        mix_x = number(said, 'mixX', number(said, 'translateMix', 1.))
        mix_y = number(said, 'mixY', mix_x)
        target = worlds[self.index[said['target']]]
        side = 1. if turned_area(target) > 0 else -1.
        for name in said['bones']:
            n = self.index[name]
            a, b, c, d, x, y = worlds[n]
            by = math.radians(wrapped(_angle(*target[:2]) - _angle(a, b) + number(said, 'rotation') * side) * turn)
            cos, sin = math.cos(by), math.sin(by)
            to = point(target, number(said, 'x'), number(said, 'y'))
            placed = (cos * a - sin * b, sin * a + cos * b, cos * c - sin * d, sin * c + cos * d,
                      x + (to[0] - x) * mix_x, y + (to[1] - y) * mix_y)
            above = worlds[self.parents[n]] if self.parents[n] >= 0 else IDENTITY
            fixed[n] = times(inverse(above), placed)


def _below(above, own, inherit: str):
    """The world matrix of a bone with the values ``own`` below ``above``; ``inherit`` says what it takes from it."""
    x, y = point(above, own['x'], own['y'])
    shape = own['scale_x'], own['scale_y'], own['shear_x'], own['shear_y']
    if inherit == 'onlyTranslation':
        return local(x, y, own['rotation'], *shape)
    a, b, c, d = above[:4]
    if inherit == 'noRotationOrReflection':
        size = math.hypot(a, b)
        if size > 1e-6:
            angle, other = _angle(a, b), abs(a * d - b * c) / size
            linear = times(local(0, 0, angle, size, other), local(0, 0, own['rotation'] - angle, *shape))
            return (*linear[:4], x, y)
    if inherit in ('noScale', 'noScaleOrReflection'):
        way = math.radians(own['rotation'])
        zx, zy = a * math.cos(way) + c * math.sin(way), b * math.cos(way) + d * math.sin(way)
        size = math.hypot(zx, zy)
        if size > 1e-6:
            zx, zy = zx / size, zy / size
            side = -1. if inherit == 'noScale' and a * d - b * c < 0 else 1.
            linear = times((zx, zy, -zy * side, zx * side, 0., 0.), local(0, 0, 0, *shape))
            return (*linear[:4], x, y)
    return times(above, local(own['x'], own['y'], own['rotation'], *shape))


# ---------------------------------------------------------------- timelines

def _time(frame) -> float:
    return number(frame, 'time') * 1000.


def _cubic(x1, y1, x2, y2, x: float) -> float:
    low, high = 0., 1.
    for _step in range(40):
        s = (low + high) / 2
        if 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3 < x:
            low = s
        else:
            high = s
    s = (low + high) / 2
    return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3


def _handles(frame, following, start, end, part: int, old: bool):
    """'linear', 'hold', or (x1, y1, x2, y2) with y in units of the value (0: the start's, 1: the end's), or, for two
    keys of one value and a bump between them, in the value itself, the fifth item then True."""
    curve = frame.get('curve')
    if curve is None or curve == 'linear':
        return 'linear'
    if curve == 'stepped':
        return 'hold'
    if old:
        if isinstance(curve, list):
            return (*map(float, curve[:4]), False) if len(curve) >= 4 else 'linear'
        return number(frame, 'curve'), number(frame, 'c2'), number(frame, 'c3', 1.), number(frame, 'c4', 1.), False
    if not isinstance(curve, list) or len(curve) < 4:
        return 'linear'
    x1, y1, x2, y2 = map(float, curve[4 * part:4 * part + 4] if len(curve) >= 4 * part + 4 else curve[:4])
    low, high = number(frame, 'time'), number(following, 'time')
    if high <= low:
        return 'linear'
    x1, x2 = (x1 - low) / (high - low), (x2 - low) / (high - low)
    if abs(end - start) < 1e-9:
        flat = abs(y1 - start) < 1e-6 and abs(y2 - start) < 1e-6
        return 'linear' if flat else (x1, y1 - start, x2, y2 - start, True)
    return x1, (y1 - start) / (end - start), x2, (y2 - start) / (end - start), False


def keyed(frames, values, part: int = 0, old: bool = False, neutral=None) -> list:
    """The app's keyframes of a timeline: ``values`` are the values of its ``frames``, ``part`` says which of the
    curves of a frame is theirs. ``neutral``: what holds before the first key when that is not at the start."""
    out = []
    for n, (frame, value) in enumerate(zip(frames, values)):
        ms = _time(frame)
        if out and ms <= out[-1][0]:
            continue
        if not out and ms > 0 and neutral is not None:
            out.append([0., neutral, 'hold'])
        if n + 1 == len(frames):
            out.append([ms, value, 'linear'])
            break
        end, until = values[n + 1], _time(frames[n + 1])
        shape = _handles(frame, frames[n + 1], value, end, part, old)
        if isinstance(shape, str):
            out.append([ms, value, shape])
            continue
        x1, y1, x2, y2, bump = shape
        low, high = easing.Y_LIMIT
        if not bump and 0 <= x1 <= 1 and 0 <= x2 <= 1 and low <= y1 <= high and low <= y2 <= high:
            out.append([ms, value, easing.bezier(x1, y1, x2, y2)])
            continue
        count = max(1, round((until - ms) * FPS / 1000))
        for step in range(count):
            at = step / count
            gone = _cubic(min(max(x1, 0.), 1.), y1, min(max(x2, 0.), 1.), y2, at)
            if bump:                                # the cubic's own end is the start's value: 3 (1-s)² s y1 + 3 (1-s) s² y2
                gone -= _cubic(min(max(x1, 0.), 1.), 0., min(max(x2, 0.), 1.), 0., at)
            out.append([ms + (until - ms) * at, value + gone * (1. if bump else end - value), 'linear'])
    return out


_BONE_LINES = {                                     # timeline -> [(field, its name in a frame)]
    'translate': (('x', 'x'), ('y', 'y')), 'translatex': (('x', 'value'),), 'translatey': (('y', 'value'),),
    'scale': (('scale_x', 'x'), ('scale_y', 'y')), 'scalex': (('scale_x', 'value'),), 'scaley': (('scale_y', 'value'),),
    'shear': (('shear_x', 'x'), ('shear_y', 'y')), 'shearx': (('shear_x', 'value'),), 'sheary': (('shear_y', 'value'),)}
_IK_LINES = (('mix', 'mix', 1., 0),)
_TRANSFORM_LINES = (('mixRotate', 'rotateMix', 0), ('mixX', 'translateMix', 1), ('mixY', 'translateMix', 2))


def _turns(frames, old: bool) -> list[float]:
    """The angles of a rotate timeline; up to 3.8 each goes on from the last the short way round."""
    angles = [number(frame, 'angle', number(frame, 'value')) for frame in frames]
    if old:
        for n in range(1, len(angles)):
            angles[n] = angles[n - 1] + wrapped(angles[n] - angles[n - 1])
    return angles


def alpha_of(colour, default: float = 1.) -> float:
    """The alpha of 'rrggbbaa' as 0..1."""
    try:
        return int(colour[6:8], 16) / 255 if isinstance(colour, str) and len(colour) >= 8 else default
    except ValueError:
        return default


def _frames(value) -> list[Mapping]:
    return [frame for frame in value if isinstance(frame, Mapping)] if isinstance(value, list) else []


def tracks(animation: Mapping, old: bool, *, turns: bool = False) -> tuple[dict, list, set[str]]:
    """(the tracks, the offsets ``deform`` tracks name by number, what was found that has no track).

    ``turns``: the angles are told with their full turns whatever ``old`` says. An ``attachment`` track holds names
    (None: nothing shown). An offset is ``{'offset': first number, 'vertices': [...]}`` or None for none."""
    out, deforms, left = {}, [], set()
    for name, lines in (animation.get('bones') or {}).items():
        for kind, frames in lines.items():
            frames = _frames(frames)
            if not frames:
                continue
            if kind == 'rotate':
                out['bone', name, 'rotation'] = keyed(frames, _turns(frames, old and not turns), 0, old, 0.)
            elif kind in _BONE_LINES:
                for part, (field, key) in enumerate(_BONE_LINES[kind]):
                    rest = FIELDS[field]
                    out['bone', name, field] = keyed(frames, [number(frame, key, rest) for frame in frames], part, old, rest)
            else:
                left.add('inherit')
    for name, lines in (animation.get('slots') or {}).items():
        for kind, frames in lines.items():
            frames = _frames(frames)
            if not frames:
                continue
            if kind == 'attachment':
                out['slot', name, 'attachment'] = [[_time(frame), frame.get('name'), 'hold'] for frame in frames]
            elif kind in ('color', 'rgba', 'twoColor', 'rgba2', 'alpha'):
                key = {'twoColor': 'light', 'rgba2': 'light'}.get(kind, 'color')
                values = [number(frame, 'value', 1.) if kind == 'alpha' else alpha_of(frame.get(key)) for frame in frames]
                out['slot', name, 'alpha'] = keyed(frames, values, 0 if kind == 'alpha' else 3, old)
                if kind != 'alpha' and any(str(frame.get(key, 'ffffff'))[:6].lower() != str(frames[0].get(key, 'ffffff'))[:6].lower()
                                           for frame in frames):
                    left.add('tint')
            elif kind in ('rgb', 'rgb2'):
                left.add('tint')
    for name, frames in (animation.get('ik') or {}).items():
        frames = _frames(frames)
        if frames:
            out['ik', name, 'mix'] = keyed(frames, [number(frame, 'mix', 1.) for frame in frames], 0, old)
            out['ik', name, 'bendPositive'] = [[_time(frame), bool(frame.get('bendPositive', True)), 'hold'] for frame in frames]
    for name, frames in (animation.get('transform') or {}).items():
        frames = _frames(frames)
        for field, before, part in _TRANSFORM_LINES if frames else ():
            values = [number(frame, field, number(frame, before, number(frame, 'mixX', 1.) if field == 'mixY' else 1.))
                      for frame in frames]
            out['transform', name, field] = keyed(frames, values, part, old)
    for skin, slots in (animation.get('deform') or {}).items():
        for slot, names in slots.items():
            for name, frames in names.items():
                _deform(out, deforms, (skin, slot, name), _frames(frames), old)
    for skin, slots in (animation.get('attachments') or {}).items():
        for slot, names in slots.items():
            for name, lines in names.items():
                _deform(out, deforms, (skin, slot, name), _frames(lines.get('deform')), old)
                if lines.get('sequence'):
                    left.add('sequence')
    for key, what in (('drawOrder', 'order'), ('draworder', 'order'), ('path', 'path'), ('paths', 'path'), ('physics', 'physics'),
                      ('events', 'events')):
        if animation.get(key):
            left.add(what)
    return out, deforms, left


def _deform(out, deforms, where, frames, old) -> None:
    """Keys whose value is the number of their offsets in ``deforms``, each with the curve to the next one. Every
    segment goes from one set of offsets (weight 1 to 0) to the next (0 to 1) along the same curve."""
    if not frames:
        return
    rows = []
    for n, frame in enumerate(frames):
        shape = 'linear' if n + 1 == len(frames) else _handles(frame, frames[n + 1], 0., 1., 0, old)
        if not isinstance(shape, str):
            x1, y1, x2, y2, _bump = shape
            low, high = easing.Y_LIMIT
            shape = easing.bezier(x1, min(max(y1, low), high), x2, min(max(y2, low), high))
        given = frame.get('vertices')
        deforms.append({'offset': int(number(frame, 'offset')), 'vertices': given} if given else None)
        rows.append([_time(frame), len(deforms) - 1, shape])
    out[('deform', *where)] = rows


def length_ms(animation: Mapping) -> float:
    """When the last key of anything in it is."""
    last, left = 0., [animation]
    while left:
        item = left.pop()
        if isinstance(item, Mapping):
            last = max(last, number(item, 'time'))
            left += item.values()
        elif isinstance(item, list) and item and isinstance(item[0], (Mapping, list)):
            left += item
    return last * 1000.


def at(points, ms: float):
    """The value of a track at ``ms`` (a name or a yes / no: the one last said)."""
    if points and not isinstance(points[0][1], (int, float)) or isinstance(points[0][1], bool):
        return video_keyframes.sample(points, ms, None, hold=True)
    return video_keyframes.sample(points, ms, None)


def moment(found: Mapping, ms: float) -> tuple[dict, dict]:
    """(``moved``, ``settings``) for ``Skeleton.worlds`` at ``ms`` of the animation whose tracks these are."""
    moved, settings = {}, {}
    for what, points in found.items():
        if what[0] == 'bone':
            moved.setdefault(what[1], {})[what[2]] = at(points, ms)
        elif what[0] in ('ik', 'transform'):
            settings.setdefault(what[:2], {})[what[2]] = at(points, ms)
    return moved, settings
