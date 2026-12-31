"""Pictures that are held for as long as their clip is: photos, GIFs (they repeat) and made layers.

Such a source has no beginning to run into. 2026-12-15 (user): a jpg on the timeline could be pulled
out to the right and not to the left, because the clip already started at source time 0. Pulling it
further now moves the clip to a later stretch of the same picture (``begin_earlier``): its source
range and every time stored in that range go up together, so what was keyed stays where it was on
the timeline. Pure Python, no Qt.
"""
from __future__ import annotations

import copy

ENDLESS = 2_147_483_647


def made_layer(asset) -> bool:
    """A layer the program made: text, shape, paint, colour, adjustment. Its file holds one frame."""
    return bool((getattr(asset, 'video_metadata', None) or {}).get('generator'))


def held(asset) -> bool:
    from ..media.animated_gif import is_frame_image
    return is_frame_image(asset.canonical_source) or made_layer(asset)


def fixed_start(clip) -> str:
    """Why the clip cannot begin earlier than its source does, '' when it can."""
    effects = clip.effects or {}
    if 'puppet' in effects:
        return '木偶的动作记在图片自己的时间里'
    if (effects.get('contentLayer') or {}).get('kind') == 'paint':
        return '画笔图层的笔画记着出现的时间'
    return ''


def head_room(clip, asset) -> bool:
    """Whether the clip may be pulled out to the left past its source's beginning."""
    return held(asset) and not fixed_start(clip)


def begin_earlier(clip, asset, missing_ms) -> None:
    """Give the clip at least ``missing_ms`` more source before its start; a GIF keeps its phase."""
    shift = int(missing_ms)
    if shift <= 0:
        return
    cycle = int(asset.duration_ms or 0)
    from ..media.animated_gif import is_one_picture
    fps = (asset.video_metadata or {}).get('fps')
    if not made_layer(asset) and not is_one_picture(asset.canonical_source, cycle, fps) and cycle > 0:
        shift = -(-shift // cycle) * cycle
    clip.source_in_ms += shift
    clip.source_out_ms += shift
    clip.effects = later(clip.effects, shift)


COVERS = ('object_masks', 'redactions')     # a mask, a hidden patch: records with the stretch they work in


def covered_ends(clip) -> dict:
    """``{(list, index): (from the clip's start, to its end)}`` of its masks and hidden patches, read before a trim."""
    return {(name, index): (int(record.get('start_ms') or 0) <= clip.source_in_ms,
                            record.get('end_ms') is not None and record['end_ms'] >= clip.source_out_ms)
            for name in COVERS for index, record in enumerate((clip.effects or {}).get(name) or ())}


def cover_ends(clip, before) -> None:
    """What ran to an end of the picture still does once that end is pulled out (2026-12-23): else the new
    part of a cut-out was clear, and a patch over a name left it to be read."""
    changed = {}
    for (name, index), (first, last) in before.items():
        record = clip.effects[name][index]
        start = min(int(record.get('start_ms') or 0), clip.source_in_ms) if first else record.get('start_ms')
        end = max(record['end_ms'], clip.source_out_ms) if last else record.get('end_ms')
        if (start, end) != (record.get('start_ms'), record.get('end_ms')) and (first or last):
            changed.setdefault(name, {})[index] = dict(record, start_ms=start, **({'end_ms': end} if last else {}))
    if changed:
        clip.effects = {**clip.effects, **{name: [rows.get(index, record) for index, record in enumerate(clip.effects[name])]
                                           for name, rows in changed.items()}}


def _rows(value, ms):
    """Keys: ``[ms, value, curve]`` rows, or records that carry their time."""
    rows = []
    for row in value:
        if isinstance(row, dict):
            rows.append({key: item+ms if key in ('ms', 't', 'source_ms') else item for key, item in row.items()})
        else:
            rows.append([row[0]+ms, *row[1:]])
    return rows


def _keys(value, ms):
    return {name: _rows(rows, ms) for name, rows in value.items()} if isinstance(value, dict) else _rows(value, ms)


def _keyed(node, ms):
    """Every ``keys`` and one-click animation inside a shape or text document."""
    if isinstance(node, list):
        return [_keyed(item, ms) for item in node]
    if not isinstance(node, dict):
        return node
    result = {}
    for name, value in node.items():
        if name == 'keys' and value:
            result[name] = _keys(value, ms)
        elif name == 'anims' and value:
            result[name] = [dict(item, start=item['start']+ms, end=item['end']+ms) for item in value]
        elif name == 'preset' and isinstance(value, dict) and 'start' in value and 'end' in value:
            result[name] = dict(value, start=value['start']+ms, end=value['end']+ms)
        else:
            result[name] = _keyed(value, ms)
    return result


def _spans(records, ms, keys):
    from .object_masks import LEGACY_END
    moved = []
    for record in records:
        record = dict(record)
        if 'start_ms' in record:
            record['start_ms'] += ms
        if record.get('end_ms') is not None and record['end_ms'] < LEGACY_END:
            record['end_ms'] += ms
        if record.get(keys):
            record[keys] = _rows(record[keys], ms)
        moved.append(record)
    return moved


def later(effects, ms) -> dict:
    """``effects`` with every time that is stored in source time ``ms`` later. The given one is left alone."""
    result = copy.deepcopy(dict(effects or {}))
    if curves := result.get('video_keyframes'):
        result['video_keyframes'] = _keys(curves, ms)
    if poses := result.get('pip_keyframes'):
        result['pip_keyframes'] = _rows(poses, ms)
    for name in ('layer3d', 'camera3d'):
        if keys := (result.get(name) or {}).get('keys'):
            result[name]['keys'] = _keys(keys, ms)
    if masks := result.get('object_masks'):
        result['object_masks'] = _spans(masks, ms, 'keys')
    if boxes := result.get('redactions'):
        result['redactions'] = _spans(boxes, ms, 'keyframes')
    if stack := result.get('fxStack'):             # an effect's keys and its own stretch (``video_keyframes``)
        for entry in stack:
            for name in ('start_ms', 'end_ms'):
                if entry.get(name) is not None:
                    entry[name] += ms
            if entry.get('source_keys'):
                entry['source_keys'] = _keys(entry['source_keys'], ms)
    if 'contentLayer' in result:
        result['contentLayer'] = _keyed(result['contentLayer'], ms)
    return result
