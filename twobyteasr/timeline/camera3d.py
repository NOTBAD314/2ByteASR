"""A camera layer: the lens 3D layers are seen through, and how it reaches the painters.

A camera is a control layer (a null: it draws nothing, keeps its box, keys and children) with::

    clip.effects['camera3d'] = {
        enabled: true,
        mode: 'two_node' | 'one_node',   # two_node keeps looking at the point of interest
        focal_length: 50.0,              # mm on a 36 mm wide film; 15 / 24 / 35 / 50 / 85 / 135 are the presets
        film_width: 36.0,
        point_of_interest: [x, y, z],    # x in canvas widths, y and z in canvas heights, like a layer's position
        near: null, far: null,           # clipping distances in canvas heights; null: the engine's own
        dof: {enabled: false, focus_distance, aperture, blur_level},     # kept for later, not drawn yet
        keys: {focal_length: [[source ms, value, easing], ...], poi_x: [...], poi_y: [...], poi_z: [...]}}

Where it stands and which way it is turned are its position and its ``layer3d`` values, exactly
as for a 3D layer, so its keys, its parents (a camera on a null is a rig) and the handles work
unchanged. A new camera stands where the default one does (``distance``): adding it changes
nothing on screen until it moves.

The topmost camera whose clip covers the moment is the one in use; without any, the default
camera (50 mm, the canvas filling the frame at depth 0) is. Control layers never reach the
painters, so the cameras travel inside each 3D layer's transform under ``layer3d.CAMERA``, as
parents do under ``parenting.FOLLOW``: ``(cameras, project ms)``, re-timed by ``parenting.at``.
"""
from __future__ import annotations

import math

from . import layer3d, parenting
from .video_keyframes import sample, sampled_transform

KEY = 'camera3d'
MODES = ('two_node', 'one_node')
PRESETS = (15., 24., 35., 50., 85., 135.)
FOCAL_LENGTH = 50.
FILM_WIDTH = 36.
CENTRE = (.5, .5, 0.)
SCALARS = dict(focal_length=(1., 2000.), poi_x=(-100., 100.), poi_y=(-100., 100.), poi_z=(-100., 100.))
_DOF = dict(enabled=False, focus_distance=0., aperture=0., blur_level=0.)


def _number(value, low, high, fallback):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    return max(low, min(high, number)) if math.isfinite(number) else fallback


def _distance(value):
    number = _number(value, 0., 1e6, 0.)
    return number if number > 0 else None


def cleaned(raw):
    """Stored values made safe, or None when the layer is not a camera."""
    if not isinstance(raw, dict) or not raw.get('enabled'):
        return None
    given = raw.get('point_of_interest')
    given = list(given) if isinstance(given, (list, tuple)) and len(given) == 3 else list(CENTRE)
    result = dict(enabled=True, mode=raw.get('mode') if raw.get('mode') in MODES else MODES[0],
                  focal_length=_number(raw.get('focal_length'), *SCALARS['focal_length'], FOCAL_LENGTH),
                  film_width=_number(raw.get('film_width'), 1., 1000., FILM_WIDTH),
                  point_of_interest=[_number(value, -100., 100., centre) for value, centre in zip(given, CENTRE)],
                  near=_distance(raw.get('near')), far=_distance(raw.get('far')))
    dof = raw.get('dof') if isinstance(raw.get('dof'), dict) else {}
    result['dof'] = dict(enabled=bool(dof.get('enabled')),
                         **{name: _number(dof.get(name), 0., 1e6, 0.) for name in ('focus_distance', 'aperture', 'blur_level')})
    keys, stored = {}, raw.get('keys') if isinstance(raw.get('keys'), dict) else {}
    for name, (low, high) in SCALARS.items():
        def scalar(value, low=low, high=high):
            number = float(value)
            return max(low, min(high, number)) if math.isfinite(number) else None
        if points := layer3d._points(stored.get(name), scalar):
            keys[name] = points
    if keys:
        result['keys'] = keys
    return result


def enabled(effects):
    raw = effects.get(KEY) if effects else None
    return isinstance(raw, dict) and bool(raw.get('enabled'))


