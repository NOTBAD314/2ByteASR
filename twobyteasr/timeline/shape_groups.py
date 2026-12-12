"""Several shapes into one and back (合成一个 / 拆开) (2026-12-11, M4).

Shapes drawn one by one are items of their own; 合并路径 works on the paths inside one item. ``combine``
moves the paths of several items into the lowest of them, which keeps its look, and gives it a merge
operator; ``split`` makes the item's paths items again. A shape whose paths do not stand alone (it has
path effects of its own, or another fill rule) goes in as the outline it shows at that moment, worked
out by the kernel (``outlines``). Pure Python, no Qt.
"""
from __future__ import annotations

import copy
import json
import uuid

from . import content_shapes as cs
from . import shape_operators as so


def groups(item):
    """The item's sources as whole paths: each with the parts that belong to it."""
    found = []
    for source in item['paths']:
        if source.get('part') and found:
            found[-1].append(source)
        else:
            found.append([source])
    return found


def merge_op(item):
    return next((op for op in item.get('ops') or () if op['type'] == 'merge'), None)


def _as_one(sources):
    """The sources as one path with parts."""
    return [dict({key: value for key, value in source.items() if key != 'part'}, **({'part': True} if index else {}))
            for index, source in enumerate(sources)]


def _outline(layer, index, ms, outlines):
    """Item ``index`` as it shows at ``ms``, its path effects worked into plain pen paths."""
    item = copy.deepcopy(layer['doc']['items'][index])
    if merge_op(item) is None:          # its paths are painted together (a ring's hole), so they merge as one
        item['paths'] = _as_one(item['paths'])
    item.update(visible=True, fill=dict(item['fill'], on=True, opacity=1.), stroke=dict(item['stroke'], on=False), keys={},
                ops=[*(item.get('ops') or ()), so.new_op('merge')])
    still = dict(layer, doc=dict(layer['doc'], items=[cs.clean_item(item)]))
    copies = json.loads(outlines(cs.frame_json(still, ms)))[0]
    contours = [contour for drawn in copies for region in drawn['regions'] for contour in region]
    return [cs.clean_source(dict(type='path', closed=contour['closed'], pts=contour['pts'])) for contour in contours]


def combine(layer, indices, ms, outlines):
    """(layer with the items ``indices`` as one, index of that one). It sits where the lowest of them was
    and keeps its look, effects and animations; ``ms`` is the moment a baked shape is taken from."""
    indices = sorted(set(indices))
    items = layer['doc']['items']
    if len(indices) < 2:
        raise ValueError('至少要选两个形状')
    base = cs.deep(items[indices[0]])
    joined = base['paths'] if merge_op(base) else _as_one(base['paths'])
    for index in indices[1:]:
        item = items[index]
        alone = item.get('ops') or (len(item['paths']) > 1 and item['fill']['rule'] != base['fill']['rule'])
        joined = joined+_as_one(_outline(layer, index, ms, outlines) if alone else cs.deep(item['paths']))
    if len(joined) > cs.MAX_PATHS:
        from ..i18n import tr
        raise ValueError(tr('合起来有 {count} 条路径，一个形状最多 {most} 条', count=len(joined), most=cs.MAX_PATHS))
    base['paths'] = joined
    if merge_op(base) is None:
        base['ops'] = [so.new_op('merge'), *(base.get('ops') or ())]
    rest = [item for index, item in enumerate(items) if index not in indices[1:]]
    place = indices[0]
    rest[place] = base
    return dict(layer, doc=dict(layer['doc'], items=rest)), place


def split(layer, index):
    """(layer with each whole path of item ``index`` as an item of its own, how many there are)."""
    items = list(layer['doc']['items'])
    item = items[index]
    parts = groups(item)
    if len(parts) < 2:
        raise ValueError('这个形状只有一条路径')
    if len(items)+len(parts)-1 > cs.MAX_ITEMS:
        raise ValueError('形状太多')
    ops = [op for op in item.get('ops') or () if op['type'] != 'merge']
    made = []
    for number, sources in enumerate(parts, 1):
        one = {key: copy.deepcopy(value) for key, value in item.items() if key != 'ops'}
        one['paths'] = _as_one(copy.deepcopy(sources))
        if number > 1:
            one.update(id=uuid.uuid4().hex[:8], name=f'{item["name"]} {number}'[:80])
        if ops:
            one['ops'] = copy.deepcopy(ops)
        made.append(one)
    items[index:index+1] = made
    return dict(layer, doc=dict(layer['doc'], items=items)), len(made)
