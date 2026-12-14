"""A paint layer's document: ``clip.effects['contentLayer']`` with ``kind == 'paint'`` (2026-12-11, M3).

The layer is a transparent generator picture whose pixels the Rust kernel paints from pen strokes
(``twobyte_gpu.render_paint``, crate ``tb-paint``). This module is the Python side without files and
without the kernel: it checks documents and strokes, makes new ones, and works out which strokes show
at a moment and how far each has got (``frame_at``). ``playback/paint_store`` keeps the strokes and
talks to the kernel. Pure Python, no Qt.

The clip holds only names and small settings; the strokes are in files named by their content, so an
undo step swaps a name and does not grow with a stroke's length::

    {"kind": "paint", "engine": "tb-paint@1",
     "doc": {"version": 1, "size": [W, H],            # layer pixels, the generator picture's own size
             "fps": 12,                               # the layer's own frames: the sheet, single-frame strokes
             "drawings": [{"id", "name", "strokes": "<sha256>" | None,   # None: nothing drawn yet
                           "count",                   # how many strokes
                           "end_ms"}, ...],           # it moves until then; 0 for a drawing that stands still
             "sheet": None                            # the first drawing all the time
                      | {"start_ms", "cells": [{"drawing": "<id>" | None, "frames": n}, ...],   # None: blank
                         "after": "hold" | "blank" | "loop"},
             "trims": {"<stroke id>": {"start": 0..1, "end": 0..1,
                                       "keys": {"start": [[source_ms, value, curve], ...], "end": [...]}}},
             "media": {"<id>": {"path", "asset", "fingerprint"}}}}   # what clone stamps follow; only when one does

    stroke = {"id", "tool": "ink" | "brush" | "clone", "preset": "<sha256>" | None,       # the MyPaint brush
              "color": "#rrggbb", "size", "opacity", "blend": "normal" | "erase" | "lock_alpha",
              "buildup": bool, "seed": int,
              "duration": "constant" | "single_frame" | "write_on" | "custom",
              "t0": source_ms, "t1": source_ms | None, "speed": 1.0,
              "ink": {"thinning", "smoothing", "streamline", "taper_in", "taper_out"},   # ink only
              "source": SOURCE, "offset": [dx * 64, dy * 64], "hardness": 0..1,                  # clone only
              "smooth": {...},                        # what the recorder did; kept for information
              "samples": [[x * 64, y * 64, pressure * 1024, tilt_x, tilt_y, rotation, dt_ms], ...]}

When a stroke shows, in source time: ``constant`` from ``t0`` on; ``single_frame`` during the layer frame
``t0`` lies in; ``write_on`` from ``t0`` on, drawing itself as it was recorded, ``speed`` times as fast;
``custom`` from ``t0`` until ``t1`` (None: to the end). An entry in ``trims`` shows the stroke from one
fraction of its length to another instead of its recorded writing. It is in the clip and not in the
stroke, so moving a key does not write a new stroke file.

**Smudging** (2026-12-11, M4) is a property of the MyPaint brush, not a tool: its dabs take colour up from what
the layer has below them at that moment, and from nothing but this layer.

**The clone stamp** copies a source picture instead of painting a colour: layer pixel ``p`` gets the source's
pixel ``p + offset``. The source is the plain picture of another clip's media fitted into the layer's own
pixels (centred, proportions kept): without that clip's transform, crop, colour or effects. Outside of it
there is nothing. SOURCE is one of::

    {"still": "<sha256>"}                             # 锁定源时间: one picture, kept beside the strokes
    {"media": "<id>", "rate": r, "shift_ms": s}       # follows: the media's picture at shift_ms + rate * source_ms

What a following stroke shows is settled when it is drawn (``follow``). The source clip may be moved, trimmed
or deleted afterwards, and the paint clip split or put into a nest: the stroke keeps copying the same pictures
of the same file. Before the file's beginning and past its end its first and last picture stand still. Drawings
with such strokes say so (``"media": [id, ...]``), so whether a layer moves is known without reading strokes.

A stroke with a tool this version does not know is refused, as a newer ``version`` is.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import uuid

from .content_shapes import sample_number
from .easing import is_valid as curve_is_valid

KEY = 'contentLayer'
KIND = 'paint'
ENGINE = 'tb-paint@1'
VERSION = 1
FRAME_VERSION = 1

TOOLS = ('ink', 'brush', 'clone')
BLENDS = ('normal', 'erase', 'lock_alpha')
DURATIONS = ('constant', 'single_frame', 'write_on', 'custom')
AFTER = ('hold', 'blank', 'loop')

FPS = 12.
FPS_RANGE = (1., 60.)
MAX_DRAWINGS = 5000
MAX_CELLS = 20000
MAX_CELL_FRAMES = 100_000
MAX_STROKES = 20000             # of one drawing
MAX_SAMPLES = 200_000
MAX_KEYS = 2000
MAX_MS = 1e12
MAX_MEDIA = 1000
MAX_OFFSET = 4_000_000          # of a clone stamp, 1/64 px
RATE_RANGE = (.0001, 10000.)
SIZE_RANGE = (.5, 2000.)
SPEED_RANGE = (.01, 100.)
DEFAULT_INK = dict(thinning=.6, smoothing=.5, streamline=.4, taper_in=0., taper_out=0.)
INK_RANGES = dict(thinning=(-1., 1.), smoothing=(0., 1.), streamline=(0., 1.), taper_in=(0., 1e5), taper_out=(0., 1e5))
SAMPLE_RANGES = ((-64_000_000, 64_000_000), (-64_000_000, 64_000_000), (0, 1024), (-90, 90), (-90, 90), (0, 359),
                 (0, 3_600_000))
# The player asks for frame times rounded to a millisecond (83 for 83.33): a frame that starts this soon has begun.
EARLY_MS = .5

_COLOR = re.compile(r'#[0-9a-fA-F]{6}')
_SHA = re.compile(r'[0-9a-f]{64}')
_ID = re.compile(r'[0-9A-Za-z_-]{1,64}')


# ---------------------------------------------------------------- checking

def _number(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{name} 不是数字')
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f'{name} 不是有限数')
    return min(high, max(low, value))


def _whole(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f'{name} 要是 {low} 到 {high} 的整数')
    return value


def _choice(value, choices, name):
    if value not in choices:
        raise ValueError(f'{name} 只能是 {"/".join(choices)}')
    return value


def _id(value, name):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f'{name} 编号无效')
    return value


def is_sha(value) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _rows(value, most, name):
    if not isinstance(value, (list, tuple)) or len(value) > most:
        raise ValueError(f'{name} 格式不对或太多')
    return value


def _keys(rows, name):
    cleaned = {}
    for row in _rows(rows, MAX_KEYS, f'{name} 关键帧'):
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            raise ValueError(f'{name} 关键帧要是 [毫秒, 值, 缓动]')
        curve = str(row[2] or 'linear')
        if not curve_is_valid(curve):
            raise ValueError(f'无效的缓动：{curve}')
        cleaned[int(_number(row[0], 0, MAX_MS, name))] = [_number(row[1], 0., 1., name), curve]
    return [[ms, *cleaned[ms]] for ms in sorted(cleaned)]


def _trim(value):
    if not isinstance(value, dict):
        raise ValueError('书写起止不是对象')
    keys = value.get('keys') or {}
    if not isinstance(keys, dict) or not keys.keys() <= {'start', 'end'}:
        raise ValueError('书写起止的关键帧格式不对')
    cleaned = {side: _keys(rows, '书写起止') for side, rows in sorted(keys.items())}
    return dict(start=_number(value.get('start', 0.), 0., 1., '书写起点'),
                end=_number(value.get('end', 1.), 0., 1., '书写终点'),
                keys={side: rows for side, rows in cleaned.items() if rows})


def _drawing(value, number):
    if not isinstance(value, dict):
        raise ValueError('画稿不是对象')
    sha = value.get('strokes')
    if sha is not None and not is_sha(sha):
        raise ValueError('画稿的笔画文件名无效')
    entry = dict(id=_id(value.get('id'), '画稿'), name=str(value.get('name') or f'画稿 {number}')[:80], strokes=sha,
                 count=0 if sha is None else _whole(value.get('count', 0), 0, MAX_STROKES, '笔画数'),
                 end_ms=0. if sha is None else _number(value.get('end_ms', 0.), 0., MAX_MS, '画稿结束时间'))
    media = sorted({_id(name, '源素材') for name in _rows(value.get('media') or [], MAX_MEDIA, '源素材')})
    return dict(entry, media=media) if media and sha is not None else entry


def _media(value):
    if not isinstance(value, dict) or len(value) > MAX_MEDIA:
        raise ValueError('源素材格式不对或太多')
    cleaned = {}
    for name, row in sorted(value.items(), key=lambda item: str(item[0])):
        if not isinstance(row, dict) or not isinstance(row.get('path'), str) or not row['path']:
            raise ValueError('源素材缺少文件')
        cleaned[_id(name, '源素材')] = {key: str(row.get(key) or '')[:4096] for key in ('path', 'asset', 'fingerprint')}
    return cleaned


def _sheet(value, known):
    if not isinstance(value, dict):
        raise ValueError('曝光表不是对象')
    cells = []
    for cell in _rows(value.get('cells', []), MAX_CELLS, '曝光表'):
        if not isinstance(cell, dict):
            raise ValueError('曝光表的格子不是对象')
        drawing = cell.get('drawing')
        if drawing is not None and (not isinstance(drawing, str) or drawing not in known):
            raise ValueError('曝光表里有不存在的画稿')
        cells.append(dict(drawing=drawing, frames=_whole(cell.get('frames', 1), 1, MAX_CELL_FRAMES, '停留帧数')))
    return dict(start_ms=_number(value.get('start_ms', 0.), 0., MAX_MS, '曝光表起点'), cells=cells,
                after=_choice(value.get('after', 'hold'), AFTER, '放完以后'))


def clean(value):
    """The layer value checked and filled in; ``ValueError`` (with a readable reason) when it cannot be."""
    if not isinstance(value, dict) or value.get('kind') != KIND:
        raise ValueError('不是画笔图层')
    doc = value.get('doc')
    if not isinstance(doc, dict):
        raise ValueError('画笔图层缺少文档')
    if int(doc.get('version', 0) or 0) > VERSION:
        raise ValueError('画笔图层是更新版本的程序存的')
    size = _rows(doc.get('size'), 2, '画笔图层尺寸')
    if len(size) != 2:
        raise ValueError('画笔图层缺少尺寸')
    width, height = (int(round(_number(side, 0, 1e6, '尺寸'))) for side in size)
    if not (1 <= width <= 16384 and 1 <= height <= 16384):
        raise ValueError('画笔图层尺寸无效')
    drawings = [_drawing(item, number) for number, item in enumerate(_rows(doc.get('drawings', []), MAX_DRAWINGS, '画稿'), 1)]
    known = {item['id'] for item in drawings}
    if len(known) != len(drawings):
        raise ValueError('画稿编号重复')
    trims = doc.get('trims') or {}
    if not isinstance(trims, dict) or len(trims) > MAX_STROKES:
        raise ValueError('书写起止格式不对或太多')
    sheet = doc.get('sheet')
    media = _media(doc.get('media') or {})
    if any(name not in media for item in drawings for name in item.get('media', ())):
        raise ValueError('画稿里有不存在的源素材')
    return dict(kind=KIND, engine=ENGINE, doc=dict(
        version=VERSION, size=[width, height], fps=_number(doc.get('fps', FPS), *FPS_RANGE, '图层帧率'), drawings=drawings,
        sheet=None if sheet is None else _sheet(sheet, known),
        trims={_id(key, '笔画'): _trim(trim) for key, trim in sorted(trims.items(), key=lambda item: str(item[0]))},
        **(dict(media=media) if media else {})))


def layer_of(effects):
    """The clip's paint document, or None when it has none or it does not check out."""
    value = effects.get(KEY) if isinstance(effects, dict) else None
    if not isinstance(value, dict) or value.get('kind') != KIND:
        return None
    try:
        return clean(value)
    except (ValueError, TypeError, AttributeError, OverflowError):
        return None


