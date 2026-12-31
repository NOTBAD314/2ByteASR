"""Undoable edits of 3D layers and cameras: what the 3D switch, the panels and the handles call.

Every function answers one command for the page's undo stack (``None`` when nothing would
change) except ``new_camera``, which pushes its two steps as one history entry. Nothing here is
a widget. A locked track, a missing clip or a value that makes no sense raises ``ValueError`` /
``KeyError`` before anything is changed.
"""
from __future__ import annotations

from . import camera3d, layer3d, parenting
from .clip_effect_command import property_command
from .studio_media_commands import media_graph_command
from .studio_media_pool import set_clip_effect_keys, track_by_id

LAYER_VALUES = (*layer3d.SCALARS, layer3d.ORIENTATION)
CAMERA_VALUES = ('mode', 'focal_length', 'film_width', 'point_of_interest', 'near', 'far', 'dof')
POINT_KEYS = ('poi_x', 'poi_y', 'poi_z')


def place(project, clip_id):
    """(track, clip) of a video clip."""
    for track in project.video_tracks:
        for clip in track.clips:
            if clip.id == clip_id:
                return track, clip
    raise KeyError(clip_id)


def _write(project, clip_id, key, value, text):
    track, clip = place(project, clip_id)
    if (clip.effects or {}).get(key) == value:
        return None
    if track.locked:
        raise ValueError('轨道已锁定，请先解锁')
    return property_command(project, track.id, clip_id, key, (clip.effects or {}).get(key), value, text)


def _stored(project, clip_id, key, cleaned, what):
    _track, clip = place(project, clip_id)
    stored = cleaned((clip.effects or {}).get(key))
    if stored is None:
        raise ValueError(what)
    return stored


def _keyed(stored, cleaned, names, name, source_ms, value, easing):
    if name not in names:
        raise ValueError(f'没有这个可以打关键帧的属性：{name}')
    ms = float(source_ms)
    points = [point for point in (stored.get('keys') or {}).get(name, []) if abs(point[0]-ms) >= .5]
    if value is not None:
        points.append([ms, value, easing])
    keys = {**(stored.get('keys') or {}), name: points}
    return cleaned({**stored, 'keys': {key: rows for key, rows in keys.items() if rows}})


# ---- 3D layers

def set_layer_3d(project, clip_id, on, text=''):
    """Make a clip a 3D layer, or flat again. Flat drops its depth and tilt, as the 3D switch in AE does."""
    _track, clip = place(project, clip_id)
    if camera3d.enabled(clip.effects):
        raise ValueError('摄像机始终在 3D 空间里')
    value = (layer3d.cleaned((clip.effects or {}).get(layer3d.KEY)) or layer3d.cleaned(dict(enabled=True))) if on else None
    return _write(project, clip_id, layer3d.KEY, value, text or ('转为 3D 图层' if on else '转回平面图层'))


def _at_keys(stored, merged, cleaned, at, values):
    """``merged`` with each of ``values`` that already has keys written to its key at ``at`` instead."""
    keys = stored.get('keys') or {}
    for name, (value, resting) in values.items():
        if at is not None and keys.get(name):
            merged = {**_keyed(merged, cleaned, tuple(values), name, at, value, 'linear'), **resting}
    return merged


def layer_edited(project, clip_id, changes, at=None):
    """What a 3D layer's stored values become with ``changes`` (see ``edit_layer``); nothing is written."""
    stored = _stored(project, clip_id, layer3d.KEY, layer3d.cleaned, '这个片段不是 3D 图层')
    if unknown := set(changes) - set(LAYER_VALUES):
        raise ValueError(f'3D 图层没有这些属性：{sorted(unknown)}')
    merged = _at_keys(stored, {**stored, **changes}, layer3d.cleaned, at,
                      {name: (changes[name], {name: stored[name]}) for name in LAYER_VALUES if name in changes})
    return layer3d.cleaned(merged)


def edit_layer(project, clip_id, changes, text='调整 3D 图层', *, at=None):
    """Set some of a 3D layer's own values (``LAYER_VALUES``).

    ``at`` (source ms, the playhead): a value that has keys changes its key there (or gets one)
    and its resting value stays; without ``at`` the keys are left alone."""
    return _write(project, clip_id, layer3d.KEY, layer_edited(project, clip_id, changes, at), text)


def key_layer(project, clip_id, name, source_ms, value, easing='linear', text=''):
    """Put a key of one 3D value at ``source_ms`` (replacing one already there); ``value`` None removes it."""
    stored = _stored(project, clip_id, layer3d.KEY, layer3d.cleaned, '这个片段不是 3D 图层')
    after = _keyed(stored, layer3d.cleaned, LAYER_VALUES, name, source_ms, value, easing)
    return _write(project, clip_id, layer3d.KEY, after, text or ('删除关键帧' if value is None else '添加关键帧'))


