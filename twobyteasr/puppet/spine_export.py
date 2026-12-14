"""A puppet as a Spine 4.1 project: ``<name>.json``, ``<name>.atlas`` with its packed pages, and every picture by itself
in ``images/`` for the editor (no Qt; the engine only through ``engine``).

``export(document, textures, folder, name)`` writes the files into ``folder``; give it one that is new. With a clip's
``record`` its own motion goes along as the animation 'clip', ``span`` (source ms) of it.

What becomes what. The skeleton's origin is the middle of the canvas's lower edge; y goes up.

- ``root`` is a bone in the middle of the canvas and does what ``root.*`` does. The document's bones lie below it with
  their own axes, so their turns, moves and scales are the same numbers (y and degrees the other way round). A part that
  parameters move as a whole hangs on a helper bone; one that has weights and is moved as a whole has bones of its own.
- Each part has a slot, in drawing order, with a region when it only lies there and a mesh when it bends.
- Pins have no bones in Spine: where they take the mesh is worked out (``held_mesh``, the engine's own method) and goes
  along as the mesh's ``deform``, 30 moments a second, sway included; so do warps and shapes.
- IK constraints go along. The bones they turn have the turns they end up with as keys, so nothing depends on how
  another program solves them.
- A named animation keeps its keys and curves where nothing else moves the same bone; everything else is sampled, keys
  that a straight line gives are left out.

``skeleton['2bpuppet']`` keeps the canvas and the stage for ``spine_import``, which makes the same picture of it again.
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..i18n import tr
from ..timeline import easing
from . import atlas, held_mesh, parameters, physics, pose, skeleton, weights
from .layers import pixels
from .picture import frame_index
from .spine_import import OWN, thinned
from .spine_pose import wrapped

VERSION = '4.1.24'
FPS = 30
REST = 0., 0., 0., 1., 1., 0.       # what a bone's keys say at rest: rotation, x, y, scale x, scale y, shear y
_LINES = (('rotate', .01), ('translatex', .01), ('translatey', .01), ('scalex', 1e-4), ('scaley', 1e-4), ('sheary', .01))
_CLOSE = .04                        # pixels: a deform key that close to a straight line is left out
_JUMP = .5                          # of opacity from one moment to the next: it is switched, not faded


class Cancelled(Exception):
    """``cancelled()`` was true."""


@dataclass
class Exported:
    files: list[Path]
    notes: list[str] = field(default_factory=list)      # what is not quite the same there, sentences for the user


def export(document: Mapping, textures: Mapping[str, bytes], folder, name: str, *, record: Mapping | None = None, span=(0., 0.),
           rate: float = 1., engine=None, cancelled: Callable[[], bool] | None = None,
           progress: Callable[[float], object] | None = None) -> Exported:
    """Write the project. ``record``: the clip's (``clip_binding.binding``) or None; ``span``: the source times (ms) it
    shows, ``rate``: source ms that pass in one of the timeline's. ``engine``: an ``EngineRenderer``, for the sway of a
    clip and the meshes the engine makes itself; without one nothing sways and such a mesh is a grid (``weights``), which
    bends a little differently. ``progress`` gets 0..1. ``Cancelled``, ``OSError``, what the engine raises."""
    def tick(share=None):
        if cancelled is not None and cancelled():
            raise Cancelled
        if share is not None and progress is not None:
            progress(share)
    folder, name = Path(folder), re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .') or 'puppet'
    maker = _Maker(document, tick, {} if engine is None or record is None else engine.meshes(record))
    animations = {}
    motions = []
    if record is not None and span[1] > span[0]:
        motions.append(('clip', _clip_motion(document, record, span, rate, engine)))
    for item in document.get('animations') or ():
        motions.append((item['name'], _named_motion(document, item, record, engine)))
    for number, (title, motion) in enumerate(motions):
        tick(.7 * number / len(motions))
        moments = motion(tick)
        animations[_free(animations, title)] = maker.prepared(moments)
    pictures = {texture['id']: pixels(textures[texture['id']]) for texture in document['textures']}
    maker.build(pictures)
    told = {}
    for number, (title, moments) in enumerate(animations.items()):
        tick(.7 + .2 * number / len(animations))
        lines = maker.animated(moments)
        if lines:
            told[title] = lines
    data = {**maker.data, 'animations': told}
    return Exported(_written(folder, name, data, maker, pictures, tick), maker.notes)


def _written(folder, name, data, maker, pictures, tick) -> list[Path]:
    from PIL import Image
    folder.mkdir(parents=True, exist_ok=True)
    images = folder / 'images'
    images.mkdir(exist_ok=True)
    used = {maker.regions[key]: picture for key, picture in pictures.items() if key in maker.used}
    pages, places = atlas.pack(used, gap=4)         # generated meshes reach a little past their picture
    files = [f'{name}.png' if not n else f'{name}{n + 1}.png' for n in range(len(pages))]
    out = [folder / f'{name}.json', folder / f'{name}.atlas']
    out[0].write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8', newline='\n')
    out[1].write_text(atlas.spine_text(files, pages, places, used), encoding='utf-8', newline='\n')
    for file, page in zip(files, pages):
        tick()
        Image.fromarray(page).save(folder / file)
        out.append(folder / file)
    for key, picture in used.items():
        tick()
        Image.fromarray(picture).save(images / f'{key}.png')
        out.append(images / f'{key}.png')
    tick(1.)
    return out


def _free(taken, name: str) -> str:
    name = str(name).strip() or 'part'
    return name if name not in taken else next(new for n in range(2, len(taken) + 3) if (new := f'{name} {n}') not in taken)


# ---------------------------------------------------------------- what happens when

@dataclass
class _Moments:
    """A motion looked at: ``times`` in seconds, ``states`` (``pose.State``) with swaying pins where they sway,
    ``tracks``: the keys of a named animation, None for a clip's motion."""
    times: list[float]
    states: list
    tracks: Mapping | None


