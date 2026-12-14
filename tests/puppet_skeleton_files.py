"""Small Spine and DragonBones projects written by hand, for tests/test_puppet_spine.py and for the samples.

One figure: a body, a head with two mouths, an arm of two bones under one weighted mesh, a flag on a mirrored bone.
``spine(folder, version)`` writes it as JSON with an ``.atlas`` (the head lies turned and trimmed in it),
``skel(folder, version)`` the same as ``.skel``, ``dragonbones(folder)`` as a DragonBones project. The pictures are
plain colours in places that tell which way round a picture is.
"""
from __future__ import annotations

import copy
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image

RED, GREEN, BLUE, YELLOW, PURPLE, WHITE, ORANGE = ((230, 40, 40), (40, 200, 60), (40, 80, 230), (240, 220, 40), (150, 40, 190),
                                                   (250, 250, 250), (250, 140, 20))


def solid(width, height, colour, *marks):
    """A picture of one colour with boxes (x, y, width, height, colour) on it."""
    out = np.zeros((height, width, 4), np.uint8)
    out[:, :] = (*colour, 255)
    for x, y, wide, high, other in marks:
        out[y:y + high, x:x + wide] = (*other, 255)
    return out


def pictures() -> dict[str, np.ndarray]:
    head = np.zeros((64, 70, 4), np.uint8)                  # 4 clear pixels left, 6 right, 3 above, 1 below
    head[3:63, 4:64] = solid(60, 60, RED, (0, 0, 20, 20, GREEN))
    return {'body': solid(40, 100, BLUE, (0, 0, 40, 10, WHITE)), 'head': head,
            'arm': solid(160, 30, YELLOW, (80, 0, 80, 30, PURPLE)),
            'mouth_a': solid(20, 6, WHITE), 'mouth_b': solid(20, 12, ORANGE), 'flag': solid(30, 20, GREEN, (20, 0, 10, 20, WHITE))}


ATLAS_OLD = """
{file}
size: {width},{height}
format: RGBA8888
filter: Linear,Linear
repeat: none
"""


def write_atlas(folder: Path, name: str, images, *, old=False, turned=('head',), trimmed=('head',)):
    """The pictures one below the other on a page, some turned counter-clockwise and with their clear edges taken off."""
    rows, y = [], 2
    page = np.zeros((600, 300, 4), np.uint8)
    for key, picture in images.items():
        high, wide = picture.shape[:2]
        left = top = 0
        if key in trimmed:
            seen = picture[:, :, 3] > 0
            ys, xs = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
            left, top = xs[0], ys[0]
            picture = picture[top:ys[-1] + 1, left:xs[-1] + 1]
        h, w = picture.shape[:2]
        lying = np.rot90(picture, 1) if key in turned else picture
        page[y:y + lying.shape[0], 3:3 + lying.shape[1]] = lying
        bottom = high - top - h
        if old:
            rows.append(f'{key}\n  rotate: {"true" if key in turned else "false"}\n  xy: 3, {y}\n  size: {w}, {h}\n  orig: {wide}, {high}\n'
                        f'  offset: {left}, {bottom}\n  index: -1')
        else:
            rows.append(f'{key}\nbounds:3,{y},{w},{h}' + (f'\noffsets:{left},{bottom},{wide},{high}' if key in trimmed else '')
                        + ('\nrotate:90' if key in turned else ''))
        y += lying.shape[0] + 3
    Image.fromarray(page).save(folder / f'{name}.png')
    head = (ATLAS_OLD.format(file=f'{name}.png', width=300, height=600) if old else f'{name}.png\nsize:300,600\nfilter:Linear,Linear\n')
    (folder / f'{name}.atlas').write_text(head + '\n'.join(rows) + '\n', encoding='utf-8', newline='\n')


