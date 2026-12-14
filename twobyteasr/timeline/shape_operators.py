"""Path effects (路径效果) and gradients of a shape layer's item (2026-12-11, M4).

An item of ``content_shapes`` may carry ``"ops"``, After Effects' "Add" operators, applied in order
to its paths before the trim and the paint; the kernel (``tb-vector``, ``operators.rs``) does the
geometry, this module says which there are, checks them and works out one moment::

    op = {"type", "id", "on": bool, <numbers>, <choices>,
          "keys": {number: [[source_ms, value, curve], ...]},      # only when something is keyed
          "origin": [x, y]}                                         # only when fixed on the layer

    repeater  copies, offset, x, y, scale_x, scale_y, rotation (per copy), anchor_x, anchor_y,
              start_opacity, end_opacity, above
    offset    amount, join, miter, copies
    round     radius
    zigzag    size, ridges, smooth
    pucker    amount                                -1 (spikes) .. 1 (bulges)
    twist     angle, center_x, center_y
    wiggle    size, detail, speed (per second), correlation, phase, seed, smooth
    merge     mode: add | subtract | intersect | exclude | merge    the first path with the others

Lengths are layer pixels, angles degrees, scales 1 for no change. A repeater's anchor and a twist's
centre count from the middle of the item's own paths, so they stay with the shape when it is moved;
``origin`` pins them to the layer instead (a Lottie import knows only that).

The keys sit inside the operator, not in the item's ``keys``: the program of 2026-12-11 12:44 and
before refuses a document with a keyed number it does not know, and the whole layer would vanish
there. It skips ``ops``, ``gradient`` and ``part``, so such a layer still opens there, drawn without
the effects; an item without them is the same document as before, byte for byte.

A fill or stroke may carry a gradient next to its ``color``, which stays as the colour older
programs show::

    "gradient": {"type": "linear" | "radial", "stops": [[0..1, "#rrggbb", opacity], ...],
                 "angle": degrees as in CSS (90 runs left to right),
                 "box": [x, y, w, h]}              # only when it does not span the item's own paths

Pure Python, no Qt; it knows nothing of ``content_shapes``, which hands it its checks.
"""
from __future__ import annotations

import math
import uuid

MAX_OPS = 24
MAX_COPIES = 1000               # the kernel's: copies an item is drawn in, all its repeaters together
MAX_STOPS = 16
_FAR = 1e5                      # largest length of an effect, layer pixels

MERGE_MODES = ('add', 'subtract', 'intersect', 'exclude', 'merge')
GRADIENT_TYPES = ('linear', 'radial')

