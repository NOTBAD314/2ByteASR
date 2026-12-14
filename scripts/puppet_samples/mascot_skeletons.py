"""spine/ and dragonbones/: the app's icon (assets/2byteasr-icon-transparent.png) on seven bones.

    python -X utf8 scripts/puppet_samples/mascot_skeletons.py <folder>

One weighted mesh over the whole picture at half its size: the head on a root bone, two bones in each ear, one in the
hair at each side. Two animations, "idle" (2 seconds) and "shake" (1.2 seconds). The files are written here by hand,
not by the app's own export, so opening them tries the import.
"""
import cmath
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

TREE = Path(__file__).resolve().parents[2]
SIDE, STEP = 600, 30
PICTURE = np.asarray(Image.open(TREE / 'assets/2byteasr-icon-transparent.png').convert('RGBa').resize((SIDE, SIDE), Image.LANCZOS).convert('RGBA'))
# name, parent, head, tail: places on the picture
BONES = [('root', None, 310 + 520j, 310 + 420j), ('head', 'root', 310 + 520j, 310 + 260j),
         ('ear_l', 'head', 238 + 232j, 165 + 165j), ('ear_l_tip', 'ear_l', 165 + 165j, 92 + 98j),
         ('ear_r', 'head', 392 + 192j, 356 + 115j), ('ear_r_tip', 'ear_r', 356 + 115j, 318 + 40j),
         ('hair_l', 'head', 185 + 400j, 165 + 555j), ('hair_r', 'head', 440 + 400j, 460 + 545j)]
NAMES = [bone[0] for bone in BONES]
IDLE, SHAKE = 60, 36            # frames, 30 a second
# bone: {frame: degrees, clockwise}; the root also goes up and down
TURNS = {'idle': {'head': {0: 0, 30: 2.5, 60: 0}, 'ear_l': {0: 0, 34: -7, 60: 0}, 'ear_l_tip': {0: 0, 40: -14, 60: 0}, 'ear_r': {0: 0, 34: 6, 60: 0},
                  'ear_r_tip': {0: 0, 40: 12, 60: 0}, 'hair_l': {0: 0, 36: 5, 60: 0}, 'hair_r': {0: 0, 36: 5, 60: 0}},
         'shake': {'head': {0: 0, 9: -9, 18: 8, 27: -4, 36: 0}, 'ear_l': {0: 0, 12: 12, 21: -12, 30: 6, 36: 0}, 'ear_l_tip': {0: 0, 14: 18, 23: -18, 32: 8, 36: 0},
                   'ear_r': {0: 0, 12: 12, 21: -12, 30: 6, 36: 0}, 'ear_r_tip': {0: 0, 14: 18, 23: -18, 32: 8, 36: 0},
                   'hair_l': {0: 0, 12: 10, 21: -9, 30: 4, 36: 0}, 'hair_r': {0: 0, 12: 10, 21: -9, 30: 4, 36: 0}}}
BOB = {'idle': {0: 0, 30: 8, 60: 0}, 'shake': {}}       # down
FRAMES = {'idle': IDLE, 'shake': SHAKE}


def smooth(value, low, high):
    t = min(1., max(0., (value - low) / (high - low)))
    return t * t * (3 - 2 * t)


def mesh():
    """Points, triangles: the cells of a grid that have something of the picture in them."""
    seen = PICTURE[:, :, 3] > 0
    cells = [(x, y) for y in range(0, SIDE, STEP) for x in range(0, SIDE, STEP)
             if seen[max(0, y - 2):y + STEP + 2, max(0, x - 2):x + STEP + 2].any()]
    places = sorted({(x + a, y + b) for x, y in cells for a in (0, STEP) for b in (0, STEP)}, key=lambda at: at[::-1])
    number = {at: n for n, at in enumerate(places)}
    triangles = []
    for x, y in cells:
        a, b, c, d = (number[at] for at in ((x, y), (x + STEP, y), (x, y + STEP), (x + STEP, y + STEP)))
        triangles += [a, b, c, c, b, d]
    return [complex(*at) for at in places], triangles


