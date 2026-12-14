"""Spine's binary skeleton (``.skel``), versions 3.8 to 4.2, told as its JSON (standard library only).

``read(raw)`` gives ``(data, notes)``: ``data`` is what the JSON export of the same version says, as far as
``spine_import`` reads it, and ``notes`` what could not be read, sentences for the user. Written from the published
description of the format. It is big-endian; whole numbers that are mostly small are written seven bits a byte, lowest
first, the top bit saying that more follow; most names are numbers into one table of strings at the front.

The versions differ in many places, always by the order of the fields, so a file of a version nobody here knows cannot
be read at all (``CannotImport``). The skeleton comes before the animations: when only an animation does not read as
expected, the character is kept, with the animations before it, and a note says so.
"""
from __future__ import annotations

import re
import struct

from ..i18n import tr
from .layers import CannotImport

MOST = 1_000_000                    # of anything a file may say it has
INHERIT = 'normal', 'onlyTranslation', 'noRotationOrReflection', 'noScale', 'noScaleOrReflection'
BLENDS = 'normal', 'additive', 'multiply', 'screen'
KINDS = 'region', 'boundingbox', 'mesh', 'linkedmesh', 'path', 'point', 'clipping'
_BONE_LINES = ('rotate', 'translate', 'translatex', 'translatey', 'scale', 'scalex', 'scaley', 'shear', 'shearx', 'sheary')
_PAIRS = ('translate', 'scale', 'shear')


class _Torn(ValueError):
    """The bytes do not read as they should."""


class _Bytes:
    def __init__(self, raw: bytes):
        self.raw, self.at, self.strings = raw, 0, []

    def take(self, count: int) -> bytes:
        if not 0 <= count <= len(self.raw) - self.at:
            raise _Torn('the file ends early')
        self.at += count
        return self.raw[self.at - count:self.at]

    def byte(self) -> int:
        return self.take(1)[0]

    def yes(self) -> bool:
        return self.byte() != 0

    def float(self) -> float:
        return struct.unpack('>f', self.take(4))[0]

    def floats(self, count: int) -> list[float]:
        return list(struct.unpack(f'>{count}f', self.take(4 * count)))

    def int32(self) -> int:
        return struct.unpack('>i', self.take(4))[0]

    def short(self) -> int:
        return struct.unpack('>h', self.take(2))[0]

    def whole(self, signed: bool = False) -> int:
        value = 0
        for shift in range(0, 35, 7):
            part = self.byte()
            value |= (part & 127) << shift
            if not part & 128:
                break
        value &= 0xffffffff
        return (value >> 1) ^ -(value & 1) if signed else value

    def count(self) -> int:
        value = self.whole()
        if value > MOST:
            raise _Torn('a count that cannot be')
        return value

    def text(self) -> str | None:
        length = self.whole()
        if length < 2:
            return '' if length else None
        return self.take(length - 1).decode('utf-8', 'replace')

    def name(self) -> str | None:
        number = self.whole()
        if not number:
            return None
        if number > len(self.strings):
            raise _Torn('a name that is not in the table')
        return self.strings[number - 1]

    def colour(self) -> str:
        return self.take(4).hex()


def read(raw: bytes) -> tuple[dict, list[str]]:
    source = _Bytes(raw)
    version = _header(raw)
    try:
        if version is None:
            raise _Torn('no version')
        if not (3, 8) <= version <= (4, 2):
            raise CannotImport(tr('这份工程是 Spine {version} 的，能导入的是 3.8 到 4.2', version='.'.join(map(str, version))))
        data = _Reader(source, version).skeleton()
    except (_Torn, struct.error, IndexError, OverflowError) as exc:
        raise CannotImport(tr('这个 .skel 读不出来，请在 Spine 里改用 JSON 导出')) from exc
    notes = []
    if data.pop('_torn'):
        notes.append(tr('有些动画读不出来，没有导入；在 Spine 里改用 JSON 导出就能带上'))
    return data, notes


