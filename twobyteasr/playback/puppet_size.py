"""How large the exporter asks for a puppet: at the size it is shown, not at its source picture's.

``export_scale`` is worked out once per clip, from the clip alone, so every section of an export asks for the
same size and nothing changes size half way: the largest scale the clip is shown at over its whole span, times
``MARGIN``, never more than the picture's own size. The layer still stands where the whole picture would
(``picture_size``).

A clip keeps its picture's own size (``keeps_full_size``) when something after the puppet counts in the
picture's pixels, or enlarges it beyond the layer's own geometry. Measured on 2026-12-11 with a checked figure
on a 1920 x 1080 canvas, the smaller request against the whole one, as the mean difference (of 255) over the
picture's own rectangle: 2000 pixels shown on 1080 lines (plain: 0.16) / 3000 on 400 (plain: 0.73). Allowed is
what stays within 1 and 2:

    smaller     object masks of every use, with feather and growth   0.09-0.29 / 0.35-0.78   (``mask_at``)
                redactions: solid, blur                              0.10-0.16 / 0.29-0.59
                chroma key, crops (soft and shaped), blend modes     0.01-0.16 / 0.04-0.73
                colour grade; colour effects of the stack            0.07-0.28 / 0.31-1.22
                Looks, except the two below                          0.07-0.38 / 0.33-1.52
    own size    redactions: pixelate                                 1.03 / 1.22, other blocks altogether
                the stack's other effects (jlitch, vhs, crt, grain, halftone, sharpen, ...): up to 14 / 12;
                a few would pass (blurs, vignette), but most count in pixels or enlarge the picture
                the Looks' film grain                                0.40 / 2.51
    not measured, so own size: the Looks' object mask (feathered in pixels), custom shaders and filter
                plug-ins, transition looks (they move and enlarge the picture), 3D layers (a camera decides
                their size)

Imported only when a puppet is exported or its masks are drawn smaller; a project without puppets never loads it.
"""
from __future__ import annotations

import math
from dataclasses import replace
from heapq import nlargest

from ..media.redaction import active_redactions
from ..timeline import keyframe_modifiers, layer3d, parenting
from ..timeline.video_keyframes import FX, MOTION, sampled_transform
from .color_grading_engine import LOOKS, NATIVE, SHADER
from .video_effects_catalog import CATALOG

MARGIN = 1.25           # drawn this much larger than it is shown, so the painter only ever makes it smaller
WORTH = .9              # from here on at its own size: the exact picture for less than a fifth of the time
KEYS = 128              # of one curve the keys with the largest values are looked at, so a tracked one stays cheap
STEPS = 240             # moments looked at between the ends, whatever the clip's length
_SCALE = ('scale_x', 'scale_y')


def mask_at(mask, ratio: float):
    """``mask`` for a picture ``ratio`` times the size it was set on: its feather and its growth are counted in
    the picture's pixels (``timeline/object_masks.ObjectMask``)."""
    if not (mask.feather or mask.expand):
        return mask
    return replace(mask, feather=mask.feather*ratio, expand=round(mask.expand*ratio))


# ---------------------------------------------------------------- the size shown

def side_scale(layer, source_w, source_h, width, height) -> float:
    """Output pixels per pixel of the layer's picture along the direction it is enlarged most: its own scale,
    fit, crop zoom and its parents', as ``layer_geometry`` places it."""
    from .video_compositor import layer_geometry
    local, matrix = layer_geometry(width, height, layer, source_w, source_h)
    wide, high = local.width()/source_w, local.height()/source_h
    a, b, c, d = matrix.m11()*wide, matrix.m12()*wide, matrix.m21()*high, matrix.m22()*high
    total, area = a*a+b*b+c*c+d*d, a*d-b*c
    return math.sqrt((total+math.sqrt(max(0., total*total-4*area*area)))/2)


