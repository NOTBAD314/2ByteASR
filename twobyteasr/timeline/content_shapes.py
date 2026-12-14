"""A shape layer's document: ``clip.effects['contentLayer']`` with ``kind == 'shape'`` (2026-12-10, M1).

The layer is a transparent generator picture (``media_generators`` kind ``shape``) whose pixels come
from the Rust kernel (``twobyte_gpu.render_shapes``, crate ``tb-vector``). This module is the Python
side: it checks a document, makes new ones, and works out what one moment looks like (``frame_at``):
every keyed number sampled, every keyed path interpolated. The kernel only paints that still
description, so the preview and the export, which both call ``frame_at`` with the clip's source time,
draw the same picture. Pure Python, no Qt.

Document (all lengths in layer pixels, the generator picture's own size ``doc['size']``)::

    {"kind": "shape", "engine": "tb-vector@1",
     "doc": {"version": 1, "size": [W, H], "items": [item, ...]}}      # later items on top

    item = {"id", "name", "visible": bool,
            "paths": [source, ...],                 # share the item's fill, stroke and trim
            "ops": [op, ...],                       # path effects (``shape_operators``); absent when there are none
            "feather": {"width", "keys": [[source_ms, value, curve], ...]},     # soft edge; absent when there is none
            "fill": {"on", "color": "#rrggbb", "opacity", "rule": "nonzero" | "evenodd"},
            "stroke": {"on", "color", "opacity", "width", "cap", "join", "miter", "dash": [..], "dash_offset",
                       "glow"},             # glow: a soft line under the stroke, this many px wider (0: none)
            "trim": {"start", "end", "offset", "mode": "simultaneous" | "individual"},
            "keys": {"stroke.width": [[source_ms, value, curve], ...], ...},    # keyed numbers, see SCALARS
            "anims": [{"kind", "start", "end", "curve"}, ...]}  # one-click animations (``shape_presets``)

    A fill or stroke may have a "gradient" beside its colour (``shape_operators``). Of several sources,
    one with "part": true belongs to the one before it, as a letter's hole does: merging takes them together.

    source = {"type": "rect", "cx", "cy", "w", "h", "r"}
           | {"type": "ellipse", "cx", "cy", "rx", "ry"}
           | {"type": "star", "cx", "cy", "points", "outer", "inner", "outer_round", "inner_round", "rotation", "polygon"}
           | {"type": "path", "closed": bool, "pts": [[x, y, in_x, in_y, out_x, out_y], ...],
              "keys": [[source_ms, {"closed": bool, "pts": [...]}, curve], ...]}
             # each may carry "reverse": true (drawn the other way round: a hole under nonzero)

The feather is a soft edge outside the finished outline (after path effects and trim): fill and line keep
their full strength up to their own edge and fade out over ``width`` layer pixels. A path may hold
``"feather": [share, ...]`` beside its ``pts`` (static and in each key), how much of that width each
vertex has; absent is 1 everywhere. The widths between two vertices ease from one to the other. Being
shares, they all follow when the width is changed or keyed. Both live in fields of their own, not in
``keys`` or in the vertex rows, so that the version of 2026-12-11 12:44 opens such a layer and draws it
with a hard edge.

A pen vertex is the six numbers of the existing pen format (point, incoming handle, outgoing handle,
handles absolute), in layer pixels rather than picture fractions so that arc lengths and stroke
widths stay true on a picture that is not square. A keyframe is ``[source_ms, value, curve]`` with
the timeline's curves (``easing``); a path key's value is the whole path, and the curve drives the
0..1 progress between two snapshots. All keys of one path hold the same number of vertices
(``set_path_key`` adds vertices where a shape has fewer, without changing it), so a moment is always
a vertex-by-vertex interpolation.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import uuid
from bisect import bisect_right

from . import shape_operators
from .easing import HOLD, is_valid as curve_is_valid, progress

KEY = 'contentLayer'
KIND = 'shape'
ENGINE = 'tb-vector@1'
VERSION = 1
FRAME_VERSION = 1

PATH_TYPES = ('path', 'rect', 'ellipse', 'star')
CAPS = ('butt', 'round', 'square')
JOINS = ('miter', 'round', 'bevel')
RULES = ('nonzero', 'evenodd')
TRIM_MODES = ('simultaneous', 'individual')

MAX_ITEMS = 256
MAX_PATHS = 64
MAX_POINTS = 4096
MAX_KEYS = 2000
LIMIT = 1e6                     # largest coordinate or length, layer pixels
DIGITS = 4                      # stored coordinates are rounded to 1/10,000 px

# Keyed numbers of an item: name -> (section, field, lowest, highest).
SCALARS = {
    'fill.opacity': ('fill', 'opacity', 0., 1.),
    'stroke.opacity': ('stroke', 'opacity', 0., 1.),
    'stroke.width': ('stroke', 'width', 0., 2000.),
    'stroke.dash_offset': ('stroke', 'dash_offset', -LIMIT, LIMIT),
    'trim.start': ('trim', 'start', 0., 1.),
    'trim.end': ('trim', 'end', 0., 1.),
    'trim.offset': ('trim', 'offset', -1000., 1000.),
}

DEFAULT_FILL = dict(on=True, color='#e8503c', opacity=1., rule='nonzero')
DEFAULT_STROKE = dict(on=False, color='#ffffff', opacity=1., width=8., cap='butt', join='miter', miter=4.,
                      dash=[], dash_offset=0., glow=0.)
MAX_FEATHER = 2000.             # widest feather, layer pixels: the kernel's ``SHAPE_MAX_FEATHER``
MAX_SHARE = 1000.               # most of the feather one vertex may have
GLOW_OPACITY = .35              # the glow line under a stroke (2026-12-11, the 霓虹 look of the card)
MAX_ANIMS = 16
_ANIM_KIND = re.compile(r'[a-z_]{1,24}')
DEFAULT_TRIM = dict(start=0., end=1., offset=0., mode='simultaneous')
KAPPA = 0.5519150244935105707435627          # the cubic quarter circle, as Lottie and the kernel use

_COLOR = re.compile(r'#[0-9a-fA-F]{6}')


# ---------------------------------------------------------------- checking

def _number(value, low=-LIMIT, high=LIMIT, name='value'):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{name} 不是数字')
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f'{name} 不是有限数')
    return min(high, max(low, value))


def _choice(value, choices, name):
    if value not in choices:
        raise ValueError(f'{name} 只能是 {"/".join(choices)}')
    return value


def _curve(curve):
    curve = str(curve or 'linear')
    if not curve_is_valid(curve):
        raise ValueError(f'无效的缓动：{curve}')
    return curve


def _vertex(row, name):
    if not isinstance(row, (list, tuple)) or len(row) != 6:
        raise ValueError(f'{name} 每个点要有 6 个数')
    return [round(_number(value, name=name), DIGITS) for value in row]


def clean_path(value, name='path'):
    """``{'closed', 'pts'}`` checked: six finite numbers per vertex, at most MAX_POINTS; ``'feather'`` only
    where the vertices do not all have the whole width."""
    if not isinstance(value, dict):
        raise ValueError(f'{name} 不是对象')
    points = value.get('pts', [])
    if not isinstance(points, (list, tuple)) or len(points) > MAX_POINTS:
        from ..i18n import tr
        raise ValueError(tr('{name} 的点太多或格式不对', name=name))
    return _with_shares(dict(closed=bool(value.get('closed', False)), pts=[_vertex(row, name) for row in points]),
                        value.get('feather'), name)


def _with_shares(path, shares, name='path'):
    """``path`` with the feather shares of its vertices; shares that do not match its vertices are let go."""
    if isinstance(shares, (list, tuple)) and len(shares) == len(path['pts']):
        shares = [round(_number(share, 0, MAX_SHARE, name), DIGITS) for share in shares]
        if any(share != 1 for share in shares):
            return dict(path, feather=shares)
    return path


def shares_of(path):
    """How much of the item's feather each vertex has."""
    return list(path.get('feather') or [1.] * len(path['pts']))