def has_paint(effects) -> bool:
    value = effects.get(KEY) if isinstance(effects, dict) else None
    return isinstance(value, dict) and value.get('kind') == KIND


def canonical(value) -> str:
    """The one JSON text of ``value``: what names are hashes of."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def digest(layer) -> str:
    """What a picture of the layer depends on besides time and size. A drawing's strokes are in it by their
    file's name; what things are called is not."""
    doc = dict(layer['doc'], drawings=[{key: item[key] for key in ('id', 'strokes')} for item in layer['doc']['drawings']])
    return hashlib.sha256((ENGINE + '\n' + canonical(doc)).encode()).hexdigest()[:32]


# ---------------------------------------------------------------- strokes

def new_stroke_id() -> str:
    return uuid.uuid4().hex[:16]


def new_seed() -> int:
    """For a stroke's random dabs; stored with it, so it never changes afterwards."""
    return secrets.randbits(32)


def _source(value):
    if not isinstance(value, dict):
        raise ValueError('仿制图章缺少来源')
    if 'still' in value:
        if not is_sha(value['still']):
            raise ValueError('仿制图章的来源画面名无效')
        return dict(still=value['still'])
    # Expanded clone strokes continue to sample the original fitted media, at its original resolution.
    size = value.get('fit_size')
    fit = {}
    if size is not None:
        if not isinstance(size, (list, tuple)) or len(size) != 2:
            raise ValueError('仿制图章缺少来源')
        fit['fit_size'] = [_whole(side, 1, 8192, '尺寸') for side in size]
    return dict(**fit, media=_id(value.get('media'), '源素材'), rate=_number(value.get('rate', 1.), *RATE_RANGE, '来源速度'),
                shift_ms=_number(value.get('shift_ms', 0.), -MAX_MS, MAX_MS, '来源时间'))


