"""The bones of a puppet: where they are, what they do to the canvas, and every change the tools make to them
(no Qt, no engine).

A bone lies from its ``head`` to its ``tail`` in the picture at rest (canvas pixels, y down). Its own axes start at
its head, x towards the tail, y a quarter turn clockwise from it; at rest they are only turned and moved, never scaled
(a bone whose tail is its head is not turned). What a bone does at a moment is five values, at rest 0 0 0 1 1:

    rotation        degrees from rest, clockwise on screen, about its head
    x, y            how far its head is moved, canvas pixels along its parent's axes (the canvas's without a parent)
    scale_x, scale_y  how much it grows along itself and across; below 0 it is mirrored

A matrix is ``(a, b, c, d, tx, ty)``: x' = a x + c y + tx, y' = b x + d y + ty, canvas pixels. A bone's **world**
matrix takes its own axes to the canvas; its **skin** matrix, world now times world at rest undone, takes a place of
the picture at rest to where the bone carries it. A child is carried by its parent whole, scale and all.

Two bones may reach for a third's head (``ik``): the upper and the lower are turned so that the lower's tail lies on
it, ``mix`` of the way, or points at it when it is out of reach; ``bend`` 1 turns the lower clockwise on screen from
the upper's direction. A constraint with one bone turns that bone towards the target. They are done in the document's
order, each after everything before it.

``Skeleton`` is a document's bones made ready; ``of(document)`` keeps the last few. The functions below take the
document and the clip's record as they are and return new ones; what they are given is never changed. What cannot be
done raises ``RigError`` (``rig`` has the same class; its codes are in that module's text).

Places and degrees "on the canvas at a moment" (``bone_handles``, ``bone_rotated``, ``bone_reached``,
``bone_placed``) are as the picture shows them, the whole puppet's root included. The keys written are the bone's own:
what its parents, the parameters and the root add is taken out first.
"""
from __future__ import annotations

import math
import re
from collections import OrderedDict
from collections.abc import Mapping

IDENTITY = (1., 0., 0., 1., 0., 0.)
BONE_FIELDS = ('rotation', 'x', 'y', 'scale_x', 'scale_y')
REST = (0., 0., 0., 1., 1.)
MOST = 256                  # bones of a document
LEAST_LENGTH = 1.           # canvas pixels of a bone that is drawn
TOUCHING = .5               # canvas pixels: a child's head this near its parent's tail is joined to it
JOINED = .25                # of the parent's length: near enough for the two to bend as a limb when one is dragged
TRUNK = frozenset({'root', 'hip', 'spine', 'body'})     # tags of bones that a limb's end never pulls along
_KEPT = 8


class RigError(ValueError):
    """``code``: see the text of ``rig.py``."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- matrices

def product(m, n) -> tuple:
    """``m`` after ``n``."""
    a, b, c, d, tx, ty = m
    e, f, g, h, ux, uy = n
    return (a * e + c * f, b * e + d * f, a * g + c * h, b * g + d * h, a * ux + c * uy + tx, b * ux + d * uy + ty)


def moved(m, at) -> tuple[float, float]:
    """Where ``m`` takes the place ``at``."""
    x, y = at
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def inverse(m) -> tuple | None:
    """What undoes ``m``; None when nothing does (a side of no length)."""
    a, b, c, d, tx, ty = m
    size = a * d - b * c
    if not math.isfinite(size) or abs(size) < 1e-12:
        return None
    a, b, c, d = d / size, -b / size, -c / size, a / size
    return a, b, c, d, -(a * tx + c * ty), -(b * tx + d * ty)


def about(at, rotation: float = 0., scale_x: float = 1., scale_y: float = 1., x: float = 0., y: float = 0.) -> tuple:
    """Scaled, then turned by ``rotation`` degrees about ``at``, then moved by (x, y)."""
    px, py = at
    if rotation:
        turn = math.radians(rotation)
        c, s = math.cos(turn), math.sin(turn)
        m = c * scale_x, s * scale_x, -s * scale_y, c * scale_y
    else:
        m = scale_x, 0., 0., scale_y
    return (*m, px + x - (m[0] * px + m[2] * py), py + y - (m[1] * px + m[3] * py))


def turn_of(m) -> float:
    """Degrees a matrix turns the canvas's x axis by."""
    return math.degrees(math.atan2(m[1], m[0]))


def growth(m) -> float:
    """How much longer a matrix makes things, all directions taken together."""
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))