def _keys(rows, clean_value, name):
    if not isinstance(rows, (list, tuple)) or len(rows) > MAX_KEYS:
        from ..i18n import tr
        raise ValueError(tr('{name} 关键帧格式不对或太多', name=name))
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            raise ValueError(f'{name} 关键帧要是 [毫秒, 值, 缓动]')
        ms = int(_number(row[0], 0, 1e12, name))
        if ms in seen:
            raise ValueError(f'{name} 在 {ms} ms 有两个关键帧')
        seen.add(ms)
        result.append([ms, clean_value(row[1]), _curve(row[2])])
    return sorted(result, key=lambda row: row[0])


def clean_source(value, name='source'):
    if not isinstance(value, dict):
        raise ValueError(f'{name} 不是对象')
    kind = _choice(value.get('type'), PATH_TYPES, f'{name}.type')
    out = dict(type=kind)
    if value.get('reverse'):
        out['reverse'] = True
    if value.get('part'):
        out['part'] = True
    if kind == 'path':
        out.update(clean_path(value, name))
        if value.get('keys'):
            keys = _keys(value['keys'], lambda path: clean_path(path, name), name)
            counts = {len(key[1]['pts']) for key in keys}
            if len(counts) > 1:
                raise ValueError(f'{name} 的关键帧点数不一致')
            out['keys'] = keys
        return out
    out['cx'], out['cy'] = _number(value.get('cx', 0), name=name), _number(value.get('cy', 0), name=name)
    if kind == 'rect':
        out['w'] = _number(value.get('w', 0), 0, LIMIT, name)
        out['h'] = _number(value.get('h', 0), 0, LIMIT, name)
        out['r'] = _number(value.get('r', 0), 0, LIMIT, name)
    elif kind == 'ellipse':
        out['rx'] = _number(value.get('rx', 0), 0, LIMIT, name)
        out['ry'] = _number(value.get('ry', 0), 0, LIMIT, name)
    else:
        out['points'] = int(_number(value.get('points', 5), 3, 100, name))
        out['outer'] = _number(value.get('outer', 0), 0, LIMIT, name)
        out['inner'] = _number(value.get('inner', 0), 0, LIMIT, name)
        out['outer_round'] = _number(value.get('outer_round', 0), 0, 1, name)
        out['inner_round'] = _number(value.get('inner_round', 0), 0, 1, name)
        out['rotation'] = _number(value.get('rotation', 0), -36000, 36000, name)
        out['polygon'] = bool(value.get('polygon', False))
    return out