def weights(at):
    """{bone: share} of a point: an ear's two bones past its root, the hair's below its own, the rest the head's."""
    out = {}
    for ear in ('ear_l', 'ear_r'):
        start, end = BONES[NAMES.index(ear)][2], BONES[NAMES.index(ear + '_tip')][3]
        along = (at - start) / (end - start)
        wide = 55 + 35 * smooth(along.real, .05, .35)           # the hair is near an ear's root only
        share = smooth(along.real, -.08, .22) * (1 - smooth(abs(along.imag) * abs(end - start), wide, wide + 20))
        if share > .01:
            tip = smooth(along.real, .3, .7)
            out.update({ear: share * (1 - tip), ear + '_tip': share * tip})
    for hair, side in (('hair_l', smooth(255 - at.real, 0, 70)), ('hair_r', smooth(at.real - 375, 0, 70))):
        share = side * smooth(at.imag, 400, 530)
        if share > .01:
            out[hair] = share
    out = {name: share for name, share in out.items() if share > .005}
    whole = max(1., sum(out.values()))                          # between the ears both want a point
    out = {name: share / whole for name, share in out.items()}
    rest = 1 - sum(out.values())
    return {**out, 'head': rest} if rest > .0005 else out


def spine(folder):
    folder.mkdir(exist_ok=True)
    up = {name: (head.conjugate(), cmath.phase((tail - head).conjugate())) for name, _parent, head, tail in BONES}     # y up, from the corner
    up = {name: (head + 1j * 520 - 310, angle) for name, (head, angle) in up.items()}                                   # from the chin
    rows = []
    for name, parent, head, tail in BONES:
        place, angle = up[name]
        row = {'name': name, 'length': round(abs(tail - head), 2)}
        if parent:
            origin, turn = up[parent]
            local = (place - origin) * cmath.exp(-1j * turn)
            row.update(parent=parent, x=round(local.real, 3), y=round(local.imag, 3), rotation=round(math.degrees(angle - turn), 3))
        else:
            row.update(rotation=round(math.degrees(angle), 3))
        rows.append(row)
    points, triangles = mesh()
    vertices = []
    for at in points:
        held = weights(at)
        vertices.append(len(held))
        for name, share in held.items():
            place, angle = up[name]
            local = (at.conjugate() + 1j * 520 - 310 - place) * cmath.exp(-1j * angle)
            vertices += [NAMES.index(name), round(local.real, 3), round(local.imag, 3), round(share, 5)]

    def line(keys, turn=-1):
        told = sorted(keys.items())
        out = []
        for n, (frame, value) in enumerate(told):
            row = {'time': round(frame / 30, 4), 'value': value * turn}
            if n + 1 < len(told):
                later, other = told[n + 1]
                span = (later - frame) / 30
                row['curve'] = [round(frame / 30 + span * .4, 4), value * turn, round(frame / 30 + span * .6, 4), other * turn]
            out.append(row)
        return out
    animations = {name: {'bones': {bone: {'rotate': line(keys)} for bone, keys in turns.items()}} for name, turns in TURNS.items()}
    for name, keys in BOB.items():
        if keys:
            animations[name]['bones']['root'] = {'translatey': line(keys)}
    data = {'skeleton': {'spine': '4.1.23', 'x': -310, 'y': -80, 'width': SIDE, 'height': SIDE, 'images': './images/'}, 'bones': rows,
            'slots': [{'name': 'bunny', 'bone': 'head', 'attachment': 'bunny'}],
            'skins': [{'name': 'default', 'attachments': {'bunny': {'bunny': {
                'type': 'mesh', 'uvs': [round(side, 5) for at in points for side in (at.real / SIDE, at.imag / SIDE)], 'triangles': triangles, 'vertices': vertices,
                'hull': 4, 'width': SIDE, 'height': SIDE}}}}],
            'animations': animations}
    (folder / 'bunny.json').write_text(json.dumps(data), encoding='utf-8', newline='\n')
    # The atlas has the picture without its clear edges, lying on its side.
    cut, left, top = trimmed()
    high, wide = cut.shape[:2]
    page = np.zeros((wide + 4, high + 4, 4), np.uint8)
    page[2:2 + wide, 2:2 + high] = np.rot90(cut, 1)
    Image.fromarray(page).save(folder / 'bunny.png')
    (folder / 'bunny.atlas').write_text(
        f'bunny.png\nsize:{page.shape[1]},{page.shape[0]}\nfilter:Linear,Linear\nbunny\nbounds:2,2,{wide},{high}\n'
        f'offsets:{left},{SIDE - top - high},{SIDE},{SIDE}\nrotate:90\n', encoding='utf-8', newline='\n')