def figure() -> dict:
    """The skeleton in Spine 4.1's JSON. The arm's mesh: 5 columns of 2 vertices, held by 'upper', then both, then
    'lower'; its points are where the setup pose has them."""
    # upper starts at (0, 110) pointing right, lower goes on from (80, 110) straight.
    columns, vertices, uvs = [0, 40, 80, 120, 160], [], []
    for x in columns:
        for y, v in ((15, 0.), (-15, 1.)):
            uvs += [x / 160, v]
            in_upper, in_lower = [3, x, y], [4, x - 80, y]
            vertices += [1, *in_upper, 1] if x < 80 else [2, *in_upper, .5, *in_lower, .5] if x == 80 else [1, *in_lower, 1]
    triangles = [at for n in range(4) for at in (2 * n, 2 * n + 2, 2 * n + 1, 2 * n + 1, 2 * n + 2, 2 * n + 3)]
    return {
        'skeleton': {'hash': 'test', 'spine': '4.1.23', 'x': -50, 'y': 0, 'width': 250, 'height': 190, 'images': ''},
        'bones': [
            {'name': 'root'},
            {'name': 'body', 'parent': 'root', 'length': 100, 'rotation': 90, 'y': 10},
            {'name': 'head', 'parent': 'body', 'length': 40, 'x': 100},
            {'name': 'upper', 'parent': 'body', 'length': 80, 'rotation': -90, 'x': 100},
            {'name': 'lower', 'parent': 'upper', 'length': 80, 'x': 80},
            {'name': 'flag', 'parent': 'body', 'length': 20, 'rotation': 90, 'x': 50, 'y': 30, 'scaleX': -1},
            {'name': 'tip', 'parent': 'flag', 'length': 10, 'x': 10},
            {'name': 'goal', 'parent': 'root', 'x': 160, 'y': 110}],
        'slots': [
            {'name': 'flag', 'bone': 'tip', 'attachment': 'flag'}, {'name': 'body', 'bone': 'body', 'attachment': 'body'},
            {'name': 'head', 'bone': 'head', 'attachment': 'head'}, {'name': 'mouth', 'bone': 'head', 'attachment': 'mouth_a'},
            {'name': 'arm', 'bone': 'upper', 'attachment': 'arm'}],
        'skins': [{'name': 'default', 'attachments': {
            'flag': {'flag': {'x': 5, 'width': 30, 'height': 20}},
            'body': {'body': {'x': 50, 'rotation': -90, 'width': 40, 'height': 100}},
            'head': {'head': {'x': 32, 'rotation': -90, 'width': 70, 'height': 64}},
            'mouth': {'mouth_a': {'x': 35, 'rotation': -90, 'width': 20, 'height': 6}, 'mouth_b': {'x': 35, 'rotation': -90, 'width': 20, 'height': 12}},
            'arm': {'arm': {'type': 'mesh', 'uvs': uvs, 'triangles': triangles, 'vertices': vertices, 'hull': 4, 'width': 160, 'height': 30}}}}],
        'animations': {
            'walk': {'bones': {'root': {'translate': [{}, {'time': 1, 'x': 40}]}, 'body': {'rotate': [{}, {'time': .5, 'value': 10}, {'time': 1}]}}},
            'idle': {
                'bones': {
                    'upper': {'rotate': [{'curve': [.25, 0, .75, 40]}, {'time': 1, 'value': 40, 'curve': 'stepped'}, {'time': 2}]},
                    'lower': {'rotate': [{}, {'time': 1, 'value': 50}, {'time': 2}]},
                    'head': {'translate': [{}, {'time': 1, 'x': 8, 'y': -6}, {'time': 2}], 'scale': [{}, {'time': 1, 'x': 1.2, 'y': .9}, {'time': 2}]},
                    'tip': {'rotate': [{}, {'time': 1, 'value': 30}, {'time': 2}]}},
                'slots': {
                    'mouth': {'attachment': [{'time': .5, 'name': 'mouth_b'}, {'time': 1.5, 'name': 'mouth_a'}]},
                    'flag': {'alpha': [{'value': 1}, {'time': 1, 'value': .5}, {'time': 2, 'value': 1}]}},
                'attachments': {'default': {'arm': {'arm': {'deform': [{}, {'time': 1, 'offset': 0, 'vertices': [0, 20, 0, 20]}, {'time': 2}]}}}}}}}


