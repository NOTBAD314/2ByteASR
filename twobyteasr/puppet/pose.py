"""The pose of a clip's puppet at a moment: its keyframes sampled, pins that follow another pin carried along, and the
bones and parameters of a layered puppet turned into matrices (no Qt, no engine).

``pose_at`` gives the protocol's ``pose`` (``puppet/README.md``) from the document and the clip's record. The engine
only ever gets places, matrices and offsets; it knows nothing of keyframes, following, bones or parameters.

A channel's value at a moment is its rest value, or what the named animation the clip plays says, or what the clip's
own keys say when it has any (``parameters.Player``); a parameter with neither may move by itself (``parameters``).
Then the parameters' ``keyforms`` are added up: between two stops a straight line, places, turns and warps of several
parameters added, scales and opacities multiplied. The bones' values and what the keyforms add to them give the
bones' skin matrices, constraints included (``skeleton.py``). A part that hangs on a bone gets the bone's matrix after
its own keyforms' (about its ``origin``) as ``m``; one whose mesh has weights only its own, the engine carries its
vertices by ``bones``. Pins are places in their part's own picture, before ``m``: ``place_matrix`` is what takes them
to the canvas.

``Clip`` is a document and a record made ready, for many moments of one clip; ``State`` what it finds at a moment;
``pose_at`` and ``_poses`` make poses of it. Only what is not at rest is named, and ``parts``, ``bones`` and ``shapes``
are there only when something is named in them, so a document without them has the poses it always had. Poses of the
frames before the one that is drawn (``_poses``) hold only what the sway chains go by: the root, the pins, the
matrices of parts with chains and of the bones that carry those parts' meshes.

Following. A pin, or a chain for all its nodes, may name in ``follow`` the pin it goes with (``document.py`` checks
it). Once the keys are sampled, the followed pin F has moved from its rest position f to (x, y), turned by r and grown
by s; a pin P that follows it, itself at p by its own keys (or its rest position), goes to

    F + s R(r) (p - f),      R(r) (dx, dy) = (cos r dx - sin r dy, sin r dx + cos r dy)   (clockwise on screen, y down)

and its rotation and scale get F's added and multiplied. F's own following is done first, so a pin that follows a pin
that follows is carried by both. While F is exactly at rest nothing is changed, not a bit: the pose is the one without
``follow``. A pin that follows a moved pin is named in the pose even without keys of its own. Fixed pins never follow.
What ``follow`` names but the document does not have (a switched-off part is taken out of the document that is drawn,
``rig.drawn_document``) carries nobody: its followers stay where their own keys put them.

A chain then sways behind positions that were carried: turning a head pin whips the hair that follows it. The keys of a
baked chain say where its nodes are before following too (``unfollowed`` makes them from the simulated positions), and
it follows like any other, whole: moving the head afterwards moves the hair with it.
"""
from __future__ import annotations

import json
import math
from bisect import bisect_right
from collections import OrderedDict
from collections.abc import Mapping

from . import parameters, physics, skeleton
from .parameters import _key_time, _number, _sampled  # noqa: F401  (also used from here)

_FIELDS = ('x', 'y', 'rotation', 'scale')
_REST_ROOT = {'x': 0.0, 'y': 0.0, 'rotation': 0.0, 'scale': 1.0}
_NUMBER_BYTES = 24          # the longest a float of a pose is written: -2.2250738585072014e-308


def _rest_positions(document) -> dict[str, tuple[float, float]]:
    pins = document.get('pins') if isinstance(document, Mapping) else None
    rest = {}
    for pin in pins if isinstance(pins, (list, tuple)) else ():
        if not isinstance(pin, Mapping):
            continue
        name, position = pin.get('id'), pin.get('position')
        if isinstance(name, str) and name and isinstance(position, (list, tuple)) and len(position) == 2:
            x, y = _number(position[0]), _number(position[1])
            if x is not None and y is not None:
                rest[name] = (x, y)
    return rest