def trimmed():
    seen = PICTURE[:, :, 3] > 0
    ys, xs = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
    return PICTURE[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1], int(xs[0]), int(ys[0])


def dragonbones(folder):
    folder.mkdir(exist_ok=True)
    down = {name: (head - 310 - 520j, cmath.phase(tail - head)) for name, _parent, head, tail in BONES}                 # y down, from the chin
    rows = []
    for name, parent, head, tail in BONES:
        place, angle = down[name]
        row, local, turn = {'name': name, 'length': round(abs(tail - head), 2)}, place, angle
        if parent:
            origin, above = down[parent]
            local, turn = (place - origin) * cmath.exp(-1j * above), angle - above
            row['parent'] = parent
        degrees = round(math.degrees(turn), 3)
        row['transform'] = {'x': round(local.real, 3), 'y': round(local.imag, 3), 'skX': degrees, 'skY': degrees}
        rows.append(row)

    def matrix(name):
        place, angle = down[name]
        return [round(value, 6) for value in (math.cos(angle), math.sin(angle), -math.sin(angle), math.cos(angle), place.real, place.imag)]
    points, triangles = mesh()
    held, pose, used = [], [], set()
    # The mesh's points are told in the slot's bone's own places.
    place, angle = down['head']
    vertices = []
    for at in points:
        local = (at - 310 - 520j - place) * cmath.exp(-1j * angle)
        vertices += [round(local.real, 3), round(local.imag, 3)]
        shares = weights(at)
        held.append(len(shares))
        for name, share in shares.items():
            held += [NAMES.index(name), round(share, 5)]
            used.add(name)
    for name in NAMES:
        if name in used:
            pose += [NAMES.index(name), *matrix(name)]

    def frames(keys, total, tell):
        told = sorted(keys.items())
        return [{'duration': (told[n + 1][0] if n + 1 < len(told) else total) - frame, 'curve': [.4, 0, .6, 1], **tell(value)}
                for n, (frame, value) in enumerate(told)]
    animations = []
    for name, turns in TURNS.items():
        bones = [{'name': bone, 'rotateFrame': frames(keys, FRAMES[name], lambda value: {'rotate': value})} for bone, keys in turns.items()]
        if BOB[name]:
            bones.append({'name': 'root', 'translateFrame': frames(BOB[name], FRAMES[name], lambda value: {'y': value})})
        animations.append({'name': name, 'duration': FRAMES[name], 'playTimes': 0, 'bone': bones})
    cut, left, top = trimmed()
    high, wide = cut.shape[:2]
    page = np.zeros((high + 4, wide + 4, 4), np.uint8)
    page[2:2 + high, 2:2 + wide] = cut
    Image.fromarray(page).save(folder / 'bunny_tex.png')
    (folder / 'bunny_tex.json').write_text(json.dumps(
        {'name': 'bunny', 'imagePath': 'bunny_tex.png', 'width': page.shape[1], 'height': page.shape[0], 'SubTexture': [
            {'name': 'bunny', 'x': 2, 'y': 2, 'width': wide, 'height': high, 'frameX': -left, 'frameY': -top, 'frameWidth': SIDE, 'frameHeight': SIDE}]}), encoding='utf-8')
    data = {'name': 'bunny', 'version': '5.5', 'compatibleVersion': '5.5', 'frameRate': 30, 'armature': [{
        'name': 'bunny', 'type': 'Armature', 'frameRate': 30, 'bone': rows, 'slot': [{'name': 'bunny', 'parent': 'head'}],
        'skin': [{'slot': [{'name': 'bunny', 'display': [{
            'type': 'mesh', 'name': 'bunny', 'width': SIDE, 'height': SIDE, 'vertices': vertices, 'triangles': triangles, 'weights': held,
            'uvs': [round(side, 5) for at in points for side in (at.real / SIDE, at.imag / SIDE)], 'slotPose': matrix('head'), 'bonePose': pose}]}]}],
        'animation': animations, 'defaultActions': [{'gotoAndPlay': 'idle'}]}]}
    (folder / 'bunny_ske.json').write_text(json.dumps(data), encoding='utf-8', newline='\n')


if __name__ == '__main__':
    spine(Path(sys.argv[1]) / 'spine')
    dragonbones(Path(sys.argv[1]) / 'dragonbones')
