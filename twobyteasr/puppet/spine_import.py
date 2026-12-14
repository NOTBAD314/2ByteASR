"""A Spine project (JSON 3.8 to 4.2, or the binary ``.skel`` of the same) as a puppet document (no Qt, no engine).

``load(path)`` reads the skeleton with the ``.atlas`` or the loose pictures next to it; ``kind_of(path)`` says whether a
file is one ('spine'), a DragonBones project ('dragonbones') or neither (None); ``load_any`` reads either.
``build(data, pictures, name)`` makes the document; ``dragonbones_import`` comes here with its own files told the same
way.

How it is carried over. Spine's y goes up and its degrees counter-clockwise, the canvas's y down and clockwise.

- The picture at rest is the setup pose, with the constraints the document cannot hold already applied. Its bounds are
  the canvas; the stage reaches as far as the animations do, within reason.
- A bone lies from its place along its own x axis. The document's bones are never scaled at rest, so a bone whose setup
  pose is scaled or mirrored hands that to what hangs on it: ``_Bone.shape`` is what the document's axes of the bone
  have to be multiplied with to give Spine's. The keyframes of what hangs on it are multiplied with it and keep their
  curves. Where that gives no turn, move and scale any more (a child turning below a bone that is squeezed, shear,
  bones that do not inherit everything, constraints that are not carried over), the bone's motion is worked out frame
  by frame, 30 a second, and what a bone here cannot do (shear) is left out.
- A slot's pictures are a part each, in the slot's place in the drawing order. The one shown in the setup pose has an
  ``opacity``, the others 0; an animation that changes pictures or fades a slot has ``part:<id>.opacity`` tracks.
- A region that lies straight is a part without a mesh, any other a mesh of two triangles. Deform timelines are shapes.
- An IK constraint of two bones that is always fully on stays one (``ik``); others are worked out frame by frame, and so
  are transform constraints.
- What does not come along (paths, physics, clipping, tints that change, drawing order that changes, events, blend
  modes, the other skins) is told in ``notes``.

``document['animations']`` begins with the one to play first: the one called idle, else the first in the file.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from collections.abc import Mapping
from pathlib import Path

import numpy as np

from ..i18n import tr
from . import atlas, document as documents
from . import spine_pose as posing
from .layers import PIXELS, CannotImport, Imported, _png
from .spine_pose import number

SUFFIXES = ('.json', '.skel', '.skel.bytes', '.skel.txt')
OWN = '2bpuppet'                    # in a skeleton we exported: the canvas and the stage it had
MARGIN = .12                        # of the canvas, clear on every side of everything the animations reach
REACH = 1.                          # of the canvas's longer side: as far as the stage goes after the animations
SIDE = 4096                         # the longest side of a stage (a still is never shown larger)
LOOKS = 12                          # moments an animation's reach is measured at, a second
STRAIGHT = 1e-3
_IDLE = re.compile(r'(^|[^a-z])(idle|stand|standby|wait|loop)([^a-z]|$)|待机|站立', re.IGNORECASE)


# ---------------------------------------------------------------- files

def kind_of(path) -> str | None:
    """'spine', 'dragonbones' or None, by what is in the file."""
    path = Path(path)
    name = path.name.lower()
    if name.endswith(('.skel', '.skel.bytes', '.skel.txt')):
        return 'spine'
    if not name.endswith('.json'):
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, Mapping):
        return None
    return 'dragonbones' if 'armature' in data else 'spine' if 'bones' in data else None


def load_any(path) -> Imported:
    if kind_of(path) == 'dragonbones':
        from . import dragonbones_import
        return dragonbones_import.load(path)
    return load(path)


def load(path) -> Imported:
    """The Spine skeleton at ``path`` (``CannotImport`` when it cannot be read)."""
    path = Path(path)
    stem = re.sub(r'(\.skel)?\.(json|skel|bytes|txt)$', '', path.name, flags=re.IGNORECASE)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise CannotImport(tr('文件 {name} 读不出来', name=path.name)) from exc
    notes = []
    if raw.lstrip(b'\xef\xbb\xbf \t\r\n')[:1] == b'{':
        try:
            data = json.loads(raw.decode('utf-8-sig'))
        except ValueError as exc:
            raise CannotImport(tr('文件 {name} 读不出来', name=path.name)) from exc
        if 'armature' in data:
            from . import dragonbones_import
            return dragonbones_import.load(path)
    else:
        from . import spine_binary
        data, notes = spine_binary.read(raw)
    if not isinstance(data, Mapping) or not isinstance(data.get('bones'), list):
        raise CannotImport(tr('{name} 不是 Spine 工程', name=path.name))
    return build(data, _pictures(path, stem, data), _title(path, stem), notes=notes)


def _title(path, stem) -> str:
    return path.parent.name if stem.lower() in ('skeleton', 'skel', 'export') and path.parent.name else stem


def _pictures(path, stem, data) -> atlas.Pictures:
    plain = re.sub(r'-(pro|ess)$', '', stem, flags=re.IGNORECASE)
    tried = [path.with_name(name + ending) for name in dict.fromkeys((stem, plain, plain + '-pma'))
             for ending in ('.atlas', '.atlas.txt')]
    others = [file for file in sorted(path.parent.iterdir()) if file.name.lower().endswith(('.atlas', '.atlas.txt'))]
    for file in tried + (others if len(others) == 1 else []):
        if file.is_file():
            return atlas.from_spine(file)
    said = (data.get('skeleton') or {}).get('images')
    folders = [path.parent / said] if isinstance(said, str) and said.strip() else []
    return atlas.from_folder([*folders, path.parent / 'images', path.parent])


def _version(data) -> tuple[int, int]:
    found = re.match(r'(\d+)\.(\d+)', str((data.get('skeleton') or {}).get('spine', '4.0')))
    return (int(found[1]), int(found[2])) if found else (4, 0)


# ---------------------------------------------------------------- what a slot can show

class _Piece:
    """One picture of one slot: ``points`` are its vertices at rest on the canvas, ``corners`` the same in the space of
    the slot's bone (None with weights), ``held`` for each vertex [(bone, x, y, weight)] when it has weights."""

    def __init__(self, slot, name, picture, uvs, triangles, corners=None, held=None, box=False, alpha=1., source=None):
        self.slot, self.name, self.picture, self.uvs, self.triangles = slot, name, picture, uvs, triangles
        self.corners, self.held, self.box, self.alpha, self.source = corners, held, box, alpha, source or (slot, name)
        self.points, self.part, self.mesh = None, '', ''

    def spine_points(self, worlds, bone) -> np.ndarray:
        if self.held is None:
            return _through(worlds[bone], self.corners)
        return np.array([np.sum([(w * np.array(posing.point(worlds[b], x, y))) for b, x, y, w in held], axis=0) if held else (0., 0.)
                         for held in self.held], float).reshape(-1, 2)