def _target(channel, rest) -> tuple[str | None, str] | None:
    """(pin id or None for the root, field) of a channel name M1.2 knows, else None."""
    if not isinstance(channel, str):
        return None
    if channel.startswith('root.'):
        field = channel[len('root.'):]
        return (None, field) if field in _FIELDS else None
    if channel.startswith('pin:'):
        name, dot, field = channel[len('pin:'):].rpartition('.')
        if dot and field in _FIELDS and name in rest:
            return name, field
    return None


def pose_at(document: Mapping, binding: Mapping, time_ms: float) -> dict:
    """The protocol's ``pose`` for the clip's record at ``time_ms``; pure, never raises.

    ``binding['keys']`` is ``{channel: [[source_ms, value, curve], ...]}`` like the app's video keyframes,
    sampled with ``video_keyframes.sample``. Channels: ``root.x``, ``root.y`` (canvas pixels, 0),
    ``root.rotation`` (degrees, clockwise on screen, 0), ``root.scale`` (1); for each pin of the document
    ``pin:<id>.x`` / ``.y`` (canvas pixels, absolute; the pin's rest position), ``.rotation`` (degrees, 0)
    and ``.scale`` (1). Rotations go out in radians. Only pins with a usable channel are named (the engine
    keeps the others at rest). Unknown channels are ignored, and so is a channel that is not such a list or
    whose keys around ``time_ms`` cannot be sampled to a finite value (``_sampled`` says which keys it
    reads): the value keeps its default; a scale not above 0 keeps 1. Each channel costs O(log keys).
    Then pins that follow a pin that moved are carried along and named too (see the module's text).
    Without usable keys: ``{'root': {x: 0, y: 0, rotation: 0, scale: 1}, 'pins': {}}``.

    ``bone:<id>.rotation`` / ``.x`` / ``.y`` / ``.scale_x`` / ``.scale_y``, ``param:<id>``, ``part:<id>.opacity`` and
    ``shape:<id>`` move what the document has of these (see the module's text); an ``opacity`` given is the part's
    final one."""
    return Clip(document, binding).pose(time_ms)


def links(document) -> dict[str, str]:
    """{pin id: the pin it follows}: what ``follow`` says of each pin, and of each pins chain for all its nodes, to a
    pin the document has. Fixed pins follow nothing."""
    chains = [chain for chain in physics._items(document, 'chains')
              if 'follow' in chain and chain.get('kind') == 'pins']
    single = [pin for pin in physics._items(document, 'pins') if 'follow' in pin]
    if not chains and not single:
        return {}
    kinds = {name: pin.get('kind') for name, pin in physics._named(document, 'pins').items()}
    wanted = []
    for chain in chains:
        nodes = chain.get('nodes')
        if isinstance(nodes, (list, tuple)):
            wanted += [(node, chain['follow']) for node in nodes]
    out = {}
    for node, followed in wanted + [(pin.get('id'), pin['follow']) for pin in single]:
        if (isinstance(node, str) and isinstance(followed, str) and followed in kinds
                and kinds.get(node, 'fixed') != 'fixed'):
            out.setdefault(node, followed)
    return out


def _followers(document, rest) -> list[tuple]:
    """``links`` as ``_carry`` applies them: (followed pin, its rest x and y, [(pin, its rest x and y), ...]),
    a followed pin's own following before its followers'. Pins that lead round in a ring follow nothing."""
    found = links(document)
    depth = {}
    for pin in found:
        path, at = [], pin
        while at in found and at not in depth and at not in path:
            path.append(at)
            at = found[at]
        above = depth.get(at, 0) if at not in path else None                # None: round in a ring
        for step in reversed(path):
            above = None if above is None else above + 1
            depth[step] = above
    groups = {}
    for pin, followed in found.items():
        if depth[pin] is not None and pin in rest and followed in rest:
            groups.setdefault((depth[pin], followed), []).append((pin, *rest[pin]))
    return [(followed, *rest[followed], group) for (_depth, followed), group in
            sorted(groups.items(), key=lambda item: item[0][0])]