def _swayed(document, record, states, frames, engine) -> None:
    if engine is None or not physics.active_chains(document, record):
        return
    places = engine.simulate(record, max(frames))
    for state, frame in zip(states, frames):
        for pin, values in places.items():
            own = state.pins.setdefault(pin, {'x': 0., 'y': 0., 'rotation': 0., 'scale': 1.})
            own['x'], own['y'] = values[2 * frame:2 * frame + 2]


def _clip_motion(document, record, span, rate, engine):
    def motion(tick) -> _Moments:
        fps = float(record.get('fps') or FPS)
        first, last = (frame_index(ms, fps) for ms in span)
        frames = list(range(first, max(last, first + 1) + 1))
        clip, states = pose.Clip(document, record), []
        for n in frames:
            tick()
            states.append(clip.state(physics.frame_ms(n, fps)))
        _swayed(document, record, states, frames, engine)
        times = [max(0., (physics.frame_ms(n, fps) - span[0]) / rate / 1000) for n in frames]
        return _Moments(times, states, None)
    return motion


def _named_motion(document, item, clip_record, engine):
    def motion(tick) -> _Moments:
        base = {'id': document['id'], 'fps': FPS, **({} if clip_record is None else {'doc': clip_record['doc']})}
        record = parameters.with_animation(base, item['id'], loop=False)
        length = float(item['duration_ms'])
        frames = list(range(max(1, math.ceil(length * FPS / 1000 - .01)) + 1))
        times = [min(n * 1000 / FPS, length) for n in frames]
        clip, states = pose.Clip(document, record), []
        for ms in times:
            tick()
            states.append(clip.state(ms))
        _swayed(document, record, states, frames, engine if 'doc' in record else None)
        # (keys before the start or after the end have no place there: then everything is sampled)
        told = all(0 <= point[0] <= length for points in item['tracks'].values() for point in points)
        return _Moments([ms / 1000 for ms in times], states, item['tracks'] if told else None)
    return motion


# ---------------------------------------------------------------- the skeleton

class _Part:
    """What a part is there. ``bones``: the names of the bones that carry it (one, or those of its weights, the last
    one for what no bone holds), ``frames`` how these lie on the canvas at rest."""
    __slots__ = ('item', 'name', 'mesh', 'slot', 'bones', 'frames', 'rows', 'own', 'faded', 'bends', 'points', 'uvs', 'triangles', 'pins',
                 'held', 'warping', 'shapes', 'rest', 'size', 'order')


