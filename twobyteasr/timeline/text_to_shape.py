"""Turn a text layer into a shape layer whose points the pen can edit (2026-12-11, motion workbench M2).

``outline_text`` of the kernel gives every character's outline in the six-number vertices shape layers use;
this module arranges them as shapes: one per character (named after it), in front of them the outside
strokes turned into wider lines behind every character, as the text painted them. Pure Python, no Qt.

A gradient runs across the same box as in the text (all of it, its line or the character: ``outline_text``
tells them), so every shape carries the piece of it that its character showed, on a path too, where the
character's box is turned.

A shape layer cannot hold everything a title can, so ``convert`` also answers what was left behind, in words
for the user: the soft shadow and glow and the per-character animation (the layer keeps the look of the
resting text).
"""
from __future__ import annotations

import json
import math
import uuid

from . import content_shapes as cs
from .shape_operators import MAX_STOPS

MAX_CONTOURS = cs.MAX_PATHS


class TooLarge(ValueError):
    """More characters or points than one shape layer holds."""


def _hex(color):
    return '#' + ''.join(f'{min(255, max(0, round(channel * 255))):02x}' for channel in color[:3])


def _solid(part):
    """(colour, opacity, whether a gradient was reduced to one colour) of a fill or stroke of the document."""
    gradient = part['gradient']
    if gradient is None:
        return part['color'], part['opacity'], False
    stops = gradient['stops']
    middle = min(stops, key=lambda stop: abs(stop[0] - .5))
    return middle[1], middle[2] * part['opacity'], True


def _mixed(one, two, share):
    """The text kernel's colour between two stops: it mixes colours by how opaque they are."""
    (at, color, alpha), (end, other, beta) = one, two
    opacity = alpha + (beta - alpha) * share
    parts = [(int(color[i:i + 2], 16) * alpha * (1 - share) + int(other[i:i + 2], 16) * beta * share) / (opacity or 1.) / 255
             for i in (1, 3, 5)]
    return [at + (end - at) * share, _hex(parts), opacity]


def _stops(stops):
    """The stops for the shape kernel, which mixes colours without their opacity: where both change, some
    steps in between show the same."""
    uneven = [a[2] != b[2] and a[1] != b[1] and b[0] > a[0] for a, b in zip(stops, stops[1:])]
    steps = (MAX_STOPS - len(stops)) // max(1, sum(uneven))
    out = []
    for one, two, between in zip(stops, stops[1:], uneven):
        out += [one, *([_mixed(one, two, step / (steps + 1)) for step in range(1, steps + 1)] if between else [])]
    return [*out, stops[-1]]


def _ramp(part, outlines, cluster):
    """``(gradient, colour, opacity)`` of a fill or stroke on one character. No gradient: that one colour."""
    gradient = part['gradient']
    color, opacity, was_gradient = _solid(part)
    if not was_gradient:
        return None, color, opacity
    box, turn = {'block': (outlines.get('block'), 0.), 'char': (cluster.get('box'), cluster.get('turn', 0.))}.get(
        gradient['space']) or (outlines['lines'][cluster['line']] if outlines.get('lines') else None, 0.)
    if box is None:
        return None, color, opacity
    x, y, width, height = box
    angle = math.radians(gradient['angle'])
    if turn:                        # a straight square whose corners are as far along the turned direction
        side = abs(width * math.cos(angle)) + abs(height * math.sin(angle))
        angle += math.radians(turn)
        side /= abs(math.cos(angle)) + abs(math.sin(angle))
        x, y, width, height = x + (width - side) / 2, y + (height - side) / 2, side, side
    # Text counts its angle from left to right, shapes as CSS does, from the bottom up.
    return dict(type='linear', stops=_stops(gradient['stops']), angle=gradient['angle'] + turn + 90.,
                box=[x, y, width, height]), color, part['opacity']


def _colours(gradient, color, opacity, whole):
    return dict(color=color, opacity=opacity * whole, **({} if gradient is None else dict(gradient=gradient)))


def _item(name, paths, fill=None, stroke=None):
    return cs.clean_item(dict(id=uuid.uuid4().hex[:8], name=name, paths=paths,
                              fill=fill or dict(on=False), stroke=stroke or dict(on=False)))


