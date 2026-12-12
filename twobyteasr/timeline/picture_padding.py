"""The same picture on a larger sheet: a clip's values rewritten for transparent margins.

A clip stores most of what it knows about its picture as fractions of that picture. When the
picture is replaced by the same one with transparent margins, ``padded`` rewrites the transform
and the effects so that the canvas shows what it showed before, and ``padded_child`` does it for
the link of a clip that hangs on this one. Both are pure: new objects come back, nothing handed in
is changed.

One rule holds for every place and length: the place ``u`` of a picture ``w`` wide becomes
``(left + u*w) / (left + w + right)``, the length ``d`` becomes ``d*w / (left + w + right)``.
``EFFECTS`` says for each key of ``clip.effects`` whether it is rewritten, does not depend on the
picture's size, or cannot be rewritten exactly.
"""
from __future__ import annotations

import base64
import math
import zlib
from dataclasses import dataclass, replace
from functools import cached_property

import numpy as np
from PIL import Image

from ..media import redaction
from ..playback import crop_shape, layer_crop
from ..projects.studio_project import VideoTransform
from . import keyframe_modifiers, object_masks, parenting
from .layer_placement import GEOMETRY, is_adjustment, picture_box
from .video_keyframes import FIELD_BY_KEY, MOTION, sampled_transform

PIP = 'pip_keyframes'           # ``pip_keyframes.EFFECT_KEY``; that module needs Qt
LEAST, MOST = FIELD_BY_KEY['scale_x'].minimum, FIELD_BY_KEY['scale_x'].maximum
_SPRING = 1.18                  # how far a 'spring' of the picture-in-picture keys passes its end
_SIDES = (('scale_x', 0), ('scale_y', 1))

CONVERTED, INDEPENDENT, APPROXIMATE = 'converted', 'independent', 'approximate'
EFFECTS = {
    'crop': (CONVERTED, 'edges, path and soft edge are parts of the picture'),
    'redactions': (CONVERTED, 'boxes are parts of the picture, cell size and blur follow its shorter side'),
    'object_masks': (CONVERTED, 'outlines and prompts are parts of the picture, cell size and blur follow its shorter side'),
    'video_keyframes': (CONVERTED, 'the scale multiplies the fitted picture'),
    'pip_keyframes': (CONVERTED, 'the scale multiplies the fitted picture'),
    'parentRef': (CONVERTED, "by padded_child for the clips that hang on this one; the clip's own link describes its parent"),

    'video_keyframe_modifiers': (INDEPENDENT, 'a wiggle is a factor of the scale, the others follow from the keys'),
    'layer3d': (INDEPENDENT, 'depth and turns are in canvas units, around the anchor'),
    'camera3d': (INDEPENDENT, 'the camera belongs to the canvas'),
    'chromaKey': (INDEPENDENT, 'works on single pixels and keeps transparent ones'),
    'blendMode': (INDEPENDENT, 'works on single pixels'),
    'colorGradeV1': (INDEPENDENT, 'works on single pixels'),
    'trackMatte': (INDEPENDENT, 'compares two layers on the canvas'),
    'matteSource': (INDEPENDENT, 'a switch'),
    'fxLayer': (INDEPENDENT, 'marks an adjustment layer, which is the canvas and has no picture of its own'),
    'colorAdjustmentV1': (INDEPENDENT, 'marks an adjustment layer, which is the canvas and has no picture of its own'),
    'adjustmentTransform': (INDEPENDENT, 'only on an adjustment layer'),
    'affectBelow': (INDEPENDENT, 'a switch'),
    'adjustBelow': (INDEPENDENT, 'a switch'),
    'nestedSequence': (INDEPENDENT, 'names the sequence that makes the picture'),
    'contentLayer': (INDEPENDENT, 'says what makes the picture'),
    'puppet': (INDEPENDENT, 'pins are places of the document, which has its own margins'),
    'cropEditing': (INDEPENDENT, 'a switch of the preview, never stored'),
    'cropDraft': (INDEPENDENT, 'a switch of the preview, never stored'),

    'fxStack': (APPROXIMATE, 'the presets of SIZED_PRESETS measure in parts of the picture'),
    'looksV1': (APPROXIMATE, 'the tools of SIZED_TOOLS measure in heights of the picture'),
    'colorShadersV1': (APPROXIMATE, 'a plug-in sees the whole picture, margins included'),
    'colorOfxFiltersV1': (APPROXIMATE, 'a plug-in sees the whole picture, margins included'),
}
# Effects of ``fxStack`` that look different on a padded picture: their lengths, middles or noise are
# taken from the whole picture, they paint the margins, or (contrast) they average over it.
SIZED_PRESETS = frozenset((
    'gaussian_blur', 'box_blur', 'sharpen', 'bloom', 'mosaic', 'vignette', 'tilt_shift', 'halftone', 'pencil',
    'chromatic_lens', 'fish_eye', 'bulge', 'pinch', 'mirror_tiles', 'contrast', 'jlitch', 'digital_glitch', 'datamosh',
    'pixel_sort', 'rgb_split', 'vhs', 'crt', 'tracking', 'interlace', 'jpeg_glitch', 'elastic_bounce', 'impact_pop',
    'impact_shake', 'motion_tween', 'slow_zoom', 'pendulum', 'film_jitter', 'wave_warp', 'heat_haze', 'ripple',
    'rolling_shutter', 'light_leak_fx', 'rays_fx', 'text_grow', 'kinetic_growth', 'elastic_pop', 'text_morph',
    'physics_3d', 'particular', 'furikake', 'solid_color', 'gradient_color', 'portrait_blur', 'turbulent_displace',
    'wave_warp_pro', 'echo_trail', 'lens_distortion', 'radial_blur_fx', 'zoom_blur_fx', 'directional_blur_fx',
    'glow_pro', 'edge_glow', 'zoom_mosaic', 'rgb_jitter', 'old_film'))