class _Maker:
    def __init__(self, document, tick, generated):
        self.document, self.tick, self.notes, self.generated = document, tick, [], generated
        canvas = document['canvas']
        self.middle = canvas['width'] / 2, canvas['height'] / 2
        self.origin = canvas['width'] / 2, float(canvas['height'])
        self.rig = skeleton.of(document) or skeleton.Skeleton(())
        still = {**document, 'parameters': [{key: value for key, value in item.items() if key != 'auto'}
                                            for item in document.get('parameters') or ()]}
        self.still = pose.Clip(still, {}).state(0.)
        self.forms = {}                             # 'part:<id>' / 'bone:<id>' -> the fields keyforms change
        for form in document.get('keyforms') or ():
            fields = self.forms.setdefault(form['target'], set())
            for stop in form['at']:
                fields.update(key for key, value in stop.items() if key != 'value' and (
                    any(value) if key == 'warp' else value != (1 if key in ('scale_x', 'scale_y', 'opacity') else 0)))
        self._bones()
        self._parts()

    # ---- bones

    def _bones(self):
        rig, names = self.rig, {bone['id']: bone['name'] for bone in self.document.get('bones') or ()}
        self.rows = [{'name': 'root', 'y': round(self.origin[1] - self.middle[1], 4)}]
        self.numbers = {'root': 0}                  # a bone's name there -> its number
        self.carries = {}                           # its name -> state -> the six numbers of ``REST``
        self.frame = {'root': (1., 0., 0., 1., *self.middle)}
        self.named, places = [], {}
        turned = {number for item in rig.ik for number in item[0]}
        for i, bone in enumerate(rig.names):
            parent = self.named[rig.parents[i]] if rig.parents[i] >= 0 else 'root'
            name = _free(self.numbers, names[bone])
            self.named.append(name)
            places[bone] = name
            frame = rig.rest_world(i)
            x, y = skeleton.moved(skeleton.inverse(self.frame[parent]), frame[4:])
            turn = math.degrees(math.atan2(frame[1], frame[0]) - math.atan2(self.frame[parent][1], self.frame[parent][0]))

            def carried(state, i=i, x=x, y=y, turn=turn):
                rotation, dx, dy, scale_x, scale_y = state.values.get(i, skeleton.REST)
                return -(turn + rotation), x + dx, -(y + dy), scale_x, scale_y, 0.
            self._bone(name, parent, frame, carried, length=math.dist(rig.heads[i], rig.tails[i]))
        self.direct = {name for i, (bone, name) in enumerate(places.items()) if i not in turned and f'bone:{bone}' not in self.forms}
        self.places = places
        self.ik = []
        for item in self.document.get('ik') or ():
            numbers = [self.rig.index[bone] for bone in item['bones']]
            if item.get('mix', 1) == 1 and (len(numbers) == 1 or self.rig.parents[numbers[1]] == numbers[0]):
                self.ik.append({'name': _free({row['name'] for row in self.ik}, item.get('name') or 'ik'), 'order': len(self.ik),
                                'bones': [places[bone] for bone in item['bones']], 'target': places[item['target']],
                                'bendPositive': item.get('bend', 1) == -1})

    def _bone(self, name, parent, frame, carried, length=0.):
        self.frame[name], self.carries[name] = frame, carried
        setup = [value if at < 3 or at == 5 or abs(value) > 1e-4 else 1e-4 for at, value in enumerate(carried(self.still))]
        setup[0], setup[5] = wrapped(setup[0]), wrapped(setup[5])
        row = {'name': name, 'parent': parent}
        if length:
            row['length'] = round(length, 3)
        row.update({key: round(value, 5) for key, value, rest in zip(('rotation', 'x', 'y', 'scaleX', 'scaleY', 'shearY'), setup, REST)
                    if abs(value - rest) > 5e-6})
        self.numbers[name] = len(self.rows)
        self.rows.append(row)

    def _helper(self, name, parent: int, frame, matrix) -> str:
        """A bone that goes where ``matrix(state)`` (None: nowhere) takes ``frame``; ``parent``: a bone's number, or -1."""
        name = _free(self.numbers, name)
        above = self.rig.rest_world(parent) if parent >= 0 else self.frame['root']

        def carried(state):
            carries = state.skins[parent] if parent >= 0 and state.skins else None
            here = frame if (own := matrix(state)) is None else skeleton.product(own, frame)
            back = skeleton.inverse(above if carries is None else skeleton.product(carries, above))
            return _taken_apart(skeleton.product(back, here)) if back is not None else REST
        self._bone(name, self.named[parent] if parent >= 0 else 'root', frame, carried)
        return name

    # ---- parts

    def _parts(self):
        document = self.document
        meshes = {mesh['part']: mesh for mesh in document['meshes']}
        self.parts, slots = [], set()
        for item in sorted(document['parts'], key=lambda item: item['order']):
            part = _Part()
            part.item, part.name, part.mesh = item, item['id'], meshes.get(item['id'])
            part.slot = _free(slots, item['name'] or item['id'])
            slots.add(part.slot)
            fields = self.forms.get(f"part:{item['id']}", set())
            part.own = bool(fields & {'x', 'y', 'rotation', 'scale_x', 'scale_y'})
            part.faded, part.warping = 'opacity' in fields, 'warp' in fields
            part.pins = [pin for pin in document['pins'] if part.mesh is not None and pin['mesh'] == part.mesh['id']]
            part.shapes = [shape for shape in document.get('shapes') or () if part.mesh is not None and shape['mesh'] == part.mesh['id']]
            part.bends, part.held, part.rest, part.rows = False, None, None, None
            self._hung(part)
            self.parts.append(part)

    def _hung(self, part):
        """The bones that carry the part."""
        item, rig = part.item, self.rig
        origin = tuple(map(float, item.get('origin') or (0, 0)))

        def matrix(state):
            found = state.parts.get(item['id'])
            return None if found is None else found[0]
        held = (part.mesh or {}).get('weights') if part.mesh is not None and part.mesh['vertices'] else None
        if not held or not held.get('bones'):
            bone = rig.index.get(item.get('bone'), -1)
            name = self.named[bone] if bone >= 0 else 'root'
            if part.own:
                name = self._helper(item['name'] or item['id'], bone, (1., 0., 0., 1., *origin), matrix)
            part.bones, part.frames = [name], [self.frame[name]]
            return
        numbers = [rig.index[bone] for bone in held['bones']]
        part.rows = weights.weights_of(part.mesh)
        if not part.own:
            part.bones = [self.named[number] for number in numbers] + ['root']
        else:                                       # the whole part moves after its bones: bones of its own
            def both(state, number):
                own, skin = matrix(state), state.skins[number] if state.skins and number >= 0 else None
                return own if skin is None else skin if own is None else skeleton.product(own, skin)
            part.bones = [self._helper(f"{self.named[number] if number >= 0 else item['name']} @ {item['name']}", -1,
                                       rig.rest_world(number) if number >= 0 else self.frame['root'],
                                       lambda state, number=number: both(state, number)) for number in (*numbers, -1)]
        part.frames = [self.frame[name] for name in part.bones]

    def prepared(self, moments: _Moments) -> _Moments:
        """Notes which meshes bend in this motion."""
        for part in self.parts:
            part.bends = part.bends or part.item['visible'] and bool(self._changing(part, moments.states))
        return moments

    def _changing(self, part, states) -> bool:
        if part.warping and any((found := state.parts.get(part.name)) is not None and found[2] is not None for state in states):
            return True
        rest = {pin['id']: pin['position'] for pin in part.pins if pin['kind'] != 'fixed'}
        names = {shape['id'] for shape in part.shapes}
        return any(any(_off_rest(state.pins[pin], rest[pin]) for pin in rest if pin in state.pins) or not names.isdisjoint(state.shapes)
                   for state in states)

    def build(self, pictures):
        """``data``, all but the animations; meshes for the parts that bend."""
        document = self.document
        self.regions, self.used = {}, {part['texture'] for part in document['parts']}
        for part in self.parts:
            key = part.item['texture']
            if key not in self.regions:
                plain = re.sub(r'[^\w\- ]', '_', part.slot).strip() or key
                self.regions[key] = _free(set(self.regions.values()), plain)
        slots, attachments = [], {}
        for part in self.parts:
            self.tick()
            part.size = np.array(pictures[part.item['texture']].shape[1::-1], float)
            self._meshed(part, pictures)
            alpha = self._alpha(part, self.still)
            slot = {'name': part.slot, 'bone': part.bones[0] if part.rows is None else 'root'}
            if alpha < 1:
                slot['color'] = f'ffffff{round(255 * alpha):02x}'
            if part.item['visible']:
                slot['attachment'] = part.slot
            slots.append(slot)
            attachments[part.slot] = {part.slot: self._attachment(part)}
        canvas, stage = document['canvas'], document['stage']
        own = {'canvas': dict(canvas), 'stage': dict(stage), 'origin': list(self.origin)}
        self.data = {
            'skeleton': {'hash': document['id'][:11], 'spine': VERSION, 'x': -canvas['width'] / 2, 'y': 0, 'width': canvas['width'],
                         'height': canvas['height'], 'images': './images/', 'audio': '', OWN: own},
            'bones': self.rows, 'slots': slots, **({'ik': self.ik} if self.ik else {}),
            'skins': [{'name': 'default', 'attachments': attachments}]}

    def _meshed(self, part, pictures):
        mesh, item = part.mesh, part.item
        if mesh is not None and mesh['vertices']:
            part.points = np.reshape(np.asarray(mesh['vertices'], float), (-1, 2))
            part.uvs = np.reshape(np.asarray(mesh['uvs'], float), (-1, 2)) / part.size
            part.triangles = np.reshape(np.asarray(mesh['triangles'], int), (-1, 3))
        elif part.pins and part.bends:
            try:
                grid = self.generated.get(mesh['id']) or weights._stored(self.document, item, pictures[item['texture']][..., 3])
            except skeleton.RigError:
                self._at_rest(part)
                return
            part.points = np.reshape(np.asarray(grid['vertices'], float), (-1, 2))
            part.uvs = np.reshape(np.asarray(grid['uvs'], float), (-1, 2)) / part.size
            part.triangles = np.reshape(np.asarray(grid['triangles'], int), (-1, 3))
        elif part.bends:                            # as fine as the engine's: render.ts, fineQuad
            cols, rows = (side * max(2, math.ceil(8 / side)) for side in _grid_of(item))
            part.uvs = np.array([(i / cols, j / rows) for j in range(rows + 1) for i in range(cols + 1)])
            part.points = np.array(item['rect'][:2], float) + part.uvs * item['rect'][2:]
            part.triangles = np.array([corner for j in range(rows) for i in range(cols) for at in [j * (cols + 1) + i]
                                       for corner in (at, at + 1, at + cols + 2, at, at + cols + 2, at + cols + 1)]).reshape(-1, 3)
        else:
            part.points = None
            return
        if part.pins and part.bends:
            try:
                part.held = held_mesh.Held(part.points, part.triangles, [(*pin['position'], pin['kind']) for pin in part.pins])
            except held_mesh.CannotHold:
                self._at_rest(part)
        part.rest = self._moved_by(part, [self.still])[0]
        part.order, hull = _hulled(part.points, part.triangles)
        part.size = part.size, hull

    def _at_rest(self, part):
        self.notes.append(tr('「{name}」的图钉动作没能带过去，导出的是静止的样子', name=part.item['name']))
        part.pins, part.held = [], None
        if part.mesh is None or not part.mesh['vertices']:
            part.points, part.bends = None, False

    def _attachment(self, part) -> dict:
        path, rect = self.regions[part.item['texture']], part.item['rect']
        if part.points is None:
            frame = part.frames[0]
            x, y = self._into(frame, np.array([[rect[0] + rect[2] / 2, rect[1] + rect[3] / 2]]))[0].tolist()
            turn = math.degrees(math.atan2(frame[1], frame[0]))
            return {'path': path, 'x': round(x, 4), 'y': round(y, 4), 'rotation': round(turn, 4), 'width': round(rect[2], 4), 'height': round(rect[3], 4)}
        size, hull = part.size
        at, order = part.points + part.rest, part.order
        back = np.empty(len(order), int)
        back[order] = np.arange(len(order))
        told = {'type': 'mesh', 'path': path, 'uvs': np.round(part.uvs[order], 6).ravel().tolist(), 'triangles': back[part.triangles].ravel().tolist()}
        if part.rows is None:
            told['vertices'] = np.round(self._into(part.frames[0], at[order]), 4).ravel().tolist()
        else:
            numbers = [self.numbers[bone] for bone in part.bones]
            own = [self._into(frame, at) for frame in part.frames]
            told['vertices'] = out = []
            for vertex in order:
                held = self._holding(part, vertex)
                out.append(len(held))
                for bone, weight in held:
                    out += [numbers[bone], *np.round(own[bone][vertex], 4).tolist(), round(weight, 6)]
        return {**told, 'hull': hull, 'width': int(size[0]), 'height': int(size[1])}

    @staticmethod
    def _holding(part, vertex) -> list[tuple[int, float]]:
        row = part.rows[vertex]
        whole = float(row.sum())
        return [(bone, float(weight) / whole) for bone, weight in enumerate(row) if weight > 0] if whole > 0 else [(len(row), 1.)]

    @staticmethod
    def _into(frame, points, places: bool = True) -> np.ndarray:
        """Canvas points (or ways, ``places`` False) as a bone that lies like ``frame`` has them, y up."""
        back = skeleton.inverse(frame)
        out = points @ np.array([[back[0], back[1]], [back[2], back[3]]])
        return (out + back[4:] if places else out) * [1, -1]

    # ---- how a mesh bends

    def _moved_by(self, part, states) -> np.ndarray:
        """(states, vertices, 2): how far pins, shapes and the warp move each vertex, before any bone does."""
        out = np.zeros((len(states), len(part.points), 2))
        if part.held is not None:
            poses = np.empty((len(states), len(part.pins), 4))
            for k, pin in enumerate(part.pins):
                rest = {'x': pin['position'][0], 'y': pin['position'][1], 'rotation': 0., 'scale': 1.}
                for n, state in enumerate(states):
                    own = state.pins.get(pin['id'], rest)
                    poses[n, k] = own['x'], own['y'], own['rotation'], own['scale']
            still = [all(not _off_rest(state.pins[pin['id']], pin['position']) for pin in part.pins if pin['id'] in state.pins) for state in states]
            moving = ~np.array(still)
            if moving.any():
                out[moving] += part.held.places(poses[moving]) - part.points
        for shape in part.shapes:
            share = np.array([state.shapes.get(shape['id'], 0.) for state in states])
            if share.any():
                out += share[:, None, None] * np.reshape(np.asarray(shape['offsets'], float), (-1, 2))
        if part.warping:
            table = None
            for n, state in enumerate(states):
                found = state.parts.get(part.name)
                if found is not None and found[2] is not None:
                    table = _warp_table(part.points, part.item) if table is None else table
                    out[n] += table @ np.reshape(found[2], (-1, 2))
        return out

    def _alpha(self, part, state) -> float:
        found = state.parts.get(part.name)
        opacity = found[1] if found is not None and found[1] is not None else part.item.get('opacity', 1.)
        return min(max(float(opacity), 0.), 1.)

    # ---- animations

    def animated(self, moments: _Moments) -> dict:
        """A motion as an animation of the project; {} when nothing moves."""
        times, states, tracks = moments.times, moments.states, moments.tracks
        bones, slots, deforms = {}, {}, {}
        root = [(-math.degrees(state.root['rotation']), state.root['x'], -state.root['y'], state.root['scale'], state.root['scale'], 0.)
                for state in states]
        self._bone_lines(bones, 'root', times, root, (0., 0., 0., 1., 1., 0.))
        kept = {} if tracks is None else {self.places[bone]: bone for bone in self.places if self.places[bone] in self.direct}
        for name, carried in self.carries.items():
            self.tick()
            if name in kept:
                lines = self._own_lines(kept[name], tracks)
                if lines:
                    bones[name] = lines
                continue
            self._bone_lines(bones, name, times, [carried(state) for state in states], carried(self.still))
        for part in self.parts:
            self.tick()
            faded = self._faded(part, times, states, tracks)
            if faded:
                slots[part.slot] = {'alpha': faded}
            if part.bends:
                lines = self._deform(part, times, states)
                if lines:
                    deforms[part.slot] = {part.slot: {'deform': lines}}
        if not (bones or slots or deforms):
            return {}
        end = round(times[-1], 4)
        line = bones.setdefault('root', {}).setdefault('translatex', [{'time': 0, 'value': 0}])
        if line[-1]['time'] < end:                  # an animation is as long as its last key says
            line.append({'time': end, 'value': line[-1]['value']})
        out = {'slots': slots, 'bones': bones}
        if deforms:
            out['attachments'] = {'default': deforms}
        return {key: value for key, value in out.items() if value}

    @staticmethod
    def _bone_lines(bones, name, times, rows, setup) -> None:
        rows = np.array(rows, float)
        rows[:, 0] = np.degrees(np.unwrap(np.radians(rows[:, 0])))
        rows[:, 5] = np.degrees(np.unwrap(np.radians(rows[:, 5])))
        setup = list(setup)
        rows[:, 0] += wrapped(rows[0, 0] - setup[0]) - rows[0, 0]
        rows[:, 5] += wrapped(rows[0, 5] - setup[5]) - rows[0, 5]
        rows[:, 1:3] -= setup[1:3]
        for at in (3, 4):
            rows[:, at] /= setup[at] if abs(setup[at]) > 1e-4 else 1e-4
        lines = {}
        for at, (line, close) in enumerate(_LINES):
            values = rows[:, at]
            if np.abs(values - REST[at]).max() <= close:
                continue
            lines[line] = [{'time': round(ms / 1000, 4), 'value': round(value, 5)} for ms, value, _curve in
                           thinned(list(zip((1000 * time for time in times), values.tolist())), close)]
        if lines:
            bones[name] = lines

    def _own_lines(self, bone, tracks) -> dict:
        """The named animation's own keys of a bone, curves and all."""
        lines = {}
        for name, line, way, rest in (('rotation', 'rotate', -1, 0.), ('x', 'translatex', 1, 0.), ('y', 'translatey', -1, 0.),
                                      ('scale_x', 'scalex', 1, 1.), ('scale_y', 'scaley', 1, 1.)):
            points = tracks.get(f'bone:{bone}.{name}')
            if points and any(point[1] != rest for point in points):
                lines[line] = _keys(points, way)
        return lines

    def _faded(self, part, times, states, tracks) -> list | None:
        points = None if tracks is None else tracks.get(f'part:{part.name}.opacity')
        if points and not part.faded:
            return _keys(points, 1)
        values = [self._alpha(part, state) for state in states]
        if max(abs(value - self._alpha(part, self.still)) for value in values) < 1e-3:
            return None
        out, start = [], 0
        for n in range(1, len(values) + 1):         # pieces between the moments it is switched at
            if n == len(values) or abs(values[n] - values[n - 1]) > _JUMP:
                piece = thinned([(1000 * time, value) for time, value in zip(times[start:n], values[start:n])], .002)
                out += [{'time': round(ms / 1000, 4), 'value': round(value, 4)} for ms, value, _curve in piece]
                if n < len(values):
                    out[-1]['curve'] = 'stepped'
                start = n
        return out

    def _deform(self, part, times, states) -> list | None:
        moved = self._moved_by(part, states) - part.rest
        if np.abs(moved).max() < _CLOSE / 2:
            return None
        out = []
        for n in _kept(np.array(times), moved.reshape(len(times), -1), _CLOSE):
            row = {'time': round(times[n], 4)}
            if np.abs(moved[n]).max() > _CLOSE / 4:
                if part.rows is None:
                    told = self._into(part.frames[0], moved[n][part.order], False)
                else:
                    own = [self._into(frame, moved[n], False) for frame in part.frames]
                    told = np.array([own[bone][vertex] for vertex in part.order for bone, _weight in self._holding(part, vertex)])
                row['vertices'] = np.round(told, 3).ravel().tolist()
            out.append(row)
        return out


