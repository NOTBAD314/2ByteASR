"""One-click looks and animations of the 形状 card (2026-12-11, motion workbench M1, step 2). Pure Python, no Qt.

The user picked the merged draft on 12-10 (``tmp/motion-m1-drafts/merged.png``): the 样式 page shows eight
looks (实心 … 强调) and the 动画 page six one-click animations (描边画出 … 闪一下), each as a small picture of
the effect. A look sets one shape's fill and stroke (标签 also rounds a rectangle's corners). An animation
writes keys on the values it moves over a span of the clip and leaves a record in ``item['anims']``, so
the card can show it, give it other times or another ease, or take it off. The record lasts only while
those keys sit where it put them (``prune``): a key added, moved or deleted by hand turns them into
ordinary keys. Changing the value of one of its keys keeps it (淡入 to 80 % instead of 100 %).

Times are the clip's source milliseconds, as every shape key.
"""
from __future__ import annotations

import copy

from . import content_shapes as cs

YELLOW = '#ffd25a'
_SOLID = dict(dash=[], glow=0., cap='round', join='round')

# kind -> (name, fill fields, stroke fields); a section with on=False only turns that part off.
LOOKS = {
    'solid': ('实心', dict(on=True, color=YELLOW, opacity=1.), dict(on=False)),
    'outline': ('线框', dict(on=False), dict(on=True, color=YELLOW, opacity=1., width=8., **_SOLID)),
    'dashed': ('虚线框', dict(on=False), dict(on=True, color=YELLOW, opacity=1., width=6., cap='butt', join='round',
                                           dash=[24., 16.], glow=0.)),
    'tag': ('标签', dict(on=True, color='#1d1b18', opacity=.85), dict(on=True, color='#ffffff', opacity=1., width=4., **_SOLID)),
    'thick': ('粗白线', dict(on=False), dict(on=True, color='#ffffff', opacity=1., width=14., **_SOLID)),
    'neon': ('霓虹', dict(on=False), dict(on=True, color='#a8e4ff', opacity=1., width=4., cap='round', join='round',
                                        dash=[], glow=14.)),
    'veil': ('半透明', dict(on=True, color='#ffffff', opacity=.35), dict(on=False)),
    'accent': ('强调', dict(on=True, color='#e8503c', opacity=1.), dict(on=False)),
}
LOOK_ORDER = tuple(LOOKS)

# kind -> (name, what it says under the name, length in ms (None: the whole clip), the ease it starts with)
ANIMS = {
    'draw_on': ('描边画出', '从起点画到终点', 1200, 'ease-out'),
    'grow_mid': ('由中间展开', '从中间往两头长', 1000, 'ease-out'),
    'dash_flow': ('虚线流动', '虚线一直往前走', None, 'linear'),
    'fade_in': ('淡入', '透明慢慢变实', 600, 'ease-out'),
    'morph': ('变成另一形状', '路径变形', 1000, 'ease-in-out'),
    'blink': ('闪一下', '亮、暗、再亮', 600, 'linear'),
}
ANIM_ORDER = tuple(ANIMS)
OPACITIES = ('fill.opacity', 'stroke.opacity')
OWNS = {'draw_on': ('trim.start', 'trim.end'), 'grow_mid': ('trim.start', 'trim.end'),
        'dash_flow': ('stroke.dash_offset',), 'fade_in': OPACITIES, 'blink': OPACITIES, 'morph': ('path',)}
REST = {'draw_on': -1, 'grow_mid': -1, 'dash_flow': 0, 'fade_in': -1, 'blink': 0, 'morph': 0}  # the key kept when taken off
FLOW = 80.                      # 虚线流动: px a second
DIM = .15                       # 闪一下: the dark moment, of the shape's own opacity
MIN_SPAN = 100                  # ms


# ---------------------------------------------------------------- looks

def apply_look(item, kind):
    """``item`` (a cleaned shape, changed in place) takes look ``kind``."""
    _name, fill, stroke = LOOKS[kind]
    item['fill'].update(copy.deepcopy(fill))
    item['stroke'].update(copy.deepcopy(stroke))
    if kind == 'tag':
        for source in item['paths']:
            if source['type'] == 'rect':
                source['r'] = round(min(source['w'], source['h']) / 2, cs.DIGITS)


