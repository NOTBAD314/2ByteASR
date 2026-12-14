"""A text layer's document: ``clip.effects['contentLayer']`` with ``kind == 'text'`` (2026-12-11, M2).

Like a shape layer (``content_shapes``) the clip's picture is drawn by the Rust kernel
(``twobyte_gpu.render_text``, crate ``tb-text``) from one still description per moment. This module checks
a document, makes new ones, edits the styled runs and samples the keys (``frame_at``). Shaping, line
breaking, the per-character selectors and the painting are the kernel's alone, so a title looks the same in
the preview and in the export. Pure Python, no Qt; which file a font name means is ``playback/text_fonts``.

Document (lengths in layer pixels, the generator picture's own size; positions are counted in Unicode code
points, that is ``str`` indices)::

    {"kind": "text", "engine": "tb-text@1",
     "doc": {"version": 1, "size": [W, H], "text": "...\\n...",
       "style": {"font": FONT, "axes": {"wght": 700.}, "features": {"liga": 0}, "size", "tracking" (1/1000 em),
                 "baseline" (px, up), "scale_x", "scale_y"},
       "spans": [{"start", "end", any of the style's fields, "color", "opacity"}, ...],   # sorted, apart
       "para":  {"align": "start" | "center" | "end" | "justify", "leading", "space", "kinsoku", "squeeze",
                 "dir": "vertical", "tcy": 0 | 3 | 4},             # both only when they are not the usual
       "frame": {"x", "y", "w": null | w, "h": null | h, "valign"},    # w null: point text anchored at x, y
       "path":  null | {"source": a ``content_shapes`` path source, "offset", "first", "last",
                        "reverse", "perpendicular", "force"},
       "paint": {"opacity", "fill": FILL, "strokes": [{..., "width", "join"}, ...],       # from the inside out
                 "shadow": {"on", "color", "opacity", "dx", "dy", "blur"},
                 "glow": {"on", "color", "opacity", "blur", "spread"},
                 "plate": {"on", "color", "opacity", "pad_x", "pad_y", "r", "mode": "block" | "line"}},
       "animators": [{"id", "name", "on", "range", "wiggle", "pivot", "props", "keys", "preset"}, ...],
       "keys": {"size": [[source_ms, value, curve], ...], ...}}}                           # see SCALARS

    FONT = {"family", "style", "file", "index", "sha256"}        # family and style name it, the rest finds it
    FILL = {"on", "color", "opacity", "gradient": null | {"stops": [[0..1, color, opacity], ...], "angle", "space"}}

Vertical text (``dir``, 2026-12-11, M4) runs in columns from right to left. ``h`` is then the length columns
wrap at, ``align`` says top, middle or bottom of it, and ``valign`` moves the columns: ``top`` keeps the first
one (the right edge), ``bottom`` the last. A number of up to ``tcy`` digits (2 when the field is absent, 0:
none) stands upright in one cell (纵中横); the style field ``tcy`` (true, false) decides for one stretch of text.
Text on a path pays no attention to any of it. A document without these fields is the same bytes as before.

``range`` and ``wiggle`` are the kernel's own fields (an After Effects range and wiggly selector): ``range``
says how much each character is covered, ``props`` what a fully covered one looks like, so an entrance is
``start`` keyed from 0 to 100 over props that hide and shift the character. ``preset`` is the one-click
animation that made an animator (``text_presets``), for the card; it draws nothing.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid

from .content_shapes import (KEY, MAX_KEYS, _choice, _color, _curve, _keys, _number, _rgba, clean_source, sample_number,
                             sample_path, shutter_of)

KIND = 'text'
ENGINE = 'tb-text@1'
VERSION = 1
FRAME_VERSION = 1

ALIGNS = ('start', 'center', 'end', 'justify')
VALIGNS = ('top', 'middle', 'bottom')
KINSOKU = ('strict', 'normal', 'loose', 'off')
DIRS = ('horizontal', 'vertical')
TCY, TCY_DIGITS = 2, (0, 2, 3, 4)          # digits that share a cell in a column
JOINS = ('miter', 'round', 'bevel')
SPACES = ('block', 'line', 'char')
PLATES = ('block', 'line')
BASED_ON = ('chars', 'chars_no_space', 'words', 'lines')
UNITS = ('percent', 'index')
SHAPES = ('square', 'ramp_up', 'ramp_down', 'triangle', 'round', 'smooth')
PIVOTS = ('char', 'word', 'line', 'block')

MAX_TEXT = 2000
MAX_SPANS = 500
MAX_STROKES = 6
MAX_STOPS = 16
MAX_ANIMATORS = 16
FAR = 100_000.                  # largest offset, px

# style fields a span may carry: name -> (lowest, highest)
STYLE_NUMBERS = {'size': (1., 4000.), 'tracking': (-1000., 10000.), 'baseline': (-4000., 4000.),
                 'scale_x': (.05, 20.), 'scale_y': (.05, 20.)}
DEFAULT_FONT = dict(family='Source Han Sans SC', style='Heavy', file='', index=0, sha256='')
DEFAULT_STYLE = dict(size=96., tracking=0., baseline=0., scale_x=1., scale_y=1.)
DEFAULT_PARA = dict(align='center', leading=1.25, space=0., kinsoku='strict', squeeze=True)
DEFAULT_FILL = dict(on=True, color='#ffffff', opacity=1., gradient=None)
DEFAULT_STROKE = dict(on=True, color='#000000', opacity=1., gradient=None, width=8., join='round')
DEFAULT_SHADOW = dict(on=False, color='#000000', opacity=.6, dx=4., dy=6., blur=10.)
DEFAULT_GLOW = dict(on=False, color='#ffffff', opacity=.8, blur=24., spread=0.)
DEFAULT_PLATE = dict(on=False, color='#000000', opacity=.7, pad_x=28., pad_y=12., r=12., mode='block')
DEFAULT_RANGE = dict(based_on='chars', units='percent', shape='square', start=0., end=100., offset=0., amount=100.,
                     ease_high=0., ease_low=0., smoothness=100., random=False, seed=0)
DEFAULT_WIGGLE = dict(min=-100., max=100., rate=2., correlation=50., seed=0)
DEFAULT_PROPS = dict(x=0., y=0., scale_x=1., scale_y=1., rotation=0., opacity=1., tracking=0., color=None)

RANGE_NUMBERS = {'start': (-10000., 10000.), 'end': (-10000., 10000.), 'offset': (-10000., 10000.), 'amount': (-100., 100.),
                 'ease_high': (-100., 100.), 'ease_low': (-100., 100.), 'smoothness': (0., 100.)}
PROP_NUMBERS = {'x': (-FAR, FAR), 'y': (-FAR, FAR), 'scale_x': (0., 100.), 'scale_y': (0., 100.),
                'rotation': (-36000., 36000.), 'opacity': (0., 1.), 'tracking': (-1000., 10000.)}

# Keyed numbers of the layer: name -> (where it lives, field, lowest, highest).
SCALARS = {
    'size': ('style', 'size', *STYLE_NUMBERS['size']),
    'tracking': ('style', 'tracking', *STYLE_NUMBERS['tracking']),
    **{field: ('style', field, *STYLE_NUMBERS[field]) for field in ('baseline', 'scale_x', 'scale_y')},
    'para.space': ('para', 'space', -4000., 4000.),
    'para.indent': ('para', 'indent', -4000., 4000.),
    'frame.w': ('frame', 'w', 0., FAR),
    'frame.h': ('frame', 'h', 0., FAR),
    'leading': ('para', 'leading', .1, 10.),
    'opacity': ('paint', 'opacity', 0., 1.),
    'path.offset': ('path', 'offset', -FAR, FAR),
    'path.first': ('path', 'first', -FAR, FAR),
    'path.last': ('path', 'last', -FAR, FAR),
}
# Keyed numbers of one animator.
ANIMATOR_SCALARS = {**{name: ('range', name, low, high) for name, (low, high) in RANGE_NUMBERS.items()
                       if name in ('start', 'end', 'offset', 'amount')},
                    **{name: ('props', name, low, high) for name, (low, high) in PROP_NUMBERS.items()}}

_TAG = re.compile(r'[\x20-\x7e]{4}')
_HASH = re.compile(r'[0-9a-f]{64}')
_CONTROL = re.compile(r'[\x00-\x08\x0b-\x1f\x7f  ]')


# ---------------------------------------------------------------- checking

def clean_text(value) -> str:
    """Line ends as ``\\n``, no control characters, no lone surrogates, at most MAX_TEXT characters."""
    if not isinstance(value, str):
        raise ValueError('文字不是字符串')
    value = value.replace('\r\n', '\n').replace('\r', '\n').replace(' ', '\n').replace(' ', '\n')
    value = _CONTROL.sub('', value.encode('utf-16', 'surrogatepass').decode('utf-16', 'ignore'))
    if len(value) > MAX_TEXT:
        from ..i18n import tr
        raise ValueError(tr('一个文字图层最多 {count} 个字', count=MAX_TEXT))
    return value


def clean_font(value):
    value = dict(DEFAULT_FONT) if value is None else value
    if not isinstance(value, dict) or not str(value.get('family') or '').strip():
        raise ValueError('文字没有字体')
    sha = str(value.get('sha256') or '').lower()
    return dict(family=str(value['family']).strip()[:200], style=str(value.get('style') or '')[:100],
                file=str(value.get('file') or '')[:1000], index=int(_number(value.get('index') or 0, 0, 255, '字体序号')),
                sha256=sha if _HASH.fullmatch(sha) else '')


def _tagged(value, low, high, name, whole=False):
    if not isinstance(value, dict) or len(value) > 32 or not all(isinstance(t, str) and _TAG.fullmatch(t) for t in value):
        raise ValueError(f'{name} 格式不对')
    return {tag: (int(_number(value[tag], low, high, name)) if whole else _number(value[tag], low, high, name))
            for tag in sorted(value)}


def _style_fields(value, name):
    out = {}
    if 'font' in value:
        out['font'] = clean_font(value['font'])
    if 'axes' in value:
        out['axes'] = _tagged(value['axes'], -100000, 100000, f'{name}可变轴')
    if 'features' in value:
        out['features'] = _tagged(value['features'], 0, 99, f'{name}字体特性', whole=True)
    for field, (low, high) in STYLE_NUMBERS.items():
        if field in value:
            out[field] = _number(value[field], low, high, f'{name}{field}')
    if value.get('tcy') is not None:
        out['tcy'] = bool(value['tcy'])
    return out


def _span(value, length):
    if not isinstance(value, dict):
        raise ValueError('局部样式格式不对')
    start, end = (int(_number(value.get(side), 0, length, '局部样式范围')) for side in ('start', 'end'))
    out = _style_fields(value, '局部样式')
    if value.get('color') is not None:
        out['color'] = _color(value['color'], '局部样式')
        out['opacity'] = _number(value.get('opacity', 1.), 0, 1, '局部样式')
    return dict(start=start, end=end, **out)


STYLE_FIELDS = ('font', 'axes', 'features', *STYLE_NUMBERS, 'tcy', 'color', 'opacity')


def _look(span):
    return {field: span[field] for field in STYLE_FIELDS if field in span}


def _tidy(spans):
    """Sorted, empty ones dropped, touching equal ones joined; overlap is an error."""
    result = []
    for span in sorted((s for s in spans if s['end'] > s['start'] and _look(s)), key=lambda s: s['start']):
        if result and span['start'] < result[-1]['end']:
            raise ValueError('局部样式重叠')
        if result and span['start'] == result[-1]['end'] and _look(span) == _look(result[-1]):
            result[-1] = dict(result[-1], end=span['end'])
        else:
            result.append(span)
    if len(result) > MAX_SPANS:
        raise ValueError('局部样式太多')
    return result


def _gradient(value, name):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(f'{name}渐变格式不对')
    stops = value.get('stops')
    if not isinstance(stops, (list, tuple)) or not 2 <= len(stops) <= MAX_STOPS:
        raise ValueError(f'{name}渐变要有 2 到 {MAX_STOPS} 个颜色')
    cleaned = []
    for stop in stops:
        if not isinstance(stop, (list, tuple)) or len(stop) != 3:
            raise ValueError(f'{name}渐变颜色要是 [位置, 颜色, 不透明度]')
        cleaned.append([_number(stop[0], 0, 1, name), _color(stop[1], name), _number(stop[2], 0, 1, name)])
    return dict(stops=sorted(cleaned, key=lambda stop: stop[0]), angle=_number(value.get('angle', 90.), -36000, 36000, name),
                space=_choice(value.get('space', 'block'), SPACES, f'{name}渐变范围'))


def _ink(value, defaults, name):
    """The fields every colour part shares, filled in from ``defaults``."""
    if value is not None and not isinstance(value, dict):
        raise ValueError(f'{name}格式不对')
    value = dict(defaults, **(value or {}))
    out = dict(on=bool(value['on']), color=_color(value['color'], name), opacity=_number(value['opacity'], 0, 1, name))
    return value, out


def _paint(value):
    value = value or {}
    if not isinstance(value, dict):
        raise ValueError('外观格式不对')
    fill_value, fill = _ink(value.get('fill'), DEFAULT_FILL, '填充')
    fill['gradient'] = _gradient(fill_value['gradient'], '填充')
    strokes = value.get('strokes') or []
    if not isinstance(strokes, (list, tuple)) or len(strokes) > MAX_STROKES:
        from ..i18n import tr
        raise ValueError(tr('描边最多 {count} 层', count=MAX_STROKES))
    cleaned = []
    for number, stroke in enumerate(strokes, 1):
        given, out = _ink(stroke, DEFAULT_STROKE, f'描边 {number}')
        cleaned.append(dict(out, gradient=_gradient(given['gradient'], f'描边 {number}'),
                            width=_number(given['width'], 0, 1000, f'描边 {number}'),
                            join=_choice(given['join'], JOINS, f'描边 {number}拐角')))
    shadow_value, shadow = _ink(value.get('shadow'), DEFAULT_SHADOW, '阴影')
    shadow.update(dx=_number(shadow_value['dx'], -4000, 4000, '阴影'), dy=_number(shadow_value['dy'], -4000, 4000, '阴影'),
                  blur=_number(shadow_value['blur'], 0, 500, '阴影'))
    glow_value, glow = _ink(value.get('glow'), DEFAULT_GLOW, '发光')
    glow.update(blur=_number(glow_value['blur'], 0, 500, '发光'), spread=_number(glow_value['spread'], 0, 500, '发光'))
    plate_value, plate = _ink(value.get('plate'), DEFAULT_PLATE, '背景框')
    plate.update({field: _number(plate_value[field], 0, 4000, '背景框') for field in ('pad_x', 'pad_y', 'r')},
                 mode=_choice(plate_value['mode'], PLATES, '背景框'))
    return dict(opacity=_number(value.get('opacity', 1.), 0, 1, '不透明度'), fill=fill, strokes=cleaned, shadow=shadow,
                glow=glow, plate=plate)


def _keyed(value, scalars, name):
    value = value or {}
    if not isinstance(value, dict) or value.keys() - scalars.keys():
        raise ValueError(f'{name}有不认识的关键帧：{sorted(set(value) - set(scalars)) if isinstance(value, dict) else value}')
    cleaned = {}
    for scalar, rows in value.items():
        _section, _field, low, high = scalars[scalar]
        if rows:
            cleaned[scalar] = _keys(rows, lambda v, low=low, high=high, scalar=scalar: _number(v, low, high, scalar), scalar)
    return cleaned


def clean_animator(value, number=1):
    name = f'逐字动画 {number}'
    if not isinstance(value, dict):
        raise ValueError(f'{name} 格式不对')
    given = dict(DEFAULT_RANGE, **(value.get('range') or {}))
    selector = {field: _number(given[field], low, high, name) for field, (low, high) in RANGE_NUMBERS.items()}
    selector.update(based_on=_choice(given['based_on'], BASED_ON, f'{name} 单位'), units=_choice(given['units'], UNITS, name),
                    shape=_choice(given['shape'], SHAPES, f'{name} 形状'), random=bool(given['random']),
                    seed=int(_number(given['seed'], 0, 2 ** 31 - 1, name)))
    wiggle = value.get('wiggle')
    if wiggle is not None:
        given = dict(DEFAULT_WIGGLE, **wiggle)
        wiggle = dict(min=_number(given['min'], -100, 100, name), max=_number(given['max'], -100, 100, name),
                      rate=_number(given['rate'], 0, 60, name), correlation=_number(given['correlation'], 0, 100, name),
                      seed=int(_number(given['seed'], 0, 2 ** 31 - 1, name)))
    given = dict(DEFAULT_PROPS, **(value.get('props') or {}))
    props = {field: _number(given[field], low, high, name) for field, (low, high) in PROP_NUMBERS.items()}
    props['color'] = None if given['color'] is None else _color(given['color'], name)
    preset = value.get('preset')
    if preset is not None:
        start, end = (int(_number(preset.get(side), 0, 1e12, name)) for side in ('start', 'end'))
        if end <= start:
            raise ValueError(f'{name} 的一键动画时间不对')
        preset = dict(kind=re.sub(r'[^a-z_]', '', str(preset.get('kind', '')))[:24], start=start, end=end,
                      out=bool(preset.get('out', False)), curve=_curve(preset.get('curve')))
    return dict(id=str(value.get('id') or uuid.uuid4().hex[:8])[:32], name=str(value.get('name') or name)[:80],
                on=bool(value.get('on', True)), range=selector, wiggle=wiggle,
                pivot=_choice(value.get('pivot', 'char'), PIVOTS, f'{name} 中心'), props=props,
                keys=_keyed(value.get('keys'), ANIMATOR_SCALARS, name), preset=preset)


def _path(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('文字路径格式不对')
    return dict(source=clean_source(value.get('source'), '文字路径'),
                **{field: _number(value.get(field, 0.), -FAR, FAR, '文字路径') for field in ('offset', 'first', 'last')},
                reverse=bool(value.get('reverse', False)), perpendicular=bool(value.get('perpendicular', True)),
                force=bool(value.get('force', False)))


def _direction(para):
    """The fields of vertical text, without those that say what is usual."""
    out = {}
    if _choice(para.get('dir', 'horizontal'), DIRS, '文字方向') == 'vertical':
        out['dir'] = 'vertical'
    digits = int(_number(para.get('tcy', TCY), 0, 4, '纵中横'))
    if digits not in TCY_DIGITS:
        raise ValueError('纵中横只能是 0、2、3 或 4 位数字')
    return out if digits == TCY else dict(out, tcy=digits)


def clean(value):
    """The layer value checked and filled in; ``ValueError`` (with a readable reason) when it cannot be."""
    if not isinstance(value, dict) or value.get('kind') != KIND:
        raise ValueError('不是文字图层')
    doc = value.get('doc')
    if not isinstance(doc, dict):
        raise ValueError('文字图层缺少文档')
    if int(doc.get('version', 0) or 0) > VERSION:
        raise ValueError('文字图层是更新版本的程序存的')
    size = doc.get('size')
    if not isinstance(size, (list, tuple)) or len(size) != 2:
        raise ValueError('文字图层缺少尺寸')
    width, height = (_number(side, name='尺寸') for side in size)
    if not (1 <= width <= 16384 and 1 <= height <= 16384):
        raise ValueError('文字图层尺寸无效')
    text = clean_text(doc.get('text', ''))
    style = doc.get('style') or {}
    if not isinstance(style, dict):
        raise ValueError('文字样式格式不对')
    style = {**dict(font=clean_font(style.get('font')), axes={}, features={}), **DEFAULT_STYLE, **_style_fields(style, '文字')}
    spans = doc.get('spans') or []
    if not isinstance(spans, (list, tuple)):
        raise ValueError('局部样式格式不对')
    para = dict(DEFAULT_PARA, **(doc.get('para') or {}))
    frame = dict(dict(x=width / 2, y=height / 2, w=None, h=None, valign='middle'), **(doc.get('frame') or {}))
    animators = doc.get('animators') or []
    if not isinstance(animators, (list, tuple)) or len(animators) > MAX_ANIMATORS:
        from ..i18n import tr
        raise ValueError(tr('逐字动画最多 {count} 个', count=MAX_ANIMATORS))
    path = _path(doc.get('path'))
    keys = _keyed(doc.get('keys'), SCALARS, '文字')
    if path is None:
        keys = {name: rows for name, rows in keys.items() if not name.startswith('path.')}
    return dict(kind=KIND, engine=ENGINE, doc=dict(
        version=VERSION, size=[width, height], text=text, style=style,
        spans=_tidy([_span(span, len(text)) for span in spans]),
        para=dict(align=_choice(para['align'], ALIGNS, '对齐'), leading=_number(para['leading'], .1, 10, '行高'),
                  space=_number(para['space'], -4000, 4000, '段后距'), kinsoku=_choice(para['kinsoku'], KINSOKU, '避头尾'),
                  squeeze=bool(para['squeeze']), **_direction(para),
                  **({'indent': _number(para['indent'], -4000, 4000, '首行缩进')} if para.get('indent') else {})),
        frame=dict(x=_number(frame['x'], -FAR, FAR, '位置'), y=_number(frame['y'], -FAR, FAR, '位置'),
                   w=None if frame['w'] is None else _number(frame['w'], 1, FAR, '文字框'),
                   h=None if frame['h'] is None else _number(frame['h'], 1, FAR, '文字框'),
                   valign=_choice(frame['valign'], VALIGNS, '上下对齐')),
        path=path, paint=_paint(doc.get('paint')),
        animators=[clean_animator(item, number) for number, item in enumerate(animators, 1)], keys=keys, **shutter_of(doc)))


def layer_of(effects):
    """The clip's text document, or None when it has none or it does not check out."""
    value = effects.get(KEY) if isinstance(effects, dict) else None
    if not isinstance(value, dict) or value.get('kind') != KIND:
        return None
    try:
        return clean(value)
    except (ValueError, TypeError, OverflowError, AttributeError):
        return None