def _through(m, points) -> np.ndarray:
    points = np.asarray(points, float).reshape(-1, 2)
    return points @ np.array([[m[0], m[1]], [m[2], m[3]]]) + [m[4], m[5]]


class _Reader:
    """Finds the attachments of the chosen skins and their pictures."""

    def __init__(self, data, pictures, skeleton, notes):
        self.data, self.pictures, self.skeleton, self.notes = data, pictures, skeleton, notes
        skins = data.get('skins') or []
        if isinstance(skins, Mapping):
            skins = [{'name': name, 'attachments': slots} for name, slots in skins.items()]
        self.skins = {str(skin.get('name')): skin.get('attachments') or {} for skin in skins if isinstance(skin, Mapping)}
        rest = [name for name in self.skins if name != 'default']
        size = {name: sum(len(slot) for slot in self.skins[name].values()) for name in rest}
        self.chosen = max(rest, key=lambda name: size[name]) if rest else None
        left = [name for name in rest if name != self.chosen]
        if left:
            notes.append(tr('有 {count} 套皮肤，只导入了「{name}」', count=len(rest), name=self.chosen))
        self.missing, self.tinted = [], {}

    def of(self, slot: str) -> dict:
        """{name: (the skin it is in, the attachment)} of a slot."""
        found = {}
        for skin in ('default', self.chosen):
            for name, item in ((self.skins.get(skin) or {}).get(slot) or {}).items():
                if isinstance(item, Mapping):
                    found[name] = skin, item
        return found

    def _linked(self, slot, skin, item):
        """(the mesh whose vertices a linked mesh has, where that is); None when it leads nowhere."""
        seen, where = set(), (skin, slot, None)
        while item.get('type') == 'linkedmesh':
            key = item.get('skin') or skin, item.get('slot') or slot, item.get('parent')
            item = ((self.skins.get(key[0]) or {}).get(key[1]) or {}).get(key[2])
            if item is None or key in seen:
                return None
            seen.add(key)
            where = key
        return item, where

    def picture(self, item, name: str, tint: str) -> np.ndarray | None:
        path = str(item.get('path') or item.get('name') or name)
        said = item.get('sequence')
        if isinstance(said, Mapping):
            path += str(int(number(said, 'start', 1)) + int(number(said, 'setup'))).zfill(int(number(said, 'digits')))
        for key in (path, path.rpartition('/')[2]):
            if key in self.pictures:
                break
        else:
            self.missing.append(path)
            return None
        if tint == 'ffffff':
            return self.pictures.get(key)
        if (key, tint) not in self.tinted:
            picture = self.pictures.get(key).copy()
            shade = np.array([int(tint[at:at + 2], 16) for at in (0, 2, 4)], float) / 255
            picture[:, :, :3] = np.round(picture[:, :, :3] * shade)
            self.tinted[key, tint] = picture
        return self.tinted[key, tint]

    def piece(self, slot: int, name: str, skin: str, item, slot_colour: str) -> _Piece | None:
        kind = item.get('type') or 'region'
        if kind not in ('region', 'mesh', 'linkedmesh', 'weightedmesh', 'skinnedmesh'):
            return None
        row = self.data['slots'][slot]
        colour = str(item.get('color', 'ffffffff'))
        tint, alpha = _times(slot_colour, colour), posing.alpha_of(colour)
        picture = self.picture(item, name, tint)
        if picture is None:
            return None
        if kind == 'region':
            width, height = number(item, 'width', picture.shape[1]), number(item, 'height', picture.shape[0])
            m = posing.local(number(item, 'x'), number(item, 'y'), number(item, 'rotation'), number(item, 'scaleX', 1.), number(item, 'scaleY', 1.))
            corners = _through(m, [(-width / 2, height / 2), (width / 2, height / 2), (width / 2, -height / 2), (-width / 2, -height / 2)])
            return _Piece(slot, name, picture, np.array([(0., 0.), (1., 0.), (1., 1.), (0., 1.)]), [0, 1, 2, 0, 2, 3], corners, box=True, alpha=alpha)
        found = self._linked(str(row['name']), skin, item)
        if found is None:
            return None
        mesh, (_skin, _slot, parent) = found
        uvs = np.array(mesh.get('uvs') or [], float).reshape(-1, 2)
        numbers, triangles = mesh.get('vertices') or [], [int(value) for value in mesh.get('triangles') or []]
        count = len(uvs)
        if not count or not triangles or max(triangles) >= count:
            return None
        source = (slot, parent or name)
        if len(numbers) == 2 * count:
            return _Piece(slot, name, picture, uvs, triangles, np.array(numbers, float).reshape(-1, 2), alpha=alpha, source=source)
        held, at = [], 0
        for _vertex in range(count):
            bones = int(numbers[at])
            rows = [numbers[at + 1 + 4 * n:at + 5 + 4 * n] for n in range(bones)]
            held.append([(int(bone), float(x), float(y), float(weight)) for bone, x, y, weight in rows])
            at += 1 + 4 * bones
        return _Piece(slot, name, picture, uvs, triangles, held=held, alpha=alpha, source=source)