SIZED_TOOLS = frozenset(('skin', 'object', 'radial', 'gradient', 'diffusion', 'bloom', 'anamorphic', 'vignette',
                         'halation', 'clarity', 'leak', 'grain'))


@dataclass(frozen=True)
class Padding:
    """Pixels of transparent margin around a picture of ``width`` x ``height``."""
    width: int
    height: int
    left: int
    top: int
    right: int
    bottom: int

    @property
    def size(self):
        """(width, height) of the padded picture."""
        return self.left+self.width+self.right, self.top+self.height+self.bottom

    @cached_property
    def shown(self):
        """The size the app works with: a still longer than ``STILL_IMAGE_MAX_SIDE`` is made smaller on import."""
        from ..media.animated_gif import STILL_IMAGE_MAX_SIDE
        if max(self.size) <= STILL_IMAGE_MAX_SIDE:
            return self.size
        sheet = Image.new('1', self.size)
        sheet.thumbnail((STILL_IMAGE_MAX_SIDE, STILL_IMAGE_MAX_SIDE))       # the import's own rounding
        return sheet.size

    def x(self, u):
        """Where the place ``u`` across the picture (0..1) is across the padded one."""
        return (self.left+u*self.width)/self.size[0]

    def y(self, v):
        return (self.top+v*self.height)/self.size[1]


def even(width, height, margin=.25):
    """The margins ``puppet.document.new_document`` lays around a picture: its stage is this rectangle."""
    wide, high = round(width*margin), round(height*margin)
    return Padding(width, height, wide, high, wide, high)