def _same(left, right):
    if isinstance(right, str):
        return str(left).lower() == right.lower()
    if isinstance(right, list):
        return isinstance(left, list) and len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    if isinstance(right, bool):
        return bool(left) is right
    return isinstance(left, (int, float)) and abs(float(left) - right) < 1e-6


LOOSE = ('width', 'cap', 'join', 'dash')     # a look stays lit after its width, ends or dash lengths are tuned


def look_matches(item, kind) -> bool:
    """The shape looks like ``kind`` now (its tile on the card is lit): the same colours, parts on and off,
    dashed or not, glowing or not; widths, ends and dash lengths may have been tuned since (粗细调到 6)."""
    _name, fill, stroke = LOOKS[kind]
    for section, wanted in (('fill', fill), ('stroke', stroke)):
        have = item[section]
        if not wanted['on']:
            if have['on']:
                return False
            continue
        for field, value in wanted.items():
            if field == 'dash':
                same = bool(have.get('dash')) == bool(value)
            elif field == 'glow':
                same = (have.get('glow') or 0) > 0 if value else not have.get('glow')
            else:
                same = field in LOOSE or _same(have.get(field), value)
            if not same:
                return False
    return True


# ---------------------------------------------------------------- animations

def default_span(kind, playhead, clip_start, clip_end):
    """(start, end) for ``kind`` applied with the playhead at ``playhead``: from there, inside the clip."""
    length = ANIMS[kind][2]
    if length is None or clip_end - clip_start <= length:
        return int(clip_start), int(max(clip_end, clip_start + MIN_SPAN))
    start = min(max(int(playhead), int(clip_start)), int(clip_end) - length)
    return start, start + length


def anim_of(item, kind):
    return next((anim for anim in item.get('anims') or () if anim['kind'] == kind), None)


def _now(item, name, ms):
    section, field, _low, _high = cs.SCALARS[name]
    return cs.sample_number(item['keys'].get(name), ms, item[section][field])


def _plan(item, kind, start, end):
    """({name: [(fraction, value), ...]}, {name: still value}): the keys ``kind`` writes and the values it holds."""
    if kind == 'draw_on':
        return {'trim.end': [(0., 0.), (1., 1.)]}, {'trim.start': 0.}
    if kind == 'grow_mid':
        return {'trim.start': [(0., .5), (1., 0.)], 'trim.end': [(0., .5), (1., 1.)]}, {}
    if kind == 'dash_flow':
        first = _now(item, 'stroke.dash_offset', start)
        return {'stroke.dash_offset': [(0., first), (1., first - FLOW * (end - start) / 1000)]}, {}
    if kind in ('fade_in', 'blink'):
        plan = {}
        for name in OPACITIES:
            full = _now(item, name, start) or 1.
            plan[name] = [(0., 0.), (1., full)] if kind == 'fade_in' else [(0., full), (.5, full * DIM), (1., full)]
        return plan, {}
    raise KeyError(kind)


def _times(start, end, fractions):
    return [int(round(start + fraction * (end - start))) for fraction in fractions]


def _rows(times, values, curve):
    return [[at, value, curve if index < len(times) - 1 else 'linear'] for index, (at, value) in enumerate(zip(times, values))]


def _as_pen_paths(item):
    item['paths'] = [source if source['type'] == 'path' else
                     dict(type='path', **cs.source_to_path(source), **{flag: True for flag in ('reverse', 'part') if source.get(flag)})
                     for source in item['paths']]


def remove_anim(item, kind):
    """Take ``kind`` off ``item``: its keys go, its values stay as at its end (淡入) or its start (闪一下)."""
    anim = anim_of(item, kind)
    if anim is None:
        return False
    keep = REST[kind]
    if kind == 'morph':
        for index, source in enumerate(item['paths']):
            rows = source.get('keys') or ()
            if rows:
                item['paths'][index] = dict({key: value for key, value in source.items() if key not in ('keys', 'feather')},
                                            **copy.deepcopy(rows[keep][1]))
    else:
        for name in OWNS[kind]:
            rows = item['keys'].pop(name, None)
            if rows:
                section, field, _low, _high = cs.SCALARS[name]
                item[section][field] = rows[keep][1]
    item['anims'] = [entry for entry in item['anims'] if entry['kind'] != kind]
    return True