def _nearest_turn(degrees: float) -> float:
    """The same turn within half a round of none."""
    return (degrees + 180.) % 360. - 180.


# ---------------------------------------------------------------- the bones made ready

def _place(value) -> tuple[float, float]:
    return float(value[0]), float(value[1])


class Skeleton:
    """A document's bones and constraints; ``index`` is {id: its number}, a parent's before its children's."""
    __slots__ = ('names', 'index', 'parents', 'heads', 'tails', 'axes', 'below', 'ik')

    def __init__(self, bones, ik=()):
        known = {bone['id']: bone for bone in bones}
        order, placed = [], set()
        for name in known:
            line, at = [], name
            while at in known and at not in placed and at not in line:     # a ring ends where it began
                line.append(at)
                at = known[at].get('parent')
            order += reversed(line)
            placed.update(line)
        self.names = order
        self.index = {name: i for i, name in enumerate(order)}
        self.parents = [self.index.get(known[name].get('parent'), -1) for name in order]
        self.parents = [parent if parent < i else -1 for i, parent in enumerate(self.parents)]
        self.heads = [_place(known[name]['head']) for name in order]
        self.tails = [_place(known[name]['tail']) for name in order]
        self.axes = []
        for (hx, hy), (tx, ty) in zip(self.heads, self.tails):
            length = math.hypot(tx - hx, ty - hy)
            self.axes.append(((tx - hx) / length, (ty - hy) / length) if length > 0 else (1., 0.))
        self.below = [[i] for i in range(len(order))]               # each bone and all it carries, parents first
        for i in range(len(order)):
            at = self.parents[i]
            while at >= 0:
                self.below[at].append(i)
                at = self.parents[at]
        self.ik = []                                                # (bones' numbers, target, bend, mix)
        for item in ik:
            reached = item.get('bones')
            mix = min(max(float(item.get('mix', 1.)), 0.), 1.)
            if (isinstance(reached, (list, tuple)) and 1 <= len(reached) <= 2 and mix > 0
                    and all(name in self.index for name in (*reached, item.get('target')))):
                numbers = [self.index[name] for name in reached]
                if len(numbers) == 1 or numbers[1] in self.below[numbers[0]][1:]:
                    self.ik.append((numbers, self.index[item['target']], -1 if item.get('bend') == -1 else 1, mix))

    def rest_world(self, i) -> tuple:
        (c, s), (x, y) = self.axes[i], self.heads[i]
        return c, s, -s, c, x, y

    def _own(self, i, value) -> tuple:
        """What the bone does by itself to the canvas at rest."""
        rotation, x, y, scale_x, scale_y = value
        hx, hy = self.heads[i]
        turn = math.radians(rotation)
        cr, sr = math.cos(turn), math.sin(turn)
        if scale_x == scale_y:
            a, b, c, d = scale_x * cr, scale_x * sr, -scale_x * sr, scale_x * cr
        else:                                                       # R(axis + rotation) S R(-axis)
            cb, sb = self.axes[i]
            cw, sw = cb * cr - sb * sr, sb * cr + cb * sr
            a, b = cw * scale_x * cb + sw * scale_y * sb, sw * scale_x * cb - cw * scale_y * sb
            c, d = cw * scale_x * sb - sw * scale_y * cb, sw * scale_x * sb + cw * scale_y * cb
        parent = self.parents[i]
        if parent >= 0 and (x or y):
            cp, sp = self.axes[parent]
            x, y = cp * x - sp * y, sp * x + cp * y
        return a, b, c, d, hx + x - (a * hx + c * hy), hy + y - (b * hx + d * hy)

    def skin(self, skins, values, numbers) -> None:
        """Work ``skins`` out anew for these bones, parents first, from ``values`` ({number: its five values}, the
        others at rest). None stands for a bone that carries nothing anywhere."""
        for i in numbers:
            parent, value = self.parents[i], values.get(i)
            carried = skins[parent] if parent >= 0 else None
            if value is None or tuple(value) == REST:
                skins[i] = carried
            else:
                own = self._own(i, value)
                skins[i] = own if carried is None else product(carried, own)

    def solved(self, values: dict) -> list:
        """The skin matrix of every bone, None for one that is where it rests. ``values``: {number: [rotation, x, y,
        scale_x, scale_y]}; the rotations the constraints give are written into it."""
        skins = [None] * len(self.names)
        self.skin(skins, values, range(len(self.names)))
        for numbers, target, bend, mix in self.ik:
            to = moved(skins[target] or IDENTITY, self.heads[target])
            before = {i: values[i][0] if i in values else 0. for i in numbers}
            self.reach(values, skins, numbers, to, bend)
            if mix < 1:
                for i, rotation in before.items():
                    if i in values:
                        values[i][0] = rotation + mix * (values[i][0] - rotation)
            self.skin(skins, values, self.below[numbers[0]])
        return skins

    def _turn(self, values, skins, i, radians: float) -> None:
        """Turn the bone by so much on the canvas."""
        parent = self.parents[i]
        carried = skins[parent] if parent >= 0 else None
        if carried is not None and carried[0] * carried[3] - carried[1] * carried[2] < 0:
            radians = -radians
        values.setdefault(i, list(REST))[0] += math.degrees(radians)

    def reach(self, values, skins, numbers, to, bend: int) -> None:
        """Turn one or two bones so that the last one's tail comes to ``to``, in ``values`` and ``skins`` (of these
        bones and what is between them). A place out of reach is pointed at."""
        first, last = numbers[0], numbers[-1]
        between = [i for i in self.below[first] if last in self.below[i]]
        for _step in range(8):                                      # once, but under a parent that is stretched
            start = moved(skins[first] or IDENTITY, self.heads[first])
            joint = moved(skins[last] or IDENTITY, self.heads[last])
            end = moved(skins[last] or IDENTITY, self.tails[last])
            away = math.dist(start, to)
            if first == last:
                if away < 1e-9 or math.dist(start, end) < 1e-9:
                    return
                turn = _angle(start, to) - _angle(start, end)
                self._turn(values, skins, first, math.remainder(turn, math.tau))
                self.skin(skins, values, between)
                if abs(math.remainder(_angle(start, to) - _angle(start, moved(skins[last], self.tails[last])),
                                      math.tau)) < 1e-7:
                    return
                continue
            upper, lower = math.dist(start, joint), math.dist(joint, end)
            if upper < 1e-9 or lower < 1e-9 or away < 1e-9:
                return
            span = min(max(away, abs(upper - lower)), upper + lower)
            corner = math.acos(min(max((upper * upper + span * span - lower * lower) / (2 * upper * span), -1.), 1.))
            wanted = _angle(start, to) - bend * corner
            self._turn(values, skins, first, math.remainder(wanted - _angle(start, joint), math.tau))
            self.skin(skins, values, between)
            joint = moved(skins[last] or IDENTITY, self.heads[last])
            end = moved(skins[last] or IDENTITY, self.tails[last])
            if math.dist(joint, to) > 1e-9 and math.dist(joint, end) > 1e-9:
                self._turn(values, skins, last, math.remainder(_angle(joint, to) - _angle(joint, end), math.tau))
                self.skin(skins, values, between)
            end = moved(skins[last] or IDENTITY, self.tails[last])
            if math.dist(end, to) - abs(span - away) < 1e-3:
                return