def has_text(effects) -> bool:
    value = effects.get(KEY) if isinstance(effects, dict) else None
    return isinstance(value, dict) and value.get('kind') == KIND


def is_vertical(layer) -> bool:
    """Whether the text stands in columns (on a path it never does)."""
    return layer['doc']['para'].get('dir') == 'vertical' and layer['doc']['path'] is None


def new_layer(width, height, text='标题文字'):
    """A layer for a ``width`` × ``height`` generator picture: one centred line, sized for the picture."""
    width, height = float(width), float(height)
    return clean(dict(kind=KIND, doc=dict(version=VERSION, size=[width, height], text=text,
                      style=dict(size=float(max(12, round(min(width, height) * .11)))))))


# ---------------------------------------------------------------- one moment

def fonts_of(layer):
    """Every font the document names, the base one first, each once."""
    doc, found = layer['doc'], []
    for font in (doc['style']['font'], *(span['font'] for span in doc['spans'] if 'font' in span)):
        if font not in found:
            found.append(font)
    return found


def _ink_frame(part):
    """The kernel's Paint for a fill or stroke, None when it would draw nothing."""
    if not part['on']:
        return None
    gradient = part['gradient']
    if gradient is None:
        return dict(color=_rgba(part['color'], part['opacity'])) if part['opacity'] > 0 else None
    return dict(gradient=dict(stops=[[at, _rgba(color, opacity * part['opacity'])] for at, color, opacity in gradient['stops']],
                              angle=gradient['angle'], space=gradient['space']))