class CannotPad(ValueError):
    """``code`` 'scale': a scale or a scale key would pass the limit of 20. The caller words it."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def padded(transform, effects, pad, canvas):
    """(transform, effects) that show the padded picture where the picture was.

    ``canvas`` is (width, height); only its shape matters. An adjustment layer is the canvas whatever
    its media is, so nothing changes there."""
    values, effects = _values(transform), dict(effects or {})
    if is_adjustment(effects):
        return VideoTransform(**values), effects
    factors, anchor, crop = _placed(values, effects.get(layer_crop.KEY), pad, canvas)
    if _largest(values, effects, factors) > MOST*(1+1e-9):
        raise CannotPad('scale')
    effects.pop(layer_crop.KEY, None)
    if crop is not None:
        effects[layer_crop.KEY] = crop
    curves = effects.get(MOTION)
    if isinstance(curves, dict) and any(curves.get(name) for name, _side in _SIDES):
        effects[MOTION] = dict(curves, **{name: [[row[0], _scale(row[1])*factors[side], *row[2:]] for row in curves[name]]
                                          for name, side in _SIDES if curves.get(name)})
    if _poses(effects):
        effects[PIP] = [dict(row, **{name: _scale(row.get(name, 1.))*factors[side] for name, side in _SIDES})
                        if isinstance(row, dict) else row for row in effects[PIP]]
    if isinstance(effects.get('redactions'), (list, tuple)):
        effects['redactions'] = [part for box in effects['redactions'] for part in _redaction(box, pad)]
    if effects.get(object_masks.EFFECT_KEY):
        effects[object_masks.EFFECT_KEY] = _masks(effects[object_masks.EFFECT_KEY], pad)
    scales = {name: _scale(values.get(name, 1.))*factors[side] for name, side in _SIDES}
    return VideoTransform(**dict(values, **scales, anchor_x=anchor[0], anchor_y=anchor[1])), effects


def padded_child(effects, parent_clip_id, pad, canvas, parent_transform, parent_effects, *, leads_to=''):
    """The effects of a clip whose parent's picture gets the margins; ``parent_*`` are the values before.

    A child is moved by its parent's pose now against the pose at the moment of binding. Both have to
    describe the same picture, so the stored one (``rest``) is rewritten like the parent itself.
    ``effects`` come back as they are when the clip does not hang on ``parent_clip_id``.

    ``leads_to`` is the clip ``parenting.Family`` finds at the end of the link, when that is not the
    one the link names (a mask that was cut out to a layer of its own)."""
    link = effects.get(parenting.KEY) if effects else None
    ref = parenting.ref_of(link)
    if ref is None or (leads_to or ref['clip_id']) != parent_clip_id or is_adjustment(parent_effects):
        return effects
    given = ref['rest']
    pose = {**_values(parent_transform), **GEOMETRY, **given['transform']}
    factors, anchor, crop = _placed(pose, given.get('crop'), pad, canvas)
    rest = dict(link['rest']) if isinstance(link.get('rest'), dict) else {}
    rest['transform'] = dict(given['transform'], anchor_x=anchor[0], anchor_y=anchor[1],
                             **{name: max(LEAST, pose[name])*factors[side] for name, side in _SIDES})
    rest.pop('crop', None)
    if crop is not None:
        rest['crop'] = crop
    if 'anchor' in given:
        x, y, size = given['anchor']
        wide, high = pad.size
        rest['anchor'] = [pad.x(x), pad.y(y), size*math.sqrt(pad.width*pad.height/(wide*high))]
    return dict(effects, **{parenting.KEY: dict(link, rest=rest)})


def _values(transform):
    return dict(transform) if isinstance(transform, dict) else dict(vars(transform))


# ---- where the picture is

def _scale(value):
    """A stored scale as the painters read it."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 1.
    return max(LEAST, min(MOST, value)) if math.isfinite(value) else 1.


def _placed(values, crop, pad, canvas):
    """((factor for scale_x, for scale_y), (anchor_x, anchor_y), crop) of the padded picture."""
    fit = dict(fit_mode=values.get('fit_mode') or 'contain')
    converted = _crop(crop, pad)
    before = picture_box(*canvas, fit, {layer_crop.KEY: crop}, pad.width, pad.height)
    after = picture_box(*canvas, fit, {layer_crop.KEY: converted}, *pad.shown)
    factors = tuple(before[2+side]*pad.size[side]/(pad.width, pad.height)[side]/after[2+side] for side in (0, 1))
    old, new = layer_crop.of({layer_crop.KEY: crop}), layer_crop.of({layer_crop.KEY: converted})
    anchor = []
    for side, name, along in ((0, 'anchor_x', pad.x), (1, 'anchor_y', pad.y)):
        stored = place = max(0., min(1., float(values.get(name, .5))))
        if old is not None and old.zoom:        # there it is a place of what the crop leaves
            place = (old.left, old.top)[side]+place*old.span[side]
        place = along(place)
        if new is not None and new.zoom:
            place = (place-(new.left, new.top)[side])/(new.span[side] or 1.)
            place = stored if abs(place-stored) < 1e-9 else max(0., min(1., place))
        anchor.append(place)
    return tuple(1. if abs(factor-1) < 1e-9 else factor for factor in factors), tuple(anchor), converted