def apply_anim(item, kind, start, end, curve=None):
    """Put ``kind`` on ``item`` from ``start`` to ``end``; another one moving the same values comes off first."""
    start, end = int(start), int(end)
    if end - start < MIN_SPAN:
        raise ValueError('一键动画至少要 0.1 秒')
    curve = curve or ANIMS[kind][3]
    item.setdefault('anims', [])
    for other in [entry['kind'] for entry in item['anims']]:
        if set(OWNS[other]) & set(OWNS[kind]):
            remove_anim(item, other)
    if kind == 'morph':
        _as_pen_paths(item)
        if not item['paths']:
            raise ValueError('这个形状还没有路径')
        for index, source in enumerate(item['paths']):
            path = cs.sample_path(source, start)
            base = {key: value for key, value in source.items() if key not in ('keys', 'feather')}
            item['paths'][index] = dict(base, **path,
                                        keys=[[start, copy.deepcopy(path), curve], [end, copy.deepcopy(path), 'linear']])
    else:
        if kind == 'dash_flow':
            stroke = item['stroke']
            width = stroke['width']
            stroke['on'] = True
            if not stroke['dash']:
                stroke['dash'] = [max(12., round(3 * width, 1)), max(8., round(2 * width, 1))]
        plan, still = _plan(item, kind, start, end)
        for name, value in still.items():
            item['keys'].pop(name, None)
            section, field, _low, _high = cs.SCALARS[name]
            item[section][field] = value
        for name, points in plan.items():
            item['keys'][name] = _rows(_times(start, end, [f for f, _v in points]), [v for _f, v in points], curve)
    item['anims'].append(dict(kind=kind, start=start, end=end, curve=curve))
    return True


def retime_anim(item, kind, start=None, end=None, curve=None):
    """``kind`` moved to ``start`` .. ``end`` and/or given ``curve``; the values of its keys stay."""
    anim = anim_of(item, kind)
    if anim is None:
        return False
    new_start = anim['start'] if start is None else int(start)
    new_end = anim['end'] if end is None else int(end)
    new_curve = curve or anim['curve']
    if new_end - new_start < MIN_SPAN:
        raise ValueError('一键动画至少要 0.1 秒')
    old_span, new_span = anim['end'] - anim['start'], new_end - new_start
    if kind == 'morph':
        for source in item['paths']:
            rows = source.get('keys') or ()
            if len(rows) == 2:
                source['keys'] = [[new_start, rows[0][1], new_curve], [new_end, rows[1][1], 'linear']]
    else:
        for name in OWNS[kind]:
            rows = item['keys'].get(name)
            if not rows:
                continue
            fractions = [(row[0] - anim['start']) / old_span for row in rows]
            values = [row[1] for row in rows]
            if kind == 'dash_flow':                 # the same speed over the new length
                values = [values[0], values[0] + (values[-1] - values[0]) * new_span / old_span]
            item['keys'][name] = _rows(_times(new_start, new_end, fractions), values, new_curve)
    anim.update(start=new_start, end=new_end, curve=new_curve)
    return True


def _intact(item, anim):
    """Its keys are where it put them: same times, same eases (values may have been changed)."""
    kind, start, end, curve = anim['kind'], anim['start'], anim['end'], anim['curve']
    if kind == 'morph':
        sources = [source for source in item['paths'] if source['type'] == 'path']
        return bool(sources) and len(sources) == len(item['paths']) and all(
            [row[0] for row in source.get('keys') or ()] == [start, end] and source['keys'][0][2] == curve
            for source in sources)
    if kind not in ANIMS:
        return False
    plan, still = _plan(item, kind, start, end)
    if any(item['keys'].get(name) for name in still):
        return False
    for name, points in plan.items():
        rows = item['keys'].get(name) or []
        times = _times(start, end, [f for f, _v in points])
        if [row[0] for row in rows] != times or any(row[2] != curve for row in rows[:-1]):
            return False
    return True


def prune(layer):
    """``layer`` (cleaned) without the records whose keys were changed by hand; the same object when none was."""
    if not any(_stale(item) for item in layer['doc']['items']):
        return layer
    layer = copy.deepcopy(layer)
    for item in layer['doc']['items']:
        item['anims'] = [anim for anim in item.get('anims') or () if _intact(item, anim)]
    return layer


def _stale(item):
    return any(not _intact(item, anim) for anim in item.get('anims') or ())