# Numbers of each operator: field -> (value in a new one, lowest, highest). All of them can be keyed.
NUMBERS = {
    'repeater': dict(copies=(3., 0., float(MAX_COPIES)), offset=(0., -1000., 1000.), x=(100., -_FAR, _FAR), y=(0., -_FAR, _FAR),
                     scale_x=(1., -100., 100.), scale_y=(1., -100., 100.), rotation=(0., -36000., 36000.),
                     anchor_x=(0., -_FAR, _FAR), anchor_y=(0., -_FAR, _FAR),
                     start_opacity=(1., 0., 1.), end_opacity=(1., 0., 1.)),
    'offset': dict(amount=(10., -_FAR, _FAR), miter=(4., 1., 100.), copies=(1., 1., 100.)),
    'round': dict(radius=(20., 0., _FAR)),
    'zigzag': dict(size=(10., -_FAR, _FAR), ridges=(5., 0., 1000.)),
    'pucker': dict(amount=(.3, -1., 1.)),
    'twist': dict(angle=(60., -36000., 36000.), center_x=(0., -_FAR, _FAR), center_y=(0., -_FAR, _FAR)),
    'wiggle': dict(size=(10., 0., _FAR), detail=(4., 0., 1000.), speed=(2., 0., 100.), correlation=(.3, 0., 1.),
                   phase=(0., -36000., 36000.), seed=(0., 0., 99999.)),
    'wave': dict(size=(10., 0., _FAR), wavelength=(80., .1, _FAR), phase=(0., -36000., 36000.), speed=(0., -100., 100.)),
    'roughen': dict(size=(5., 0., _FAR), detail=(12., 1., 1000.), seed=(0., 0., 99999.), phase=(0., -36000., 36000.)),
    'bend': dict(amount=(.3, -1., 1.), horizontal=(0., -1., 1.), vertical=(0., -1., 1.),
                 center_x=(0., -_FAR, _FAR), center_y=(0., -_FAR, _FAR)),
    'mirror': dict(angle=(0., -36000., 36000.), center_x=(0., -_FAR, _FAR), center_y=(0., -_FAR, _FAR),
                   count=(6., 2., 100.)),
    'scatter': dict(x=(40., 0., _FAR), y=(40., 0., _FAR), rotation=(15., 0., 36000.), scale=(.1, 0., 1.), seed=(0., 0., 99999.)),
    'trim_op': dict(end=(.7, 0., 1.), start=(0., 0., 1.), offset=(0., -1000., 1000.)),
    'merge': {},
}
CHOICES = {
    'repeater': dict(above=(False, (False, True))),
    'offset': dict(join=('miter', ('miter', 'round', 'bevel'))),
    'zigzag': dict(smooth=(False, (False, True))),
    'wiggle': dict(smooth=(True, (False, True))),
    'wave': dict(direction=('horizontal', ('horizontal', 'vertical', 'path')), waveform=('sine', ('sine', 'triangle', 'square'))),
    'roughen': dict(smooth=(False, (False, True))),
    'mirror': dict(mode=('horizontal', ('horizontal', 'vertical', 'radial'))),
    'trim_op': dict(mode=('simultaneous', ('simultaneous', 'individual'))),
    'merge': dict(mode=('add', MERGE_MODES)),
}
TYPES = tuple(NUMBERS)
TITLES = dict(repeater='中继器', offset='偏移路径', round='圆角', zigzag='Z 字形', pucker='收缩膨胀', twist='扭转',
              wiggle='摆动路径', merge='合并路径', wave='波浪变形', roughen='毛边', bend='弧形弯曲',
              mirror='镜像', scatter='随机散射', trim_op='修剪路径')
_PINNED = ('repeater', 'twist', 'bend', 'mirror')
_EXTENDED = frozenset(('wave', 'roughen', 'bend', 'mirror', 'scatter', 'trim_op'))


def pack(layer):
    """Store new effects beside ops with their indices. Older readers reject unknown ops."""
    items = []
    for item in layer['doc']['items']:
        ops = item.get('ops') or []
        extra = [[at, op] for at, op in enumerate(ops) if op['type'] in _EXTENDED]
        if extra:
            item = dict(item, extra_ops=extra, ops=[op for op in ops if op['type'] not in _EXTENDED])
        items.append(item)
    return dict(layer, doc=dict(layer['doc'], items=items))


def unpack(ops, extra):
    if not isinstance(extra, list) or not isinstance(ops or [], list) or len(extra)+len(ops or []) > MAX_OPS:
        raise ValueError('路径效果格式不对')
    merged = list(ops or [])
    previous = -1
    for entry in extra:
        if not isinstance(entry, list) or len(entry) != 2 or type(entry[0]) is not int or not previous < entry[0] <= len(merged):
            raise ValueError('路径效果次序不对')
        previous = entry[0]
        merged.insert(previous, entry[1])
    return merged


# ---------------------------------------------------------------- checking