def _times(first: str, second: str) -> str:
    """Two tints (rrggbb…) on one another."""
    try:
        pair = [[int(text[at:at + 2], 16) for at in (0, 2, 4)] for text in (first, second)]
    except ValueError:
        return 'ffffff'
    return ''.join(f'{round(a * b / 255):02x}' for a, b in zip(*pair))


# ---------------------------------------------------------------- bones

class _Bone:
    """``frame``: the document's world matrix of the bone at rest, turned and moved only; ``shape`` (a, b, c, d): what
    it has to be followed by to be Spine's, the canvas's y included. ``plain``: no shear in it; ``even``: it only
    scales, the same both ways, and perhaps mirrors, so that a turn below it stays one."""

    def __init__(self, canvas, world):
        here = posing.times(canvas, world)
        length = math.hypot(here[0], here[1])
        way = math.atan2(here[1], here[0]) if length > 1e-9 else math.atan2(here[3], here[2]) - math.pi / 2
        cos, sin = math.cos(way), math.sin(way)
        self.frame = cos, sin, -sin, cos, here[4], here[5]
        self._shaped(posing.times(posing.inverse(self.frame), here))

    def _shaped(self, m):
        self.shape = m[:4]
        size = max(map(abs, m[:4]), default=0.) or 1.
        self.plain = abs(m[1]) < STRAIGHT * size and abs(m[2]) < STRAIGHT * size
        self.even = self.plain and abs(abs(m[0]) - abs(m[3])) < STRAIGHT * size
        self.side = -1. if posing.turned_area(m) < 0 else 1.

    @classmethod
    def ground(cls, canvas):
        """What bones without a parent hang on: the canvas."""
        bone = cls.__new__(cls)
        bone.frame = posing.IDENTITY
        bone._shaped((*canvas[:4], 0., 0.))
        return bone


# ---------------------------------------------------------------- the document

def build(data: Mapping, pictures: atlas.Pictures, name: str, *, notes=(), turns: bool = False, source: str = 'spine') -> Imported:
    """The document of a skeleton told as Spine's JSON. ``turns``: its angles are told with their full turns."""
    try:
        return _Builder(data, pictures, str(name), list(notes), turns, source).imported()
    except CannotImport:
        raise
    except documents.PuppetDocumentError as exc:
        raise CannotImport(tr('这份工程超出了能导入的范围：{reason}', reason=str(exc))) from exc
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, ZeroDivisionError) as exc:
        raise CannotImport(tr('这份工程的内容不完整或已损坏，没能导入')) from exc