# ---- cameras

def edit_camera(project, clip_id, changes, text='调整摄像机', *, at=None):
    """Set some of a camera's lens values (``CAMERA_VALUES``); ``dof`` merges into what is stored.

    ``at`` (source ms, the playhead): the focal length or a point-of-interest axis that has keys
    changes its key there (or gets one) and its resting value stays."""
    stored = _stored(project, clip_id, camera3d.KEY, camera3d.cleaned, '这个片段不是摄像机')
    if unknown := set(changes) - set(CAMERA_VALUES):
        raise ValueError(f'摄像机没有这些属性：{sorted(unknown)}')
    if 'mode' in changes and changes['mode'] not in camera3d.MODES:
        raise ValueError(f"摄像机类型只能是 {' / '.join(camera3d.MODES)}")
    merged = {**stored, **changes}
    if isinstance(changes.get('dof'), dict):
        merged['dof'] = {**stored['dof'], **changes['dof']}
    merged = camera3d.cleaned(merged)
    if merged is None:
        raise ValueError('摄像机的数值无效')
    timed = {}
    if 'focal_length' in changes:
        timed['focal_length'] = (merged['focal_length'], dict(focal_length=stored['focal_length']))
    if 'point_of_interest' in changes:
        for index, name in enumerate(POINT_KEYS):
            timed[name] = (merged['point_of_interest'][index], {})
    after = _at_keys(stored, merged, camera3d.cleaned, at, timed)
    if at is not None and 'point_of_interest' in changes:       # an axis with keys keeps its resting value
        keys = stored.get('keys') or {}
        after = {**after, 'point_of_interest': [stored['point_of_interest'][index] if keys.get(name) else
                                                merged['point_of_interest'][index] for index, name in enumerate(POINT_KEYS)]}
    return _write(project, clip_id, camera3d.KEY, camera3d.cleaned(after), text)


def key_camera(project, clip_id, name, source_ms, value, easing='linear', text=''):
    """Put a key of the focal length or of one point-of-interest axis (``camera3d.SCALARS``); None removes it."""
    stored = _stored(project, clip_id, camera3d.KEY, camera3d.cleaned, '这个片段不是摄像机')
    after = _keyed(stored, camera3d.cleaned, tuple(camera3d.SCALARS), name, source_ms, value, easing)
    return _write(project, clip_id, camera3d.KEY, after, text or ('删除关键帧' if value is None else '添加关键帧'))


def key_camera_point(project, clip_id, source_ms, point, easing='linear', text=''):
    """Key all three axes of the point of interest at ``source_ms`` in one step; ``point`` None removes them."""
    stored = _stored(project, clip_id, camera3d.KEY, camera3d.cleaned, '这个片段不是摄像机')
    after = stored
    for index, name in enumerate(POINT_KEYS):
        after = _keyed(after, camera3d.cleaned, POINT_KEYS, name, source_ms, None if point is None else point[index], easing)
    return _write(project, clip_id, camera3d.KEY, after, text or ('删除关键帧' if point is None else '添加关键帧'))


def new_camera(stack, project, start_ms, end_ms, *, focal_length=camera3d.FOCAL_LENGTH, mode=camera3d.MODES[0],
               text='新建摄像机', directory=None):
    """Add a camera layer over ``start_ms``–``end_ms`` as one history entry; answers (track id, clip id).

    It stands where the default camera does, so the picture is the same until it is moved.
    """
    from .media_generators import CreateGeneratorCommand, GeneratorSpec
    start, end = int(start_ms), int(end_ms)
    if end <= start:
        raise ValueError('摄像机的结束时间必须晚于开始时间')
    if mode not in camera3d.MODES:
        raise ValueError(f"摄像机类型只能是 {' / '.join(camera3d.MODES)}")
    tracks = {track.id for track in project.video_tracks}
    clips = {clip.id for track in project.video_tracks for clip in track.clips}
    effects = camera3d.new_effects(parenting.canvas_aspect(project), focal_length, mode)
    create = CreateGeneratorCommand(project, GeneratorSpec('adjustment', width=project.media.width or 1920,
                                                           height=project.media.height or 1080, duration_ms=end-start),
                                    start, '', directory=directory)
    from ..studio.rehearsal import one_step
    with one_step(stack, project, text) as step:
        step.push(create)
        track_id, clip_id = next((track.id, clip.id) for track in step.project.video_tracks for clip in track.clips
                                 if clip.id not in clips)

        def dress(working):
            set_clip_effect_keys(working, track_id, clip_id, effects)
            if track_id not in tracks:
                track_by_id(working, track_id).name = '摄像机'
        step.push(media_graph_command(step.project, text, dress))
    return track_id, clip_id
