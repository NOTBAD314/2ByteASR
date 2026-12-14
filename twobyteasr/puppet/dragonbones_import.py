"""A DragonBones project (``*_ske.json`` 5.x with ``*_tex.json`` and ``*_tex.png``) as a puppet document (no Qt, no
engine).

``load(path)`` tells the armature the way Spine's JSON tells a skeleton and hands it to ``spine_import.build``, which
makes the document; everything said there about rest, bones, parts and notes holds here too. Written from the published
description of the format. What differs and is turned here:

- DragonBones' y goes down and its degrees clockwise; a bone's ``skY`` is how far its x axis is turned, ``skX`` its y
  axis. Keyframes say how far they are from the bone's own pose (scale: how many times).
- A timeline is a list of frames with a ``duration`` in frames of ``frameRate``; the way to the next frame is its
  ``tweenEasing`` (none: it stays and jumps; 0: straight; up to 1: slower at the end; below 0: slower at the start;
  above 1: both) or a ``curve`` of cubic pieces. ``clockwise`` on a turn counts whole rounds. A bone's motion is in
  ``translateFrame``, ``rotateFrame``, ``scaleFrame``, or in older files all together in ``frame``.
- A picture lies about its ``pivot`` and is then placed by its ``transform``; a mesh with weights is told in the slot's
  space with the pose the slot and each bone had when it was bound (``slotPose``, ``bonePose``).

Of several armatures the one with most slots is read; armatures inside an armature are told in a note.
"""
from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from pathlib import Path

from ..i18n import tr
from . import atlas, spine_import
from . import spine_pose as posing
from .layers import CannotImport, Imported
from .spine_pose import number

SUFFIXES = ('.json',)
_OLD = '3.8.0'                      # curves are told as Spine 3.8 does: in parts of a segment


def load(path) -> Imported:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise CannotImport(tr('文件 {name} 读不出来', name=path.name)) from exc
    if isinstance(data, Mapping) and 'SubTexture' in data:      # the pictures were picked, not the bones
        other = path.with_name(re.sub(r'_tex\.json$', '_ske.json', path.name, flags=re.IGNORECASE))
        if other != path and other.is_file():
            return load(other)
    if not isinstance(data, Mapping) or not isinstance(data.get('armature'), list):
        raise CannotImport(tr('{name} 不是 DragonBones 工程', name=path.name))
    found = [item for item in data['armature'] if isinstance(item, Mapping) and item.get('bone')]
    if not found:
        raise CannotImport(tr('这份工程里没有骨骼'))
    stem = re.sub(r'(_ske)?\.json$', '', path.name, flags=re.IGNORECASE)
    armature = max(found, key=lambda item: len(item.get('slot') or ()))
    pictures = _pictures(path, stem)
    try:
        skeleton, notes = _Armature(data, armature, pictures).told()
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, ZeroDivisionError) as exc:
        raise CannotImport(tr('这份工程的内容不完整或已损坏，没能导入')) from exc
    if len(found) > 1:
        notes.insert(0, tr('文件里有 {count} 个骨架，只导入了「{name}」', count=len(found), name=str(armature.get('name', ''))))
    imported = spine_import.build(skeleton, pictures, str(armature.get('name') or data.get('name') or stem), notes=notes,
                                  turns=True, source='dragonbones')
    first = next((action.get('gotoAndPlay') for action in armature.get('defaultActions') or () if isinstance(action, Mapping)), None)
    imported.document.get('animations', []).sort(key=lambda item: item['name'] != first if first else 0)
    return imported


# ---------------------------------------------------------------- pictures

def _pictures(path, stem) -> atlas.Pictures:
    tried = [path.with_name(f'{stem}_tex.json'), *sorted(path.parent.glob(f'{stem}_tex_*.json'))]
    sheets = [file for file in tried if file.is_file()]
    if not sheets:
        others = [file for file in sorted(path.parent.glob('*_tex.json'))]
        sheets = others if len(others) == 1 else []
    if not sheets:
        return atlas.from_folder([path.parent / f'{stem}_texture', path.parent / 'texture', path.parent / 'images', path.parent])
    cuts = {}
    for sheet in sheets:
        try:
            data = json.loads(sheet.read_text(encoding='utf-8-sig'))
            rows = [row for row in data.get('SubTexture') or () if isinstance(row, Mapping)]
        except (OSError, ValueError, AttributeError) as exc:
            raise CannotImport(tr('图集 {name} 读不出来', name=sheet.name)) from exc
        file = next((file for file in (sheet.parent / str(data.get('imagePath') or ''), sheet.with_suffix('.png')) if file.is_file()), None)
        if file is None:
            raise CannotImport(tr('找不到图集里写的图片 {name}，请把它放在工程文件旁边', name=data.get('imagePath') or sheet.with_suffix('.png').name))
        known = []

        def pixels(file=file, known=known):
            if not known:
                known.append(atlas.open_picture(file))
            return known[0]
        for row in rows:
            cuts.setdefault(str(row.get('name')), lambda row=row, pixels=pixels: _cut(pixels(), row))
    return atlas.Pictures(cuts)