def clean_stroke(value):
    """A stroke checked and filled in; ``ValueError`` when it cannot be. Samples included: for strokes made
    here or that come from outside, not for every stroke of a file whose hash is right."""
    if not isinstance(value, dict):
        raise ValueError('笔画不是对象')
    tool = value.get('tool', 'ink')
    if tool not in TOOLS:
        raise ValueError(f'这个版本不认识画笔工具「{tool}」')
    preset = value.get('preset')
    if tool == 'brush' and not is_sha(preset):
        raise ValueError('笔刷笔画缺少预设')
    if tool == 'clone' and preset is not None and not is_sha(preset):
        raise ValueError('仿制图章的笔头无效')
    color = value.get('color', '#000000')
    if not isinstance(color, str) or not _COLOR.fullmatch(color):
        raise ValueError('笔画颜色要写成 #rrggbb')
    samples = _rows(value.get('samples'), MAX_SAMPLES, '笔画采样')
    if not samples:
        raise ValueError('笔画没有采样')
    for row in samples:
        if not isinstance(row, (list, tuple)) or len(row) != 7 or any(type(number) is not int or not low <= number <= high
                                for number, (low, high) in zip(row, SAMPLE_RANGES)):
            raise ValueError('笔画采样要是 7 个范围内的整数')
    t0 = _number(value.get('t0', 0.), 0., MAX_MS, '笔画起点')
    t1 = value.get('t1')
    smooth = value.get('smooth') or {}
    if not isinstance(smooth, dict) or len(canonical(smooth)) > 2000:
        raise ValueError('笔画的平滑参数格式不对')
    stroke = dict(
        id=_id(value.get('id') or new_stroke_id(), '笔画'), tool=tool, preset=None if tool == 'ink' else preset,
        color=color.lower(), size=_number(value.get('size', 12.), *SIZE_RANGE, '笔画粗细'),
        opacity=_number(value.get('opacity', 1.), 0., 1., '笔画不透明度'),
        blend=_choice(value.get('blend', 'normal'), BLENDS, '笔画混合'), buildup=bool(value.get('buildup', False)),
        seed=_whole(value.get('seed', 0), 0, (1 << 53) - 1, '随机种子'),
        duration=_choice(value.get('duration', 'constant'), DURATIONS, '笔画持续方式'), t0=t0,
        t1=None if t1 is None else max(t0, _number(t1, 0., MAX_MS, '笔画终点')),
        speed=_number(value.get('speed', 1.), *SPEED_RANGE, '书写速度'), smooth=dict(smooth),
        samples=[list(row) for row in samples])
    if tool == 'ink':
        ink = value.get('ink') or {}
        if not isinstance(ink, dict):
            raise ValueError('钢笔参数不是对象')
        stroke['ink'] = {key: _number(ink.get(key, DEFAULT_INK[key]), *INK_RANGES[key], '钢笔参数') for key in DEFAULT_INK}
    elif tool == 'clone':
        offset = _rows(value.get('offset'), 2, '仿制偏移')
        if stroke['blend'] == 'erase' or len(offset) != 2:
            raise ValueError('仿制图章不能用来擦除' if len(offset) == 2 else '仿制偏移要是两个整数')
        stroke.update(source=_source(value.get('source')), hardness=_number(value.get('hardness', .5), 0., 1., '笔头硬度'),
                      offset=[_whole(side, -MAX_OFFSET, MAX_OFFSET, '仿制偏移') for side in offset])
    return stroke


