"""One-click looks and entrances of a text layer (2026-12-11, motion workbench M2). Pure Python, no Qt.

A look (``LOOKS``) replaces the whole appearance (fill, strokes, shadow, glow, box) and leaves the words,
font, size and colour runs alone. An animation (``ANIMS``) adds one animator: a range selector whose ramp
is pushed through the text by two ``offset`` keys, so the characters come in (or, for an exit, leave) one
after another, or a wiggle that never ends. The ramp is as wide as the number of characters on their way at
once. The animator remembers its ``preset`` so the card can show it as a row with a start, an end and an
ease, and can take it off again; its numbers stay ordinary keyed numbers.

In vertical text the same entrances come from the same side of the line: what rose from below a line comes
out of the next column, on the left, and a line that slid in along itself slides down (``_beside``).
``set_direction`` turns the ones a title already has.
"""
from __future__ import annotations

import uuid

from .content_text import clean, clean_animator, deep, is_vertical

INK, PAPER, YELLOW, RED = '#14161b', '#ffffff', '#ffd25a', '#e8503c'
_OFF = dict(shadow=dict(on=False), glow=dict(on=False), plate=dict(on=False))


def _fill(color, gradient=None, on=True):
    return dict(on=on, color=color, opacity=1., gradient=gradient)


def _ramp(*colors, angle=90.):
    last = len(colors) - 1
    return dict(stops=[[at / last, color, 1.] for at, color in enumerate(colors)], angle=angle, space='line')


def _line(color, width, join='round'):
    """``width`` in hundredths of the type size."""
    return dict(on=True, color=color, opacity=1., gradient=None, width=width, join=join)


# name, then the appearance; lengths are in hundredths of the type size
LOOKS = {
    'plain': ('干净', dict(_OFF, fill=_fill(PAPER), strokes=[])),
    'outline': ('黑描边', dict(_OFF, fill=_fill(PAPER), strokes=[_line(INK, 7)])),
    'variety': ('综艺', dict(_OFF, fill=_fill(YELLOW), strokes=[_line(INK, 6), _line(PAPER, 5)],
                           shadow=dict(on=True, color='#000000', opacity=.45, dx=3, dy=7, blur=6))),
    'shadow': ('柔影', dict(_OFF, fill=_fill(PAPER), strokes=[],
                          shadow=dict(on=True, color='#000000', opacity=.7, dx=0, dy=5, blur=14))),
    'neon': ('霓虹', dict(_OFF, fill=_fill('#fff3fb'), strokes=[_line('#ff5fc1', 2)],
                        glow=dict(on=True, color='#ff3fb4', opacity=.95, blur=26, spread=3))),
    'gold': ('金字', dict(_OFF, fill=_fill('#f4cf73', _ramp('#fff6c9', '#e3a938', '#fbe39a')), strokes=[_line('#5a3208', 4)],
                        shadow=dict(on=True, color='#2a1400', opacity=.6, dx=0, dy=5, blur=8))),
    'plate': ('底框', dict(_OFF, fill=_fill(INK), strokes=[],
                         plate=dict(on=True, color=YELLOW, opacity=1., pad_x=32, pad_y=12, r=16, mode='block'))),
    'hollow': ('镂空', dict(_OFF, fill=_fill(PAPER, on=False), strokes=[_line(PAPER, 4)])),
}
LOOK_ORDER = tuple(LOOKS)
_LENGTHS = {'shadow': ('dx', 'dy', 'blur'), 'glow': ('blur', 'spread'), 'plate': ('pad_x', 'pad_y', 'r')}


def look_paint(kind, size, opacity=1.):
    """The ``paint`` of a look for type of ``size`` px."""
    part = LOOKS[kind][1]
    unit = size / 100
    paint = dict(opacity=opacity, fill=dict(part['fill']),
                 strokes=[dict(line, width=round(line['width'] * unit, 2)) for line in part['strokes']])
    for name, lengths in _LENGTHS.items():
        paint[name] = {field: (round(value * unit, 2) if field in lengths else value) for field, value in part[name].items()}
    return paint