def _poses(effects):
    rows = effects.get(PIP)
    return sorted((row for row in rows if isinstance(row, dict)), key=lambda row: row.get('source_ms') or 0) \
        if isinstance(rows, (list, tuple)) else []


def _largest(values, effects, factors):
    """The largest scale the padded picture needs at any time, overshoots included."""
    curves = effects[MOTION] if isinstance(effects.get(MOTION), dict) else {}
    shake = keyframe_modifiers.modifiers_of(effects).get('scale') or {}
    wiggle = 1+shake['amplitude'] if shake.get('kind') == 'wiggle' else 1.
    largest = 0.
    for name, side in _SIDES:
        rows, poses = curves.get(name) or (), [_scale(row.get(name, 1.)) for row in _poses(effects)]
        found = [_scale(values.get(name, 1.)), *(_scale(row[1]) for row in rows), *poses]
        found += [first+_SPRING*(second-first) for first, second in zip(poses, poses[1:])]
        found += [pose[name] for pose in _between(values, effects, rows)]
        largest = max(largest, max(found)*factors[side]*wiggle)
    return largest


def _between(values, effects, rows):
    """Poses between and after the keys, where a curve or a modifier may pass them."""
    held = {name: effects[name] for name in (MOTION, keyframe_modifiers.KEY) if effects.get(name)}
    if len(rows) < 2 or not (keyframe_modifiers.KEY in held or any(str(row[2]).startswith('bezier') for row in rows)):
        return
    stamps = [first[0]+(last[0]-first[0])*step/24 for first, last in zip(rows, rows[1:]) for step in range(1, 24)]
    stamps += [rows[-1][0]+20*step for step in range(1, 150)]       # an elastic arrival has died down in three seconds
    for stamp in stamps:
        yield sampled_transform({**GEOMETRY, **values}, held, stamp)


# ---- crop

def _crop(raw, pad):
    """The crop of the padded picture, or None. Past an edge that is not cut there is nothing to see, so
    it stays 0 unless the shape or 铺满画布 is measured from it."""
    value = layer_crop.stored(raw) if raw else None
    if value is None:
        return None
    old = layer_crop.of({layer_crop.KEY: raw})
    cut = {name: value[name] > 0 for name in layer_crop.EDGES}
    every = dict(left=100*pad.x(value['left']/100), right=100*(pad.right+value['right']/100*pad.width)/pad.size[0],
                 top=100*pad.y(value['top']/100), bottom=100*(pad.bottom+value['bottom']/100*pad.height)/pad.size[1])
    # A soft crop would also soften a side that was not cut, so such a side stays 0 even with 铺满. The
    # canvas is then filled by more than before, which the scale makes up for (``_placed``).
    filled = value['zoom_to_fill'] and (not old.feather or all(cut.values()))
    new = dict(value, **(every if filled or old.shaped else {name: every[name] for name in layer_crop.EDGES if cut[name]}))
    if old.shape == 'pen':
        contour = _open_at_the_border(old.path, pad, old.invert) if old.feather else None
        new['path'] = contour or [[pad.y(place) if index % 2 else pad.x(place) for index, place in enumerate(knot)] for knot in old.path]
        new = layer_crop.normalized(new)        # the edges follow from the path
    kept = layer_crop.of({layer_crop.KEY: new})
    if old.feather and kept is not None:
        new['feather'] = min(100., value['feather']*_shorter(old.outline, pad.width, pad.height)/max(1e-9, _shorter(kept.outline, *pad.size)))
    return layer_crop.stored(new)


def _shorter(box, width, height):
    """The length the soft edge is a part of."""
    return min((box[2]-box[0])*width, (box[3]-box[1])*height)