def spine(folder: Path, version='4.1', name='figure') -> Path:
    data = figure()
    if version == '3.8':
        data = as_38(data)
    write_atlas(folder, name, pictures(), old=version == '3.8')
    path = folder / f'{name}.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def as_38(data: dict) -> dict:
    """The same told as 3.8 does: 'angle', curves in parts of a segment, 'color' for the alpha, 'deform' by itself."""
    data = copy.deepcopy(data)
    data['skeleton']['spine'] = '3.8.99'
    for animation in data['animations'].values():
        for lines in animation.get('bones', {}).values():
            for frame in lines.get('rotate', ()):
                if 'value' in frame:
                    frame['angle'] = frame.pop('value')
                if isinstance(frame.get('curve'), list):
                    frame['curve'], frame['c2'], frame['c3'], frame['c4'] = .25, 0, .75, 1
        for lines in animation.get('slots', {}).values():
            if 'alpha' in lines:
                lines['color'] = [{**{key: frame[key] for key in frame if key != 'value'}, 'color': 'ffffff' + f"{round(255 * frame['value']):02x}"}
                                  for frame in lines.pop('alpha')]
        if 'attachments' in animation:
            animation['deform'] = {skin: {slot: {name: lines['deform'] for name, lines in names.items()} for slot, names in slots.items()}
                                   for skin, slots in animation.pop('attachments').items()}
    return data


# ---------------------------------------------------------------- .skel

class _Out:
    def __init__(self, strings):
        self.raw, self.strings = bytearray(), strings

    def float(self, *values):
        self.raw += struct.pack(f'>{len(values)}f', *values)

    def byte(self, value):
        self.raw.append(int(value) & 255)

    def whole(self, value):
        while value > 127:
            self.raw.append(value & 127 | 128)
            value >>= 7
        self.raw.append(value)

    def text(self, value):
        told = value.encode('utf-8')
        self.whole(len(told) + 1)
        self.raw += told

    def name(self, value):
        self.whole(0 if value is None else self.strings.index(value) + 1)

    def hex(self, value):
        self.raw += bytes.fromhex(value)


def skel(folder: Path, version='4.1', name='figure') -> Path:
    """``figure`` as a binary skeleton of 3.8, 4.0, 4.1 or 4.2."""
    old, new = version == '3.8', version == '4.2'
    data = as_38(figure()) if old else figure()
    strings = sorted({key for skin in data['skins'] for slot in skin['attachments'].values() for key in slot})
    out = _Out(strings)
    out.text('hash') if old else out.hex('0011223344556677')
    out.text({'3.8': '3.8.99', '4.0': '4.0.64', '4.1': '4.1.23', '4.2': '4.2.40'}[version])
    out.float(-50, 0, 250, 190)
    if new:
        out.float(100)
    out.byte(0)                                             # nothing that only the editor needs
    out.whole(len(strings))
    for text in strings:
        out.text(text)
    bones = [bone['name'] for bone in data['bones']]
    out.whole(len(bones))
    for n, bone in enumerate(data['bones']):
        out.text(bone['name'])
        if n:
            out.whole(bones.index(bone['parent']))
        out.float(bone.get('rotation', 0), bone.get('x', 0), bone.get('y', 0), bone.get('scaleX', 1), bone.get('scaleY', 1), 0, 0, bone.get('length', 0))
        out.byte(0)
        out.byte(0)
    slots = [slot['name'] for slot in data['slots']]
    out.whole(len(slots))
    for slot in data['slots']:
        out.text(slot['name'])
        out.whole(bones.index(slot['bone']))
        out.hex('ffffffff' 'ffffffff')
        out.name(slot['attachment'])
        out.whole(0)
    for _kind in range(4 if new else 3):                    # ik, transform, path, physics
        out.whole(0)
    held = data['skins'][0]['attachments']
    out.whole(len(held))
    for slot, names in held.items():
        out.whole(slots.index(slot))
        out.whole(len(names))
        for key, item in names.items():
            out.name(key)
            _attachment(out, item, old, new, version)
    out.whole(0)                                            # other skins, events
    out.whole(0)
    out.whole(len(data['animations']))
    for key, animation in data['animations'].items():
        out.text(key)
        _animation(out, animation, bones, slots, old, new, version)
    write_atlas(folder, name, pictures())
    path = folder / f'{name}.skel'
    path.write_bytes(bytes(out.raw))
    return path