def _angle(a, b) -> float:
    return math.atan2(b[1] - a[1], b[0] - a[0])


_made: OrderedDict[tuple, tuple] = OrderedDict()


def of(document) -> Skeleton | None:
    """The document's bones made ready, the last few documents' kept; None when it has none. Documents are replaced,
    never changed in place, so the very lists are what they are known by."""
    bones = document.get('bones') if isinstance(document, Mapping) else None
    if not bones or not isinstance(bones, (list, tuple)):
        return None
    ik = document.get('ik') or ()
    key = id(bones), id(ik) if ik else 0
    kept = _made.get(key)
    if kept is None:
        kept = _made[key] = bones, ik, Skeleton(bones, ik)          # holding the lists, so their ids stay theirs
        while len(_made) > _KEPT:
            _made.pop(next(iter(_made)), None)
    return kept[2]


# ---------------------------------------------------------------- matrices by name

def _ready(document, values) -> tuple[Skeleton, list]:
    found = of(document)
    if found is None:
        return Skeleton(()), []
    given = {}
    for name, value in (values or {}).items():
        if name in found.index:
            given[found.index[name]] = [float(value.get(field, rest)) for field, rest in zip(BONE_FIELDS, REST)]
    return found, found.solved(given)


def skin_matrices(document, values=None) -> dict[str, tuple]:
    """``{bone id: its skin matrix}`` of every bone. ``values``: ``{bone id: {rotation, x, y, scale_x, scale_y}}``, what
    is not there at rest. The document's constraints are applied."""
    found, skins = _ready(document, values)
    return {name: skin or IDENTITY for name, skin in zip(found.names, skins)}