def kernel_style(stroke) -> dict:
    """What the kernel needs to know of a stroke besides its samples. When it shows is not among it, so the
    painted tiles of a stroke whose duration changes stay good."""
    style = dict(v=FRAME_VERSION, tool=stroke['tool'], color=stroke['color'], size=stroke['size'],
                 opacity=stroke['opacity'], blend=stroke['blend'], buildup=stroke['buildup'], seed=stroke['seed'])
    if stroke['tool'] == 'brush':
        style['brush'] = stroke['preset']
    elif stroke['tool'] == 'clone':                     # which picture it copies is in the frame, not in the stroke
        style.update(dict(brush=stroke['preset']) if stroke['preset'] else dict(hardness=stroke['hardness']),
                     offset=stroke['offset'], color='#000000')
    else:
        style['ink'] = stroke['ink']
    return style


def kernel_stroke(stroke) -> tuple[str, str]:
    """(key, JSON): the stroke as the kernel registers it, and the name it is registered under."""
    text = canonical(dict(kernel_style(stroke), samples=stroke['samples']))
    return hashlib.sha256(text.encode()).hexdigest(), text


def clone_offset(source_point, start) -> list[int]:
    """The ``offset`` of a clone stamp that begins at layer point ``start`` and copies from ``source_point``."""
    return [max(-MAX_OFFSET, min(MAX_OFFSET, round((float(a) - float(b)) * 64))) for a, b in zip(source_point, start)]