def _style_frame(fields, font_key):
    out = {name: fields[name] for name in (*STYLE_NUMBERS, 'axes', 'features', 'tcy') if name in fields}
    if 'font' in fields:
        out['font'] = font_key(fields['font'])
    if 'color' in fields:
        out['color'] = _rgba(fields['color'], fields['opacity'])
    return out


def frame_at(layer, source_ms, font_key, fallback=()):
    """The still description the kernel paints for ``source_ms`` (``layer`` already cleaned).

    ``font_key(font)`` turns a FONT into the key its bytes are registered under; ``fallback`` are the keys
    tried for characters the font lacks."""
    doc = layer['doc']
    values = {scalar: sample_number(rows, source_ms, 0.) for scalar, rows in doc['keys'].items()}

    def with_keys(section):
        return {**doc[section], **{field: values[scalar] for scalar, (where, field, _low, _high) in SCALARS.items()
                                   if where == section and scalar in values}}

    frame = with_keys('frame')
    for axis in ('w', 'h'):
        if frame[axis] is not None and frame[axis] < 1:
            frame[axis] = None  # zero is point text
    paint, path = with_keys('paint'), None
    if doc['path'] is not None:
        path = with_keys('path')
        source = path['source']
        if source['type'] == 'path':
            sampled = sample_path(source, source_ms)
            source = {**{key: value for key, value in source.items() if key != 'keys'}, **sampled}
        path = dict(path, source=source)
    strokes = [dict(width=stroke['width'], paint=ink, join=stroke['join']) for stroke in paint['strokes']
               if stroke['width'] > 0 and (ink := _ink_frame(stroke)) is not None]
    shadow, glow, plate = paint['shadow'], paint['glow'], paint['plate']

    def part(value, *fields):
        if not value['on'] or value['opacity'] <= 0:
            return None
        return dict(color=_rgba(value['color'], value['opacity']), **{field: value[field] for field in fields})

    return dict(v=FRAME_VERSION, size=list(doc['size']), text=doc['text'], fallback=list(fallback),
                style=dict(_style_frame(with_keys('style'), font_key), color=None),
                spans=[dict(start=span['start'], end=span['end'], **_style_frame(span, font_key)) for span in doc['spans']],
                para=with_keys('para'), frame=frame, path=path,
                paint=dict(fill=_ink_frame(paint['fill']), opacity=paint['opacity'], strokes=strokes,
                           shadow=part(shadow, 'dx', 'dy', 'blur'), glow=part(glow, 'blur', 'spread'),
                           plate=part(plate, 'pad_x', 'pad_y', 'r', 'mode')),
                animators=[_animator_frame(item, source_ms) for item in doc['animators'] if item['on']])