def _cut(page, row):
    x, y, width, height = (round(number(row, key)) for key in ('x', 'y', 'width', 'height'))
    whole = round(number(row, 'frameWidth', width)) or width, round(number(row, 'frameHeight', height)) or height
    left, top = -round(number(row, 'frameX')), -round(number(row, 'frameY'))
    turned = str(row.get('rotated', False)).lower() == 'true'
    if turned and whole == (width, height):                 # the box is told as it lies in the page
        whole = height, width
    if turned:
        width, height = height, width
    return atlas.cut_out(page, (x, y, width, height), (left, whole[1] - top - height, *whole), 270 if turned else 0)


# ---------------------------------------------------------------- the armature told as a Spine skeleton

def _matrix(values) -> tuple:
    return tuple(map(float, values))


class _Armature:
    def __init__(self, data, armature, pictures):
        self.armature, self.pictures = armature, pictures
        self.rate = number(armature, 'frameRate', number(data, 'frameRate', 24.)) or 24.
        self.bones = [bone for bone in armature['bone'] if isinstance(bone, Mapping)]
        self.slots = [slot for slot in armature.get('slot') or () if isinstance(slot, Mapping)]
        self.notes, self.inside = [], False
        self.deforms = {}                   # (slot, display name) -> what turns an offset of its mesh into Spine's

    def told(self) -> tuple[dict, list[str]]:
        skeleton = {'skeleton': {'spine': _OLD}, 'bones': self._bones(), 'slots': [], 'skins': [], 'ik': [], 'animations': {}}
        shown = self._skins(skeleton)
        for slot in self.slots:
            names = shown.get(slot['name'], [])
            at = int(number(slot, 'displayIndex'))
            told = {'name': slot['name'], 'bone': slot['parent'], 'attachment': names[at] if 0 <= at < len(names) else None,
                    'color': _colour(slot.get('color'))}
            if slot.get('blendMode') not in (None, '', 'normal'):
                told['blend'] = str(slot['blendMode'])
            skeleton['slots'].append(told)
        self._constraints(skeleton)
        for animation in self.armature.get('animation') or ():
            if isinstance(animation, Mapping):
                skeleton['animations'][str(animation.get('name') or 'animation')] = self._animation(animation, shown)
        if self.inside:
            self.notes.append(tr('骨架里套着的另一个骨架没有导入'))
        return skeleton, self.notes

    def _bones(self) -> list[dict]:
        rows = {str(bone['name']): bone for bone in self.bones}
        order, done = [], set()
        for name in rows:                   # parents first, whatever the file's order
            line = []
            while name in rows and name not in done and name not in line:
                line.append(name)
                name = rows[name].get('parent')
            order += reversed(line)
            done.update(line)
        out = []
        for name in order:
            bone = rows[name]
            place = bone.get('transform') or {}
            turn, across = number(place, 'skY'), number(place, 'skX')
            told = {'name': name, 'length': number(bone, 'length'), 'x': number(place, 'x'), 'y': -number(place, 'y'), 'rotation': -turn,
                    'shearY': -posing.wrapped(across - turn), 'scaleX': number(place, 'scX', 1.), 'scaleY': number(place, 'scY', 1.)}
            if bone.get('parent') in rows:
                told['parent'] = bone['parent']
            turns, scales = bone.get('inheritRotation', True), bone.get('inheritScale', True)
            if not turns or not scales:
                told['transform'] = 'noScale' if turns else 'noRotationOrReflection' if scales else 'onlyTranslation'
            out.append(told)
        return out

    def _constraints(self, skeleton):
        parents = {bone['name']: bone.get('parent') for bone in skeleton['bones']}
        turns = {bone['name']: bone['rotation'] for bone in skeleton['bones']}
        for number_, item in enumerate(self.armature.get('ik') or ()):
            lower = item.get('bone')
            if lower not in parents or item.get('target') not in parents:
                continue
            bones = [parents[lower], lower] if number(item, 'chain') > 0 and parents[lower] else [lower]
            bend = item.get('bendPositive', True) is False          # the flag is told for a y that goes down
            if len(bones) == 2 and abs(posing.wrapped(turns[lower])) > 3:
                bend = posing.wrapped(turns[lower]) > 0             # the pose the file was saved in bends that way
            skeleton['ik'].append({'name': str(item.get('name') or f'ik{number_}'), 'order': number(item, 'order', number_), 'bones': bones,
                                   'target': item['target'], 'bendPositive': bend, 'mix': number(item, 'weight', 1.)})

    # ---- pictures and meshes

    def _skins(self, skeleton) -> dict[str, list]:
        """{slot: the name of each of its displays, None for one that cannot be shown}"""
        shown = {}
        for skin in self.armature.get('skin') or ():
            name = str(skin.get('name') or 'default') if skeleton['skins'] else 'default'
            attachments = {}
            for slot in skin.get('slot') or ():
                names, held = [], attachments.setdefault(slot['name'], {})
                displays = [item for item in slot.get('display') or ()]
                for at, display in enumerate(displays):
                    told = self._display(slot['name'], display, displays)
                    if told is None:
                        names.append(None)
                        continue
                    key = str(display.get('name') or at)
                    key = key if key not in held else f'{key} {at + 1}'
                    held[key] = told
                    names.append(key)
                if names and len(names) >= len(shown.get(slot['name'], ())):
                    shown[slot['name']] = names
            skeleton['skins'].append({'name': name, 'attachments': attachments})
        return shown

    def _display(self, slot, display, others) -> dict | None:
        kind = display.get('type') or 'image'
        if kind == 'armature':
            self.inside = True
            return None
        name = str(display.get('path') or display.get('name') or '')
        place = display.get('transform') or {}
        if kind == 'image':
            picture = self.pictures.get(name)
            if picture is None:
                return {'type': 'region', 'path': name}             # build says that it is missing
            high, wide = picture.shape[:2]
            pivot = display.get('pivot') or {}
            # The middle of the picture, seen from its pivot, then placed.
            m = _placed(place)
            x, y = posing.point(m, (.5 - number(pivot, 'x', .5)) * wide, (.5 - number(pivot, 'y', .5)) * high)
            return {'type': 'region', 'path': name, 'x': x, 'y': -y, 'rotation': -number(place, 'skY'), 'scaleX': number(place, 'scX', 1.),
                    'scaleY': number(place, 'scY', 1.) * (-1 if abs(posing.wrapped(number(place, 'skX') - number(place, 'skY'))) > 90 else 1),
                    'width': wide, 'height': high}
        if kind != 'mesh':
            return None
        shape = display
        if display.get('share'):
            shape = next((item for item in others if item.get('name') == display['share'] and item.get('type') == 'mesh'), None)
            if shape is None:
                return None
        points = [float(value) for value in shape.get('vertices') or ()]
        pairs = list(zip(points[::2], points[1::2]))
        told = {'type': 'mesh', 'path': name, 'uvs': list(shape.get('uvs') or ()), 'triangles': list(shape.get('triangles') or ())}
        weights = shape.get('weights')
        key = slot, str(display.get('name'))
        if not weights:
            m = _placed(place)
            told['vertices'] = [value for x, y in pairs for value in _flipped(posing.point(m, x, y))]
            self.deforms[key] = [[m]] * len(pairs)
            return told
        bound = _matrix(shape.get('slotPose') or posing.IDENTITY)
        rows = shape.get('bonePose') or ()
        poses = {int(rows[at]): posing.inverse(_matrix(rows[at + 1:at + 7])) for at in range(0, len(rows), 7)}
        order = {bone['name']: at for at, bone in enumerate(self._bones())}
        numbers, ways, at = [], [], 0
        for x, y in pairs:
            count = int(weights[at])
            held = [(int(weights[at + 1 + 2 * n]), float(weights[at + 2 + 2 * n])) for n in range(count)]
            at += 1 + 2 * count
            numbers.append(count)
            ways.append([])
            for bone, weight in held:
                into = posing.times(poses[bone], bound)
                numbers += [order[str(self.bones[bone]['name'])], *_flipped(posing.point(into, x, y)), weight]
                ways[-1].append(into)
        told['vertices'] = numbers
        self.deforms[key] = ways
        return told

    # ---- animations

    def _animation(self, animation, shown) -> dict:
        out = {'bones': {}, 'slots': {}, 'deform': {}}
        length = number(animation, 'duration')
        for row in animation.get('bone') or ():
            lines = self._bone_lines(row)
            if lines:
                out['bones'][row['name']] = lines
        for row in animation.get('slot') or ():
            lines = self._slot_lines(row, shown.get(row['name'], []))
            if lines:
                out['slots'][row['name']] = lines
        for row in animation.get('ffd') or ():
            name, slot = str(row.get('name')), str(row.get('slot'))
            if (slot, name) in self.deforms:
                out['deform'].setdefault('default', {}).setdefault(slot, {})[name] = self._deform(row, self.deforms[slot, name])
        if (animation.get('zOrder') or {}).get('frame'):
            out['drawOrder'] = [True]
        if any(frame.get('events') or frame.get('event') for frame in animation.get('frame') or ()):
            out['events'] = [True]
        out['end'] = {'time': length / self.rate}                   # the animation is this long whatever has keys
        return out

    def _timed(self, frames):
        """(its start in seconds, the frame) of each frame."""
        at = 0.
        for frame in frames or ():
            yield at / self.rate, frame
            at += number(frame, 'duration', 1.)

    def _eased(self, time, frame, values: dict, following, ahead: dict | None) -> list[dict]:
        """The frame told with its curve; more than one when the curve has several pieces."""
        told = {'time': time, **values}
        if ahead is None:
            return [told]
        curve = frame.get('curve')
        if isinstance(curve, list) and len(curve) == 4:
            told['curve'] = list(map(float, curve))
        elif isinstance(curve, list) and len(curve) > 4:
            points = [(0., 0.), *zip(map(float, curve[::2]), map(float, curve[1::2])), (1., 1.)]
            points = points[:1 + 3 * ((len(points) - 1) // 3)]
            out = []
            for at in range(0, len(points) - 1, 3):
                (x0, y0), (x1, y1), (x2, y2), (x3, y3) = points[at:at + 4]
                wide, high = x3 - x0 or 1e-6, y3 - y0
                step = {key: value + (ahead[key] - value) * y0 if isinstance(value, float) else value for key, value in values.items()}
                step['time'] = time + (following - time) * x0
                if abs(high) > 1e-6:
                    step['curve'] = [(x1 - x0) / wide, (y1 - y0) / high, (x2 - x0) / wide, (y2 - y0) / high]
                out.append(step)
            return out
        else:
            easing = frame.get('tweenEasing')
            if not isinstance(easing, (int, float)) or isinstance(easing, bool) or easing < -1.5:
                told['curve'] = 'stepped'
            elif easing:
                told['curve'] = _ease(float(easing))
        return [told]

    def _line(self, frames, read) -> list[dict]:
        rows = [(time, frame, read(frame)) for time, frame in self._timed(frames)]
        out = []
        for n, (time, frame, values) in enumerate(rows):
            after = rows[n + 1] if n + 1 < len(rows) else (None, None, None)
            if after[0] is not None and after[0] <= time:
                continue
            out += self._eased(time, frame, values, after[0], after[2])
        return out

    def _turned(self, frames, key) -> list[float]:
        """The angles of the frames with their whole rounds: the short way, or as many rounds as ``clockwise`` of the
        frame before says."""
        out, rounds = [], 0
        for frame in frames:
            angle = key(frame)
            if out:
                last = out[-1]
                if not rounds:
                    angle = last + posing.wrapped(angle - last)
                else:
                    if angle >= last if rounds > 0 else angle <= last:
                        rounds += -1 if rounds > 0 else 1
                    angle += 360. * rounds
            out.append(angle)
            said = frame.get('clockwise', (frame.get('transform') or {}).get('clockwise') if isinstance(frame.get('transform'), Mapping) else 0)
            rounds = int(said) if isinstance(said, (int, float)) else 0
        return out

    def _bone_lines(self, row) -> dict:
        lines = {}
        together = row.get('frame') or ()
        turning, moving, growing = row.get('rotateFrame'), row.get('translateFrame'), row.get('scaleFrame')

        def angles(frames, key, skew):
            turned = {id(frame): value for frame, value in zip(frames, self._turned(frames, key))}
            lines['rotate'] = self._line(frames, lambda frame: {'angle': -turned[id(frame)]})
            if any(abs(skew(frame)) > 1e-6 for frame in frames):
                lines['shear'] = self._line(frames, lambda frame: {'x': 0., 'y': -skew(frame)})
        if together:
            def of(frame):
                return frame.get('transform') or {}
            angles(together, lambda frame: number(of(frame), 'skY'), lambda frame: posing.wrapped(number(of(frame), 'skX') - number(of(frame), 'skY')))
            lines['translate'] = self._line(together, lambda frame: {'x': number(of(frame), 'x'), 'y': -number(of(frame), 'y')})
            lines['scale'] = self._line(together, lambda frame: {'x': number(of(frame), 'scX', 1.), 'y': number(of(frame), 'scY', 1.)})
        if turning:
            angles(turning, lambda frame: number(frame, 'rotate'), lambda frame: number(frame, 'skew'))
        if moving:
            lines['translate'] = self._line(moving, lambda frame: {'x': number(frame, 'x'), 'y': -number(frame, 'y')})
        if growing:
            lines['scale'] = self._line(growing, lambda frame: {'x': number(frame, 'x', 1.), 'y': number(frame, 'y', 1.)})
        return lines

    def _slot_lines(self, row, names) -> dict:
        lines = {}
        together = row.get('frame') or ()
        showing, fading = row.get('displayFrame') or together, row.get('colorFrame') or [frame for frame in together]
        if showing:
            def shown(frame):
                at = int(number(frame, 'value', number(frame, 'displayIndex')))
                return names[at] if 0 <= at < len(names) else None
            told = [{'time': time, 'name': shown(frame)} for time, frame in self._timed(showing)]
            if len({item['name'] for item in told}) > 1 or row.get('displayFrame'):
                lines['attachment'] = told
        colours = [frame.get('value') if isinstance(frame.get('value'), Mapping) else frame.get('color') for frame in fading]
        if any(isinstance(colour, Mapping) and colour for colour in colours):
            told = {id(frame): _colour(colour) for frame, colour in zip(fading, colours)}
            lines['color'] = self._line(fading, lambda frame: {'color': told[id(frame)]})
        return lines

    def _deform(self, row, ways) -> list[dict]:
        def read(frame):
            given = [float(value) for value in frame.get('vertices') or ()]
            if not given:
                return {}
            whole = [0.] * (2 * len(ways))
            start = int(number(frame, 'offset'))
            whole[start:start + len(given)] = given[:len(whole) - start]
            out = []
            for vertex, into in enumerate(ways):
                x, y = whole[2 * vertex:2 * vertex + 2]
                for m in into:
                    out += [m[0] * x + m[2] * y, -(m[1] * x + m[3] * y)]
            return {'vertices': out}
        return self._line(row.get('frame'), read)


def _placed(place) -> tuple:
    """The matrix of a transform, y down."""
    turn, across = math.radians(number(place, 'skY')), math.radians(number(place, 'skX'))
    wide, high = number(place, 'scX', 1.), number(place, 'scY', 1.)
    return math.cos(turn) * wide, math.sin(turn) * wide, -math.sin(across) * high, math.cos(across) * high, number(place, 'x'), number(place, 'y')


def _flipped(at) -> tuple[float, float]:
    return at[0], -at[1]


def _colour(said) -> str:
    """A colour told as percentages of each channel, as 'rrggbbaa'."""
    said = said if isinstance(said, Mapping) else {}
    return ''.join(f'{min(max(round(number(said, key, 100.) * 2.55), 0), 255):02x}' for key in ('rM', 'gM', 'bM', 'aM'))


def _ease(strength: float) -> list[float]:
    """The cubic of a ``tweenEasing``: a square one, as much of it as the number says, the rest straight."""
    kind, part = ((1 / 3, 0., 2 / 3, 1 / 3), -strength) if strength < 0 else ((1 / 3, 2 / 3, 2 / 3, 1.), strength) if strength <= 1 else (
        (.45, 0., .55, 1.), strength - 1)
    part = min(part, 1.)
    line = 1 / 3, 1 / 3, 2 / 3, 2 / 3
    return [own * part + straight * (1 - part) for own, straight in zip(kind, line)]