def title(effects):
    """What a camera layer is called on screen."""
    raw = cleaned((effects or {}).get(KEY)) or {}
    return f"摄像机 · {raw.get('focal_length', FOCAL_LENGTH):g} mm"


def distance(aspect, focal_length=FOCAL_LENGTH, film_width=FILM_WIDTH):
    """How far in front of depth 0 (canvas heights) a camera of this lens sees the canvas fill its frame."""
    return float(focal_length)/float(film_width)*float(aspect)


def new_effects(aspect, focal_length=FOCAL_LENGTH, mode=MODES[0]):
    """The effects of a fresh camera layer: where the default camera stands, looking at the canvas centre."""
    return {'fxLayer': 'adjustment', 'affectBelow': False,
            KEY: cleaned(dict(enabled=True, mode=mode, focal_length=focal_length)),
            layer3d.KEY: layer3d.cleaned(dict(enabled=True, position_z=-distance(aspect, focal_length)))}


def lens(effects, source_ms, normalized=None):
    """The camera's own values at ``source_ms``."""
    raw = normalized or cleaned(effects.get(KEY)) or cleaned(dict(enabled=True))
    keys = raw.get('keys') or {}
    x, y, z = raw['point_of_interest']
    return dict(mode=raw['mode'], film_width=raw['film_width'], near=raw['near'], far=raw['far'], dof=raw['dof'],
                focal_length=max(1., float(sample(keys.get('focal_length'), source_ms, raw['focal_length']))),
                point_of_interest=(float(sample(keys.get('poi_x'), source_ms, x)), float(sample(keys.get('poi_y'), source_ms, y)),
                                   float(sample(keys.get('poi_z'), source_ms, z))))


# ---- reaching the painters

def link(transform, effects, timeline_in_ms, timeline_out_ms, source_in_ms, rate=1., *, normalized=None):
    """One camera clip as the painters carry it. ``transform``: its stored values, with its parents
    (``parenting.carried``) when it has any."""
    return dict(transform=transform, effects=effects, lens=normalized or cleaned(effects.get(KEY)), out=float(timeline_out_ms),
                clock=(float(timeline_in_ms), float(source_in_ms), float(rate or 1.)))


def seen_through(transform, cameras, project_ms):
    """``transform`` of a 3D layer, carrying the cameras (topmost first) it may be seen through."""
    return dict(transform, **{layer3d.CAMERA: (list(cameras), float(project_ms))}) if cameras else transform


def in_use(transform, project_ms=None):
    """(the camera's transform of the moment, its lens) for a carried transform, or None: the default camera."""
    ride = transform.get(layer3d.CAMERA) if transform else None
    if not ride:
        return None
    cameras, stamped = ride[0], ride[1]
    moment = float(stamped if project_ms is None else project_ms)
    for camera in cameras:
        timeline_in, source_in, rate = camera['clock']
        if timeline_in <= moment < camera['out']:
            source_ms = source_in+(moment-timeline_in)*rate
            pose = parenting.at(sampled_transform(camera['transform'], camera['effects'], source_ms), moment)
            return pose, lens(camera['effects'],source_ms,camera.get('lens'))
    return None


def stamped_tracks(tracks):
    """Tracks of an export graph (parents already frozen) with the cameras inside every 3D clip's transform.

    Control layers are dropped from the graph right after this; the 3D clips keep what they need."""
    cameras = []
    for track in sorted(tracks, key=lambda item: item.get('z_index', 0), reverse=True):
        if track.get('enabled', True) is False:
            continue
        for clip in track.get('clips') or ():
            if enabled(clip.get('effects')) and clip.get('enabled', True) is not False:
                cameras.append(link(clip.get('transform') or {}, clip.get('effects') or {}, clip.get('timeline_in_ms') or 0,
                                    clip.get('timeline_out_ms') or 0, clip.get('source_in_ms') or 0,
                                    clip.get('playback_rate') or 1.))
    if not cameras:
        return tracks

    def seen(clip):
        effects = clip.get('effects') or {}
        if not layer3d.enabled(effects) or enabled(effects):
            return clip
        return dict(clip, transform=seen_through(clip.get('transform') or {}, cameras, clip.get('timeline_in_ms') or 0))

    return [dict(track, clips=[seen(clip) for clip in track.get('clips') or ()]) for track in tracks]