# ---------------------------------------------------------------- numbers

def _off_rest(own, position) -> bool:
    return own['x'] != position[0] or own['y'] != position[1] or own['rotation'] != 0 or own['scale'] != 1


def _grid_of(item) -> tuple[int, int]:
    warp = item.get('warp') or {}
    return int(warp.get('cols', 4)), int(warp.get('rows', 4))


def _warp_table(points, item) -> np.ndarray:
    """(vertices, grid points): how much of each grid point's displacement a vertex gets."""
    (cols, rows), rect = _grid_of(item), item['rect']
    out = np.zeros((len(points), (cols + 1) * (rows + 1)))
    u, v = (np.clip((points[:, n] - rect[n]) / rect[2 + n], 0, 1) * side for n, side in enumerate((cols, rows)))
    i, j = np.minimum(u.astype(int), cols - 1), np.minimum(v.astype(int), rows - 1)
    fx, fy, all_ = u - i, v - j, np.arange(len(points))
    for di, dj, share in ((0, 0, (1 - fx) * (1 - fy)), (1, 0, fx * (1 - fy)), (0, 1, (1 - fx) * fy), (1, 1, fx * fy)):
        out[all_, (j + dj) * (cols + 1) + i + di] += share
    return out


def _taken_apart(m) -> tuple:
    """A bone's six numbers from where it lies below its parent, y down."""
    a, b, c, d, x, y = m[0], -m[1], -m[2], m[3], m[4], -m[5]
    wide, high = math.hypot(a, b), math.hypot(c, d)
    up = math.degrees(math.atan2(d, c)) - 90 if high > 1e-12 else None
    turn = math.degrees(math.atan2(b, a)) if wide > 1e-12 else up or 0.
    shear = 0. if up is None else wrapped(up - turn)
    if abs(shear) > 90:
        high, shear = -high, wrapped(shear + 180)
    return turn, x, y, wide, high, shear