def world(document, values=None) -> dict[str, tuple]:
    """``{bone id: its world matrix}`` (as ``skin_matrices``)."""
    found, skins = _ready(document, values)
    return {name: found.rest_world(i) if skins[i] is None else product(skins[i], found.rest_world(i))
            for i, name in enumerate(found.names)}


# ---------------------------------------------------------------- the bones of a clip at a moment

def _bone(document, name: str) -> Mapping:
    for bone in document.get('bones') or ():
        if bone['id'] == name:
            return bone
    raise RigError('missing')


def bones(document) -> list[dict]:
    """The document's bones, in its order."""
    return [dict(bone) for bone in document.get('bones') or ()]


def _state(document, record, ms):
    """(the skeleton, its ``pose.State`` at ``ms``, the root's matrix)."""
    from . import pose
    found = of(document)
    if found is None:
        raise RigError('missing')
    state = pose.state_at(document, record, ms)
    return found, state, pose.root_matrix(document, state.root)


def bone_handles(document, record, ms) -> dict[str, dict]:
    """``{bone id: {'head': (x, y), 'tail': (x, y), 'rotation': degrees}}`` of every bone as the picture at ``ms``
    shows it; ``rotation`` is how far it is turned from rest, its parents' turns and the root's included."""
    if of(document) is None:
        return {}
    found, state, root = _state(document, record, ms)
    out = {}
    for i, name in enumerate(found.names):
        m = product(root, state.skins[i] or IDENTITY)
        head, tail = moved(m, found.heads[i]), moved(m, found.tails[i])
        (c, s) = found.axes[i]
        now = math.atan2(m[1] * c + m[3] * s, m[0] * c + m[2] * s)
        out[name] = {'head': head, 'tail': tail, 'rotation': _nearest_turn(math.degrees(now - math.atan2(s, c)))}
    return out


def bone_values(document, record, bone: str, ms) -> dict[str, float]:
    """``{rotation, x, y, scale_x, scale_y}``, what the clip's own keys or its animation say of the bone at ``ms``: the
    numbers ``bone_keyed`` takes, without what parameters and constraints add."""
    from . import pose
    _bone(document, bone)
    own = pose.state_at(document, record, ms).own.get(of(document).index[bone], REST)
    return dict(zip(BONE_FIELDS, own))


def bone_keyed(record, bone: str, ms, **values) -> dict:
    """The record with some of the bone's ``rotation``, ``x``, ``y``, ``scale_x``, ``scale_y`` keyed at ``ms``."""
    from .parameters import channels_keyed
    for field in values:
        if field not in BONE_FIELDS:
            raise ValueError(f'不认识的通道：{field}')
    return channels_keyed(record, ms, {f'bone:{bone}.{field}': value for field, value in values.items()})


def _turned(document, record, ms, found, state, after: dict, names) -> dict:
    """The record with the rotation of these bones keyed by how much further ``after`` turns them than ``state``."""
    for name in names:
        i = found.index[name]
        before = state.values[i][0] if i in state.values else 0.
        by = _nearest_turn(after[i][0] - before) if i in after else 0.
        record = bone_keyed(record, name, ms, rotation=bone_values(document, record, name, ms)['rotation'] + by)
    return record


def bone_rotated(document, record, bone: str, ms, degrees: float) -> dict:
    """The record with the bone's rotation keyed at ``ms`` so that it is turned by ``degrees`` from rest on the canvas,
    as ``bone_handles`` gives its ``rotation``."""
    _bone(document, bone)
    found, state, root = _state(document, record, ms)
    i = found.index[bone]
    by = _nearest_turn(float(degrees) - bone_handles(document, record, ms)[bone]['rotation'])
    values, skins = {k: list(value) for k, value in state.values.items()}, list(state.skins)
    if root[0] * root[3] - root[1] * root[2] < 0:
        by = -by
    found._turn(values, skins, i, math.radians(by))
    return _turned(document, record, ms, found, state, values, (bone,))


def _limb(document, bone: str) -> list[str]:
    """The bones that bend when this one's tail is dragged: its parent too when the two are joined like a limb's, not
    when the parent is the trunk."""
    this = _bone(document, bone)
    parent = next((other for other in document['bones'] if other['id'] == this.get('parent')), None)
    if parent is None or TRUNK & set(parent.get('tags') or ()):
        return [bone]
    length = math.dist(parent['head'], parent['tail'])
    joined = length > 0 and math.dist(parent['tail'], this['head']) <= max(JOINED * length, TOUCHING)
    return [parent['id'], bone] if joined else [bone]