def _color(value, name):
    if not isinstance(value, str) or not _COLOR.fullmatch(value):
        raise ValueError(f'{name} 颜色要是 #RRGGBB')
    return value.lower()


def clean_item(value, number=1, *, depth=0):
    name = f'形状 {number}'
    if not isinstance(value, dict):
        raise ValueError(f'{name} 不是对象')
    paths = value.get('paths', [])
    if not isinstance(paths, (list, tuple)) or len(paths) > MAX_PATHS:
        from ..i18n import tr
        raise ValueError(tr('{name} 的路径太多或格式不对', name=name))
    fill = dict(DEFAULT_FILL, **(value.get('fill') or {}))
    stroke = dict(DEFAULT_STROKE, **(value.get('stroke') or {}))
    trim = dict(DEFAULT_TRIM, **(value.get('trim') or {}))
    dash = stroke.get('dash') or []
    if not isinstance(dash, (list, tuple)) or len(dash) > 32:
        raise ValueError(f'{name} 的虚线格式不对')
    keys = value.get('keys') or {}
    if not isinstance(keys, dict) or keys.keys() - SCALARS.keys():
        raise ValueError(f'{name} 有不认识的关键帧：{sorted(set(keys) - set(SCALARS))}')
    cleaned_keys = {}
    for scalar, rows in keys.items():
        _section, _field, low, high = SCALARS[scalar]
        if rows:
            cleaned_keys[scalar] = _keys(rows, lambda v, low=low, high=high: _number(v, low, high, scalar), scalar)
    anims = value.get('anims') or []
    if not isinstance(anims, (list, tuple)) or len(anims) > MAX_ANIMS:
        raise ValueError(f'{name} 的一键动画格式不对或太多')
    cleaned_anims, kinds = [], set()
    for anim in anims:
        if not isinstance(anim, dict) or not _ANIM_KIND.fullmatch(str(anim.get('kind', ''))):
            raise ValueError(f'{name} 的一键动画格式不对')
        start, end = (int(_number(anim.get(side), 0, 1e12, f'{name} 一键动画')) for side in ('start', 'end'))
        if end <= start or anim['kind'] in kinds:
            raise ValueError(f'{name} 的一键动画时间不对或重复')
        kinds.add(anim['kind'])
        cleaned_anims.append(dict(kind=anim['kind'], start=start, end=end, curve=_curve(anim.get('curve'))))
    cleaned = dict(
        id=str(value.get('id') or uuid.uuid4().hex[:8])[:32],
        name=str(value.get('name') or name)[:80],
        visible=bool(value.get('visible', True)),
        paths=[clean_source(source, f'{name} 路径 {index}') for index, source in enumerate(paths, 1)],
        fill=dict(on=bool(fill['on']), color=_color(fill['color'], name), opacity=_number(fill['opacity'], 0, 1, name),
                  rule=_choice(fill['rule'], RULES, f'{name} 填充规则')),
        stroke=dict(on=bool(stroke['on']), color=_color(stroke['color'], name),
                    opacity=_number(stroke['opacity'], 0, 1, name), width=_number(stroke['width'], 0, 2000, name),
                    cap=_choice(stroke['cap'], CAPS, f'{name} 端点'), join=_choice(stroke['join'], JOINS, f'{name} 拐角'),
                    miter=_number(stroke['miter'], 1, 100, name), dash=[_number(v, 0, LIMIT, name) for v in dash],
                    dash_offset=_number(stroke['dash_offset'], name=name), glow=_number(stroke['glow'], 0, 2000, name)),
        trim=dict(start=_number(trim['start'], 0, 1, name), end=_number(trim['end'], 0, 1, name),
                  offset=_number(trim['offset'], -1000, 1000, name), mode=_choice(trim['mode'], TRIM_MODES, f'{name} 修剪方式')),
        keys=cleaned_keys, anims=cleaned_anims)
    # Only where they are used: a document without them stays the one it was, digest and all.
    for part, given in (('fill', fill), ('stroke', stroke)):
        if given.get('gradient'):
            cleaned[part]['gradient'] = shape_operators.clean_gradient(given['gradient'], name, _number, _color)
    if _choice(value.get('paint_order', 'fill_first'), ('fill_first', 'stroke_first'), name) == 'stroke_first':
        cleaned['paint_order'] = 'stroke_first'
    original = value.get('originals')
    if original is not None:
        if depth >= 16 or not isinstance(original, list) or not 2 <= len(original) <= MAX_ITEMS:
            raise ValueError('形状组合太多')
        cleaned['originals'] = [clean_item(child, at, depth=depth+1) for at, child in enumerate(original, 1)]
    ops = value.get('ops')
    if value.get('extra_ops'):
        ops = shape_operators.unpack(ops, value['extra_ops'])
    if ops:
        cleaned['ops'] = shape_operators.clean(ops, name, _number, _keys)
    soft = clean_feather(value.get('feather'), name)
    if soft is not None:
        cleaned['feather'] = soft
    return cleaned


