"""One evaluated picture for every consumer, independent of Qt, codecs and devices.

The only time accepted here is the project sample, in milliseconds. Callers
select pictures with their decoder clocks, never with a second animation clock.
Texture bytes, cache keys, decoder generations and route names stay out of the IR.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import json
import math

from ..timeline import layer3d, parenting
from ..timeline.clip_time_mapper import project_to_source_exact
from ..timeline.layer_placement import picture_box, point, then
from ..timeline.studio_transitions import IDENTITY_FX, transition_effect
from ..timeline.video_keyframes import MODIFIERS, MOTION, sampled_effects, sampled_transform
from . import color_grading_engine as grading
from . import gpu_scene, layer_crop

VERSION = 1


@dataclass(frozen=True, slots=True)
class ColorSpec:
    """Y'CbCr boundary and the target RGB transfer. See the W8 ADR for coefficients."""

    matrix: str = 'bt709'
    range: str = 'limited'
    chroma_location: str = 'left'
    transfer: str = 'srgb'

    def __post_init__(self):
        if (self.matrix not in ('bt601', 'bt709') or self.range not in ('limited', 'full')
                or self.chroma_location not in ('left', 'center', 'topleft')
                or self.transfer not in ('srgb', 'linear')):
            raise ValueError('unsupported video colour description')


@dataclass(frozen=True, slots=True)
class Transition:
    offset: tuple[float, float] = (0., 0.)
    scale: tuple[float, float] = (1., 1.)
    opacity: float = 1.
    blur: tuple[float, float] = (0., 0.)
    zoom_blur: float = 0.


@dataclass(frozen=True, slots=True)
class Crop:
    bounds: tuple[float, float, float, float]
    feather: float


@dataclass(frozen=True, slots=True)
class RenderLayerIR:
    """A card and the operations on its source. Carry includes solved Studio parents."""

    layer_id: str
    kind: str
    source_us: int
    rect: tuple[float, float, float, float]
    color: ColorSpec
    opacity: float = 1.
    blend: str = 'normal'
    position: tuple = (0., 0., 0.)
    rotation: tuple = (0., 0., 0.)
    orientation: tuple = (0., 0., 0., 1.)
    carry: tuple | None = None
    is_3d: bool = False
    parent_id: str | None = None
    crop: Crop | None = None
    grade: tuple = ()
    transition: Transition = Transition()
    # Canonical snapshots preserve even animated mask records and Looks that
    # require the legacy painter. No mutable project objects survive this call.
    masks: tuple[str, ...] = ()
    looks: str | None = None
    deferred: tuple[str, ...] = ()

    def node(self):
        return dict(id=self.layer_id, parent_id=self.parent_id, is_3d=self.is_3d,
                    opacity=self.opacity, blend=self.blend, carry=self.carry,
                    transform=dict(position=self.position, orientation=self.orientation, rotation=self.rotation),
                    content=dict(kind='card', texture=self.layer_id, rect=self.rect))

    def operators(self):
        return dict(layer_id=self.layer_id, kind=self.kind, source_us=self.source_us,
                    color=gpu_scene._plain(self.color), crop=gpu_scene._plain(self.crop),
                    transition=gpu_scene._plain(self.transition), grade=dict(self.grade),
                    masks=[json.loads(x) for x in self.masks], looks=json.loads(self.looks) if self.looks else None,
                    deferred=self.deferred)