def clean(values, name, number, keys):
    """The operators checked and filled in; ``number`` and ``keys`` are ``content_shapes``' own checks."""
    if not isinstance(values, (list, tuple)) or len(values) > MAX_OPS:
        from ..i18n import tr
        raise ValueError(tr('{name} 的路径效果太多或格式不对', name=name))
    cleaned, ids = [], set()
    for value in values:
        if not isinstance(value, dict) or value.get('type') not in NUMBERS:
            raise ValueError(f'{name} 有不认识的路径效果')
        kind = value['type']
        title = f'{name} {TITLES[kind]}'
        op = dict(type=kind, id=str(value.get('id') or uuid.uuid4().hex[:8])[:32], on=bool(value.get('on', True)))
        if op['id'] in ids:
            op['id'] = uuid.uuid4().hex[:8]
        ids.add(op['id'])
        for field, (default, low, high) in NUMBERS[kind].items():
            op[field] = number(value.get(field, default), low, high, title)
        for field, (default, choices) in CHOICES.get(kind, {}).items():
            chosen = value.get(field, default)
            if chosen not in choices:
                raise ValueError(f'{title} 的 {field} 不对')
            op[field] = choices[choices.index(chosen)]
        rows = value.get('keys') or {}
        if not isinstance(rows, dict) or rows.keys() - NUMBERS[kind].keys():
            raise ValueError(f'{title} 有不认识的关键帧')
        cleaned_keys = {}
        for field, given in rows.items():
            _default, low, high = NUMBERS[kind][field]
            if given:
                cleaned_keys[field] = keys(given, lambda v, low=low, high=high: number(v, low, high, title), title)
        if cleaned_keys:
            op['keys'] = cleaned_keys
        origin = value.get('origin')
        if origin is not None and kind in _PINNED:
            if not isinstance(origin, (list, tuple)) or len(origin) != 2:
                raise ValueError(f'{title} 的中心不对')
            op['origin'] = [number(v, name=title) for v in origin]
        cleaned.append(op)
    return cleaned


def clean_gradient(value, name, number, color):
    if not isinstance(value, dict) or value.get('type', 'linear') not in GRADIENT_TYPES:
        raise ValueError(f'{name} 的渐变格式不对')
    stops = value.get('stops')
    if not isinstance(stops, (list, tuple)) or not 2 <= len(stops) <= MAX_STOPS:
        raise ValueError(f'{name} 的渐变要有 2 到 {MAX_STOPS} 个颜色')
    cleaned = []
    for stop in stops:
        if not isinstance(stop, (list, tuple)) or len(stop) != 3:
            raise ValueError(f'{name} 的渐变颜色要是 [位置, 颜色, 不透明度]')
        cleaned.append([number(stop[0], 0., 1., name), color(stop[1], name), number(stop[2], 0., 1., name)])
    out = dict(type=value.get('type', 'linear'), stops=sorted(cleaned, key=lambda stop: stop[0]),
               angle=number(value.get('angle', 90.), -36000., 36000., name))
    box = value.get('box')
    if box is not None:
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            raise ValueError(f'{name} 的渐变范围不对')
        out['box'] = [number(box[0], name=name), number(box[1], name=name), number(box[2], 0., name=name),
                      number(box[3], 0., name=name)]
    return out


# ---------------------------------------------------------------- one moment

def paint_at(part, opacity, rgba):
    """``{'color'}`` or ``{'gradient'}`` of a fill or stroke for the kernel."""
    gradient = part.get('gradient')
    if gradient is None:
        return dict(color=rgba(part['color'], opacity))
    out = dict(type=gradient['type'], stops=[[at, rgba(color, alpha*opacity)] for at, color, alpha in gradient['stops']],
               angle=gradient['angle'])
    if 'box' in gradient:
        out['box'] = list(gradient['box'])
    return dict(gradient=out)