def clean_feather(value, name='羽化'):
    """``{'width', 'keys'}`` checked, None when there is no soft edge at any time."""
    if not value:
        return None
    if not isinstance(value, dict):
        raise ValueError(f'{name} 的羽化格式不对')
    width = _number(value.get('width', 0), 0, MAX_FEATHER, f'{name} 羽化')
    keys = _keys(value.get('keys') or (), lambda v: _number(v, 0, MAX_FEATHER, f'{name} 羽化'), f'{name} 羽化')
    return dict(width=width, keys=keys) if keys or width > 0 else None


FEATHER = 'feather.width'        # the card's name for it, beside those of SCALARS


def scalar_limits(name):
    return (0., MAX_FEATHER) if name == FEATHER else SCALARS[name][2:]


def scalar(item, name):
    """(the still value, its keys) of a keyed number of an item, the feather's width included."""
    if name == FEATHER:
        soft = item.get('feather') or {}
        return soft.get('width', 0.), soft.get('keys') or ()
    section, field, _low, _high = SCALARS[name]
    return item[section][field], item['keys'].get(name) or ()


def set_scalar(item, name, value, keys):
    """Give ``item`` (changed in place) the still value and the keys of a number."""
    if name == FEATHER:
        item['feather'] = dict(width=value, keys=list(keys))
        return
    section, field, _low, _high = SCALARS[name]
    item[section][field] = value
    if keys:
        item['keys'][name] = list(keys)
    else:
        item['keys'].pop(name, None)


def feather_at(item, source_ms):
    """The width of the item's soft edge at a moment, 0 without one."""
    soft = item.get('feather')
    return sample_number(soft['keys'], source_ms, soft['width']) if soft else 0.


def clean(value):
    """The layer value checked and filled in; ``ValueError`` (with a readable reason) when it cannot be."""
    if not isinstance(value, dict) or value.get('kind') != KIND:
        raise ValueError('不是形状图层')
    doc = value.get('doc')
    if not isinstance(doc, dict):
        raise ValueError('形状图层缺少文档')
    if int(doc.get('version', 0) or 0) > VERSION:
        raise ValueError('形状图层是更新版本的程序存的')
    size = doc.get('size')
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        raise ValueError('形状图层缺少尺寸')
    width, height = (_number(side, name='尺寸') for side in size)
    if not (1 <= width <= 16384 and 1 <= height <= 16384):
        raise ValueError('形状图层尺寸无效')
    items = doc.get('items', [])
    if not isinstance(items, (list, tuple)) or len(items) > MAX_ITEMS:
        raise ValueError('形状太多')
    return dict(kind=KIND, engine=ENGINE, doc=dict(version=VERSION, size=[width, height],
                items=[clean_item(item, number) for number, item in enumerate(items, 1)], **shutter_of(doc)))


def shutter_of(doc):
    """``{'shutter': angle}`` of a shape or text document, nothing when it has no motion blur
    (``playback/layer_shutter``): a layer without it keeps its digest."""
    angle = _number(doc.get('shutter') or 0, 0, 360, '快门角度')
    return {'shutter': angle} if angle else {}


def layer_of(effects):
    """The clip's shape document, or None when it has none or it does not check out."""
    value = effects.get(KEY) if isinstance(effects, dict) else None
    if not isinstance(value, dict) or value.get('kind') != KIND:
        return None
    try:
        return clean(value)
    except (ValueError, TypeError, OverflowError):
        return None


def has_shapes(effects) -> bool:
    value = effects.get(KEY) if isinstance(effects, dict) else None
    return isinstance(value, dict) and value.get('kind') == KIND


# ---------------------------------------------------------------- new documents

def rect_source(width, height, fraction=.4):
    side = min(width, height) * fraction
    return dict(type='rect', cx=width / 2, cy=height / 2, w=side * 1.5, h=side, r=0.)


def ellipse_source(width, height, fraction=.2):
    radius = min(width, height) * fraction
    return dict(type='ellipse', cx=width / 2, cy=height / 2, rx=radius, ry=radius)