def _overshoots(record):
    """Milliseconds after a key at which its physics swings furthest."""
    if record is None:
        return ()
    if record['kind'] == 'elastic':
        return 250/record['frequency'], 750/record['frequency']
    if record['kind'] == 'bounce':
        return (1000*record['elasticity']/record['gravity'],)
    return ()


def moments(clip) -> list[float]:
    """Project times (ms) at which ``clip`` may be at its largest: its ends, the keys that change its size or a
    parent's, the swings of their physics, and a bounded number of steps between."""
    begin, end = float(clip['timeline_in_ms']), float(clip['timeline_out_ms'])
    effects = clip.get('effects') or {}
    own = (clip['timeline_in_ms'], clip['source_in_ms'], float(clip.get('playback_rate') or 1.)), effects, None
    rig = ((clip.get('transform') or {}).get(parenting.FOLLOW) or ((), 0))[0]
    stamps, moving = {begin, end}, False
    for (timeline_in, source_in, rate), values, anchor in (own, *((link['clock'], link['effects'], link.get('anchor'))
                                                                  for link in rig)):
        curves = values.get(MOTION) or {}
        physics = keyframe_modifiers.modifiers_of(values).get('scale')
        rows = [curves[name] for name in _SCALE if curves.get(name)]
        moving |= bool(rows or physics or anchor or values is not effects and curves)
        rows += [anchor['size']] if anchor else []
        for points in rows:
            chosen = points if len(points) <= KEYS else nlargest(KEYS, points, key=lambda point: point[1])
            for point in chosen:
                for after in (0., *_overshoots(physics)):
                    stamps.add(timeline_in+(float(point[0])+after-source_in)/rate)
    if not moving:
        return [begin]
    kept = sorted(stamp for stamp in stamps if begin <= stamp <= end)
    between = [left+(right-left)*share for left, right in zip(kept, kept[1:]) for share in (.25, .5, .75)]
    return kept+(between if len(between) <= 3*KEYS else [])+[begin+(end-begin)*step/STEPS for step in range(1, STEPS)]


def largest_shown(clip, source_w, source_h, width, height) -> float:
    """The largest ``side_scale`` of the clip over its whole span in an output of ``width`` x ``height``: the
    answer depends on the clip alone, never on the part of it an export segment covers."""
    effects, transform = clip.get('effects') or {}, clip.get('transform') or {}
    rate = float(clip.get('playback_rate') or 1.)
    largest = 0.
    for stamp in moments(clip):
        source_ms = clip['source_in_ms']+(stamp-clip['timeline_in_ms'])*rate
        placed = parenting.at(sampled_transform(transform, effects, source_ms), stamp)
        largest = max(largest, side_scale(dict(effects=effects, transform=placed), source_w, source_h, width, height))
    return largest


def keeps_full_size(clip) -> bool:
    """Whether the clip has something that needs the picture's own pixels (see the module's text)."""
    effects = clip.get('effects') or {}
    if (layer3d.enabled(effects) or effects.get(SHADER) or effects.get(NATIVE)
            or any(envelope.get('curve') == 'look' for envelope in clip.get('envelopes') or ())
            or any(box.get('kind') == 'pixelate' for box in active_redactions(effects))):
        return True
    for entry in effects.get(FX) or ():
        preset = CATALOG.get(entry.get('id'))
        if entry.get('enabled', True) and preset is not None and preset.family != 'color':
            return True
    look = effects.get(LOOKS) or {}
    tools = look.get('tools') or {}
    return look.get('on', True) is not False and any(
        name in tools and tools[name].get('on', True) is not False for name in ('grain', 'object'))


def export_scale(clip, source_w, source_h, width, height) -> float:
    """How much of its picture's size the exporter asks of a clip's puppet, one value for the whole clip."""
    if keeps_full_size(clip):
        return 1.
    scale = MARGIN*largest_shown(clip, source_w, source_h, width, height)
    return scale if scale < WORTH else 1.