def apply_look(layer, kind):
    layer = deep(layer)
    doc = layer['doc']
    doc['paint'] = look_paint(kind, doc['style']['size'], doc['paint']['opacity'])
    layer = clean(layer)            # a look without a plate takes the plate's usual margins
    if is_vertical(layer):
        _turn_plate(layer['doc'])
    return layer


def _turn_plate(doc):
    """The box's longer margin belongs at the two ends of the lines."""
    plate = doc['paint']['plate']
    plate['pad_x'], plate['pad_y'] = plate['pad_y'], plate['pad_x']


def _shape(paint):
    """What makes a look recognisable: which parts are on and their colours, not their sizes."""
    ink = lambda part: (part['on'], part['color'] if part['on'] else None, part['gradient'] is not None and part['on'])
    return (ink(paint['fill']), tuple(ink(stroke) for stroke in paint['strokes'] if stroke['on']),
            *((paint[name]['on'], paint[name]['color'] if paint[name]['on'] else None) for name in _LENGTHS))


def look_of(layer):
    """The look the layer has, its sizes aside, or None."""
    now = _shape(layer['doc']['paint'])
    for kind in LOOK_ORDER:
        sample = clean(dict(kind='text', doc=dict(size=[16, 16], paint=look_paint(kind, 100.))))
        if _shape(sample['doc']['paint']) == now:
            return kind
    return None


# ---------------------------------------------------------------- animations
# kind -> (name, the selector, what a covered character looks like (px in hundredths of the type size), pivot,
#          ms one character takes to come in, ms between two, ease)
ANIMS = {
    'type': ('打字', dict(based_on='chars', smoothness=0.), dict(opacity=0.), 'char', 90, 90, 'linear'),
    'fade': ('逐字淡入', dict(based_on='chars', shape='ramp_up'), dict(opacity=0.), 'char', 360, 60, 'linear'),
    'rise': ('逐字上浮', dict(based_on='chars', shape='ramp_up'), dict(opacity=0., y=60.), 'char', 420, 60, 'linear'),
    'pop': ('逐字弹出', dict(based_on='chars_no_space', shape='ramp_up'), dict(opacity=0., scale_x=0., scale_y=0.), 'char',
            300, 80, 'linear'),
    'words': ('逐词出现', dict(based_on='words', shape='ramp_up'), dict(opacity=0., y=30.), 'word', 360, 160, 'linear'),
    'lines': ('逐行滑入', dict(based_on='lines', shape='ramp_up'), dict(opacity=0., x=-120.), 'line', 480, 280, 'ease-out'),
    'spread': ('字距收拢', dict(based_on='chars', shape='square'), dict(opacity=0., tracking=600.), 'char', 900, 0, 'ease-out'),
    'shake': ('抖动', None, dict(x=4., y=5., rotation=3.), 'char', 0, 0, 'linear'),
}
ANIM_ORDER = tuple(ANIMS)
COLUMN_NAMES = {'rise': '逐字移入', 'lines': '逐列滑入'}           # what they are called in vertical text
LOOPS = ('shake',)                  # goes on for the whole clip: no start and end to set
MIN_SPAN = 120                      # ms
_LEAVING = {'ease-out': 'ease-in'}   # an exit starts slowly and is gone at its end, not long before it


def anim_name(layer, kind):
    return COLUMN_NAMES.get(kind, ANIMS[kind][0]) if is_vertical(layer) else ANIMS[kind][0]


def _beside(props):
    """A move along and across a line, as the same move along and across a column."""
    return dict(props, x=0. - props.get('y', 0.), y=props.get('x', 0.))


def _along(props):
    return dict(props, x=props['y'], y=0. - props['x'])