def carried(pose: Mapping, rest, point) -> tuple[float, float]:
    """Where ``point`` goes with a pin whose rest position is ``rest`` and whose pose is ``pose`` (radians)."""
    dx, dy = point[0] - rest[0], point[1] - rest[1]
    c, s = pose['scale'] * math.cos(pose['rotation']), pose['scale'] * math.sin(pose['rotation'])
    return pose['x'] + (c * dx - s * dy), pose['y'] + (s * dx + c * dy)


def uncarried(pose: Mapping, rest, point) -> tuple[float, float]:
    """The point that ``carried`` takes to ``point``."""
    dx, dy = point[0] - pose['x'], point[1] - pose['y']
    c, s = math.cos(pose['rotation']) / pose['scale'], math.sin(pose['rotation']) / pose['scale']
    return rest[0] + (c * dx + s * dy), rest[1] + (c * dy - s * dx)


def _carry(pins: dict, followers: list[tuple]) -> None:
    """Move the pins that follow a pin which is not at rest, in ``pins`` (a pose's) itself."""
    for followed, fx, fy, group in followers:
        pose = pins.get(followed)
        if pose is None or pose['x'] == fx and pose['y'] == fy and pose['rotation'] == 0 and pose['scale'] == 1:
            continue
        rotation, scale = pose['rotation'], pose['scale']
        c, s = scale * math.cos(rotation), scale * math.sin(rotation)
        for name, x, y in group:
            own = pins.get(name)
            if own is None:
                own = {'x': x, 'y': y, 'rotation': 0.0, 'scale': 1.0}
            dx, dy = own['x'] - fx, own['y'] - fy
            moved = {'x': pose['x'] + (c * dx - s * dy), 'y': pose['y'] + (s * dx + c * dy),
                     'rotation': own['rotation'] + rotation, 'scale': own['scale'] * scale}
            if all(map(math.isfinite, moved.values())) and moved['scale'] > 0:     # else it stays where it is
                pins[name] = moved


# ---------------------------------------------------------------- the rig of a document

_IDLE = (0., 0., 0., 1., 1., 1.)        # a keyform's x, y, rotation, scale_x, scale_y, opacity that change nothing
_SECTIONS = ('parts', 'meshes', 'chains', 'pins', 'bones', 'ik', 'parameters', 'keyforms', 'shapes')
_RIG = ('bones', 'parameters', 'keyforms', 'shapes')
_KEPT = 8


class _Part:
    __slots__ = ('name', 'bone', 'opacity', 'origin', 'visible', 'warp', 'chained')