def _open_at_the_border(path, pad, invert):
    """The knots of a soft pen contour that leaves the old border as hard as it was, or None when it never gets there.

    A picture's own border is never softened. With margins around it the old border is an ordinary place
    inside the picture, so where the contour runs along it or past it, it now goes straight out to the new
    border instead, around corners where needed. Inside the old picture the contour holds what it held,
    and no place it leaves out in the margin is nearer to the picture than one it leaves out inside.
    """
    reach = 0. if invert else .5        # a pixel covered by half counts as held
    box = low, top, right, bottom = reach/pad.width, reach/pad.height, 1-reach/pad.width, 1-reach/pad.height
    slack = -1e-9 if invert else 1e-9

    pieces = []                         # (part of the contour, whether it is at or past the border)
    for start, end in zip(path, (*path[1:], path[0])):
        curve = np.array([start[:2], start[4:6], end[2:4], end[:2]], dtype=np.float64)
        cuts = sorted({0., 1., *_crossings(curve, box)})
        for part in (_part(curve, first, last) for first, last in zip(cuts, cuts[1:])):
            x, y = _at(part, .5)
            pieces.append((part, bool(x < low+slack or x > right-slack or y < top+slack or y > bottom-slack)))
    if not any(past for _part_, past in pieces):
        return None

    def along(point):
        """Where the nearest point of the border is on the way around it: 0..4 clockwise from the top left corner."""
        x, y = min(right, max(low, point[0])), min(bottom, max(top, point[1]))
        side = min((y-top, 0), (right-x, 1), (bottom-y, 2), (x-low, 3))[1]
        return side+((x-low)/(right-low), (y-top)/(bottom-top), (right-x)/(right-low), (bottom-y)/(bottom-top))[side]

    def travelled(parts):
        places = [along(_at(part, step/8)) for part in parts for step in range(9)]
        return sum((after-before+2) % 4-2 for before, after in zip(places, places[1:]))

    corners = ((0., 0.), (1., 0.), (1., 1.), (0., 1.))      # of the padded picture
    if all(past for _part_, past in pieces):
        return [list(crop_shape.knot(*corner)) for corner in corners] if abs(travelled([part for part, _past in pieces])) > 2 else None

    def sheet(point):
        return np.array((pad.x(point[0]), pad.y(point[1])))

    def detour(parts):
        """Straight lines: out to the new border, along it, back in."""
        begin, way = along(parts[0][0]), travelled(parts)
        end = begin+way
        sides = (math.floor(begin+1e-9), math.ceil(end-1e-9)-1) if way > 1e-9 else (math.ceil(begin-1e-9)-1, math.floor(end+1e-9)) \
            if way < -1e-9 else (math.floor(begin), math.floor(begin))
        outer = []
        for point, side in zip((sheet(parts[0][0]), sheet(parts[-1][3])), sides):
            x, y = point
            outer.append(np.array(((x, 0.), (1., y), (x, 1.), (0., y))[side % 4]))
        near, far = sorted((begin, end))
        turns = [np.array(corners[number % 4]) for number in range(math.ceil(near+1e-9), math.ceil(far-1e-9))]
        stops = [sheet(parts[0][0]), outer[0], *(turns if way >= 0 else turns[::-1]), outer[1], sheet(parts[-1][3])]
        return [np.array((here, here, there, there)) for here, there in zip(stops, stops[1:]) if np.abs(here-there).max() > 1e-7]

    first = next(index for index, (_part_, past) in enumerate(pieces) if not past and pieces[index-1][1])
    curves, run = [], []
    for part, past in (*pieces[first:], *pieces[:first], (None, False)):
        if past:
            run.append(part)
            continue
        if run:
            curves += detour(run)
            run = []
        if part is not None:
            curves.append(np.array([sheet(point) for point in part]))
    if len(curves) > crop_shape.MOST_KNOTS:
        return None
    return [[*curve[0], *before[2], *curve[1]] for before, curve in zip((curves[-1], *curves), curves)]


def _at(curve, t):
    return (1-t)**3*curve[0]+3*(1-t)**2*t*curve[1]+3*(1-t)*t**2*curve[2]+t**3*curve[3]


def _part(curve, first, last):
    """The stretch of a cubic between two of its parameters, as a cubic."""
    def blossom(*stamps):
        points = curve
        for t in stamps:
            points = points[:-1]+(points[1:]-points[:-1])*t
        return points[0]
    return np.array((blossom(first, first, first), blossom(first, first, last), blossom(first, last, last), blossom(last, last, last)))