def star_source(width, height, fraction=.22):
    radius = min(width, height) * fraction
    return dict(type='star', cx=width / 2, cy=height / 2, points=5, outer=radius, inner=radius * .45,
                outer_round=0., inner_round=0., rotation=0., polygon=False)


def new_item(source, number=1, name=None):
    titles = dict(rect='矩形', ellipse='椭圆', star='多角星', path='路径')
    return clean_item(dict(id=uuid.uuid4().hex[:8], name=name or f'{titles[source["type"]]} {number}',
                           paths=[source]), number)


def new_layer(width, height, kind='rect'):
    """A layer for a ``width`` × ``height`` generator picture holding one shape of ``kind``."""
    width, height = float(width), float(height)
    sources = dict(rect=rect_source, ellipse=ellipse_source, star=star_source)
    items = [new_item(sources[kind](width, height))] if kind in sources else []
    if kind == 'polygon':
        items = [new_item(dict(star_source(width, height), polygon=True), name='多边形 1')]
    return clean(dict(kind=KIND, doc=dict(version=VERSION, size=[width, height], items=items)))


# ---------------------------------------------------------------- one moment

def _bracket(keys, ms):
    """(left key, right key, progress 0..1) around ``ms``; right is None outside the keyed span."""
    index = bisect_right(keys, ms, key=lambda row: row[0])
    if index == 0:
        return keys[0], None, 0.
    if index == len(keys):
        return keys[-1], None, 0.
    left, right = keys[index - 1], keys[index]
    if left[2] == HOLD:
        return left, None, 0.
    return left, right, progress((ms - left[0]) / (right[0] - left[0]), left[2])


def sample_number(keys, ms, fallback):
    if not keys:
        return fallback
    left, right, amount = _bracket(keys, ms)
    if right is None:
        return left[1]
    return left[1] + (right[1] - left[1]) * amount


def interpolate(first, second, amount):
    """Vertex by vertex; the closed flag of ``first`` holds until ``amount`` reaches 1."""
    if len(first['pts']) != len(second['pts']):
        raise ValueError('两个路径点数不同，先用 set_path_key 补点')
    if amount <= 0:
        return _copied(first)
    if amount >= 1:
        return _copied(second)
    made = dict(closed=first['closed'], pts=[[a + (b - a) * amount for a, b in zip(left, right)]
                                             for left, right in zip(first['pts'], second['pts'])])
    if 'feather' in first or 'feather' in second:
        made['feather'] = [a + (b - a) * amount for a, b in zip(shares_of(first), shares_of(second))]
    return made


def _copied(path):
    made = dict(closed=path['closed'], pts=[list(row) for row in path['pts']])
    if 'feather' in path:
        made['feather'] = list(path['feather'])
    return made


def sample_path(source, ms):
    keys = source.get('keys')
    if not keys:
        return _bare(source)
    left, right, amount = _bracket(keys, ms)
    if right is None:
        return left[1]
    return interpolate(left[1], right[1], amount)


def _bare(source):
    """The static path of a source, without its type and keys (its lists are the source's own)."""
    path = dict(closed=source.get('closed', False), pts=source.get('pts') or [])
    if 'feather' in source:
        path['feather'] = source['feather']
    return path


def _onto(source, path, **more):
    """``source`` with ``path`` as its static path."""
    made = {key: value for key, value in source.items() if key != 'feather'}
    made.update(closed=path['closed'], pts=path['pts'], **more)
    if 'feather' in path:
        made['feather'] = path['feather']
    return made


def _rgba(color, opacity):
    return [int(color[1:3], 16) / 255, int(color[3:5], 16) / 255, int(color[5:7], 16) / 255, float(opacity)]