class _Builder:
    def __init__(self, data, pictures, name, notes, turns, source):
        self.data, self.name, self.notes, self.turns, self.source = data, name, notes, turns, source
        version = _version(data)
        if source == 'spine' and not (3, 5) <= version < (5, 0):
            raise CannotImport(tr('这份工程是 Spine {version} 的，能导入的是 3.8 到 4.2', version='.'.join(map(str, version))))
        self.old = version < (4, 0)
        if isinstance(data.get('constraints'), list):               # 4.3: all kinds in one list
            kinds = [item for item in data['constraints'] if isinstance(item, Mapping)]
            data = self.data = {**data, **{kind: [{'order': at, **item} for at, item in enumerate(kinds) if item.get('type') == kind]
                                           for kind in ('ik', 'transform', 'path', 'physics')}}
        self.skeleton = posing.Skeleton(data)
        if not self.skeleton.names:
            raise CannotImport(tr('这份工程里没有骨骼'))
        self.slots = [slot for slot in data.get('slots') or () if isinstance(slot, Mapping) and slot.get('bone') in self.skeleton.index]
        self.data = {**data, 'slots': self.slots}
        self.animations = [(str(key), *posing.tracks(value, self.old, turns=turns), posing.length_ms(value))
                           for key, value in (data.get('animations') or {}).items() if isinstance(value, Mapping)]
        self.reader = _Reader(self.data, pictures, self.skeleton, notes)

    def imported(self) -> Imported:
        self._read_pieces()
        self._choose_constraints()
        self.rest = self.skeleton.worlds(skip=self.kept)
        self._place()
        self._bones()
        document = {
            'format': documents.FORMAT, 'version': documents.VERSION, 'id': uuid.uuid4().hex, 'name': self.name,
            'canvas': self.canvas, 'stage': self.stage, 'textures': [], 'parts': [], 'meshes': [], 'pins': [], 'chains': [],
            'bones': self.bones, 'ik': self.ik, 'shapes': [], 'animations': [], 'provenance': {'source': self.source}}
        textures = self._parts(document)
        self._animate(document)
        self._tell()
        for section in ('ik', 'shapes', 'animations'):
            if not document[section]:
                del document[section]
        return Imported(documents.validate(document), textures, self.name, self.notes)

    # ---- what is shown

    def _read_pieces(self):
        self.pieces, self.shown, skipped = [], {}, set()
        for at, slot in enumerate(self.slots):
            self.shown[at] = slot.get('attachment')
            for name, (skin, item) in self.reader.of(str(slot['name'])).items():
                kind = item.get('type') or 'region'
                if kind in ('path', 'clipping'):
                    skipped.add(kind)
                piece = self.reader.piece(at, name, skin, item, str(slot.get('color', 'ffffffff')))
                if piece is not None:
                    self.pieces.append(piece)
        self.skipped = skipped
        if not self.pieces:
            if self.reader.missing:
                raise CannotImport(tr('找不到图片 {name}，请把图集（.atlas 和 .png）放在工程文件旁边', name=self.reader.missing[0]))
            raise CannotImport(tr('这份工程里没有图片'))

    def _visible(self, piece) -> bool:
        return self.shown[piece.slot] == piece.name

    # ---- constraints

    def _choose_constraints(self):
        """``kept``: the IK constraints the document can hold; ``worked``: the bones the others move, whose motion is
        worked out frame by frame."""
        changed = {what[1] for _name, found, *_rest in self.animations for what in found if what[0] == 'ik'}
        self.kept, self.worked, self.frozen = [], set(), 0
        for kind, item in self.skeleton.constraints:
            bones = [self.skeleton.index[bone] for bone in item['bones']]
            if (kind == 'ik' and len(bones) == 2 and item.get('name') not in changed and number(item, 'mix', 1.) == 1
                    and not number(item, 'softness') and not item.get('stretch') and self.skeleton.parents[bones[1]] == bones[0]
                    and self.skeleton.lengths[bones[1]] > 1e-3 and item['target'] not in item['bones']
                    and all(self.skeleton.inherit[bone] == 'normal' for bone in bones)):
                self.kept.append(item.get('name'))
            elif kind == 'ik' or not (item.get('local') or item.get('relative')):
                self.worked |= self.skeleton.moved_by(kind, item)
            else:
                self.frozen += 1

    # ---- where the canvas lies

    def _place(self):
        corners = [piece.spine_points(self.rest, self._bone_of(piece)) for piece in self.pieces if self._visible(piece)]
        corners = np.concatenate(corners or [piece.spine_points(self.rest, self._bone_of(piece)) for piece in self.pieces])
        low, high = corners.min(axis=0), corners.max(axis=0)
        own = (self.data.get('skeleton') or {}).get(OWN)
        if isinstance(own, Mapping):
            self.canvas, self.stage = dict(own['canvas']), dict(own['stage'])
            self.to_canvas = 1., 0., 0., -1., float(own['origin'][0]), float(own['origin'][1])
            return
        size = high - low
        if not np.isfinite(size).all() or max(size) <= 0:
            raise CannotImport(tr('这份工程里没有图片'))
        grown = [max(piece.picture.shape[:2]) / max(np.ptp(piece.corners, axis=0).max(), 1e-6) for piece in self.pieces if piece.box]
        scale = float(np.median(grown)) if grown else 1.
        scale = min(scale if scale > 1.5 else 1., SIDE / (2 * max(size)) if max(size) > 0 else 1.)
        scale = scale if scale > 1 else min(1., SIDE / max(size))
        self.to_canvas = scale, 0., 0., -scale, -float(low[0]) * scale, float(high[1]) * scale
        width, height = (max(1, math.ceil(side * scale - 1e-6)) for side in size)
        self.canvas = {'width': width, 'height': height}
        reach = self._reach()
        room = REACH * max(width, height)
        left, top = (max(min(0., reach[0][n]), -room) for n in (0, 1))
        right, bottom = (min(max(side, reach[1][n]), side + room) for n, side in enumerate((width, height)))
        pad = MARGIN * max(width, height)
        left, top, right, bottom = math.floor(left - pad), math.floor(top - pad), math.ceil(right + pad), math.ceil(bottom + pad)
        self.stage = {'x': left, 'y': top, 'width': right - left, 'height': bottom - top}

    def _reach(self):
        """The canvas box of everything the animations show, (low, high)."""
        low, high = np.zeros(2), np.array([self.canvas['width'], self.canvas['height']], float)
        boxes = [(piece, *self._box_of(piece)) for piece in self.pieces]
        most = max(6, 1500 // max(len(self.animations), 1))
        for _name, found, _deforms, _left, length in self.animations:
            count = min(most, max(2, int(length * LOOKS / 1000) + 1))
            for step in range(count):
                ms = length * step / (count - 1)
                worlds = self.skeleton.worlds(*posing.moment(found, ms))
                for piece, bones, corners in boxes:
                    if self._share(found, piece, ms) <= 0:
                        continue
                    for bone, points in zip(bones, corners):
                        seen = _through(posing.times(self.to_canvas, worlds[bone]), points)
                        low, high = np.minimum(low, seen.min(axis=0)), np.maximum(high, seen.max(axis=0))
        return low, high

    def _box_of(self, piece):
        """The bones that hold a picture and, for each, the corners of what it holds, in the bone's space."""
        if piece.held is None:
            return [self._bone_of(piece)], [piece.corners]
        own = {}
        for held in piece.held:
            for bone, x, y, weight in held:
                if weight > .3:
                    own.setdefault(bone, []).append((x, y))
        return list(own), [np.array(points) for points in own.values()]

    def _bone_of(self, piece) -> int:
        return self.skeleton.index[self.slots[piece.slot]['bone']]

    # ---- bones

    def _bones(self):
        names, parents = self.skeleton.names, self.skeleton.parents
        needed = {self._bone_of(piece) for piece in self.pieces if piece.held is None}
        needed |= {bone for piece in self.pieces for held in piece.held or () for bone, *_at in held}
        ends = [item for kind, item in self.skeleton.constraints if item.get('name') in self.kept]
        needed |= {self.skeleton.index[bone] for item in ends for bone in (*item['bones'], item['target'])}
        if len(names) <= documents.MAX_BONES:
            needed = set(range(len(names)))
        for bone in list(needed):
            while bone >= 0:
                needed.add(bone)
                bone = parents[bone]
        self.needed = sorted(needed)
        self.made = {bone: _Bone(self.to_canvas, self.rest[bone]) for bone in self.needed}
        self.ground = _Bone.ground(self.to_canvas)
        self.ids = {bone: f'b{bone}' for bone in self.needed}
        self.bones = []
        short = max(4., .02 * max(self.canvas.values()))
        for bone in self.needed:
            frame, shape = self.made[bone].frame, self.made[bone].shape
            length = self.skeleton.lengths[bone] * abs(shape[0])
            length = length if length > 1e-3 else short
            head = round(frame[4], 4), round(frame[5], 4)
            self.bones.append({
                'id': self.ids[bone], 'name': names[bone] or self.ids[bone],
                'parent': self.ids[parents[bone]] if parents[bone] >= 0 else None, 'head': list(head),
                'tail': [head[0] + frame[0] * length, head[1] + frame[1] * length], 'tags': []})
        self.ik = []
        for item in ends:
            upper, lower = (self.skeleton.index[bone] for bone in item['bones'])
            above = self.made[parents[upper]] if parents[upper] >= 0 else self.ground
            bend = (1 if item.get('bendPositive', True) else -1) * int(above.side)
            self.ik.append({'id': f'k{len(self.ik)}', 'name': str(item.get('name') or 'IK'), 'bones': [self.ids[upper], self.ids[lower]],
                            'target': self.ids[self.skeleton.index[item['target']]], 'bend': bend, 'mix': 1})

    # ---- parts

    def _parts(self, document) -> dict[str, bytes]:
        made, textures = {}, {}
        total = sum({id(piece.picture): piece.picture.size / 4 for piece in self.pieces}.values())
        share = min(1., math.sqrt(PIXELS / max(total, 1.)))
        several = {}
        for piece in self.pieces:
            several[piece.slot] = several.get(piece.slot, 0) + 1
        for number_, piece in enumerate(self.pieces):
            if id(piece.picture) not in made:
                png, size = _png(piece.picture, share)
                sha = hashlib.sha256(png).hexdigest()
                texture = f't{len(made)}'
                made[id(piece.picture)] = texture, size
                textures[texture] = png
                document['textures'].append({'id': texture, 'file': f'textures/{sha}.png', 'sha256': sha, 'width': size[0], 'height': size[1]})
            texture, size = made[id(piece.picture)]
            slot, bone = self.slots[piece.slot], self._bone_of(piece)
            points = piece.points = _through(self.to_canvas, piece.spine_points(self.rest, bone))
            low, high = points.min(axis=0), points.max(axis=0)
            wide, deep = (max(float(side), .01) for side in high - low)
            part = piece.part = f'p{number_}'
            straight = piece.box and np.abs(points - [[low[0], low[1]], [high[0], low[1]], [high[0], high[1]], [low[0], high[1]]]).max() < .02
            name = str(slot['name']) if several[piece.slot] == 1 else f"{slot['name']} / {piece.name}"
            alpha = posing.alpha_of(slot.get('color')) * piece.alpha if self._visible(piece) else 0.
            record = {'id': part, 'name': name, 'texture': texture, 'rect': [round(float(low[0]), 4), round(float(low[1]), 4), wide, deep],
                      'origin': [round(value, 4) for value in self.made[bone].frame[4:]] if bone in self.made else [float(low[0]), float(low[1])],
                      'order': piece.slot, 'visible': True, 'tags': []}
            if piece.held is None:
                record['bone'] = self.ids[bone]
            if alpha < 1:
                record['opacity'] = round(max(alpha, 0.), 4)
            document['parts'].append(record)
            if straight:
                continue
            piece.mesh = f'm{number_}'
            mesh = {'id': piece.mesh, 'part': part, 'vertices': np.round(points, 4).ravel().tolist(),
                    'uvs': np.round(piece.uvs * size, 4).ravel().tolist(), 'triangles': list(piece.triangles)}
            if piece.held is not None:
                bones = sorted({held[0] for rows in piece.held for held in rows})
                at = {bone: n for n, bone in enumerate(bones)}
                weights = []
                for rows in piece.held:
                    whole = sum(weight for *_at, weight in rows) or 1.
                    weights.append(len(rows))
                    for held, _x, _y, weight in rows:
                        weights += [at[held], round(max(weight / whole, 0.), 6)]
                mesh['weights'] = {'bones': [self.ids[bone] for bone in bones], 'data': weights}
            document['meshes'].append(mesh)
        return textures

    # ---- animations

    def _animate(self, document):
        for number_, (name, found, deforms, left, length) in enumerate(self.animations):
            tracks = {}
            self._bone_tracks(tracks, found, length)
            for piece in self.pieces:
                points = self._opacity_track(found, piece, length)
                if points:
                    tracks[f'part:{piece.part}.opacity'] = points
            self._shape_tracks(tracks, document, found, deforms)
            document['animations'].append({'id': f'a{number_}', 'name': name, 'duration_ms': round(length, 3), 'tracks': tracks})
            self.skipped |= left
        document['animations'].sort(key=lambda item: 0 if _IDLE.search(item['name']) else 1)

    def _bone_tracks(self, tracks, found, length):
        skeleton, parents = self.skeleton, self.skeleton.parents
        moving = {skeleton.index[what[1]] for what in found if what[0] == 'bone' and what[1] in skeleton.index}
        carried = skeleton.children(moving)
        worked = set(self.worked) if found else set()
        for bone in self.needed:
            above = self.made[parents[bone]] if parents[bone] >= 0 else self.ground
            own = {what[2] for what in found if what[0] == 'bone' and what[1] == skeleton.names[bone]}
            if (parents[bone] >= 0 and skeleton.inherit[bone] != 'normal' and bone in carried
                    or 'rotation' in own and not above.even or own & {'x', 'y'} and not above.plain
                    or own & {'shear_x', 'shear_y'} or own & {'scale_x', 'scale_y'} and not self.made[bone].plain):
                worked.add(bone)
        worked &= set(self.needed)
        for bone in self.needed:
            if bone in worked:
                continue
            above = self.made[parents[bone]] if parents[bone] >= 0 else self.ground
            for field, size in (('rotation', above.side), ('x', above.shape[0]), ('y', above.shape[3]), ('scale_x', 1.), ('scale_y', 1.)):
                points = found.get(('bone', skeleton.names[bone], field))
                if points and any(abs(value - posing.FIELDS[field]) > 1e-9 for _ms, value, _curve in points):
                    tracks[f'bone:{self.ids[bone]}.{field}'] = [[round(ms, 3), round(value * size, 6), curve] for ms, value, curve in points]
        if worked:
            self._worked_out(tracks, found, sorted(worked), length)

    def _worked_out(self, tracks, found, bones, length):
        """Keys of these bones at every frame, from where Spine has them."""
        count = max(1, math.ceil(length * posing.FPS / 1000 - 1e-6))
        moments = [min(step * 1000 / posing.FPS, length) for step in range(count + 1)] if length > 0 else [0.]
        rows = {bone: [] for bone in bones}
        back = {bone: posing.inverse((*self.made[bone].shape, 0., 0.)) for bone in self.needed}
        for ms in moments:
            worlds = self.skeleton.worlds(*posing.moment(found, ms))
            for bone in bones:
                parent = self.skeleton.parents[bone]
                here = posing.times(posing.times(self.to_canvas, worlds[bone]), back[bone])
                rest = self.made[bone].frame
                if parent >= 0:
                    above = posing.times(posing.times(self.to_canvas, worlds[parent]), back[parent])
                    here = posing.times(posing.inverse(above), here)
                    rest = posing.times(posing.inverse(self.made[parent].frame), rest)
                length_x = math.hypot(here[0], here[1])
                turn = math.degrees(math.atan2(here[1], here[0]) - math.atan2(rest[1], rest[0]))
                last = rows[bone][-1][0] if rows[bone] else 0.
                rows[bone].append((last + posing.wrapped(turn - last), here[4] - rest[4], here[5] - rest[5],
                                   length_x, posing.turned_area(here) / length_x if length_x > 1e-9 else 0.))
        for bone, values in rows.items():
            for at, (field, close) in enumerate((('rotation', .02), ('x', .02), ('y', .02), ('scale_x', 2e-4), ('scale_y', 2e-4))):
                points = thinned([(ms, row[at]) for ms, row in zip(moments, values)], close)
                if any(abs(value - posing.FIELDS[field]) > close for _ms, value, _curve in points):
                    tracks[f'bone:{self.ids[bone]}.{field}'] = points

    # ---- what shows when

    def _share(self, found, piece, ms) -> float:
        """The opacity of a picture at a moment of an animation."""
        slot = str(self.slots[piece.slot]['name'])
        names, alpha = found.get(('slot', slot, 'attachment')), found.get(('slot', slot, 'alpha'))
        shown = self.shown[piece.slot]
        if names and ms >= names[0][0] - 1e-6:
            shown = posing.at(names, ms + 1e-6)
        if shown != piece.name:
            return 0.
        setup = posing.alpha_of(self.slots[piece.slot].get('color'))
        return (posing.at(alpha, ms) if alpha and ms >= alpha[0][0] - 1e-6 else setup) * piece.alpha

    def _opacity_track(self, found, piece, length):
        slot = str(self.slots[piece.slot]['name'])
        names, alpha = found.get(('slot', slot, 'attachment')), found.get(('slot', slot, 'alpha'))
        if not names and not alpha:
            return None
        rest = self._share({}, piece, 0.)
        if not names:
            if rest == 0 and not self._visible(piece):
                return None
            points = [[round(ms, 3), min(max(value * piece.alpha, 0.), 1.), curve] for ms, value, curve in alpha]
            if points[0][0] > 0:
                points.insert(0, [0., rest, 'hold'])
        else:
            moments = {0., *(ms for ms, _name, _curve in names)}
            if alpha:
                moments |= {ms for ms, _value, _curve in alpha} | {step * 1000 / posing.FPS for step in range(int(length * posing.FPS / 1000) + 1)}
            moments = sorted({round(ms, 3) for ms in moments})
            values = [self._share(found, piece, ms) for ms in moments]
            points = [[ms, value, 'hold' if not alpha or (value > 0) != (then > 0) else 'linear']
                      for ms, value, then in zip(moments, values, values[1:] + values[-1:])]
            points = [point for n, point in enumerate(points) if not n or n + 1 == len(points) or point[1] != points[n - 1][1] or points[n + 1][1] != point[1]]
        if all(abs(value - rest) < 1e-6 for _ms, value, _curve in points):
            return None
        return points

    def _shape_tracks(self, tracks, document, found, deforms):
        for what, rows in found.items():
            if what[0] != 'deform':
                continue
            _kind, skin, slot, name = what
            if skin not in ('default', self.reader.chosen):
                continue
            number_ = next((at for at, row in enumerate(self.slots) if str(row['name']) == slot), None)
            for piece in self.pieces:
                if piece.slot != number_ or name not in (piece.name, piece.source[1]) or not piece.mesh:
                    continue
                ids = []
                for _ms, key, _curve in rows:
                    offsets = self._offsets(piece, deforms[key])
                    if not offsets.any():
                        ids.append(None)
                        continue
                    told = np.round(offsets, 3).ravel().tolist()
                    same = next((shape['id'] for shape in document['shapes'] if shape['mesh'] == piece.mesh and shape['offsets'] == told), None)
                    if same is None:
                        same = f"f{len(document['shapes'])}"
                        document['shapes'].append({'id': same, 'mesh': piece.mesh, 'offsets': told})
                    ids.append(same)
                for shape in dict.fromkeys(item for item in ids if item is not None):
                    points = [[round(ms, 3), 1. if shape == own else 0., curve] for (ms, _key, curve), own in zip(rows, ids)]
                    if points[0][0] > 0:
                        points.insert(0, [0., 0., 'hold'])
                    tracks[f'shape:{shape}'] = points

    def _offsets(self, piece, deform) -> np.ndarray:
        """What a deform key moves each vertex by, on the canvas at rest."""
        if deform is None:
            return np.zeros((len(piece.uvs), 2))
        size = 2 * len(piece.uvs) if piece.held is None else 2 * sum(map(len, piece.held))
        whole = np.zeros(size)
        given = np.asarray(deform['vertices'], float)[:max(0, size - deform['offset'])]
        whole[deform['offset']:deform['offset'] + len(given)] = given
        whole = whole.reshape(-1, 2)

        def carried(bone, points):
            m = posing.times(self.to_canvas, self.rest[bone])
            return points @ np.array([[m[0], m[1]], [m[2], m[3]]])
        if piece.held is None:
            return carried(self._bone_of(piece), whole)
        out, at = np.zeros((len(piece.uvs), 2)), 0
        for vertex, held in enumerate(piece.held):
            for bone, _x, _y, weight in held:
                out[vertex] += weight * carried(bone, whole[at:at + 1])[0]
                at += 1
        return out

    # ---- what stayed out

    def _tell(self):
        data, notes = self.data, self.notes
        if self.reader.missing:
            names = list(dict.fromkeys(self.reader.missing))
            notes.append(tr('有 {count} 张图片找不到，没有导入：{names}', count=len(names), names=tr('、').join(names[:3])))
        paths = len(data.get('path') or ())
        if paths or 'path' in self.skipped:
            notes.append(tr('路径约束没有导入，沿路径走的骨骼只按自己的关键帧动'))
        if data.get('physics') or 'physics' in self.skipped:
            notes.append(tr('物理没有导入，头发和衣摆可以在这里加摆动链'))
        if self.frozen:
            notes.append(tr('有 {count} 个变换约束没有导入', count=self.frozen))
        if 'clipping' in self.skipped:
            notes.append(tr('裁剪蒙版没有导入，被它挡住的地方会露出来'))
        if any(slot.get('blend', 'normal') != 'normal' for slot in self.slots):
            notes.append(tr('叠加、滤色这些混合方式没有导入，按普通方式显示'))
        if 'tint' in self.skipped or any(slot.get('dark') for slot in self.slots):
            notes.append(tr('会变化的颜色没有导入，图片保持原来的颜色'))
        if 'order' in self.skipped:
            notes.append(tr('动画里前后次序的变化没有导入'))
        if 'sequence' in self.skipped:
            notes.append(tr('序列帧图片只导入了一张'))
        if 'events' in self.skipped:
            notes.append(tr('动画里的事件没有导入'))


def thinned(points, close: float) -> list:
    """[[ms, value, 'linear']] of (ms, value) points without the ones a straight line gives within ``close``."""
    if len(points) < 3:
        return [[round(ms, 3), round(value, 6), 'linear'] for ms, value in points]
    kept, left = {0, len(points) - 1}, [(0, len(points) - 1)]
    ms, values = np.array([point[0] for point in points]), np.array([point[1] for point in points])
    while left:
        first, last = left.pop()
        if last - first < 2:
            continue
        line = values[first] + (values[last] - values[first]) * (ms[first:last + 1] - ms[first]) / (ms[last] - ms[first])
        off = np.abs(values[first:last + 1] - line)
        worst = int(off.argmax())
        if off[worst] > close:
            kept.add(first + worst)
            left += [(first, first + worst), (first + worst, last)]
    return [[round(float(ms[at]), 3), round(float(values[at]), 6), 'linear'] for at in sorted(kept)]