def _crossings(curve, box):
    """Parameters at which a cubic meets the lines of a box's four sides."""
    for axis in (0, 1):
        a, b, c, d = curve[:, axis]
        for line in (box[axis], box[axis+2]):
            for root in np.roots(np.trim_zeros(np.array((d-3*c+3*b-a, 3*(a-2*b+c), 3*(b-a), a-line)), 'f')):
                if abs(root.imag) < 1e-9 and 1e-6 < root.real < 1-1e-6:
                    yield float(root.real)


# ---- mosaics

def _nearest(size, pad, strength, steps):
    """The step whose size (cells, blur) on the padded picture is nearest to what ``strength`` gave on the picture."""
    wanted = size(strength, pad.width, pad.height)*pad.shown[0]/pad.size[0]
    return min(steps, key=lambda step: (abs(size(step, *pad.shown)-wanted), abs(step-strength)))


def _redaction(item, pad):
    """The box on the padded picture; several when a solid one leaves the picture on its way."""
    box = redaction.normalize_redaction(item)
    if box is None:
        return [item]
    if not item.get('id'):
        del box['id']                   # it was made up just now
    size = {'pixelate': redaction.pixel_block, 'blur': redaction.blur_radius}.get(box['kind'])
    if size is not None:
        box['strength'] = _nearest(size, pad, box['strength'], range(1, 101))

    def moved(rows):
        return [dict(t=row['t'], x=round(pad.x(row['x']), 6), y=round(pad.y(row['y']), 6), w=round(row['w']*pad.width/pad.size[0], 6),
                     h=round(row['h']*pad.height/pad.size[1], 6)) for row in rows]

    # Cells and blur change colours only, so the margin stays transparent under them.
    runs = _inside(box) if box['kind'] == 'solid' else [(box['start_ms'], box['end_ms'], box['keyframes'])]
    if not runs:
        return [dict(box, enabled=False, keyframes=moved(box['keyframes']))]
    return [dict(box, **({'id': f"{box['id']}-{number}"} if number > 1 and 'id' in box else {}),
                 start_ms=start, end_ms=end, keyframes=moved(rows)) for number, (start, end, rows) in enumerate(runs, 1)]


def _inside(box):
    """[(start, end, keyframes)]: a solid box cut to the picture, one entry for each stretch in which some of it shows.

    It also paints transparent pixels, so what reached past the old picture would show on the margin.
    A side that crosses the border gets keys in the milliseconds before and after."""
    frames = box['keyframes']
    if all(row['x'] >= 0 and row['y'] >= 0 and row['x']+row['w'] <= 1 and row['y']+row['h'] <= 1 for row in frames):
        return [(box['start_ms'], box['end_ms'], frames)]
    stamps = {row['t'] for row in frames}
    for first, last in zip(frames, frames[1:]):
        for place, length in (('x', 'w'), ('y', 'h')):
            for before, after in ((first[place], last[place]), (first[place]+first[length], last[place]+last[length])):
                for border in (0., 1.):
                    if (before-border)*(after-border) < 0:
                        stamp = first['t']+(last['t']-first['t'])*(border-before)/(after-before)
                        stamps |= {math.floor(stamp), math.ceil(stamp)}
    whole, shown = dict(box, start_ms=frames[0]['t'], end_ms=frames[-1]['t']+1), []
    for stamp in sorted(stamps):
        x, y, wide, high = redaction.rect_at(whole, stamp)
        left, top, right, bottom = (min(1., max(0., side)) for side in (x, y, x+wide, y+high))
        shown.append(dict(t=stamp, x=left, y=top, w=right-left, h=bottom-top))
    runs, rows = [], []
    for index, row in enumerate((*shown, None)):
        seen = row is not None and min(row['w'], row['h']) > 1e-6
        if rows and not seen:           # the key at which nothing is left of it ends the stretch
            first = box['start_ms'] if rows[0]['t'] == frames[0]['t'] else rows[0]['t']
            runs.append((first, box['end_ms'], rows) if row is None else (first, row['t'], [*rows, row]))
            rows = []
        if seen:
            if not rows and index:
                rows.append(shown[index-1])
            rows.append(row)
    return runs