def frame_at(layer, source_ms):
    """The still description the kernel paints for ``source_ms`` (``layer`` already cleaned)."""
    doc = layer['doc']
    items = []
    for item in doc['items']:
        if not item['visible'] or not item['paths']:
            continue
        values = {}
        for scalar, (section, field, _low, _high) in SCALARS.items():
            values[scalar] = sample_number(item['keys'].get(scalar), source_ms, item[section][field])
        feather = feather_at(item, source_ms)
        paths = []
        for source in item['paths']:
            if source['type'] == 'path':
                sampled = sample_path(source, source_ms)
                entry = dict(type='path', closed=sampled['closed'], pts=sampled['pts'])
                if feather > 0 and 'feather' in sampled:
                    entry['feather'] = sampled['feather']
            else:
                entry = {key: value for key, value in source.items() if key not in ('reverse', 'part')}
            if source.get('reverse'):
                entry['reverse'] = True
            if source.get('part'):
                entry['part'] = True
            paths.append(entry)
        fill, stroke, trim = item['fill'], item['stroke'], item['trim']
        frame_fill = (dict(shape_operators.paint_at(fill, values['fill.opacity'], _rgba), rule=fill['rule'])
                      if fill['on'] and values['fill.opacity'] > 0 else None)
        frame_stroke = (dict(shape_operators.paint_at(stroke, values['stroke.opacity'], _rgba), width=values['stroke.width'],
                             cap=stroke['cap'], join=stroke['join'], miter=stroke['miter'], dash=list(stroke['dash']),
                             dash_offset=values['stroke.dash_offset'])
                        if stroke['on'] and values['stroke.opacity'] > 0 and values['stroke.width'] > 0 else None)
        start, end, offset = values['trim.start'], values['trim.end'], values['trim.offset']
        frame_trim = (None if start == 0 and end == 1 else
                      dict(start=start, end=end, offset=offset, mode=trim['mode']))
        if frame_fill is None and frame_stroke is None:
            continue
        ops = shape_operators.frame_at(item.get('ops') or (), source_ms, paths, sample_number)
        effects = dict(ops=ops) if ops else {}
        if feather > 0:
            effects['feather'] = feather
        if frame_stroke is not None and stroke['glow'] > 0:     # the glow: the same line, wider and faint, underneath
            glow = dict(frame_stroke, **shape_operators.paint_at(stroke, values['stroke.opacity'] * GLOW_OPACITY, _rgba),
                        width=values['stroke.width'] + stroke['glow'], cap='round', join='round')
            items.append(dict(paths=paths, fill=None, stroke=glow, trim=frame_trim, **effects))
        if item.get('paint_order') == 'stroke_first':
            effects['paint_order'] = 'stroke_first'
        items.append(dict(paths=paths, fill=frame_fill, stroke=frame_stroke, trim=frame_trim, **effects))
    return dict(v=FRAME_VERSION, size=list(doc['size']), items=items)


def frame_json(layer, source_ms) -> str:
    return json.dumps(frame_at(layer, source_ms), separators=(',', ':'), ensure_ascii=False)


def is_animated(layer) -> bool:
    return any(item['keys'] or any(source.get('keys') for source in item['paths']) or shape_operators.moves(item.get('ops') or ())
               or (item.get('feather') or {}).get('keys') for item in layer['doc']['items'])