def set_direction(layer, vertical):
    """The layer in columns, or in lines again. Its one-click animations come from the matching side, and the
    length it wrapped at becomes the length of the columns as far as the picture has room. Where it stands then
    depends on its size: ``moved_to`` puts it where it was."""
    was = is_vertical(layer)
    layer = deep(layer)
    doc = layer['doc']
    doc['para']['dir'] = 'vertical' if vertical else 'horizontal'
    frame, (width, height) = doc['frame'], doc['size']
    if is_vertical(layer) != was and (frame['w'] is None) != (frame['h'] is None):
        if vertical and frame['w'] is not None:
            frame.update(w=None, h=min(frame['w'], height * .9))
        elif not vertical and frame['h'] is not None:
            frame.update(w=min(frame['h'], width * .9), h=None)
    return turned(clean(layer), was)


def moved_to(layer, box, middle):
    """The layer whose text fills ``box`` (x, y, w, h) moved so that its middle is at ``middle``, or as near as
    it can be without leaving the picture."""
    layer = deep(layer)
    frame = layer['doc']['frame']
    for side, start, length, wanted, room in zip('xy', box[:2], box[2:], middle, layer['doc']['size']):
        to = wanted - length / 2
        if length <= room:
            to = min(max(to, 0.), room - length)
        frame[side] += to - start
    return clean(layer)


def turned(layer, was):
    """The layer after a change of its direction (``was``: whether it stood in columns before): the animations
    and the box it got with one click turn with it."""
    vertical = is_vertical(layer)
    if vertical == was:
        return layer
    layer = deep(layer)
    keys = layer['doc']['keys']
    wide, high = keys.pop('frame.w', None), keys.pop('frame.h', None)
    if wide:
        keys['frame.h'] = wide
    if high:
        keys['frame.w'] = high
    _turn_plate(layer['doc'])
    for item in layer['doc']['animators']:
        kind = item['preset'] and item['preset']['kind']
        if kind in ANIMS and kind not in LOOPS:
            item['props'] = (_beside if vertical else _along)(item['props'])
            names = [ANIMS[kind][0], COLUMN_NAMES.get(kind, ANIMS[kind][0])]
            if not vertical:
                names.reverse()
            item['name'] = item['name'].replace(*names)
    return clean(layer)


def units(layer, based_on):
    """How many pieces a selector counts in the text, at least one."""
    text = layer['doc']['text']
    if based_on == 'lines':
        return max(1, len([line for line in text.split('\n') if line]))
    if based_on == 'words':
        return max(1, len(text.split()))
    return max(1, len(''.join(text.split()) if based_on == 'chars_no_space' else text.replace('\n', '')))


def default_span(layer, kind, playhead, clip_start, clip_end, out=False):
    """(start, end) in source ms: from the playhead for an entrance, up to the clip's end for an exit, kept
    inside the clip."""
    _name, selector, _props, _pivot, each, gap, _curve = ANIMS[kind]
    if kind in LOOPS:
        return int(clip_start), int(max(clip_end, clip_start + MIN_SPAN))
    length = min(each + gap * (units(layer, selector['based_on']) - 1), 4000)
    length = int(max(MIN_SPAN, min(length, clip_end - clip_start)))
    start = clip_end - length if out else min(max(playhead, clip_start), clip_end - length)
    start = int(max(clip_start, start))
    return start, start + length


def animator_of(layer, kind, out=False):
    return next((item for item in layer['doc']['animators'] if item['preset'] and item['preset']['kind'] == kind
                 and item['preset']['out'] == out), None)


def _keys(kind, start, end, curve, out, width):
    """The keys of a preset's animator; ``width`` is the ramp's, in percent of the text."""
    if kind in LOOPS:
        return {}
    if kind == 'spread':                                    # everybody at once: the cover itself fades
        first, last, scalar = (0., 100., 'amount') if out else (100., 0., 'amount')
    elif kind == 'type':                                    # a hard edge; an exit deletes from the end
        first, last, scalar = (100., 0., 'offset') if out else (0., 100., 'offset')
    else:
        first, last, scalar = -width, 100., 'offset'
    return {scalar: [[int(start), first, curve], [int(end), last, 'linear']]}