def convert(layer, outlines, boxes=()):
    """(shape layer, left behind) for a checked text ``layer``.

    ``outlines`` is the kernel's ``outline_text`` answer (text or parsed), ``boxes`` the background boxes
    ``[x, y, w, h]`` when the layer shows them (from ``layout_text``)."""
    outlines = json.loads(outlines) if isinstance(outlines, (str, bytes)) else outlines
    doc, paint = layer['doc'], layer['doc']['paint']
    lost, glyphs = [], []
    for cluster in outlines['clusters']:
        paths = [dict(type='path', closed=True, pts=path['pts']) for path in cluster['paths'] if len(path['pts']) > 1]
        paths[1:] = [dict(path, part=True) for path in paths[1:]]           # a letter's hole belongs to the letter
        if not paths:
            continue
        if len(paths) > MAX_CONTOURS or any(len(path['pts']) > cs.MAX_POINTS for path in paths):
            raise TooLarge('有的字笔画太多，转不成形状；换一个笔画简单的字体再试')
        glyphs.append((doc['text'][cluster['start']:cluster['end']] or '字', cluster, paths))
    strokes = [stroke for stroke in paint['strokes'] if stroke['on'] and stroke['width'] > 0 and stroke['opacity'] > 0]
    single = len(strokes) == 1
    if len(glyphs) * (1 if single else len(strokes) + 1) + len(boxes) > cs.MAX_ITEMS:
        from ..i18n import tr
        raise TooLarge(tr('字太多：一个形状图层最多 {count} 个形状，先把文字分成几个图层', count=cs.MAX_ITEMS))
    items = []
    told = outlines.get('block') is not None        # a kernel from before 2026-12-11 says nothing of boxes
    plate = paint['plate']
    if plate['on'] and plate['opacity'] > 0:
        for x, y, width, height in boxes:
            box = dict(type='rect', cx=x + width / 2, cy=y + height / 2, w=width, h=height,
                       r=min(plate['r'], width / 2, height / 2))
            items.append(_item('背景框', [box], dict(on=True, color=plate['color'], opacity=plate['opacity'])))
    reach = sum(stroke['width'] for stroke in strokes)
    for number, stroke in reversed(list(enumerate([] if single else strokes, 1))):        # the outermost is painted first
        for text, cluster, paths in glyphs:
            gradient, color, opacity = _ramp(stroke, outlines, cluster)
            items.append(_item(f'{text} 描边' + (f' {number}' if len(strokes) > 1 else ''), paths,
                               stroke=dict(on=True, width=2 * reach, cap='round', join=stroke['join'],
                                           **_colours(gradient, color, opacity, paint['opacity']))))
        reach -= stroke['width']
    for text, cluster, paths in glyphs:
        own = cluster.get('color')
        colours = _ramp(paint['fill'], outlines, cluster) if own is None else (None, _hex(own), own[3])
        item = _item(text, paths, dict(on=paint['fill']['on'], **_colours(*colours, paint['opacity'])))
        if single:
            stroke = strokes[0]
            item.update(paint_order='stroke_first', stroke=dict(on=True, width=2 * reach, cap='round', join=stroke['join'],
                        **_colours(*_ramp(stroke, outlines, cluster), paint['opacity'])))
        items.append(item)
    for part, name in (('shadow', '阴影'), ('glow', '发光')):
        if paint[part]['on'] and paint[part]['opacity'] > 0:
            lost.append(name)
    if not told and any(part['on'] and part['gradient'] for part in (paint['fill'], *strokes)):
        lost.append('渐变（先用中间那个颜色）')
    fill = paint['fill']
    alphas = [stop[2] for stop in fill['gradient']['stops']] if fill['gradient'] else [fill['opacity']]
    if strokes and (not fill['on'] or min(*alphas, fill['opacity']) < 1):
        lost.append('字里面的镂空（描边会露出里半边）')       # the text's strokes stop at the letter's edge
    if any(item['on'] for item in doc['animators']) or doc['keys']:
        lost.append('逐字动画和文字关键帧')
    if not items:
        raise ValueError('这个文字图层里没有能转的字')
    return cs.clean(dict(kind=cs.KIND, doc=dict(version=cs.VERSION, size=list(doc['size']), items=items, **cs.shutter_of(doc)))), lost