def digest(layer) -> str:
    """What a picture of the layer depends on besides time and size."""
    text = json.dumps(layer['doc'], sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256((ENGINE + '\n' + text).encode()).hexdigest()[:32]


def key_times(layer) -> list[int]:
    """Every keyed source time of the layer, sorted."""
    times = set()
    for item in layer['doc']['items']:
        for rows in item['keys'].values():
            times.update(row[0] for row in rows)
        for source in item['paths']:
            times.update(row[0] for row in source.get('keys') or ())
        times |= shape_operators.key_times(item.get('ops') or ())
        times.update(row[0] for row in (item.get('feather') or {}).get('keys') or ())
    return sorted(times)


# ---------------------------------------------------------------- path editing

def _segment(points, index, closed):
    """The cubic from vertex ``index`` to the next one: four (x, y) points."""
    a, b = points[index], points[(index + 1) % len(points)]
    return (a[0], a[1]), (a[4], a[5]), (b[2], b[3]), (b[0], b[1])


def segment_count(path):
    count = len(path['pts'])
    return count if path['closed'] and count > 1 else max(0, count - 1)


def _length(curve):
    """Average of chord and control-net length: enough to pick the longest segment."""
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = curve
    net = math.hypot(x1 - x0, y1 - y0) + math.hypot(x2 - x1, y2 - y1) + math.hypot(x3 - x2, y3 - y2)
    return (net + math.hypot(x3 - x0, y3 - y0)) / 2


def split_segment(path, index, t=.5):
    """A vertex added on segment ``index`` at parameter ``t`` (de Casteljau): the shape does not change.
    The feather is as wide there as it was."""
    points = [list(row) for row in path['pts']]
    if not 0 <= index < segment_count(path):
        raise ValueError('没有这一段')
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = _segment(points, index, path['closed'])

    def lerp(p, q):
        return p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
    p01, p12, p23 = lerp((x0, y0), (x1, y1)), lerp((x1, y1), (x2, y2)), lerp((x2, y2), (x3, y3))
    p012, p123 = lerp(p01, p12), lerp(p12, p23)
    mid = lerp(p012, p123)
    following = (index + 1) % len(points)
    points[index][4:6] = [p01[0], p01[1]]
    points[following][2:4] = [p23[0], p23[1]]
    new = [mid[0], mid[1], p012[0], p012[1], p123[0], p123[1]]
    points.insert(index + 1, new)
    made = dict(closed=path['closed'], pts=[[round(value, DIGITS) for value in row] for row in points])
    if 'feather' not in path:
        return made
    shares = list(path['feather'])
    curve = (x0, y0), (x1, y1), (x2, y2), (x3, y3)
    along = [cubic_point(curve, step / 32) for step in range(33)]
    lengths = [math.dist(a, b) for a, b in zip(along, along[1:])]
    done = sum(lengths[:int(t * 32)]) + lengths[min(31, int(t * 32))] * (t * 32 - int(t * 32))
    s = done / sum(lengths) if sum(lengths) > 0 else t
    start, end = shares[index], shares[following]
    shares.insert(index + 1, round(start + (end - start) * s * s * (3 - 2 * s), DIGITS))     # the kernel's easing
    return dict(made, feather=shares)


def with_points(path, count):
    """``path`` with ``count`` vertices: the longest segment is halved until there are enough."""
    if len(path['pts']) > count:
        raise ValueError('不能减少点数')
    if len(path['pts']) < 2 and count > len(path['pts']):
        raise ValueError('至少要有两个点才能补点')
    while len(path['pts']) < count:
        lengths = [_length(_segment(path['pts'], index, path['closed'])) for index in range(segment_count(path))]
        path = split_segment(path, max(range(len(lengths)), key=lengths.__getitem__))
    return path


def set_first_vertex(path, index):
    """A closed path starting at vertex ``index`` (the shape and direction stay)."""
    if not path['closed']:
        raise ValueError('只有闭合路径能设第一个点')
    points = path['pts']
    index %= len(points)
    made = dict(closed=True, pts=[list(row) for row in points[index:] + points[:index]])
    if 'feather' in path:
        made['feather'] = path['feather'][index:] + path['feather'][:index]
    return made


def reversed_path(path):
    """The same outline drawn the other way round: vertices reversed and each vertex's handles swapped.
    A closed path keeps its first vertex."""
    points = [[x, y, out_x, out_y, in_x, in_y] for x, y, in_x, in_y, out_x, out_y in path['pts']]
    def turned(rows):
        return rows[:1] + rows[1:][::-1] if path['closed'] else rows[::-1]
    made = dict(closed=path['closed'], pts=turned(points))
    if 'feather' in path:
        made['feather'] = turned(list(path['feather']))
    return made


def set_path_key(source, ms, path, curve='linear'):
    """``source`` (a ``path`` source) with a key at ``ms`` holding ``path``; every key and the static
    path brought to the same number of vertices. The feather of the vertices as in ``edit_path``."""
    if source.get('type') != 'path':
        raise ValueError('只有钢笔路径能打路径关键帧')
    path = _feathered_as(source, ms, path)
    keys = [list(row) for row in source.get('keys') or ()]
    keys = [row for row in keys if row[0] != int(ms)] + [[int(ms), path, _curve(curve)]]
    count = max(len(row[1]['pts']) for row in keys)
    count = max(count, len(source.get('pts') or ()))
    keys = sorted(([row[0], with_points(row[1], count), row[2]] for row in keys), key=lambda row: row[0])
    static = _bare(source)
    static = with_points(static, count) if len(static['pts']) >= 2 else keys[0][1]
    return _onto(source, static, keys=keys)


def remove_path_key(source, ms):
    keys = [row for row in source.get('keys') or () if row[0] != int(ms)]
    out = dict(source)
    if keys:
        out['keys'] = keys
    else:
        out.pop('keys', None)
    return out


def source_to_path(source):
    """A rect, ellipse or star as a pen path with the kernel's start point and direction (Lottie's)."""
    kind = source['type']
    if kind == 'path':
        return _copied(source)
    cx, cy = source['cx'], source['cy']
    if kind == 'ellipse':
        rx, ry = source['rx'], source['ry']
        kx, ky = rx * KAPPA, ry * KAPPA
        pts = [[cx, cy - ry, cx - kx, cy - ry, cx + kx, cy - ry],
               [cx + rx, cy, cx + rx, cy - ky, cx + rx, cy + ky],
               [cx, cy + ry, cx + kx, cy + ry, cx - kx, cy + ry],
               [cx - rx, cy, cx - rx, cy + ky, cx - rx, cy - ky]]
    elif kind == 'rect':
        w, h = source['w'], source['h']
        left, right, top, bottom = cx - w / 2, cx + w / 2, cy - h / 2, cy + h / 2
        r = min(source['r'], w / 2, h / 2)
        if r <= 0:
            corners = [(right, top), (right, bottom), (left, bottom), (left, top)]
            pts = [[x, y, x, y, x, y] for x, y in corners]
        else:
            k = r * KAPPA
            pts = [[right, top + r, right, top + r - k, right, top + r],
                   [right, bottom - r, right, bottom - r, right, bottom - r + k],
                   [right - r, bottom, right - r + k, bottom, right - r, bottom],
                   [left + r, bottom, left + r, bottom, left + r - k, bottom],
                   [left, bottom - r, left, bottom - r + k, left, bottom - r],
                   [left, top + r, left, top + r, left, top + r - k],
                   [left + r, top, left + r - k, top, left + r, top],
                   [right - r, top, right - r, top, right - r + k, top]]
    else:
        pts = _star_points(source)
    return dict(closed=True, pts=[[round(value, DIGITS) for value in row] for row in pts])


def _star_points(source):
    """lottie-web ``convertStarToPath`` / ``convertPolygonToPath`` (MIT), clockwise on screen from the top."""
    cx, cy, count = source['cx'], source['cy'], int(source['points'])
    polygon = source['polygon']
    angle = math.radians(source['rotation']) - math.pi / 2
    steps = count if polygon else count * 2
    step = 2 * math.pi / steps
    outer, inner = source['outer'], source['inner']
    rows = []
    for index in range(steps):
        long = polygon or index % 2 == 0
        radius = outer if long else inner
        roundness = source['outer_round'] if long else source['inner_round']
        perimeter = 2 * math.pi * radius / (count * 4)       # lottie-web: 2πr/(numPts·2) with numPts = 2·points for a star
        x, y = radius * math.cos(angle), radius * math.sin(angle)
        norm = math.hypot(x, y)
        ox, oy = (0., 0.) if norm == 0 else (-y / norm, x / norm)
        handle = perimeter * roundness
        rows.append([cx + x, cy + y, cx + x - ox * handle, cy + y - oy * handle, cx + x + ox * handle, cy + y + oy * handle])
        angle += step
    return rows


def deep(layer):
    """A copy the caller may change."""
    return copy.deepcopy(layer)


def edit_path(source, ms, path, curve='linear'):
    """``source`` with ``path`` as its shape at ``ms``: a key there when the path has keys, else the path.
    A ``path`` that says nothing of the feather keeps what the vertices had, if it has as many."""
    if source.get('keys'):
        return set_path_key(source, ms, path, curve)
    return _onto(source, _feathered_as(source, ms, path))


def _feathered_as(source, ms, path):
    """``path`` checked, with the vertices' feather at ``ms`` where it does not name one."""
    made = clean_path(path)
    had = sample_path(source, ms).get('feather') if 'feather' not in path and source.get('pts') else None
    if had and len(made['pts']) >= len(had):            # the pen adds its vertices at the end
        made = _with_shares(made, [*had, *had[-1:] * (len(made['pts']) - len(had))])
    return made


def set_feather(source, ms, shares, curve='linear'):
    """``source`` (a path) with ``shares`` as its vertices' feather at ``ms``."""
    return edit_path(source, ms, dict(_copied(sample_path(source, ms)), feather=list(shares)), curve)


def remove_vertex(source, index):
    """``source`` without vertex ``index``, in its path and in every key (other keys lose that vertex too)."""
    def without(path):
        points = [list(row) for number, row in enumerate(path['pts']) if number != index]
        shares = [share for number, share in enumerate(path.get('feather') or ()) if number != index]
        return _with_shares(dict(closed=path['closed'] and len(points) > 2, pts=points), shares)
    out = _onto(source, without(_bare(source)))
    if source.get('keys'):
        out['keys'] = [[ms, without(path), curve] for ms, path, curve in source['keys']]
    return out


def insert_vertex(source, index, t):
    """``source`` with a vertex on segment ``index`` at ``t`` in its path and in every key: no outline
    changes and the keys still match vertex for vertex (``set_path_key`` would add the vertex on each
    other key's longest segment instead). The split is linear in the control points, so a moment
    between two keys keeps its outline too. A key that is open where the segment closes the path gets
    a still vertex on its end."""
    def split(path):
        if index < segment_count(path):
            return split_segment(path, index, t)
        points = [list(row) for row in path['pts']]
        if not points:
            raise ValueError('没有这一段')
        last = points[-1]
        points[-1] = last[:4] + last[:2]
        points.append(last[:2] * 2 + last[4:6])
        return _with_shares(dict(closed=path['closed'], pts=points), [*path.get('feather', ()), *path.get('feather', ())[-1:]])
    out = _onto(source, split(_bare(source)))
    if source.get('keys'):
        out['keys'] = [[ms, split(path), curve] for ms, path, curve in source['keys']]
    return out


def nearest_on_segment(path, index, x, y, steps=24):
    """(parameter t, distance) of the point of segment ``index`` nearest to (x, y): a coarse search, then
    a finer one around the best sample. Good to a fraction of a pixel for picking where to add a vertex."""
    curve = _segment(path['pts'], index, path['closed'])
    best = min(((step / steps, math.dist(cubic_point(curve, step / steps), (x, y))) for step in range(steps + 1)),
               key=lambda row: row[1])
    low, high = max(0., best[0] - 1 / steps), min(1., best[0] + 1 / steps)
    for _round in range(12):
        a, b = low + (high - low) / 3, high - (high - low) / 3
        if math.dist(cubic_point(curve, a), (x, y)) < math.dist(cubic_point(curve, b), (x, y)):
            high = b
        else:
            low = a
    t = (low + high) / 2
    return t, math.dist(cubic_point(curve, t), (x, y))


def cubic_point(curve, t):
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = curve
    u = 1 - t
    return (u**3*x0 + 3*u*u*t*x1 + 3*u*t*t*x2 + t**3*x3, u**3*y0 + 3*u*u*t*y1 + 3*u*t*t*y2 + t**3*y3)