# ---- object masks

def _masks(records, pad):
    """The masks on the padded picture.

    Every use keeps the transparency a pixel has, so an inverted mask, which also covers the margin,
    needs no more than its outline moved. Outlines are not cut at the old border: a clip that hangs on
    a mask follows the middle and the size of its outline."""
    share = pad.shown[0]/pad.size[0]
    packed, found = {}, []
    for record in records:
        try:
            mask = object_masks.ObjectMask.from_dict(record)
        except (AttributeError, KeyError, TypeError, ValueError):
            found.append(record)
            continue
        new = dict(record, keys=[_mask_key(key, pad, packed) for key in record['keys']])
        if share != 1:                  # these are pixels of the picture
            new.update(feather=mask.feather*share, expand=round(mask.expand*share))
        if mask.use in ('mosaic', 'blur'):
            new['strength'] = _nearest(lambda step, *size, use=mask.use: object_masks.effect_size(size, step, use), pad, mask.strength, range(1, 65))
        found.append(new)
    return found


def _mask_key(key, pad, packed):
    shape = key['shape']
    if shape['kind'] == 'bitmap':
        shape = _bitmap(object_masks.Shape.from_dict(shape), pad, packed).to_dict()
    elif shape['kind'] == 'pen':
        shape = dict(shape, coords=[_outline(knot, pad) for knot in shape['coords']])
    else:
        shape = dict(shape, coords=_outline(shape['coords'], pad))
    new = dict(key, shape=shape)
    if key.get('prompts') is not None:
        box = key['prompts'].get('box')
        new['prompts'] = dict(key['prompts'], box=None if box is None else _outline(box, pad),
                              points=[[pad.x(x), pad.y(y), sign] for x, y, sign in key['prompts']['points']])
    return new


def _outline(values, pad):
    """x, y, x, y, … of an outline. The painter rounds a side that is exactly in the middle of a pixel to
    one neighbour, so the last bit of a number must not push it over to the other."""
    found = []
    for index, value in enumerate(values):
        margin, length, whole = (pad.top, pad.height, pad.size[1]) if index % 2 else (pad.left, pad.width, pad.size[0])
        place = margin+float(value)*length
        part = place/whole
        while part*whole > place:
            part = math.nextafter(part, -math.inf)
        found.append(part)
    return found


def _bitmap(shape, pad, packed):
    """A painted or tracked mask. Its pixels stay as they are when the margins are whole pixels of its own
    size, which may be smaller than the picture's; otherwise it is enlarged as the painter would do it."""
    (wide, high), (left, top, right, bottom) = shape.size, shape.crop
    size = wide*pad.size[0]/pad.width, high*pad.size[1]/pad.height
    margin = pad.left*wide/pad.width, pad.top*high/pad.height
    if all(number == int(number) for number in (*size, *margin)) and size[0]*size[1] <= object_masks.MAX_PIXELS:
        across, down = map(int, margin)
        return replace(shape, size=tuple(map(int, size)),
                       crop=(left+across, top+down, right+across, bottom+down) if shape.data else shape.crop)
    if not shape.data:
        return replace(shape, size=pad.shown)

    def place(x, y):
        return round(pad.x(x/wide)*pad.shown[0]), round(pad.y(y/high)*pad.shown[1])
    x, y = place(left, top)
    # Keys with the same pixels at other places keep having the same: between such keys the mask only moves.
    name = shape.data, right-left, bottom-top
    if name not in packed:
        end_x, end_y = place(right, bottom)
        extent = max(1, end_x-x), max(1, end_y-y)
        pixels = object_masks._alpha_crop(shape).resize(extent, Image.Resampling.BILINEAR)
        packed[name] = extent, base64.b64encode(zlib.compress(pixels.tobytes(), 3)).decode('ascii')
    (wide, high), data = packed[name]
    x, y = max(0, min(x, pad.shown[0]-wide)), max(0, min(y, pad.shown[1]-high))
    return replace(shape, size=pad.shown, crop=(x, y, x+wide, y+high), data=data)
