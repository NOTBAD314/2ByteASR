"""Sample clip geometry and effect parameters at exact source timestamps."""
from bisect import bisect_right

from ..playback.video_effects_catalog import CATALOG, Parameter
from . import keyframe_modifiers, layer3d
from .object_masks import eased


MOTION = 'video_keyframes'
FX = 'fxStack'
FIELDS = (
    Parameter('position_x', '位置 X', .5, minimum=-4, maximum=5),
    Parameter('position_y', '位置 Y', .5, minimum=-4, maximum=5),
    Parameter('scale_x', '缩放 X', 1., minimum=.01, maximum=20),
    Parameter('scale_y', '缩放 Y', 1., minimum=.01, maximum=20),
    Parameter('rotation', '旋转', 0., minimum=-36000, maximum=36000, step=1.),
    Parameter('opacity', '不透明度', 1.),
)
FIELD_BY_KEY = {field.key: field for field in FIELDS}
MODIFIERS = keyframe_modifiers.KEY


def sample(points, ms, fallback, *, hold=False):
    """Sample ordered source-PTS keys; easing belongs to the key leaving a segment."""
    if not points:
        return fallback
    index = bisect_right(points, ms, key=lambda point: point[0])
    if not index or index == len(points) or hold:
        return points[max(0, index-1)][1]
    left, right = points[index-1:index+1]
    return left[1]+(right[1]-left[1])*eased((ms-left[0])/(right[0]-left[0]), left[2])


def sampled_effects(effects, source_ms):
    stack = effects.get(FX, ())
    if not any('source_keys' in item or 'start_ms' in item or 'end_ms' in item for item in stack):
        return effects
    result = []
    for item in stack:
        if not item.get('start_ms', 0) <= source_ms < item.get('end_ms', float('inf')):
            continue
        curves = item.get('source_keys', {})
        preset = CATALOG.get(item.get('id'))
        if curves and preset:
            params = dict(item.get('params', {}))
            for field in preset.parameters:
                if field.key in curves:
                    params[field.key] = field.clean(sample(curves[field.key], source_ms,
                        params.get(field.key, field.default), hold=field.interpolation=='hold'))
            item = dict(item, params=params, keyframes={key: val for key,val in
                        item.get('keyframes', {}).items() if key not in curves})
        result.append(item)
    return dict(effects, fxStack=result)


def sampled_transform(transform, effects, source_ms, *, modifiers=True):
    """Transform at ``source_ms``. ``modifiers=False`` gives the keyed values without physics, wiggle
    or loop (number boxes and auto-keying use that, so none of them is ever baked into a key)."""
    curves = effects.get(MOTION, {})
    space = layer3d.sampled(effects, source_ms, sample)      # None for a flat layer
    if not curves and not (modifiers and keyframe_modifiers.moves_without_keys(effects)):
        return transform if space is None else dict(transform, **{layer3d.SPACE: space})
    result = dict(transform)
    if space is not None:
        result[layer3d.SPACE] = space
    for field in FIELDS:
        if curves.get(field.key):
            result[field.key] = sample(curves[field.key], source_ms, result.get(field.key, field.default))
    if modifiers and (physics := keyframe_modifiers.modifiers_of(effects)):
        keyframe_modifiers.apply(result, curves, physics, source_ms, sample, FIELD_BY_KEY)
    return result