def bone_reached(document, record, bone: str, ms, to) -> dict:
    """The record with keys at ``ms`` that bring the bone's tail to ``to`` on the canvas, as far as it reaches: the
    rotation of the bone and of its parent when they are joined like a limb (``_limb``), else its own. The joint goes on
    bending the way it does. Where a constraint turns the bone, what it reaches for is moved instead."""
    _bone(document, bone)
    found, state, root = _state(document, record, ms)
    i = found.index[bone]
    for numbers, target, _bend, mix in found.ik:
        if i == numbers[-1] and mix > 0:
            return bone_placed(document, record, found.names[target], ms, to)
    undone = inverse(root)
    if undone is None:
        return record
    numbers = [found.index[name] for name in _limb(document, bone)]
    values, skins = {k: list(value) for k, value in state.values.items()}, list(state.skins)
    bend = 1
    if len(numbers) == 2:
        corners = [moved(skins[numbers[0]] or IDENTITY, found.heads[numbers[0]]),
                   moved(skins[i] or IDENTITY, found.heads[i]), moved(skins[i] or IDENTITY, found.tails[i])]
        (ax, ay), (bx, by), (cx, cy) = corners
        bend = -1 if (bx - ax) * (cy - by) - (by - ay) * (cx - bx) < -1e-6 else 1
    found.reach(values, skins, numbers, moved(undone, to), bend)
    return _turned(document, record, ms, found, state, values, [found.names[k] for k in numbers])


def bone_placed(document, record, bone: str, ms, to) -> dict:
    """The record with the bone's ``x`` and ``y`` keyed at ``ms`` so that its head is at ``to`` on the canvas."""
    _bone(document, bone)
    found, state, root = _state(document, record, ms)
    i = found.index[bone]
    parent = found.parents[i]
    carried = root if parent < 0 else product(root, product(state.skins[parent] or IDENTITY, found.rest_world(parent)))
    undone = inverse(carried)
    if undone is None:
        return record
    at = moved(undone, to)
    now = moved(undone, moved(product(root, state.skins[i] or IDENTITY), found.heads[i]))
    own = bone_values(document, record, bone, ms)
    return bone_keyed(record, bone, ms, x=own['x'] + at[0] - now[0], y=own['y'] + at[1] - now[1])


# ---------------------------------------------------------------- changes to the document