class _Rig:
    """What the parts, bones, parameters, keyforms and shapes of a document say, made ready once.

    ``parts``: {id: _Part}; ``bone`` is the number of the bone that carries the part whole, -1 for none. ``forms``:
    (number of its parameter, 'part' or the number of a bone, the part's id, its stops' values, its stops). ``worn``:
    the numbers of the bones that weights name; ``chained``: those of meshes with a sway chain."""

    def __init__(self, document):
        self.skeleton = skeleton.of(document) or skeleton.Skeleton(())
        index = self.skeleton.index
        self.params = parameters.parameters(document)
        self.params = [(item['id'], parameters.limits(item), parameters.auto_of(item)) for item in self.params]
        self.shapes = [item['id'] for item in physics._items(document, 'shapes') if isinstance(item.get('id'), str)]
        self.meshes = physics._named(document, 'meshes')
        self._places = {}
        swaying = {self.meshes[pin['mesh']]['id'] for nodes in physics._simulated(document).values()
                   for pin in physics._items(document, 'pins') if pin.get('id') in nodes and pin.get('mesh') in self.meshes}
        worn, chained, weighted = set(), set(), set()
        for name, mesh in self.meshes.items():
            names = (mesh.get('weights') or {}).get('bones') or ()
            if names:
                weighted.add(mesh.get('part'))
                found = {index[bone] for bone in names if bone in index}
                worn |= found
                chained |= found if name in swaying else set()
        self.worn, self.chained = sorted(worn), sorted(chained)
        self.parts = {}
        for item in physics._items(document, 'parts'):
            part = self.parts[item['id']] = _Part()
            part.name, part.visible = item['id'], item.get('visible') is not False
            part.bone = -1 if item['id'] in weighted else index.get(item.get('bone'), -1)
            opacity = _number(item.get('opacity'))
            part.opacity = 1. if opacity is None else opacity
            part.origin = tuple(_number(value) or 0. for value in item.get('origin') or (0, 0))
            warp = item.get('warp') or {}
            part.warp = 2 * (int(warp.get('cols', 4)) + 1) * (int(warp.get('rows', 4)) + 1)
            part.chained = any(self.meshes[mesh].get('part') == item['id'] for mesh in swaying)
        numbers = {name: k for k, (name, _limits, _auto) in enumerate(self.params)}
        self.forms = []
        for form in document.get('keyforms') or ():
            kind, _colon, target = str(form.get('target')).partition(':')
            if form.get('param') in numbers and (target in self.parts if kind == 'part' else target in index):
                size = self.parts[target].warp if kind == 'part' else 0
                stops = [(float(stop['value']), self._stop(stop, size)) for stop in form['at']]
                self.forms.append((numbers[form['param']], 'part' if kind == 'part' else index[target], target,
                                   [value for value, _stop in stops], [stop for _value, stop in stops]))

    @staticmethod
    def _stop(stop, size) -> tuple:
        """(x, y, rotation, scale_x, scale_y, opacity), the warp as an array or None, whether it changes nothing."""
        numbers = tuple(rest if (value := _number(stop.get(field))) is None else value for field, rest in
                        zip(('x', 'y', 'rotation', 'scale_x', 'scale_y', 'opacity'), _IDLE))
        warp = stop.get('warp')
        if warp is not None and len(warp) == size and any(warp):
            import numpy as np
            warp = np.array(warp, float)
        else:
            warp = None
        return numbers, warp, warp is None and numbers == _IDLE

    def formed(self, values, warps: bool) -> tuple[dict, dict]:
        """({part id: [x, y, rotation, scale_x, scale_y, opacity, warp]}, {bone's number: the same}) that the keyforms
        add up to when the parameters have these values; only what some keyform changes."""
        parts, bones = {}, {}
        for number, kind, target, stops, rows in self.forms:
            value = values[number]
            k = bisect_right(stops, value)
            if k == 0 or k == len(stops):
                now, warp, idle = rows[0 if k == 0 else -1]
                if idle:
                    continue
            else:
                (now, warp, idle), (then, other, still) = rows[k - 1], rows[k]
                share = (value - stops[k - 1]) / (stops[k] - stops[k - 1])
                if share == 0:
                    if idle:
                        continue
                elif idle and still:
                    continue
                else:
                    now = [a + (b - a) * share for a, b in zip(now, then)]
                    if warps and (warp is not None or other is not None):
                        warp = other * share if warp is None else warp * (1 - share) if other is None else (
                            warp + (other - warp) * share)
            table, key = (parts, target) if kind == 'part' else (bones, kind)
            have = table.get(key)
            if have is None:
                table[key] = [*now, warp]
                continue
            have[0] += now[0]
            have[1] += now[1]
            have[2] += now[2]
            have[3] *= now[3]
            have[4] *= now[4]
            have[5] *= now[5]
            if warp is not None:
                have[6] = warp if have[6] is None else have[6] + warp
        return parts, bones

    def held(self, mesh: str, at) -> list | None:
        """[(bone's number, weight)] of the vertex of a weighted mesh that is nearest to ``at``, where the engine takes
        hold of a pin; None for a mesh without weights."""
        item = self.meshes.get(mesh) or {}
        weights = item.get('weights')
        if not weights:
            return None
        key = mesh, float(at[0]), float(at[1])
        if key not in self._places:
            points = item['vertices']
            nearest = min(range(len(points) // 2),
                          key=lambda k: (points[2 * k] - key[1]) ** 2 + (points[2 * k + 1] - key[2]) ** 2)
            data, start = weights['data'], 0
            for _vertex in range(nearest):
                start += 1 + 2 * int(data[start])
            pairs = data[start + 1:start + 1 + 2 * int(data[start])]
            self._places[key] = [(self.skeleton.index[weights['bones'][int(bone)]], float(weight))
                                 for bone, weight in zip(pairs[::2], pairs[1::2])]
        return self._places[key]


_rigs: OrderedDict[tuple, tuple] = OrderedDict()


def _rig(document) -> _Rig | None:
    """The document's ``_Rig``, the last few kept (by its very sections: documents are replaced, never changed in
    place); None for a document that has only pins and chains."""
    if not isinstance(document, Mapping) or not any(document.get(section) for section in _RIG):
        return None
    held = [document.get(section) for section in _SECTIONS]
    key = tuple(id(section) if section else 0 for section in held)
    kept = _rigs.get(key)
    if kept is None:
        kept = _rigs[key] = held, _Rig(document)
        while len(_rigs) > _KEPT:
            _rigs.pop(next(iter(_rigs)), None)
    return kept[1]


# ---------------------------------------------------------------- a clip made ready

class State:
    """What a clip's puppet is at a moment. ``root`` and ``pins`` as in a pose; ``own``: {a bone's number: its five
    values by the clip's channels}, ``values``: the same with what keyforms and constraints add, ``skins``: every bone's
    skin matrix, None at rest; ``params``: the parameters' values in the document's order; ``parts``: {part id: [m or
    None, opacity or None, warp or None]}; ``shapes``: {id: weight}."""
    __slots__ = ('root', 'pins', 'own', 'values', 'skins', 'params', 'parts', 'shapes')

    def __init__(self, root, pins):
        self.root, self.pins = root, pins
        self.own, self.values, self.skins, self.params, self.parts, self.shapes = {}, {}, [], [], {}, {}


class Clip:
    """A document and a clip's record made ready for many moments; what neither's change costs is worked out once.
    Neither is changed, or may be changed in place, while this is used."""

    def __init__(self, document, record):
        self.rest, self.known, self.followers, self.rig, self.player = {}, [], [], None, parameters.Player({}, {})
        self.params, self.bones, self.opacities, self.shapes = [], [], [], []
        self.drives = []
        try:
            self._read_pins(document, record)
        except Exception:               # a record that cannot be read: every pose is the rest pose
            self.known = []
        try:
            self._read_rig(document, record)
        except Exception:               # a rig nobody checked: the pins alone
            self.rig = None

    def _read_pins(self, document, record):
        self.player = parameters.Player(document, record)
        tracks = self.player.tracks
        if not tracks:
            return
        if any(isinstance(key, str) and key.startswith('chain:') for key in tracks):
            chains = physics._named(document, 'chains')
            for name in physics.active_chains(document, record):
                field = physics.drive_field(chains[name])
                track = tracks.get(f'chain:{name}.{field}')
                if track is not None:
                    self.drives.append((track, name, field))
        self.rest = _rest_positions(document)
        for channel, track in tracks.items():
            target = _target(channel, self.rest)
            if target is not None:
                self.known.append((track, *target))
        self.followers = _followers(document, self.rest)

    def _read_rig(self, document, record):
        rig = _rig(document)
        tracks, acts = self.player.tracks, self.player.acts
        faded = [(name[5:-8], track) for name, track in tracks.items()
                 if isinstance(name, str) and name.startswith('part:') and name.endswith('.opacity')]
        if rig is None:
            if not faded:
                return
            rig = _Rig(document)
        self.params = [tracks.get(f'param:{name}') for name, _limits, _auto in rig.params]
        for name, i in rig.skeleton.index.items():
            for k, field in enumerate(skeleton.BONE_FIELDS):
                channel = f'bone:{name}.{field}'
                track, acted = tracks.get(channel), acts is not None and channel in acts.channels
                if track is not None or acted:
                    self.bones.append((i, k, track, channel if acted else None))
        self.opacities = [(name, track) for name, track in faded if name in rig.parts]
        self.shapes = [(name, track) for name in rig.shapes if (track := tracks.get(f'shape:{name}')) is not None]
        self.rig = rig

    # ---- a moment

    def state(self, time_ms, warps: bool = True) -> State:
        """What the puppet is at source time ``time_ms``; never raises."""
        try:
            state = State(*self._pins(time_ms))
        except Exception:               # never raises: a binding it cannot read draws the rest pose
            state = State(dict(_REST_ROOT), {})
        if self.rig is not None:
            try:
                self._rigged(state, time_ms, warps)
            except Exception:
                state = State(state.root, state.pins)
                state.skins = [None] * len(self.rig.skeleton.names)
        return state

    def _pins(self, time_ms) -> tuple[dict, dict]:
        root, pins = dict(_REST_ROOT), {}
        if not self.known:
            return root, pins
        sampled, clock = self.player.sampled, self.player.clock(time_ms)
        for track, name, field in self.known:
            value = sampled(track, time_ms, clock)
            if value is None:
                continue
            if field == 'rotation':
                value = math.radians(value)
            elif field == 'scale' and not value > 0:
                continue
            if name is None:
                root[field] = value
            else:
                x, y = self.rest[name]
                pins.setdefault(name, {'x': x, 'y': y, 'rotation': 0.0, 'scale': 1.0})[field] = value
        if self.followers:
            _carry(pins, self.followers)
        return root, pins

    def _rigged(self, state, time_ms, warps):
        rig, player, sampled, clock = self.rig, self.player, self.player.sampled, self.player.clock(time_ms)
        state.params = [player.value(name, bounds, auto, track, time_ms, clock)
                        for (name, bounds, auto), track in zip(rig.params, self.params)]
        parts, bones = rig.formed(state.params, warps) if rig.forms else ({}, {})
        for i, k, track, acted in self.bones:
            value = None if track is None else sampled(track, time_ms, clock)
            if acted is not None:
                value = player.acts.over(acted, skeleton.REST[k] if value is None else value, time_ms)
            if value is not None:
                state.own.setdefault(i, list(skeleton.REST))[k] = value
        values = state.values = {i: list(own) for i, own in state.own.items()}
        for i, (x, y, rotation, scale_x, scale_y, _opacity, _warp) in bones.items():
            value = values.setdefault(i, list(skeleton.REST))
            value[0] += rotation
            value[1] += x
            value[2] += y
            value[3] *= scale_x
            value[4] *= scale_y
        skins = state.skins = rig.skeleton.solved(values)
        faded = {name: value for name, track in self.opacities if (value := sampled(track, time_ms, clock)) is not None}
        for name, part in rig.parts.items():
            m = skins[part.bone] if part.bone >= 0 else None
            form, opacity, warp = parts.get(name), faded.get(name, part.opacity), None
            if form is not None:
                x, y, rotation, scale_x, scale_y, times, warp = form
                if (x, y, rotation, scale_x, scale_y) != _IDLE[:5]:
                    own = skeleton.about(part.origin, rotation, scale_x, scale_y, x, y)
                    m = own if m is None else skeleton.product(m, own)
                opacity *= times
            if m is None and warp is None and opacity == part.opacity:
                continue
            if m is not None and (m == skeleton.IDENTITY or not all(map(math.isfinite, m))):
                m = None
            opacity = min(max(opacity, 0.), 1.)
            state.parts[name] = [m, None if opacity == part.opacity else opacity, warp]
        for name, track in self.shapes:
            value = sampled(track, time_ms, clock)
            if value:
                state.shapes[name] = value

    # ---- poses

    def pose(self, time_ms, drawn: bool = True) -> dict:
        """The protocol's pose at ``time_ms``; ``drawn`` False: only what the sway chains go by."""
        state = self.state(time_ms, drawn)
        pose = {'root': state.root, 'pins': state.pins}
        if self.drives:
            clock = self.player.clock(time_ms)
            for track, name, field in self.drives:
                value = self.player.sampled(track, time_ms, clock)
                if value is not None:
                    pose.setdefault('chains', {})[name] = {field: max(0., min(value, physics.DRIVE_MAX[field]))}
        rig = self.rig
        if rig is None:
            return pose
        parts = {}
        for name, (m, opacity, warp) in state.parts.items():
            part = rig.parts[name]
            if not part.visible or not (drawn or part.chained):
                continue
            named = {}
            hidden = (part.opacity if opacity is None else opacity) == 0
            if m is not None and (part.chained or not hidden):
                named['m'] = list(m)
            if drawn and opacity is not None:
                named['opacity'] = opacity
            if drawn and warp is not None and not hidden:
                named['warp'] = warp.tolist()
            if named:
                parts[name] = named
        bones = {rig.skeleton.names[i]: list(state.skins[i]) for i in (rig.worn if drawn else rig.chained)
                 if state.skins[i] is not None}
        for name, found in (('parts', parts), ('bones', bones), ('shapes', dict(state.shapes) if drawn else {})):
            if found:
                pose[name] = found
        return pose

    def bounds(self) -> tuple[int, int]:
        """At least the bytes a pose of ``_poses``, and one that is drawn, takes in a request line at any moment."""
        names = {name for _track, name, _field in self.known if name is not None}
        names.update(name for _followed, _x, _y, group in self.followers for name, *_at in group)
        fields = len('{"x":,"y":,"rotation":,"scale":}') + 4 * _NUMBER_BYTES

        def named(name):
            return len(json.dumps(name, ensure_ascii=False).encode('utf-8')) + len(':,')
        least = len('{"root":,"pins":{}}') + fields + sum(named(name) + fields for name in names)
        if self.drives:
            least += len(',"chains":{}') + sum(named(name) + len('{"depth":}') + _NUMBER_BYTES
                                               for _track, name, _field in self.drives)
        rig = self.rig
        if rig is None:
            return least, least
        matrix = len('[,,,,,]') + 6 * _NUMBER_BYTES
        least += len(',"parts":{},"bones":{}') + sum(
            named(name) + len('{"m":}') + matrix for name, part in rig.parts.items() if part.chained) + sum(
            named(rig.skeleton.names[i]) + matrix for i in rig.chained)
        whole = least + len(',"shapes":{}') + sum(named(name) + _NUMBER_BYTES for name, _track in self.shapes) + sum(
            named(rig.skeleton.names[i]) + matrix for i in rig.worn)
        warped = {target for _number_, kind, target, _stops, rows in rig.forms if kind == 'part'
                  and any(warp is not None for _now, warp, _idle in rows)}
        for name, part in rig.parts.items():
            if part.visible:
                whole += named(name) + len('{"m":,"opacity":}') + matrix + _NUMBER_BYTES
                if name in warped:
                    whole += len(',"warp":[]') + part.warp * (_NUMBER_BYTES + 1)
        return least, whole


def state_at(document, record, time_ms) -> State:
    """What the puppet is at ``time_ms`` (``State``), for the tools."""
    return Clip(document, record).state(time_ms)


def root_matrix(document, root) -> tuple:
    """What a pose's root does to the canvas: turned and scaled about its middle, then moved."""
    middle = document['canvas']['width'] / 2, document['canvas']['height'] / 2
    return skeleton.about(middle, math.degrees(root['rotation']), root['scale'], root['scale'], root['x'], root['y'])


def place_matrix(document, state: State, mesh: str, at) -> tuple | None:
    """What takes a place of the picture at rest on this mesh, such as a pin's, to the canvas before the root: the
    part's ``m`` and, for a mesh with weights, the bones that hold the vertex there. None: it stays."""
    rig = _rig(document)
    if rig is None or mesh not in rig.meshes:
        return None
    found, m = state.parts.get(rig.meshes[mesh].get('part')), None
    if found is not None:
        m = found[0]
    held = rig.held(mesh, at)
    if not held or all(state.skins[i] is None for i, _weight in held):
        return m
    total = sum(weight for _i, weight in held)
    if total <= 0:
        return m
    skin = tuple(sum(weight * (state.skins[i] or skeleton.IDENTITY)[k] for i, weight in held) / total for k in range(6))
    return skin if m is None else skeleton.product(m, skin)


def _pose_bound(document, binding) -> int:
    """At least the bytes any pose of ``_poses(document, binding, ...)`` takes in a request line:
    each number a float at its longest, every pin a channel names and every pin that follows another. Lets a
    request's length be checked without writing its poses (``engine_renderer._sim_line_length``); worked out
    once per clip and frame rate (``Clip.bounds``, which also has the bound of a pose that is drawn)."""
    return Clip(document, binding).bounds()[0]


def _poses(document, binding, fps: float, first: int, last: int) -> list[dict]:
    """The poses of frames first..last that a simulation goes by, each sampled at ``physics.frame_ms``; the clip and
    the document made ready once for all of them."""
    clip = Clip(document, binding)
    return [clip.pose(physics.frame_ms(n, fps), False) for n in range(first, last + 1)]


def unfollowed(document, record, positions: Mapping, first: int, last: int, fps: float) -> dict:
    """Positions as drawn, turned into what the pins' own keys have to say for following to bring them there again:
    to be given to ``physics.bake``, which writes them down.

    ``positions``: ``{pin id: [x0, y0, x1, y1, ...]}`` from frame 0 on, as ``EngineRenderer.simulate`` gives them, of
    the pins that are to be baked and no others (a pin may follow one of them, and then goes by these positions).
    ``record``: the clip's, before baking. Returned in the same shape: each place in frames ``first``..``last`` taken
    back through everything that carries the pin at that frame's time, the other frames as they were; the very list
    given for a pin that follows nothing. ``pose_at`` with the baked record then gives ``positions`` at those frames
    again, to rounding. A place that is no number once taken back stays as given. ``document``: the one that is drawn."""
    clip = Clip(document, record)
    known, followers = clip.known, clip.followers
    above = {name: followed for followed, _x, _y, group in followers for name, *_at in group}
    needed = set()                          # the pins to be taken back and whatever carries them
    for pin in positions:
        while pin in above and pin not in needed:
            needed.add(pin)
            pin = above[pin]
        needed.add(pin)
    carriers = {above[pin] for pin in needed if pin in above}
    clip.known, clip.followers = [channel for channel in known if channel[1] in carriers], []
    groups = [(followed, x, y, [at for at in group if at[0] in needed]) for followed, x, y, group in followers
              if followed in carriers]
    out = {pin: list(values) if pin in above else values for pin, values in positions.items()}
    if not groups:
        return out
    moving = {pin: positions[pin] for pin in carriers if pin in positions}
    for n in range(first, last + 1):
        pins = clip._pins(physics.frame_ms(n, fps))[1]
        for pin, values in moving.items():
            own = pins.setdefault(pin, {'x': 0.0, 'y': 0.0, 'rotation': 0.0, 'scale': 1.0})
            own['x'], own['y'] = values[2 * n], values[2 * n + 1]
        for followed, fx, fy, group in groups:
            pose = pins.get(followed)
            if pose is None or pose['x'] == fx and pose['y'] == fy and pose['rotation'] == 0 and pose['scale'] == 1:
                continue
            for name, _x, _y in group:
                if name in positions:
                    x, y = uncarried(pose, (fx, fy), positions[name][2 * n:2 * n + 2])
                    if math.isfinite(x) and math.isfinite(y):
                        out[name][2 * n:2 * n + 2] = x, y
                        if name in moving:
                            pins[name]['x'], pins[name]['y'] = x, y
            _carry(pins, [(followed, fx, fy, [at for at in group if at[0] in carriers])])
    return out