def follow(media, paint, source, offset_ms=0.) -> dict:
    """The SOURCE of a stroke that follows the clip ``source`` while the paint clip ``paint`` plays: at every
    project time the picture ``source`` shows then, ``offset_ms`` of its own time later. The clips are anything
    with ``source_in_ms``, ``timeline_in_ms`` and ``playback_rate``; ``media`` names the file (``with_media``)."""
    paint_rate, rate = float(paint.playback_rate or 1.), float(source.playback_rate or 1.)
    begins = float(paint.timeline_in_ms) - float(paint.source_in_ms) / paint_rate       # project time of source_ms 0
    return _source(dict(media=media, rate=rate / paint_rate, shift_ms=round(
        float(source.source_in_ms) + (begins - float(source.timeline_in_ms)) * rate + float(offset_ms), 6)))


def media_ms(source, source_ms) -> float:
    """Which moment of its file a following stroke copies at the layer's ``source_ms``."""
    return source['shift_ms'] + source['rate'] * float(source_ms)


def follows(stroke) -> str | None:
    """The media a stroke follows, or None."""
    return (stroke.get('source') or {}).get('media')


def recorded_ms(stroke) -> int:
    """How long drawing the stroke took."""
    return sum(row[6] for row in stroke['samples'])


def stroke_end(stroke, fps=FPS) -> float:
    """The source time after which the stroke does not change any more; 0 for one that is always there."""
    t0, kind = stroke['t0'], stroke['duration']
    if kind == 'write_on':
        return t0 + recorded_ms(stroke) / stroke['speed'] + 1.
    if kind == 'single_frame':
        return (layer_frame(t0, fps) + 1) * 1000. / fps
    if kind == 'custom' and stroke['t1'] is not None:
        return stroke['t1']
    return t0


# ---------------------------------------------------------------- one moment