def _spot(value) -> list[float]:
    x, y = float(value[0]), float(value[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        raise RigError('outside')
    return [round(x, 3), round(y, 3)]


def _with_bone(document, name: str, /, **fields) -> dict:
    _bone(document, name)
    return {**document, 'bones': [{**bone, **fields} if bone['id'] == name else bone for bone in document['bones']]}


def add_bone(document, head, tail, *, parent: str | None = None, name: str, tags=()) -> tuple[dict, str]:
    """(the document with one more bone, its id ``b<n>``); places in the picture at rest. A bone shorter than a pixel
    is ``RigError('too_short')``."""
    head, tail, there = _spot(head), _spot(tail), list(document.get('bones') or ())
    if math.dist(head, tail) < LEAST_LENGTH:
        raise RigError('too_short')
    if len(there) >= MOST:
        raise RigError('too_many')
    if parent is not None:
        _bone(document, parent)
    numbers = [int(found[1]) for bone in there if (found := re.fullmatch(r'b(\d{1,9})', bone['id']))]
    made = f'b{max(numbers, default=-1) + 1}'
    return {**document, 'bones': [*there, {'id': made, 'name': str(name), 'parent': parent, 'head': head, 'tail': tail,
                                           'tags': list(tags)}]}, made


def bone_moved(document, bone: str, *, head=None, tail=None) -> dict:
    """The bone lies elsewhere in the picture at rest. What is joined to the end that moves stays joined: the heads of
    its children at its tail, and its parent's tail at its head."""
    this = _bone(document, bone)
    if this['head'] == this['tail']:                        # a place only, such as what a constraint reaches for
        head = tail = head or tail
    head, tail = this['head'] if head is None else _spot(head), this['tail'] if tail is None else _spot(tail)
    if math.dist(head, tail) < LEAST_LENGTH and this['head'] != this['tail']:
        raise RigError('too_short')
    out = []
    for other in document['bones']:
        if other['id'] == bone:
            other = {**other, 'head': head, 'tail': tail}
        elif other.get('parent') == bone and math.dist(other['head'], this['tail']) <= TOUCHING:
            if math.dist(other['tail'], tail) >= LEAST_LENGTH:
                other = {**other, 'head': tail}
        elif other['id'] == this.get('parent') and math.dist(other['tail'], this['head']) <= TOUCHING:
            if math.dist(other['head'], head) >= LEAST_LENGTH:
                other = {**other, 'tail': head}
        out.append(other)
    return {**document, 'bones': out}


def bone_renamed(document, bone: str, name: str) -> dict:
    return _with_bone(document, bone, name=str(name))


def bone_parented(document, bone: str, parent: str | None) -> dict:
    """The bone is carried by ``parent``, or by nothing (None). ``RigError('cycle')`` for itself or one it carries."""
    _bone(document, bone)
    if parent is not None:
        by, at = {other['id']: other.get('parent') for other in document['bones']}, parent
        _bone(document, parent)
        while at is not None:
            if at == bone:
                raise RigError('cycle')
            at = by.get(at)
    return _with_bone(document, bone, parent=parent)


def attached(document, part: str, bone: str | None) -> dict:
    """The document's part ``part`` (its id in ``parts``) is carried whole by the bone, or by none (None)."""
    if all(item['id'] != part for item in document['parts']):
        raise RigError('missing')
    if bone is not None:
        _bone(document, bone)

    def changed(item):
        item = {key: value for key, value in item.items() if key != 'bone'}
        return item if bone is None else {**item, 'bone': bone}
    return {**document, 'parts': [changed(item) if item['id'] == part else item for item in document['parts']]}


def _reweighted(weights: Mapping, gone: str, heir: str | None) -> dict | None:
    """A mesh's weights without the bone ``gone``, what it held given to ``heir``, or shared among the others when that
    is None; None when nothing is left."""
    names = list(weights['bones'])
    if gone not in names:
        return dict(weights)
    old = names.index(gone)
    if heir is not None and heir not in names:
        names.append(heir)
    left = [name for name in names if name != gone]
    if not left:
        return None
    renumbered = {i: left.index(name) for i, name in enumerate(names) if name != gone}
    if heir is not None:
        renumbered[old] = left.index(heir)
    data, at, given = [], 0, weights['data']
    while at < len(given):
        held = {}
        for k in range(int(given[at])):
            bone, weight = int(given[at + 1 + 2 * k]), given[at + 2 + 2 * k]
            if bone in renumbered:
                held[renumbered[bone]] = held.get(renumbered[bone], 0.) + weight
        before, total = sum(given[at + 2:at + 1 + 2 * int(given[at]):2]), sum(held.values())
        held = {bone: weight * before / total for bone, weight in held.items() if weight > 0} if total > 0 else {}
        data += [len(held), *(value for pair in sorted(held.items()) for value in pair)]
        at += 1 + 2 * int(given[at])
    return {**weights, 'bones': left, 'data': data}


def remove_bone(document, record, bone: str) -> tuple[dict, dict]:
    """The document and the record without the bone. Its children, the parts it carried and the weights it held go to
    its parent; constraints, keyforms and keys of it go with it."""
    from .acts import without_channels as acts_without
    from .parameters import without_channels, without_tracks
    heir = _bone(document, bone).get('parent')
    if heir is not None and all(other['id'] != heir for other in document['bones']):
        heir = None
    out = {**document, 'bones': [{**other, 'parent': heir} if other.get('parent') == bone else other
                                 for other in document['bones'] if other['id'] != bone]}
    for part in document['parts']:
        if part.get('bone') == bone:
            out = attached(out, part['id'], heir)
    if any(bone in mesh.get('weights', {}).get('bones', ()) for mesh in document['meshes']):
        meshes = []
        for mesh in document['meshes']:
            if bone in mesh.get('weights', {}).get('bones', ()):
                weights = _reweighted(mesh['weights'], bone, heir)
                mesh = {key: value for key, value in mesh.items() if key != 'weights'}
                if weights is not None:
                    mesh['weights'] = weights
            meshes.append(mesh)
        out['meshes'] = meshes
    if out.get('ik'):
        out['ik'] = [item for item in out['ik'] if bone not in (*item['bones'], item['target'])]
    if out.get('keyforms'):
        out['keyforms'] = [form for form in out['keyforms'] if form.get('target') != f'bone:{bone}']

    def its(channel):
        return isinstance(channel, str) and channel.startswith('bone:') and channel[5:].rpartition('.')[0] == bone
    return without_tracks(out, its), acts_without(without_channels(record, its), its)