def bounds_of(paths):
    """(x0, y0, x1, y1) of a still frame's path sources, or None: pen paths by their control points."""
    xs, ys = [], []
    for source in paths:
        if source['type'] == 'path':
            for row in source['pts']:
                xs += row[0::2]
                ys += row[1::2]
            continue
        if source['type'] == 'rect':
            rx, ry = source['w']/2, source['h']/2
        elif source['type'] == 'ellipse':
            rx, ry = source['rx'], source['ry']
        else:
            rx = ry = source['outer'] if source['polygon'] else max(source['outer'], source['inner'])
        xs += source['cx']-rx, source['cx']+rx
        ys += source['cy']-ry, source['cy']+ry
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def frame_at(ops, source_ms, paths, sample):
    """The operators as the kernel takes them at ``source_ms``; ``paths`` are the item's still sources,
    ``sample`` is ``content_shapes.sample_number``."""
    found, middle = [], None
    for op in ops:
        if not op['on']:
            continue
        kind, keys = op['type'], op.get('keys') or {}
        at = {field: sample(keys.get(field), source_ms, op[field]) for field in NUMBERS[kind]}
        if kind in _PINNED:
            if 'origin' in op:
                cx, cy = op['origin']
            else:
                if middle is None:
                    box = bounds_of(paths) or (0., 0., 0., 0.)
                    middle = (box[0]+box[2])/2, (box[1]+box[3])/2
                cx, cy = middle
        if kind == 'repeater':
            found.append(dict(type=kind, copies=at['copies'], offset=at['offset'], position=[at['x'], at['y']],
                              anchor=[cx+at['anchor_x'], cy+at['anchor_y']], scale=[at['scale_x'], at['scale_y']],
                              rotation=at['rotation'], start_opacity=at['start_opacity'], end_opacity=at['end_opacity'],
                              above=op['above']))
        elif kind == 'twist':
            found.append(dict(type=kind, angle=at['angle'], center=[cx+at['center_x'], cy+at['center_y']]))
        else:
            entry = dict(type=kind, **at, **{field: op[field] for field in CHOICES.get(kind, {})})
            if kind in ('bend', 'mirror'):
                entry['center'] = [cx + entry.pop('center_x'), cy + entry.pop('center_y')]
            if kind in ('wiggle', 'wave'):
                entry['time'] = source_ms/1000
            found.append(entry)
    return found


def moves(ops):
    """Whether the operators look different from one moment to the next."""
    return any(op['on'] and (op.get('keys') or (op['type'] in ('wiggle', 'wave') and op['speed'] and op['size'] > 0)) for op in ops)


def key_times(ops):
    return {row[0] for op in ops for rows in (op.get('keys') or {}).values() for row in rows}


def copies_at(ops, source_ms, sample):
    """(copies asked for, copies drawn) at ``source_ms``: the kernel stops at ``MAX_COPIES``, a later
    repeater making only as many whole rounds as still fit."""
    asked = drawn = 1
    for op in ops:
        if not op['on']:
            continue
        if op['type'] == 'merge':
            asked = drawn = 1
        elif op['type'] == 'mirror':
            count = sample((op.get('keys') or {}).get('count'), source_ms, op['count'])
            copies = int(count+.5) if op['mode'] == 'radial' else 2
            asked *= copies
            drawn *= min(copies, max(1, MAX_COPIES//max(1, drawn)))
        elif op['type'] == 'repeater':
            copies = math.ceil(sample((op.get('keys') or {}).get('copies'), source_ms, op['copies']))
            asked *= copies
            drawn *= min(copies, max(1, MAX_COPIES//max(1, drawn)))
    return asked, drawn


# ---------------------------------------------------------------- new ones

def new_op(kind, box=None):
    """An operator of ``kind`` with values that show on a shape whose bounds are ``box``."""
    op = dict(type=kind, id=uuid.uuid4().hex[:8], on=True, **{field: spec[0] for field, spec in NUMBERS[kind].items()},
              **{field: spec[0] for field, spec in CHOICES.get(kind, {}).items()})
    if box is None:
        return op
    width, height = box[2]-box[0], box[3]-box[1]
    side = min(width, height) or max(width, height)
    if side <= 0:
        return op

    def part(share):
        return float(max(1, round(side*share)))
    if kind == 'repeater':
        op['x'] = float(round(width*1.2) or round(side*1.2))
    elif kind == 'offset':
        op['amount'] = part(.08)
    elif kind == 'round':
        op['radius'] = part(.2)
    elif kind == 'mirror':
        op['center_x'] = width/2
    elif kind == 'wave':
        op.update(size=part(.08), wavelength=part(.6))
    elif kind in ('zigzag', 'wiggle', 'roughen'):
        op['size'] = part(.05)
    return op


def new_gradient(color, opacity=1.):
    """A left-to-right gradient from ``color`` to a lighter or darker shade of it."""
    red, green, blue = (int(color[index:index+2], 16) for index in (1, 3, 5))
    light = .299*red+.587*green+.114*blue > 150
    other = [round(v*.45) if light else round(v+(255-v)*.62) for v in (red, green, blue)]
    return dict(type='linear', stops=[[0., color.lower(), float(opacity)], [1., '#%02x%02x%02x' % tuple(other), float(opacity)]],
                angle=90.)