def _expected(item):
    preset = item['preset']
    return _keys(preset['kind'], preset['start'], preset['end'], preset['curve'], preset['out'], item['range']['end'])


def make(layer, kind, start, end, *, out=False, curve=None):
    """The animator of one entrance (or exit) between two source times."""
    _name, selector, props, pivot, each, gap, ease = ANIMS[kind]
    name = anim_name(layer, kind)
    unit = layer['doc']['style']['size'] / 100
    props = {field: round(value * unit, 2) if field in ('x', 'y') else value for field, value in props.items()}
    if is_vertical(layer) and kind not in LOOPS:
        props = _beside(props)
    if kind in LOOPS:
        return clean_animator(dict(id=uuid.uuid4().hex[:8], name=name, range=dict(based_on='chars'), pivot=pivot, props=props,
                                   wiggle=dict(min=-100., max=100., rate=5., correlation=0., seed=1),
                                   preset=dict(kind=kind, start=start, end=end)))
    selector, width = dict(selector), 100.
    if selector.get('shape') == 'ramp_up':
        # up: clear before the ramp, covered after it, so pushing it along reveals; down: the reverse
        selector['shape'] = 'ramp_down' if out else 'ramp_up'
        width = round(min(400., 100 * each / (gap * units(layer, selector['based_on']))), 3)
    curve = curve or (_LEAVING.get(ease, ease) if out else ease)
    return clean_animator(dict(
        id=uuid.uuid4().hex[:8], name=name + ('（退场）' if out else ''), range=dict(selector, end=width), pivot=pivot,
        props=props, keys=_keys(kind, start, end, curve, out, width),
        preset=dict(kind=kind, start=int(start), end=int(end), out=out, curve=curve)))


def apply_anim(layer, kind, start, end, *, out=False, curve=None):
    """The layer with this animation; another one-click entrance (exit for an exit) makes way for it."""
    layer = deep(layer)
    made = make(layer, kind, start, end, out=out, curve=curve)
    doc = layer['doc']
    doc['animators'] = [item for item in doc['animators'] if not (
        item['preset'] and (item['preset']['kind'] == kind and item['preset']['out'] == out
                            or kind not in LOOPS and item['preset']['kind'] not in LOOPS and item['preset']['out'] == out))]
    doc['animators'].append(made)
    return clean(layer)


def remove_anim(layer, kind, out=False):
    layer = deep(layer)
    found = animator_of(layer, kind, out)
    layer['doc']['animators'] = [item for item in layer['doc']['animators'] if found is None or item['id'] != found['id']]
    return clean(layer)


def retime_anim(layer, kind, start=None, end=None, *, out=False, curve=None):
    found = animator_of(layer, kind, out)
    if found is None:
        return layer
    preset = found['preset']
    start, end = preset['start'] if start is None else int(start), preset['end'] if end is None else int(end)
    if end - start < MIN_SPAN:
        raise ValueError(f'动画至少要 {MIN_SPAN} 毫秒')
    layer = deep(layer)
    for item in layer['doc']['animators']:
        if item['id'] == found['id']:
            item['preset'] = dict(preset, start=start, end=end, curve=curve or preset['curve'])
            item['keys'] = _expected(item)
    return clean(layer)


def prune(layer):
    """The layer whose ``preset`` records match their keys: one changed by hand becomes an ordinary animator."""
    stale = {item['id'] for item in layer['doc']['animators'] if item['preset'] and item['keys'] != _expected(item)}
    if not stale:
        return layer
    layer = deep(layer)
    for item in layer['doc']['animators']:
        if item['id'] in stale:
            item['preset'] = None
    return clean(layer)