def layer_frame(source_ms, fps) -> int:
    """The number of the layer's own frame at ``source_ms``, counted from 0."""
    return math.floor((float(source_ms) + EARLY_MS) * fps / 1000.)


def drawing_of(layer, drawing_id):
    return next((item for item in layer['doc']['drawings'] if item['id'] == drawing_id), None)


def cell_at(layer, source_ms):
    """(index of the exposure sheet's cell at ``source_ms``, frames into it), or None outside the cells."""
    sheet, fps = layer['doc']['sheet'], layer['doc']['fps']
    if not sheet or not sheet['cells']:
        return None
    frame = layer_frame(float(source_ms) - sheet['start_ms'], fps)
    if frame < 0:
        return None
    total = sum(cell['frames'] for cell in sheet['cells'])
    if frame >= total:
        if sheet['after'] == 'blank':
            return None
        if sheet['after'] == 'hold':
            return len(sheet['cells']) - 1, sheet['cells'][-1]['frames'] - 1
        frame %= total
    for index, cell in enumerate(sheet['cells']):
        if frame < cell['frames']:
            return index, frame
        frame -= cell['frames']
    return None


def cell_start(layer, index) -> float:
    """The source time a cell starts at (the first time round)."""
    sheet = layer['doc']['sheet']
    return sheet['start_ms'] + sum(cell['frames'] for cell in sheet['cells'][:index]) * 1000. / layer['doc']['fps']


def drawing_at(layer, source_ms):
    """The drawing shown at ``source_ms``, or None for a blank."""
    doc = layer['doc']
    if doc['sheet'] is None:
        return doc['drawings'][0] if doc['drawings'] else None
    found = cell_at(layer, source_ms)
    return None if found is None else drawing_of(layer, doc['sheet']['cells'][found[0]]['drawing'])


def stroke_part(stroke, source_ms, fps, trim=None):
    """How much of a stroke shows: None, ``{}`` for all of it, ``{'until': ms}`` or ``{'start', 'end'}``."""
    t0, kind = stroke['t0'], stroke['duration']
    if kind == 'single_frame':
        if layer_frame(source_ms, fps) != layer_frame(t0, fps):
            return None
    elif source_ms + EARLY_MS < t0:
        return None
    elif kind == 'custom' and stroke['t1'] is not None and source_ms + EARLY_MS >= stroke['t1']:
        return None
    if trim is not None:
        start, end = (sample_number(trim['keys'].get(side), source_ms, trim[side]) for side in ('start', 'end'))
        start, end = min(1., max(0., start)), min(1., max(0., end))
        return None if end <= start else {} if (start, end) == (0., 1.) else dict(start=start, end=end)
    if kind == 'write_on':
        return dict(until=max(0., source_ms - t0) * stroke['speed'])
    return {}


def frame_at(layer, strokes, source_ms, key_of, picture_of=None) -> dict:
    """What the kernel paints at ``source_ms``. ``strokes`` are those of the drawing shown then
    (``drawing_at``), ``key_of(stroke)`` is the name one is registered under, ``picture_of(stroke)`` that of the
    picture a clone stamp copies from now; None leaves the stroke out."""
    doc, parts = layer['doc'], []
    for stroke in strokes:
        part = stroke_part(stroke, source_ms, doc['fps'], doc['trims'].get(stroke['id']))
        if part is not None and stroke['tool'] == 'clone':
            picture = picture_of(stroke)
            if picture is None:
                continue
            part = dict(part, source=picture)
        if part is not None:
            parts.append(dict(part, key=key_of(stroke)) if part else key_of(stroke))
    return dict(v=FRAME_VERSION, size=list(doc['size']), strokes=parts)


def is_animated(layer) -> bool:
    doc = layer['doc']
    if any(trim['keys'] for trim in doc['trims'].values()) or any(
            item['end_ms'] > 0 or item.get('media') for item in doc['drawings']):
        return True
    sheet = doc['sheet']
    if sheet is None or not sheet['cells']:
        return False
    return sheet['start_ms'] > 0 or sheet['after'] == 'blank' or len({cell['drawing'] for cell in sheet['cells']}) > 1