def _animator_frame(item, source_ms):
    values = {scalar: sample_number(rows, source_ms, 0.) for scalar, rows in item['keys'].items()}
    sections = {where: {**item[where], **{field: values[scalar] for scalar, (section, field, _low, _high)
                                          in ANIMATOR_SCALARS.items() if section == where and scalar in values}}
                for where in ('range', 'props')}
    color = sections['props']['color']
    wiggle = item['wiggle']
    return dict(range=sections['range'], pivot=item['pivot'],
                wiggle=None if wiggle is None else dict(wiggle, time=float(source_ms) / 1000.),
                props=dict(sections['props'], color=None if color is None else _rgba(color, 1.)))


def frame_json(layer, source_ms, font_key, fallback=()) -> str:
    return json.dumps(frame_at(layer, source_ms, font_key, fallback), separators=(',', ':'), ensure_ascii=False)


def is_animated(layer) -> bool:
    doc = layer['doc']
    return bool(doc['keys'] or (doc['path'] and doc['path']['source'].get('keys'))
                or any(item['on'] and (item['keys'] or (item['wiggle'] and item['wiggle']['rate'] > 0))
                       for item in doc['animators']))


def digest(layer, font_key, fallback=()) -> str:
    """What a picture of the layer depends on besides time and size, the fonts' own bytes included (a font
    file replaced on this machine is another picture)."""
    doc = dict(layer['doc'], fonts=[font_key(font) for font in fonts_of(layer)], fallback=list(fallback))
    text = json.dumps(doc, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256((ENGINE + '\n' + text).encode('utf-8')).hexdigest()[:32]


def key_times(layer) -> list[int]:
    """Every keyed source time of the layer, sorted."""
    doc = layer['doc']
    rows = [*doc['keys'].values(), *(keys for item in doc['animators'] for keys in item['keys'].values())]
    if doc['path'] is not None:
        rows.append(doc['path']['source'].get('keys') or ())
    return sorted({row[0] for keys in rows for row in keys})


# ---------------------------------------------------------------- editing (every one returns a new document)

def deep(layer):
    return copy.deepcopy(layer)


def style_at(layer, position):
    """The style of the character after ``position`` (of the last one at the end), its colour included."""
    doc = layer['doc']
    fill = doc['paint']['fill']
    style = dict(doc['style'], color=fill['color'], opacity=fill['opacity'])
    position = min(max(0, position), max(0, len(doc['text']) - 1))
    for span in doc['spans']:
        if span['start'] <= position < span['end']:
            style.update(_look(span))
    return style


def styled(layer, start, end, fields):
    """``fields`` (style fields; a value of None takes that field off) on the characters ``start..end``.
    Over the whole text it changes the base style instead and drops the runs' own value of those fields."""
    layer = deep(layer)
    doc = layer['doc']
    length = len(doc['text'])
    start, end = max(0, min(start, length)), max(0, min(end, length))
    if not fields:
        return layer
    if start == 0 and end >= length:
        for field, value in fields.items():
            if field in ('color', 'opacity'):
                if value is not None:
                    doc['paint']['fill'][field] = value
            elif value is not None:
                doc['style'][field] = value
            elif field == 'tcy':                    # the one style field that can be absent
                doc['style'].pop(field, None)
        doc['spans'] = [{key: value for key, value in span.items() if key not in fields} for span in doc['spans']]
        return clean(layer)
    pieces, at = [], start
    for span in doc['spans']:
        if span['end'] <= start or span['start'] >= end:
            pieces.append(span)
            continue
        if span['start'] < start:
            pieces.append(dict(span, end=start))
        if at < span['start']:
            pieces.append(dict(start=at, end=span['start']))
        pieces.append(dict(span, start=max(start, span['start']), end=min(end, span['end'])))
        at = min(end, span['end'])
        if span['end'] > end:
            pieces.append(dict(span, start=end))
    if at < end:
        pieces.append(dict(start=at, end=end))
    for piece in pieces:
        if start <= piece['start'] and piece['end'] <= end:
            for field, value in fields.items():
                piece.pop(field, None)
                if value is not None:
                    piece[field] = value
            if 'color' in piece:
                piece.setdefault('opacity', 1.)
            else:
                piece.pop('opacity', None)
    doc['spans'] = pieces
    return clean(layer)


def replaced(layer, start, end, text):
    """The characters ``start..end`` replaced by ``text``. New text takes the style of the first character it
    replaces, of the one before it when it replaces nothing, of the first one at the very start."""
    layer = deep(layer)
    doc = layer['doc']
    length = len(doc['text'])
    start, end = max(0, min(start, length)), max(0, min(end, length))
    if end < start:
        start, end = end, start
    text = clean_text(text)
    doc['text'] = clean_text(doc['text'][:start] + text + doc['text'][end:])
    grown, typed_end = len(text) - (end - start), start + len(text)
    owner = start if end > start else max(0, start - 1)         # whose style the new text takes
    spans = []
    for span in doc['spans']:
        first, last = span['start'], span['end']
        if first <= owner < last:
            spans.append(dict(span, end=last + grown if last >= end else typed_end))
        elif last <= start:
            spans.append(span)
        else:
            spans.append(dict(span, start=first + grown if first >= end else typed_end,
                              end=last + grown if last >= end else typed_end))
    doc['spans'] = [span for span in spans if span['end'] > span['start']]
    return clean(layer)


def set_key(keys, name, ms, value, curve=None):
    """``keys`` (a ``keys`` mapping, changed in place) with ``name`` set to ``value`` at ``ms``; a key already
    there keeps its curve unless one is given."""
    rows = [list(row) for row in keys.get(name) or ()]
    ms = int(ms)
    for row in rows:
        if row[0] == ms:
            row[1] = float(value)
            row[2] = _curve(curve) if curve else row[2]
            break
    else:
        if len(rows) >= MAX_KEYS:
            raise ValueError('关键帧太多')
        rows.append([ms, float(value), _curve(curve)])
    keys[name] = sorted(rows, key=lambda row: row[0])


def remove_key(keys, name, ms):
    rows = [row for row in keys.get(name) or () if row[0] != int(ms)]
    if rows:
        keys[name] = rows
    else:
        keys.pop(name, None)
