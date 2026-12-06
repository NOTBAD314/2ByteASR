"""Language-layer transform keys. Positions use project pixels, scale uses percent."""
from copy import deepcopy
from math import isfinite

from ..timeline.easing import is_valid
from ..timeline.video_keyframes import sample

FIELDS = ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation', 'opacity')


def layer(cue, language):
    return (cue.transform or {}).get('language_layers', {}).get(language, {})


def animated(cue):
    transform = cue.transform or {}
    return bool(transform.get('caption_keys') or transform.get('caption_opacity', 1.) != 1.
                or any(row.get('keyframes') or row.get('opacity', 1.) != 1.
                       for row in transform.get('language_layers', {}).values()))


def sampled(base, curves, local_ms):
    values = dict(base)
    for key in FIELDS:
        if points := curves.get(key):
            values[key] = float(sample(points, local_ms, base.get(key)))
    if 'opacity' in values:
        values['opacity'] = max(0., min(1., values['opacity']))
    return values


def shown(cue, language, base, project_ms):
    if base is None:
        return None
    row = layer(cue, language)
    return sampled(dict(base, opacity=row.get('opacity', 1.)), row.get('keyframes', {}),
                   project_ms - cue.start_ms)


def put(curves, key, stamp, value, ease=None):
    if key not in FIELDS or not isfinite(value):
        raise ValueError('Invalid caption key')
    points = curves.get(key, ())
    curve = ease or next((p[2] for p in points if p[0] == stamp), 'linear')
    if not is_valid(curve):
        raise ValueError('Invalid easing')
    curves[key] = sorted([list(p) for p in points if p[0] != stamp] + [[int(stamp), value, curve]])


def write(page, cue, language, curves, *, plain=None, label='编辑字幕关键帧'):
    from .caption_layer_transform import presentation_command
    transform = deepcopy(cue.transform or {})
    layers = transform.setdefault('language_layers', {})
    row = layers.setdefault(language, {})
    if plain:
        row.update(plain)
    if curves:
        row['keyframes'] = curves
    else:
        row.pop('keyframes', None)
    if not row:
        layers.pop(language)
    if not layers:
        transform.pop('language_layers')
    command = presentation_command(page.project, [cue], {cue.id: transform}, changed=page._changed, text=label)
    if command:
        page.undo_stack.push(command)
    return bool(command)


def snapshot_pose(snapshot, local_ms):
    return sampled(dict(position_x=snapshot.position_x, position_y=snapshot.position_y,
                        scale_x=snapshot.scale_x * 100, scale_y=snapshot.scale_y * 100,
                        rotation=snapshot.rotation, opacity=snapshot.caption_opacity),
                   snapshot.caption_keys or {}, local_ms)