def moment(layer, source_ms) -> float:
    """A time with the same picture as ``source_ms``, the same one for as long as the picture stays the same:
    a drawing held for three frames is painted once, whatever the project's frame rate."""
    source_ms, doc = float(source_ms), layer['doc']
    if any(trim['keys'] for trim in doc['trims'].values()):
        return source_ms
    shown = drawing_at(layer, source_ms)
    if shown is not None and (source_ms < shown['end_ms'] or shown.get('media')):
        return source_ms
    if doc['sheet'] is None:
        return shown['end_ms'] if shown is not None else 0.
    found = cell_at(layer, source_ms)
    if found is None:
        return -1.
    start = cell_start(layer, found[0])
    return start if shown is None or shown['end_ms'] <= start else source_ms


# ---------------------------------------------------------------- onion skin

def neighbours(layer, source_ms, count, direction):
    """Up to ``count`` other drawings before (-1) or after (1) the one shown, nearest first. Blanks are passed
    over, a drawing held or used again counts once. Without a sheet: the neighbours in the drawing list."""
    doc = layer['doc']
    if doc['sheet'] is None:
        order, at = [item['id'] for item in doc['drawings']], 0
    else:
        order = [cell['drawing'] for cell in doc['sheet']['cells']]
        found = cell_at(layer, source_ms)
        at = found[0] if found else (len(order) if source_ms >= doc['sheet']['start_ms'] else -1)
    current = order[at] if 0 <= at < len(order) else None
    result = []
    at += direction
    while 0 <= at < len(order) and len(result) < count:
        if order[at] is not None and order[at] != current and order[at] not in result:
            result.append(order[at])
        at += direction
    return result


def onion(layer, source_ms, before=3, after=3, opacity=.45, before_tint=(.90, .25, .20), after_tint=(.20, .62, .35),
          amount=.75):
    """The neighbouring drawings to show faintly, bottom first: ``[{'drawing', 'opacity', 'tint'}, ...]``.

    Opacity falls in a straight line: with three, the nearest has all of ``opacity``, then two thirds, then
    one. For the editor only. It is worked out next to ``frame_at`` and never in it, so no export can have it."""
    skins = []
    for count, direction, tint in ((before, -1, before_tint), (after, 1, after_tint)):
        count = max(0, min(20, int(count)))
        for distance, drawing in enumerate(neighbours(layer, source_ms, count, direction)):
            skins.append((distance, dict(drawing=drawing, opacity=opacity * (count - distance) / count,
                                         tint=[*tint, amount])))
    return [skin for _distance, skin in sorted(skins, key=lambda item: -item[0])]


# ---------------------------------------------------------------- making and changing documents
# Every function returns a new layer value and leaves the one it was given alone.

def new_layer(width, height, fps=FPS):
    """A paint layer with one empty drawing, shown all the time."""
    return clean(dict(kind=KIND, doc=dict(size=[width, height], fps=fps, drawings=[dict(id='d1', name='画稿 1')])))


def _with(layer, **changes):
    return dict(layer, doc=dict(layer['doc'], **changes))


def with_strokes(layer, drawing_id, sha, strokes):
    """The drawing now has ``strokes``, stored under ``sha`` (``paint_store.put_strokes``)."""
    doc, strokes = layer['doc'], list(strokes)
    if drawing_of(layer, drawing_id) is None:
        raise ValueError('找不到这张画稿')
    end = max((stroke_end(stroke, doc['fps']) for stroke in strokes), default=0.)
    entry = dict(strokes=sha if strokes else None, count=len(strokes), end_ms=end)
    media = sorted({follows(stroke) for stroke in strokes} - {None})
    if not set(media) <= doc.get('media', {}).keys():
        raise ValueError('画稿里有不存在的源素材')

    def changed(item):
        item = {key: value for key, value in item.items() if key != 'media'}
        return dict(item, **entry, media=media) if media else dict(item, **entry)
    return _with(layer, drawings=[changed(item) if item['id'] == drawing_id else item for item in doc['drawings']])


def with_media(layer, path, asset='', fingerprint=''):
    """(layer, id): the file ``path`` (project asset ``asset``) as something clone stamps can follow."""
    row = dict(path=str(path), asset=str(asset), fingerprint=str(fingerprint))
    known = layer['doc'].get('media', {})
    name = next((name for name, have in known.items() if have == row), None)
    if name is None:
        name = 'm' + hashlib.sha256(canonical(row).encode()).hexdigest()[:12]
    return _with(layer, media=_media(dict(known, **{name: row}))), name