@dataclass(frozen=True, slots=True)
class RenderFrameIR:
    width: int
    height: int
    time_us: int
    background: tuple[float, float, float, float]
    color: ColorSpec
    layers: tuple[RenderLayerIR, ...]
    version: int = VERSION

    def __post_init__(self):
        if self.version != VERSION or not (0 < self.width <= 16384 and 0 < self.height <= 16384):
            raise ValueError('unsupported render frame version or dimensions')
        if len(self.background) != 4 or not all(0 <= v <= 1 for v in self.background):
            raise ValueError('invalid premultiplied RGBA background')
        if len({layer.layer_id for layer in self.layers}) != len(self.layers):
            raise ValueError('duplicate render layer')

    def to_dict(self):
        return dict(version=self.version, color=gpu_scene._plain(self.color),
                    scene=dict(ir_version=gpu_scene.IR_VERSION, width=self.width, height=self.height,
                               time_seconds=self.time_us / 1_000_000, background=self.background,
                               layers=[item.node() for item in self.layers]),
                    inputs=[item.operators() for item in self.layers])

    def to_json(self):
        return json.dumps(self.to_dict(), ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _record(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _carry(pose, rect, size, fx):
    """Studio parents first, then the transition about the *placed* picture centre."""
    width, height = size
    parent = parenting.matrix_of(pose, width, height)
    if parent is None and fx.scale == (1., 1.) and fx.offset == (0., 0.):
        return None
    affine = parent or (1., 0., 0., 1., 0., 0.)
    angle = math.radians(pose.get('rotation', 0.))
    c, s = math.cos(angle), math.sin(angle)
    placed = then((c, s, -s, c, pose.get('position_x', .5)*width, pose.get('position_y', .5)*height), affine)
    x, y = point(placed, rect[0]+rect[2]*.5, rect[1]+rect[3]*.5)
    sx, sy = fx.scale
    a, b, c, d, e, f = then(affine, (sx, 0., 0., sy, x*(1-sx)+fx.offset[0]*width, y*(1-sy)+fx.offset[1]*height))
    return a, b, 0., 0., c, d, 0., 0., 0., 0., 1., 0., e, f, 0., 1.


_SUPPORTED = frozenset(('blendMode', 'chromaKey', MOTION, MODIFIERS, layer3d.KEY, parenting.KEY,
                        layer_crop.KEY, grading.GRADE, grading.LOOKS, 'object_masks', 'playbackPitchV1'))


def _grade_and_look(effects):
    """Lower a single full-strength Looks colour tool to the same grade.
    Mixed or ordered stages cannot be collapsed without changing the result.
    """
    grade = effects.get(grading.GRADE)
    look = effects.get(grading.LOOKS)
    if not look:
        return grade, None
    from .looks_engine import _read
    try:
        steps = _read(look) if isinstance(look, dict) else None
    except (ValueError, TypeError, KeyError, AttributeError):
        steps = None
    if steps == []:
        return grade, None
    if not grade and steps and len(steps) == 1 and look.get('strength', 1.) == 1.:
        name, values, strength = steps[0]
        if name in ('grade', 'primary') and strength == 1. and set(values['grade']) <= set(grading.BASIC):
            return values['grade'], None
    return grade, look


def deferred_effects(effects):
    """Conservative allow-list, shared by whole-job preflight and per-picture checks."""
    reasons = set(effects) - _SUPPORTED
    if (effects.get('chromaKey') or {}).get('enabled'):
        reasons.add('chromaKey')
    if effects.get('blendMode', 'normal') not in gpu_scene.BLEND_MODES:
        reasons.add('blendMode')
    if effects.get('object_masks'):
        reasons.add('object_masks')
    _, look = _grade_and_look(effects)
    if look:
        reasons.add(grading.LOOKS)
    crop = layer_crop.of(effects)
    if crop is not None and (crop.shaped or crop.ghost or crop.draft):
        reasons.add('crop_shape')
    if effects.get(grading.GRADE):
        grade = grading.grade_spec(effects[grading.GRADE])
        if set(grade) - set(grading.BASIC) - {'version', 'keyframes'}:
            reasons.add('advanced_grade')
    return reasons


def _sample_layer(row, size, stamp, color):
    # The UI may already have evaluated a pose for its selection handles.
    # Its raw input is retained separately. Never apply its fade a second time.
    source = row.get('render_source') or row
    base, effects = source.get('keyframe_source') or (source.get('transform') or {}, source.get('effects') or {})
    if 'timeline_in_ms' in source and 'timeline_out_ms' in source:
        seconds = project_to_source_exact(source, stamp/1000)
        if seconds is None:
            return None
        source_ms = float(seconds*1000)
    else:
        source_ms = float(source.get('source_ms', stamp))
    effects = sampled_effects(effects, source_ms)
    pose = parenting.at(sampled_transform(base, effects, source_ms), stamp)
    deferred = deferred_effects(effects)
    if pose.get(layer3d.CAMERA):
        deferred.add('camera')
    if effects.get(parenting.KEY) and not pose.get(parenting.FOLLOW):
        deferred.add('unresolved_parent')
    if 'envelopes' in source:
        fx = transition_effect(source['envelopes'], stamp)
    elif source.get('fades'):
        envelopes, opacity, _ = source['fades']
        fx = transition_effect(envelopes, stamp)
        if not effects.get(MOTION, {}).get('opacity'):
            pose = dict(pose, opacity=opacity)
    else:
        fx = source.get('transition_fx') or {}
        if fx.get('color_pass'):
            fx = fx.get('prior') or {}
        # An already sampled preview row has its opacity in the transform.
        fx = {**IDENTITY_FX, **fx, 'opacity': 1.}
    if fx.get('catalog') or fx.get('motion') or fx.get('glitch') or fx.get('tint_alpha') or fx.get('rgb_split'):
        deferred.add('transition_fx')
    transition = Transition((fx['dx'], fx['dy']), (fx['sx'], fx['sy']), fx['opacity'],
                            (fx['blur_x'], fx['blur_y']), fx['zoom_blur'])
    width, height = size
    rect = picture_box(width, height, pose, effects, row.get('source_w'), row.get('source_h'))
    spatial = layer3d.SPACE in pose
    space = layer3d.space_of(pose)
    if spatial:
        carry = parenting.space_matrix_of(pose, width, height)
        if transition.offset != (0., 0.) or transition.scale != (1., 1.) or transition.zoom_blur or any(transition.blur):
            deferred.add('spatial_transition')
    else:
        carry = _carry(pose, rect, size, transition)
    crop = layer_crop.of(effects)
    cut = Crop((crop.left, crop.top, crop.right, crop.bottom), crop.feather) if crop and crop.cuts else None
    grade = ()
    base_grade, look = _grade_and_look(effects)
    if base_grade:
        local = max(0., float(stamp) - source.get('grade_origin_ms', source.get('timeline_in_ms', 0)))
        spec = grading.at_time(grading.grade_spec(base_grade), local)
        grade = tuple((k, spec[k]) for k in grading.BASIC if k in spec)
    clip = row.get('clip_id') or row.get('id')
    if not clip:
        raise ValueError('missing clip id')
    # The track prefix disambiguates two timeline lanes referring to the same clip.
    identity = _record([str(row.get('track_id', '')), str(clip)])
    return RenderLayerIR(
        identity, 'video', round(source_ms*1000), rect, row.get('color_spec') or color,
        opacity=max(0., min(1., pose.get('opacity', 1.)*transition.opacity)),
        blend=effects.get('blendMode', 'normal'),
        position=(pose.get('position_x', .5)*width, pose.get('position_y', .5)*height, space['z']*height),
        orientation=tuple(space['q']), rotation=(space['rx'], space['ry'], float(pose.get('rotation', 0.))),
        carry=tuple(carry) if carry is not None else None, is_3d=spatial, crop=cut, grade=grade,
        transition=transition, masks=tuple(_record(x) for x in effects.get('object_masks', ())),
        looks=_record(look) if look else None,
        deferred=tuple(sorted(deferred)))


def evaluate_frame(size, project_ms, rows, *, background=(0., 0., 0., 1.), color=ColorSpec(), captions=()):
    """Sample bottom-to-top rows, then premultiplied caption tiles (left, top, width, height)."""
    stamp = project_ms if isinstance(project_ms, Fraction) else Fraction(str(project_ms))
    layers = tuple(layer for row in rows if row.get('enabled', True)
                   if (layer := _sample_layer(row, size, stamp, color)) is not None)
    tiles = tuple(RenderLayerIR(f'caption:{index}', 'caption', 0, tuple(rect), color)
                  for index, rect in enumerate(captions))
    return RenderFrameIR(*size, round(stamp*1000), tuple(background), color, layers+tiles)
