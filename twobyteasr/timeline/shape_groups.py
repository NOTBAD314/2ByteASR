"""Several shapes into one and back (合成一个 / 拆开) (2026-12-11, M4).

Shapes drawn one by one are items of their own; 合并路径 works on the paths inside one item. ``combine``
moves the paths of several items into the lowest of them, which keeps its look, and gives it a merge
operator; ``split`` restores the original items and their styles. A shape whose paths do not stand alone (it has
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


def can_split(item):
    return bool(item.get('originals')) or len(groups(item)) > 1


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
    base['originals'] = [cs.deep(items[index]) for index in indices]
    # A converted letter in older projects has the same contours twice. A boolean
    # union would discard one paint and bake curves. Keep its paths editable once.
    paired = False
    if len(indices) == 2:
        first, second = base['originals']
        line, ink = (first, second) if first['stroke']['on'] else (second, first)
        if line['stroke']['on'] and not line['fill']['on'] and ink['fill']['on'] and not ink['stroke']['on']:
            base.update(fill=cs.deep(ink['fill']), stroke=cs.deep(line['stroke']), paint_order='stroke_first')
            base['keys'] = {k: v for k, v in base['keys'].items() if not k.startswith(('stroke.', 'fill.'))}
            for part, source in (('fill.', ink), ('stroke.', line)):
                base['keys'].update({k: cs.deep(v) for k, v in source['keys'].items() if k.startswith(part)})
            paired = line['paths'] == ink['paths'] and line.get('ops') == ink.get('ops')
    joined = base['paths'] if paired or merge_op(base) else _as_one(base['paths'])
    for index in (() if paired else indices[1:]):
        item = items[index]
        alone = item.get('ops') or (len(item['paths']) > 1 and item['fill']['rule'] != base['fill']['rule'])
        joined = joined+_as_one(_outline(layer, index, ms, outlines) if alone else cs.deep(item['paths']))
    if len(joined) > cs.MAX_PATHS:
        from ..i18n import tr
        raise ValueError(tr('合起来有 {count} 条路径，一个形状最多 {most} 条', count=len(joined), most=cs.MAX_PATHS))
    base['paths'] = joined
    if not paired and merge_op(base) is None:
        base['ops'] = [so.new_op('merge'), *(base.get('ops') or ())]
    rest = [item for index, item in enumerate(items) if index not in indices[1:]]
    place = indices[0]
    rest[place] = base
    return dict(layer, doc=dict(layer['doc'], items=rest)), place


def _restore_paths(item, made):
    """Keep edits to shared letter outlines or directly joined paths when splitting.
    A baked path (effects applied by the kernel) has no vertex mapping back to its
    source. In that case the original editable item, including its keys, wins.
    """
    paths = item['paths']
    if len(made) == 2:
        a, b = made
        if (a['paths'] == b['paths'] and a.get('ops') == b.get('ops')
                and a['fill']['on'] != b['fill']['on'] and a['stroke']['on'] != b['stroke']['on']
                and a['fill']['on'] != a['stroke']['on']):
            for child in made:
                child['paths'] = cs.deep(paths)
            return
    if sum(len(child['paths']) for child in made) != len(paths):
        return
    start = 0
    for number, child in enumerate(made):
        end = start + len(child['paths'])
        baked = child.get('ops') or (end-start > 1 and child['fill']['rule'] != item['fill']['rule'])
        if number == 0 or not baked:
            updated = cs.deep(paths[start:end])
            if number or not merge_op(child):
                for before, after in zip(child['paths'], updated):
                    after.pop('part', None)
                    if before.get('part'):
                        after['part'] = True
            child['paths'] = updated
        start = end


def split(layer, index):
    """(layer with each whole path of item ``index`` as an item of its own, how many there are)."""
    items = list(layer['doc']['items'])
    item = items[index]
    if item.get('originals'):
        made = cs.deep(item['originals'])
        _restore_paths(item, made)
        if len(items)+len(made)-1 > cs.MAX_ITEMS:
            raise ValueError('形状太多')
        # A duplicated combined item must not recreate already used ids.
        used = {entry['id'] for at, entry in enumerate(items) if at != index}
        for child in made:
            if child['id'] in used:
                child['id'] = uuid.uuid4().hex[:8]
            used.add(child['id'])
        items[index:index+1] = made
        return dict(layer, doc=dict(layer['doc'], items=items)), len(made)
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