def with_trim(layer, stroke_id, trim):
    """Sets a stroke's written part, ``{'start', 'end', 'keys'}``; None goes back to its recorded writing."""
    trims = {key: value for key, value in layer['doc']['trims'].items() if key != stroke_id}
    if trim is not None:
        trims[stroke_id] = _trim(trim)
    return _with(layer, trims=dict(sorted(trims.items())))


def with_fps(layer, fps, ends=None):
    """Sets the layer's frame rate. ``ends``: drawing id -> new ``end_ms``, for drawings with single-frame
    strokes (``paint_store.set_fps`` works them out)."""
    drawings = [dict(item, end_ms=float((ends or {}).get(item['id'], item['end_ms']))) for item in layer['doc']['drawings']]
    return _with(layer, fps=_number(fps, *FPS_RANGE, '图层帧率'), drawings=drawings)


def add_drawing(layer, name=None, like=None):
    """(layer, id): a new drawing at the end of the list, empty or with the strokes of ``like``. It is not in
    the exposure sheet yet, see ``insert_cell``."""
    drawings = layer['doc']['drawings']
    used = {item['id'] for item in drawings}
    number = next(n for n in range(len(drawings) + 1, len(drawings) + len(used) + 2) if f'd{n}' not in used)
    source = drawing_of(layer, like) if like is not None else None
    entry = dict(source or dict(strokes=None, count=0, end_ms=0.), id=f'd{number}', name=str(name or f'画稿 {number}')[:80])
    if len(drawings) >= MAX_DRAWINGS:
        raise ValueError('画稿太多')
    return _with(layer, drawings=[*drawings, entry]), entry['id']


def remove_drawing(layer, drawing_id):
    """Takes a drawing away; the cells that showed it go blank, so nothing after them moves."""
    doc = layer['doc']
    sheet = doc['sheet']
    if sheet is not None:
        sheet = dict(sheet, cells=[dict(cell, drawing=None) if cell['drawing'] == drawing_id else cell for cell in sheet['cells']])
    return _with(layer, drawings=[item for item in doc['drawings'] if item['id'] != drawing_id], sheet=sheet)


def rename_drawing(layer, drawing_id, name):
    return _with(layer, drawings=[dict(item, name=str(name)[:80]) if item['id'] == drawing_id else item
                                  for item in layer['doc']['drawings']])


def with_sheet(layer, cells, start_ms=0., after='hold'):
    """Sets the exposure sheet: ``cells`` are ``{'drawing', 'frames'}`` or ``(drawing id or None, frames)``.
    ``cells=None`` shows the first drawing all the time again."""
    if cells is None:
        return _with(layer, sheet=None)
    cells = [cell if isinstance(cell, dict) else dict(drawing=cell[0], frames=cell[1]) for cell in cells]
    known = {item['id'] for item in layer['doc']['drawings']}
    return _with(layer, sheet=_sheet(dict(start_ms=start_ms, cells=cells, after=after), known))


def _cells(layer, change):
    sheet = layer['doc']['sheet'] or dict(start_ms=0., cells=[], after='hold')
    cells = [dict(cell) for cell in sheet['cells']]
    change(cells)
    return with_sheet(layer, cells, sheet['start_ms'], sheet['after'])


def insert_cell(layer, index, drawing_id, frames=1):
    """Puts a drawing (None: a blank) before cell ``index``; what follows moves back."""
    return _cells(layer, lambda cells: cells.insert(index, dict(drawing=drawing_id, frames=frames)))


def set_cell(layer, index, **changes):
    """Changes a cell's ``drawing`` or ``frames`` (how long it is held)."""
    def change(cells):
        cells[index].update(changes)
    return _cells(layer, change)


def remove_cell(layer, index):
    return _cells(layer, lambda cells: cells.pop(index))


def key_times(layer) -> list[int]:
    """Every keyed source time of the layer, sorted."""
    return sorted({row[0] for trim in layer['doc']['trims'].values() for rows in trim['keys'].values() for row in rows})