def _attachment(out, item, old, new, version):
    mesh = item.get('type') == 'mesh'
    if new:
        out.byte((2 | 128) if mesh else 0 | 128)
    else:
        out.name(None)
        out.byte(2 if mesh else 0)
        out.name(None)
    if not mesh:
        out.float(item.get('rotation', 0), item.get('x', 0), item.get('y', 0), 1, 1, item['width'], item['height'])
        if not new:
            out.hex('ffffffff')
            if version == '4.1':
                out.byte(0)
        return
    count = len(item['uvs']) // 2

    def vertices():
        at = 0
        while at < len(item['vertices']):
            held = item['vertices'][at]
            out.whole(held)
            for n in range(held):
                bone, *rest = item['vertices'][at + 1 + 4 * n:at + 5 + 4 * n]
                out.whole(bone)
                out.float(*rest)
            at += 1 + 4 * held
    if new:
        out.whole(2 * count - 2 - len(item['triangles']) // 3)
        out.whole(count)
        vertices()
        out.float(*item['uvs'])
        for at in item['triangles']:
            out.whole(at)
        return
    out.hex('ffffffff')
    out.whole(count)
    out.float(*item['uvs'])
    out.whole(len(item['triangles']))
    for at in item['triangles']:
        out.raw += struct.pack('>h', at)
    out.byte(1)
    vertices()
    out.whole(4)
    if version == '4.1':
        out.byte(0)


def _line(out, frames, write, old, curves=1):
    out.whole(len(frames))

    def curve(frame):
        told = frame.get('curve')
        out.byte(0 if told is None else 1 if told == 'stepped' else 2)
        if told is not None and told != 'stepped':
            out.float(*((told, frame['c2'], frame['c3'], frame['c4']) if old else told))
    if old:
        for n, frame in enumerate(frames):
            out.float(frame.get('time', 0))
            write(frame)
            if n + 1 < len(frames):
                curve(frame)
        return
    out.whole(0)
    for n, frame in enumerate(frames):
        out.float(frame.get('time', 0))
        write(frame)
        if n:
            curve(frames[n - 1])


def _animation(out, animation, bones, slots, old, new, version):
    if not old:
        out.whole(99)
    rows = animation.get('slots', {})
    out.whole(len(rows))
    for name, lines in rows.items():
        out.whole(slots.index(name))
        out.whole(len(lines))
        for kind, frames in lines.items():
            out.byte({'attachment': 0, 'color': 1, 'alpha': 5}[kind])
            if kind == 'attachment':
                out.whole(len(frames))
                for frame in frames:
                    out.float(frame.get('time', 0))
                    out.name(frame['name'])
            else:
                _line(out, frames, (lambda frame: out.hex(frame['color'])) if kind == 'color' else (lambda frame: out.byte(round(255 * frame['value']))), old)
    rows = animation.get('bones', {})
    out.whole(len(rows))
    for name, lines in rows.items():
        out.whole(bones.index(name))
        out.whole(len(lines))
        for kind, frames in lines.items():
            out.byte({'rotate': 0, 'translate': 1, 'scale': 2 if old else 4}[kind])
            rest = 1 if kind == 'scale' else 0
            _line(out, frames, (lambda frame: out.float(frame.get('angle', frame.get('value', 0)))) if kind == 'rotate'
                  else (lambda frame: out.float(frame.get('x', rest), frame.get('y', rest))), old)
    for _kind in range(4 if new else 3):
        out.whole(0)
    rows = animation.get('deform') or {skin: {slot: {name: lines['deform'] for name, lines in names.items()} for slot, names in found.items()}
                                       for skin, found in animation.get('attachments', {}).items()}
    out.whole(len(rows))
    for _skin, found in rows.items():
        out.whole(0)
        out.whole(len(found))
        for slot, names in found.items():
            out.whole(slots.index(slot))
            out.whole(len(names))
            for name, frames in names.items():
                out.name(name)
                if version in ('4.1', '4.2'):
                    out.byte(0)

                def offsets(frame):
                    given = frame.get('vertices', ())
                    out.whole(len(given))
                    if given:
                        out.whole(frame.get('offset', 0))
                        out.float(*given)
                _deforms(out, frames, offsets, old)
    out.whole(0)
    out.whole(0)


def _deforms(out, frames, offsets, old):
    out.whole(len(frames))
    if not old:
        out.whole(0)
        out.float(frames[0].get('time', 0))
    for n, frame in enumerate(frames):
        if old:
            out.float(frame.get('time', 0))
        offsets(frame)
        if n + 1 < len(frames):
            if not old:
                out.float(frames[n + 1].get('time', 0))
            out.byte(0)


# ---------------------------------------------------------------- DragonBones

def dragonbones(folder: Path, name='figure', old=False) -> Path:
    """The same figure, y down. ``old``: a bone's motion all together in ``frame``."""
    images = pictures()
    page, rows, y = np.zeros((600, 300, 4), np.uint8), [], 2
    for key, picture in images.items():
        high, wide = picture.shape[:2]
        seen = picture[:, :, 3] > 0
        ys, xs = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
        cut = picture[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
        page[y:y + cut.shape[0], 3:3 + cut.shape[1]] = cut
        row = {'name': key, 'x': 3, 'y': y, 'width': cut.shape[1], 'height': cut.shape[0]}
        if cut.shape != picture.shape:
            row.update(frameX=-int(xs[0]), frameY=-int(ys[0]), frameWidth=wide, frameHeight=high)
        rows.append(row)
        y += cut.shape[0] + 3
    Image.fromarray(page).save(folder / f'{name}_tex.png')
    (folder / f'{name}_tex.json').write_text(json.dumps(
        {'name': name, 'imagePath': f'{name}_tex.png', 'width': 300, 'height': 600, 'SubTexture': rows}), encoding='utf-8')

    def turned(frames):
        """[(frames it lasts, degrees)] as rotateFrame."""
        return [{'duration': duration, 'tweenEasing': 0, 'rotate': angle} for duration, angle in frames]
    columns, vertices, weights, uvs = [0, 40, 80, 120, 160], [], [], []
    for x in columns:
        for y_, v in ((-15, 0.), (15, 1.)):
            vertices += [x, y_]
            uvs += [x / 160, v]
            weights += [1, 3, 1] if x < 80 else [2, 3, .5, 4, .5] if x == 80 else [1, 4, 1]
    triangles = [at for n in range(4) for at in (2 * n, 2 * n + 2, 2 * n + 1, 2 * n + 1, 2 * n + 2, 2 * n + 3)]
    arm = {'type': 'mesh', 'name': 'arm', 'width': 160, 'height': 30, 'vertices': vertices, 'uvs': uvs, 'triangles': triangles, 'weights': weights,
           'slotPose': [1, 0, 0, 1, 0, -110], 'bonePose': [3, 1, 0, 0, 1, 0, -110, 4, 1, 0, 0, 1, 80, -110]}
    upright = {'x': 50, 'skX': 90, 'skY': 90}
    idle = {'duration': 48, 'name': 'idle', 'playTimes': 0,
            'bone': [{'name': 'upper', 'rotateFrame': turned([(24, 0), (24, -40), (0, 0)])}, {'name': 'lower', 'rotateFrame': turned([(24, 0), (24, -50), (0, 0)])},
                     {'name': 'head', 'translateFrame': [{'duration': 24, 'tweenEasing': 0}, {'duration': 24, 'tweenEasing': 0, 'x': 8, 'y': 6}, {'duration': 0}],
                      'scaleFrame': [{'duration': 24, 'tweenEasing': 0}, {'duration': 24, 'tweenEasing': 0, 'x': 1.2, 'y': .9}, {'duration': 0}]}],
            'slot': [{'name': 'mouth', 'displayFrame': [{'duration': 12}, {'duration': 24, 'value': 1}, {'duration': 12}]},
                     {'name': 'flag', 'colorFrame': [{'duration': 24, 'tweenEasing': 0, 'value': {}}, {'duration': 24, 'tweenEasing': 0, 'value': {'aM': 50}}, {'duration': 0, 'value': {}}]}],
            'ffd': [{'name': 'arm', 'slot': 'arm', 'frame': [{'duration': 24, 'tweenEasing': 0}, {'duration': 24, 'tweenEasing': 0, 'vertices': [0, -20, 0, -20]}, {'duration': 0}]}]}
    if old:
        for row in idle['bone']:
            lines = {key: row.pop(key, None) for key in ('rotateFrame', 'translateFrame', 'scaleFrame')}
            row['frame'] = []
            for at, (duration, _none) in enumerate(((24, 0), (24, 0), (0, 0))):
                place = {}
                if lines['rotateFrame']:
                    place['skX'] = place['skY'] = lines['rotateFrame'][at]['rotate']
                if lines['translateFrame']:
                    place.update({key: value for key, value in lines['translateFrame'][at].items() if key in 'xy'})
                if lines['scaleFrame']:
                    place.update(scX=lines['scaleFrame'][at].get('x', 1), scY=lines['scaleFrame'][at].get('y', 1))
                row['frame'].append({'duration': duration, 'tweenEasing': 0, 'transform': place})
    data = {
        'frameRate': 24, 'name': name, 'version': '5.5', 'compatibleVersion': '5.5', 'armature': [{
            'type': 'Armature', 'frameRate': 24, 'name': name,
            'bone': [
                {'name': 'root'}, {'name': 'body', 'parent': 'root', 'length': 100, 'transform': {'y': -10, 'skX': -90, 'skY': -90}},
                {'name': 'head', 'parent': 'body', 'length': 40, 'transform': {'x': 100}},
                {'name': 'upper', 'parent': 'body', 'length': 80, 'transform': {'x': 100, 'skX': 90, 'skY': 90}},
                {'name': 'lower', 'parent': 'upper', 'length': 80, 'transform': {'x': 80}},
                {'name': 'flag', 'parent': 'body', 'length': 20, 'transform': {'x': 50, 'y': -30, 'skX': -90, 'skY': -90, 'scX': -1}}],
            'slot': [{'name': 'flag', 'parent': 'flag'}, {'name': 'body', 'parent': 'body'}, {'name': 'head', 'parent': 'head'},
                     {'name': 'mouth', 'parent': 'head'}, {'name': 'arm', 'parent': 'upper'}],
            'skin': [{'slot': [
                {'name': 'flag', 'display': [{'type': 'image', 'name': 'flag', 'transform': {'x': 15}}]},
                {'name': 'body', 'display': [{'type': 'image', 'name': 'body', 'transform': upright}]},
                {'name': 'head', 'display': [{'type': 'image', 'name': 'head', 'transform': {**upright, 'x': 32}}]},
                {'name': 'mouth', 'display': [{'type': 'image', 'name': 'mouth_a', 'transform': {**upright, 'x': 35}},
                                              {'type': 'image', 'name': 'mouth_b', 'transform': {**upright, 'x': 35}}]},
                {'name': 'arm', 'display': [arm]}]}],
            'animation': [{'duration': 24, 'name': 'walk', 'playTimes': 0, 'bone': [
                {'name': 'root', 'translateFrame': [{'duration': 24, 'tweenEasing': 0}, {'duration': 0, 'x': 40}]}]}, idle],
            'defaultActions': [{'gotoAndPlay': 'idle'}]}]}
    path = folder / f'{name}_ske.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path