def _keys(points, way) -> list[dict]:
    """Keyframes of the app as a timeline of one value: ``way`` times each value, the curves in seconds and values."""
    out = []
    for n, (ms, value, curve) in enumerate(points):
        row = {'time': round(ms / 1000, 4), 'value': round(way * value, 5)}
        if n + 1 < len(points):
            handles = easing.handles(curve)
            if curve == easing.HOLD:
                row['curve'] = 'stepped'
            elif curve != 'linear' and handles is not None:
                span, rise = (points[n + 1][0] - ms) / 1000, way * (points[n + 1][1] - value)
                x1, y1, x2, y2 = handles
                row['curve'] = [round(ms / 1000 + x1 * span, 4), round(way * value + y1 * rise, 5),
                                round(ms / 1000 + x2 * span, 4), round(way * value + y2 * rise, 5)]
        out.append(row)
    return out


def _kept(times, rows, close: float) -> list[int]:
    """The moments that are needed: between them straight lines give all of ``rows`` within ``close``."""
    kept, left = {0, len(times) - 1}, [(0, len(times) - 1)]
    while left:
        first, last = left.pop()
        if last - first < 2:
            continue
        share = ((times[first + 1:last] - times[first]) / (times[last] - times[first]))[:, None]
        off = np.abs(rows[first + 1:last] - rows[first] - share * (rows[last] - rows[first])).max(1)
        worst = int(off.argmax())
        if off[worst] > close:
            kept.add(first + 1 + worst)
            left += [(first, first + 1 + worst), (first + 1 + worst, last)]
    return sorted(kept)


def _hulled(points, triangles) -> tuple[np.ndarray, int]:
    """(the vertices in an order that begins with the outer edge, how many lie on it), as Spine's editor wants it."""
    ways = {}
    for corners in triangles.tolist():
        a, b, c = (points[corner] for corner in corners)
        if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) < 0:
            corners = corners[::-1]
        for start, end in zip(corners, corners[1:] + corners[:1]):
            if (end, start) in ways:
                del ways[end, start]
            else:
                ways[start, end] = True
    following = {}
    for start, end in ways:
        following.setdefault(start, []).append(end)
    best, largest = [], 0.
    for first in list(following):
        loop, at = [], first
        while following.get(at) and at not in loop:
            loop.append(at)
            at = following[at].pop()
        x, y = points[loop].T if loop else (np.zeros(1), np.zeros(1))
        area = abs(float(np.sum(x * np.roll(y, -1) - y * np.roll(x, -1))))
        if at == first and area > largest:
            best, largest = loop, area
    inside = np.ones(len(points), bool)
    inside[best] = False
    return np.array([*best, *np.flatnonzero(inside).tolist()], int), len(best)