def _header(raw) -> tuple[int, int] | None:
    """The version follows the hash, which is eight bytes from 4.0 on and a text before."""
    for at in (8, len(raw) and raw[0]):
        found = re.match(rb'(\d+)\.(\d+)', raw[at + 1:at + 20]) if at < len(raw) and 3 < raw[at] < 64 else None
        if found:
            return int(found[1]), int(found[2])
    return None


class _Reader:
    def __init__(self, source: _Bytes, version: tuple[int, int]):
        self.b, self.version = source, version
        self.old, self.new = version < (4, 0), version >= (4, 2)
        self.extras = False                 # whether the file carries what only the editor needs

    def skeleton(self) -> dict:
        b = self.b
        if self.old:
            b.text()
        else:
            b.take(8)
        head = {'spine': b.text()}
        head['x'], head['y'], head['width'], head['height'] = b.floats(4)
        if self.new:
            head['referenceScale'] = b.float()
        self.extras = b.yes()
        if self.extras:
            head['fps'], head['images'], head['audio'] = b.float(), b.text(), b.text()
        b.strings = [b.text() or '' for _n in range(b.count())]
        data = {'skeleton': head, 'bones': [self.bone(n) for n in range(b.count())]}
        self.bones = [bone['name'] for bone in data['bones']]
        for number, bone in enumerate(data['bones']):
            if number:
                bone['parent'] = self.bones[bone['parent']]
        data['slots'] = [self.slot() for _n in range(b.count())]
        self.slots = [slot['name'] for slot in data['slots']]
        for kind in ('ik', 'transform', 'path') + (('physics',) if self.new else ()):
            data[kind] = [getattr(self, kind)() for _n in range(b.count())]
        self.named = {kind: [item['name'] for item in data[kind]] for kind in ('ik', 'transform', 'path')}
        self.held, self.sizes = {}, {}      # (skin, slot, name) -> whether it has weights; how many numbers a deform has
        self.links = []
        self.skins = []
        first = self.skin(True)
        data['skins'] = [first] if first else []
        data['skins'] += [self.skin(False) for _n in range(b.count())]
        self.skins = [skin['name'] for skin in data['skins']]
        for skin, slot, name, item in self.links:
            if isinstance(item.get('skin'), int):
                item['skin'] = self.skins[item['skin']]
            parent = item.get('skin') or 'default', slot, item['parent']
            self.sizes[skin, slot, name] = self.sizes.get(parent, 0)
        self.events = [self.event() for _n in range(b.count())]
        data['animations'], data['_torn'] = {}, False
        try:
            for _n in range(b.count()):
                name = b.text() or ''
                data['animations'][name] = self.animation()
        except (_Torn, struct.error, IndexError, KeyError, OverflowError):
            data['_torn'] = True
        return data

    # ---- what there is

    def bone(self, number) -> dict:
        b = self.b
        bone = {'name': b.text() or ''}
        if number:
            bone['parent'] = b.whole()
        for key in ('rotation', 'x', 'y', 'scaleX', 'scaleY', 'shearX', 'shearY', 'length'):
            bone[key] = b.float()
        bone['transform'] = INHERIT[b.byte() if self.new else b.whole()]
        b.yes()                             # only with some skins
        if self.extras:
            b.take(4)
            if self.new:
                b.text()
                b.yes()
        return bone

    def slot(self) -> dict:
        b = self.b
        slot = {'name': b.text() or '', 'bone': self.bones[b.whole()], 'color': b.colour()}
        dark = b.take(4)
        if dark != b'\xff\xff\xff\xff':
            slot['dark'] = dark.hex()[2:]
        slot['attachment'] = b.name()
        slot['blend'] = BLENDS[b.whole()]
        if self.new and self.extras:
            b.yes()
        return slot

    def _constrained(self, skinned: bool = True) -> dict:
        """What every constraint begins with: its name, its order, its bones."""
        b = self.b
        item = {'name': b.text() or '', 'order': b.whole()}
        if skinned:
            b.yes()
        item['bones'] = [self.bones[b.whole()] for _n in range(b.count())]
        return item

    def ik(self) -> dict:
        b = self.b
        item = {**self._constrained(not self.new), 'target': self.bones[b.whole()]}
        if self.new:
            flags = b.byte()
            item.update(bendPositive=bool(flags & 2), compress=bool(flags & 4), stretch=bool(flags & 8), uniform=bool(flags & 16),
                        mix=(b.float() if flags & 64 else 1.) if flags & 32 else 0.)
            item['softness'] = b.float() if flags & 128 else 0.
        else:
            item['mix'], item['softness'] = b.floats(2)
            item['bendPositive'] = struct.unpack('b', b.take(1))[0] > 0
            item['compress'], item['stretch'], item['uniform'] = b.yes(), b.yes(), b.yes()
        return item

    def transform(self) -> dict:
        b = self.b
        item = {**self._constrained(not self.new), 'target': self.bones[b.whole()]}
        offsets = ('rotation', 'x', 'y', 'scaleX', 'scaleY', 'shearY')
        if self.new:
            flags = b.byte()
            item['local'], item['relative'] = bool(flags & 2), bool(flags & 4)
            more = 0
            for at, key in enumerate(offsets):
                if at == 5:
                    more = b.byte()
                if (more & 1) if at == 5 else flags & 8 << at:
                    item[key] = b.float()
            for at, key in enumerate(('mixRotate', 'mixX', 'mixY', 'mixScaleX', 'mixScaleY', 'mixShearY')):
                item[key] = b.float() if more & 2 << at else 0.
            return item
        item['local'], item['relative'] = b.yes(), b.yes()
        item.update(zip(offsets, b.floats(6)))
        mixes = (('rotateMix', 'translateMix', 'scaleMix', 'shearMix') if self.old
                 else ('mixRotate', 'mixX', 'mixY', 'mixScaleX', 'mixScaleY', 'mixShearY'))
        item.update(zip(mixes, b.floats(len(mixes))))
        return item

    def path(self) -> dict:
        b = self.b
        item = self._constrained()
        item['target'] = self.slots[b.whole()]
        if self.new:
            flags = b.byte()
            if flags & 128:
                b.float()
        else:
            for _n in range(3):
                b.whole()
            b.float()
        b.floats(4 if self.old else 5)
        return item

    def physics(self) -> dict:
        b = self.b
        item = {'name': b.text() or '', 'order': b.whole(), 'bone': self.bones[b.whole()]}
        flags = b.byte()
        b.floats(sum(1 for bit in (2, 4, 8, 16, 32, 64) if flags & bit))
        b.byte()
        b.floats(3)
        if flags & 128:
            b.float()
        b.floats(2)
        if b.byte() & 128:
            b.float()
        return item

    def event(self) -> dict:
        b = self.b
        event = {'name': b.text() if self.new else b.name()}
        b.whole(True)
        b.float()
        event['text'] = b.text()
        event['audio'] = b.text() is not None
        if event['audio']:
            b.floats(2)
        return event

    # ---- skins

    def skin(self, default: bool) -> dict | None:
        b = self.b
        if default:
            slots = b.count()
            if not slots:
                return None
            name = 'default'
        else:
            name = (b.text() if self.new else b.name()) or ''
            if self.new and self.extras:
                b.take(4)
            for _kind in range(5 if self.new else 4):
                for _n in range(b.count()):
                    b.whole()
            slots = b.count()
        found = {}
        for _n in range(slots):
            slot = self.slots[b.whole()]
            held = found.setdefault(slot, {})
            for _m in range(b.count()):
                key = b.name() or ''
                held[key] = self.attachment(name, slot, key)
        return {'name': name, 'attachments': found}

    def vertices(self, count: int | None = None, weighted: bool | None = None) -> tuple[list, int, bool]:
        """(the numbers as the JSON has them, how many vertices, whether they have weights)."""
        b = self.b
        if weighted is None:                # before 4.2
            weighted = b.yes()
        else:
            count = b.count()
        if not weighted:
            return b.floats(2 * count), count, False
        out = []
        for _n in range(count):
            bones = b.count()
            out.append(bones)
            for _m in range(bones):
                out.append(b.whole())
                out += b.floats(3)
        return out, count, True

    def shorts(self, count: int | None = None) -> list[int]:
        if self.new:
            return [self.b.whole() for _n in range(self.b.count() if count is None else count)]
        return [self.b.short() for _n in range(self.b.count())]

    def sequence(self) -> dict:
        b = self.b
        return {'count': b.whole(), 'start': b.whole(), 'digits': b.whole(), 'setup': b.whole()}

    def _noted(self, where, numbers, count, weighted):
        self.held[where] = weighted
        self.sizes[where] = 2 * count
        if weighted:
            at = total = 0
            while at < len(numbers):
                total += numbers[at]
                at += 1 + 4 * numbers[at]
            self.sizes[where] = 2 * total

    def attachment(self, skin, slot, key) -> dict:
        b = self.b
        flags = b.byte() if self.new else 0
        if self.new:
            name, kind = b.name() if flags & 8 else key, KINDS[flags & 7]
        else:
            name = b.name() or key
            kind = KINDS[b.byte()]
        item = {'name': name, 'type': kind}
        where = skin, slot, key
        if kind in ('region', 'mesh', 'linkedmesh'):
            item['path'] = (b.name() if not self.new or flags & 16 else None) or name
        if kind == 'region':
            if self.new:
                item['color'] = b.colour() if flags & 32 else 'ffffffff'
                if flags & 64:
                    item['sequence'] = self.sequence()
                item['rotation'] = b.float() if flags & 128 else 0.
            else:
                item['rotation'] = b.float()
            for field in ('x', 'y', 'scaleX', 'scaleY', 'width', 'height'):
                item[field] = b.float()
            if not self.new:
                item['color'] = b.colour()
                if self.version >= (4, 1) and b.yes():
                    item['sequence'] = self.sequence()
        elif kind == 'mesh' and self.new:
            item['color'] = b.colour() if flags & 32 else 'ffffffff'
            if flags & 64:
                item['sequence'] = self.sequence()
            hull = b.whole()
            item['vertices'], count, weighted = self.vertices(weighted=bool(flags & 128))
            item['uvs'] = b.floats(2 * count)
            item['triangles'] = self.shorts(3 * (2 * count - hull - 2))
            if self.extras:
                self.shorts()
                b.floats(2)
            self._noted(where, item['vertices'], count, weighted)
        elif kind == 'mesh':
            item['color'] = b.colour()
            count = b.count()
            item['uvs'] = b.floats(2 * count)
            item['triangles'] = self.shorts()
            item['vertices'], count, weighted = self.vertices(count)
            b.whole()
            if self.version >= (4, 1) and b.yes():
                item['sequence'] = self.sequence()
            if self.extras:
                self.shorts()
                b.floats(2)
            self._noted(where, item['vertices'], count, weighted)
        elif kind == 'linkedmesh':
            item['color'] = b.colour() if not self.new or flags & 32 else 'ffffffff'
            if self.new:
                if flags & 64:
                    item['sequence'] = self.sequence()
                item['timelines'] = bool(flags & 128)
                item['skin'], item['parent'] = b.whole(), b.name()
            else:
                item['skin'], item['parent'], item['timelines'] = b.name(), b.name(), b.yes()
                if self.version >= (4, 1) and b.yes():
                    item['sequence'] = self.sequence()
            if self.extras:
                b.floats(2)
            self.links.append((skin, slot, key, item))
        elif kind == 'point':
            b.floats(3)
            if self.extras:
                b.take(4)
        else:
            bit = {'boundingbox': 16, 'path': 64, 'clipping': 16}[kind]
            if kind == 'path' and not self.new:
                b.take(2)
            if kind == 'clipping':
                b.whole()
            numbers, count, weighted = (self.vertices(weighted=bool(flags & bit)) if self.new else self.vertices(b.count()))
            self._noted(where, numbers, count, weighted)
            if kind == 'path':
                b.floats(count // 3)
            if self.extras:
                b.take(4)
        return item

    # ---- animations

    def _old_curve(self, frame) -> None:
        kind = self.b.byte()
        if kind == 1:
            frame['curve'] = 'stepped'
        elif kind == 2:
            frame['curve'], frame['c2'], frame['c3'], frame['c4'] = self.b.floats(4)

    def _line(self, read, values: int) -> list[dict]:
        """The frames of a timeline with curves: ``read()`` the values of one, ``values`` how many curves it has."""
        b = self.b
        frames = []
        count = b.count()
        if self.old:
            for n in range(count):
                frames.append({'time': b.float(), **read()})
                if n + 1 < count:
                    self._old_curve(frames[-1])
            return frames
        b.whole()                           # how many curves there are in all
        frames.append({'time': b.float(), **read()})
        for _n in range(count - 1):
            following = {'time': b.float(), **read()}
            kind = b.byte()
            if kind == 1:
                frames[-1]['curve'] = 'stepped'
            elif kind == 2:
                frames[-1]['curve'] = b.floats(4 * values)
            frames.append(following)
        return frames

    def animation(self) -> dict:
        b = self.b
        if not self.old:
            b.whole()                       # how many timelines
        out = {'slots': {}, 'bones': {}, 'ik': {}, 'transform': {}, 'path': {}, 'deform': {}}
        for _n in range(b.count()):
            lines = out['slots'].setdefault(self.slots[b.whole()], {})
            for _m in range(b.count()):
                self._slot_line(lines)
        for _n in range(b.count()):
            lines = out['bones'].setdefault(self.bones[b.whole()], {})
            for _m in range(b.count()):
                self._bone_line(lines)
        for _n in range(b.count()):
            out['ik'][self.named['ik'][b.whole()]] = self._ik_line()
        for _n in range(b.count()):
            keys = (('rotateMix', 'translateMix', 'scaleMix', 'shearMix') if self.old
                    else ('mixRotate', 'mixX', 'mixY', 'mixScaleX', 'mixScaleY', 'mixShearY'))
            name = self.named['transform'][b.whole()]
            out['transform'][name] = self._line(lambda: dict(zip(keys, b.floats(len(keys)))), len(keys))
        for _n in range(b.count()):
            name = self.named['path'][b.whole()]
            for _m in range(b.count()):
                kind = b.byte()
                size = 1 if kind < 2 else 2 if self.old else 3
                out['path'][name] = self._line(lambda size=size: {'value': b.floats(size)[0]}, size)
        if self.new:
            self._physics_lines(out)
        self._deform_lines(out)
        count = b.count()
        if count:
            out['drawOrder'] = [{'time': b.float(), 'offsets': [(b.whole(), b.whole()) for _m in range(b.count())]} for _n in range(count)]
        count = b.count()
        if count:
            out['events'] = [self._told_event() for _n in range(count)]
        return {key: value for key, value in out.items() if value}

    def _slot_line(self, lines) -> None:
        b = self.b
        kind = b.byte()
        if kind == 0:
            lines['attachment'] = [{'time': b.float(), 'name': b.name()} for _n in range(b.count())]
        elif self.old:
            key = 'color' if kind == 1 else 'twoColor'
            lines[key] = self._line(lambda: {'color' if kind == 1 else 'light': b.colour(), **({} if kind == 1 else {'dark': b.colour()})}, 1)
        else:
            key, size = (('rgba', 4), ('rgb', 3), ('rgba2', 7), ('rgb2', 6), ('alpha', 1))[kind - 1]
            if key == 'alpha':
                lines[key] = self._line(lambda: {'value': b.byte() / 255}, 1)
            else:
                lines[key] = self._line(lambda: {'light' if size > 4 else 'color': b.take(size).hex()}, size)

    def _bone_line(self, lines) -> None:
        b = self.b
        kind = b.byte()
        if self.old:
            key = ('rotate', 'translate', 'scale', 'shear')[kind]
        elif kind == 10:
            lines['inherit'] = [{'time': b.float(), 'inherit': b.byte()} for _n in range(b.count())]
            return
        else:
            key = _BONE_LINES[kind]
        if key in _PAIRS:
            lines[key] = self._line(lambda: dict(zip('xy', b.floats(2))), 2)
        else:
            lines[key] = self._line(lambda: {'angle' if self.old else 'value': b.float()}, 1)

    def _ik_line(self) -> list[dict]:
        b = self.b
        if self.old:
            def read():
                mix, softness = b.floats(2)
                bend = struct.unpack('b', b.take(1))[0] > 0
                b.take(2)
                return {'mix': mix, 'softness': softness, 'bendPositive': bend}
            return self._line(read, 2)
        count, _curves = b.count(), b.whole()
        frames = []
        if self.new:
            flags = b.byte()
            frame = {'time': b.float(), 'mix': (b.float() if flags & 2 else 1.) if flags & 1 else 0.}
            if flags & 4:
                b.float()
            for n in range(count):
                frame['bendPositive'] = bool(flags & 8)
                frames.append(frame)
                if n + 1 == count:
                    break
                flags = b.byte()
                frame = {'time': b.float(), 'mix': (b.float() if flags & 2 else 1.) if flags & 1 else 0.}
                if flags & 4:
                    b.float()
                if flags & 64:
                    frames[-1]['curve'] = 'stepped'
                elif flags & 128:
                    frames[-1]['curve'] = b.floats(8)
            return frames
        frame = {'time': b.float(), 'mix': b.float()}
        b.float()
        for n in range(count):
            frame['bendPositive'] = struct.unpack('b', b.take(1))[0] > 0
            b.take(2)
            frames.append(frame)
            if n + 1 == count:
                break
            frame = {'time': b.float(), 'mix': b.float()}
            b.float()
            kind = b.byte()
            if kind == 1:
                frames[-1]['curve'] = 'stepped'
            elif kind == 2:
                frames[-1]['curve'] = b.floats(8)
        return frames

    def _physics_lines(self, out) -> None:
        b = self.b
        for _n in range(b.count()):
            b.whole()
            for _m in range(b.count()):
                if b.byte() == 8:
                    b.floats(b.count())
                else:
                    self._line(lambda: {'value': b.float()}, 1)
                out['physics'] = [True]

    def _deform_lines(self, out) -> None:
        b = self.b
        for _n in range(b.count()):
            skin = self.skins[b.whole()]
            for _m in range(b.count()):
                slot = self.slots[b.whole()]
                for _k in range(b.count()):
                    name = b.name() or ''
                    if self.version >= (4, 1) and b.byte() == 1:
                        for _frame in range(b.count()):
                            b.take(12)
                        out.setdefault('attachments', {}).setdefault(skin, {}).setdefault(slot, {})[name] = {'sequence': [{}]}
                        continue
                    frames = self._deforms(self.sizes.get((skin, slot, name), 0))
                    out['deform'].setdefault(skin, {}).setdefault(slot, {})[name] = frames

    def _deforms(self, size) -> list[dict]:
        b = self.b

        def offsets() -> dict:
            end = b.whole()
            if not end:
                return {}
            start = b.whole()
            if start + end > max(size, 1) and size:
                raise _Torn('more offsets than vertices')
            return {'offset': start, 'vertices': b.floats(end)}
        count = b.count()
        frames = []
        if self.old:
            for n in range(count):
                frames.append({'time': b.float(), **offsets()})
                if n + 1 < count:
                    self._old_curve(frames[-1])
            return frames
        b.whole()
        time = b.float()
        for n in range(count):
            frames.append({'time': time, **offsets()})
            if n + 1 == count:
                break
            time = b.float()
            kind = b.byte()
            if kind == 1:
                frames[-1]['curve'] = 'stepped'
            elif kind == 2:
                frames[-1]['curve'] = b.floats(4)
        return frames

    def _told_event(self) -> dict:
        b = self.b
        out = {'time': b.float()}
        event = self.events[b.whole()]
        b.whole(True)
        b.float()
        if self.new or b.yes():
            b.text()
        if event['audio']:
            b.floats(2)
        return out
