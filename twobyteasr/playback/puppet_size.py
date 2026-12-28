"""How large the exporter asks for a puppet: at the size it is shown, not at its source picture's.

``export_scale`` is worked out once per clip, from the clip and the output alone, so every section of an export asks
for the same size and nothing changes size half way: the largest scale the clip is shown at over its whole span,
times ``MARGIN``, never more than the picture's own size. The layer still stands where the whole picture would
(``picture_size``). Two things ask for more:

- A loop beside another movement of the clip or a parent: the moment at which both are largest can be one in a long
  clip, so at least the size they would have together is asked for (``all_at_once``).
- A canvas background: the one that is blurred from the lowest picture needs its pixels however small the puppet
  itself is shown (``for_background``). Every puppet of the project then keeps that least size; its picture,
  without the margins of its sheet, is 144 pixels across at the default blur, 512 at none. The margins are cut off
  for the background, so they have to be whole pixels (``whole_margins``).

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
import random
from dataclasses import replace
from functools import lru_cache
from heapq import nlargest

from ..media.redaction import active_redactions
from ..timeline import keyframe_modifiers, layer3d, parenting
from ..timeline.video_keyframes import FX, MOTION, sampled_transform
from .canvas_background import soft_size
from .color_grading_engine import LOOKS, NATIVE, SHADER
from .puppet_layer import picture_part
from .video_effects_catalog import CATALOG

MARGIN = 1.25           # drawn this much larger than it is shown, so the painter only ever makes it smaller
WORTH = .9              # from here on at its own size: the exact picture for less than a fifth of the time
KEYS = 128              # of one curve the keys with the largest values are looked at, so a tracked one stays cheap
STEPS = 240             # moments looked at between the ends, whatever the clip's length
BLURRED = 2.            # a blurred canvas background is made from a picture with at least this many times its pixels a side,
SOFTEST = 144           # and at least this many: within 1 of 255 of the whole picture's at every blur (with 72 up to 1.2)
LEAST = 4               # pixels: ``canvas_background`` takes less for an adjustment layer's stand-in and lays nothing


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


@lru_cache(maxsize=1)
def _steps():
    """``STEPS`` shares of a span, one at a fixed random place in each of as many equal parts. Evenly spaced ones would
    meet a loop or a spin whose round fits their distance at the same moment of every round."""
    chance = random.Random(STEPS)
    return tuple((step+chance.random())/STEPS for step in range(STEPS))


def _overshoots(record):
    """Milliseconds after a key at which its physics swings furthest."""
    if record is None:
        return ()
    if record['kind'] == 'elastic':
        return 250/record['frequency'], 750/record['frequency']
    if record['kind'] == 'bounce':
        return (1000*record['elasticity']/record['gravity'],)
    return ()


def _round(points, record):
    """(start, length) in source ms of the stretch of keys that a loop plays again (``keyframe_modifiers.looped``),
    None where nothing repeats."""
    if record is None or record['kind'] != 'loop' or record['mode'] == 'continue' or len(points) < 2:
        return None
    count = int(record['keys'])
    start, end = float(points[0 if count < 2 else -min(count, len(points))][0]), float(points[-1][0])
    return (start, end-start) if end > start else None


def _highest(points):
    """The ``KEYS`` largest keys of a curve."""
    return points if len(points) <= KEYS else nlargest(KEYS, points, key=lambda point: point[1])


def _replayed(points, begun, again, mirrored):
    """Source times after ``begun`` at which the moments of a round (its keys and the quarters between them) come
    first: once each, as every later round repeats them."""
    start, length = again
    keys = sorted({float(point[0])-start for point in _highest([point for point in points if float(point[0]) >= start])})
    phases = keys+[left+(right-left)*share for left, right in zip(keys, keys[1:]) for share in (.25, .5, .75)]
    phases.append(length*.999)          # a round that starts over has left its last key when it reaches it
    turn = length
    if mirrored:
        turn = 2*length
        phases += [turn-phase for phase in phases]
    return [start+phase+max(0, math.floor((begun-start-phase)/turn)+1)*turn for phase in phases]


def _lines(clip) -> list[list[dict]]:
    """What places the clip: itself, then its parents, nearest first (``parenting.Family``'s links). One line for
    each piece of a parent that was cut."""
    transform = clip.get('transform') or {}
    clock = clip['timeline_in_ms'], clip['source_in_ms'], float(clip.get('playback_rate') or 1.)
    own = dict(transform=transform, effects=clip.get('effects') or {}, clock=clock)
    return [[own, *line] for line in parenting.lines((transform.get(parenting.FOLLOW) or ((), 0))[0])]


def moments(clip) -> tuple[list[float], bool]:
    """Project times (ms) at which ``clip`` may be at its largest: its ends, the keys that change its size or a
    parent's, their next replay inside the clip when they loop, the swings of their physics, and a bounded number of
    steps between. A turn counts under a parent: one that is stretched makes the side turned its way longer.
    And whether a loop runs beside another movement: they may be largest together at a moment none of these tells."""
    begin, end = float(clip['timeline_in_ms']), float(clip['timeline_out_ms'])
    taken = {stamp for stamp in parenting.turns(((clip.get('transform') or {}).get(parenting.FOLLOW) or ((), 0))[0]) if begin < stamp < end}
    stamps, moving, beside = {begin, end, *taken}, False, False
    for members in _lines(clip):
        movements, loops = set(), False
        for number, member in enumerate(members):
            timeline_in, source_in, rate = member['clock']
            curves, modifiers = member['effects'].get(MOTION) or {}, keyframe_modifiers.modifiers_of(member['effects'])
            rows = [(group, curves.get(name), modifiers.get(group)) for group in ('scale', 'rotation')[:len(members)]
                    for name in keyframe_modifiers.GROUPS[group]]
            if member.get('anchor'):
                rows.append(('anchor', member['anchor']['size'], None))
            for group, points, physics in rows:
                if physics and physics['kind'] == 'wiggle':
                    movements.add((number, group))
                if not points:
                    continue
                again = _round(points, physics)
                movements.add((number, group, again))
                sources = [float(point[0])+after for point in _highest(points) for after in (0., *_overshoots(physics))]
                if again:
                    loops = True
                    sources += _replayed(points, source_in+(begin-timeline_in)*rate, again, physics['mode'] == 'pingpong')
                stamps.update(timeline_in+(source-source_in)/rate for source in sources)
        moving, beside = moving or bool(movements), beside or (loops and len(movements) > 1)
    if not moving:
        return [begin, *sorted(taken)], False
    kept = sorted(stamp for stamp in stamps if begin <= stamp <= end)
    between = [left+(right-left)*share for left, right in zip(kept, kept[1:]) for share in (.25, .5, .75)]
    return (kept+(between if len(between) <= 3*KEYS else [])+[begin+(end-begin)*share for share in _steps()],
            beside)


def largest_shown(clip, stamps, source_w, source_h, width, height) -> float:
    """The largest ``side_scale`` of the clip at ``stamps`` in an output of ``width`` x ``height``."""
    effects, transform = clip.get('effects') or {}, clip.get('transform') or {}
    rate = float(clip.get('playback_rate') or 1.)
    largest = 0.
    for stamp in stamps:
        source_ms = clip['source_in_ms']+(stamp-clip['timeline_in_ms'])*rate
        placed = parenting.at(sampled_transform(transform, effects, source_ms), stamp)
        largest = max(largest, side_scale(dict(effects=effects, transform=placed), source_w, source_h, width, height))
    return largest


def all_at_once(clip, stamps, source_w, source_h, width, height) -> float:
    """Its ``side_scale`` if every curve of the clip and its parents were at its largest at the same moment, each turn
    at its worst: what it is shown at whenever the loops meet, and no less than at any other moment."""
    return max(_at_its_worst(line, stamps, source_w, source_h, width, height) for line in _lines(clip))


def _at_its_worst(members, stamps, source_w, source_h, width, height) -> float:
    held, turning = [], []
    for member in members:
        timeline_in, source_in, rate = member['clock']
        sources = [source_in+(stamp-timeline_in)*rate for stamp in stamps]
        poses = [sampled_transform(member['transform'], member['effects'], source_ms) for source_ms in sources]
        pose = dict(member['transform'], **{name: max(float(row.get(name, 1.)) for row in poses)
                                            for name in keyframe_modifiers.GROUPS['scale']})
        still = {name: value for name, value in member['effects'].items() if name not in (MOTION, keyframe_modifiers.KEY)}
        held.append(dict(member, transform=pose, effects=still))
        if member.get('anchor'):
            size = max(parenting.anchor_at(member['anchor'], source_ms)[2] for source_ms in sources)
            held[-1]['anchor'] = dict(x=[[0, 0., 'linear']], y=[[0, 0., 'linear']], size=[[0, size, 'linear']])
        if len({row.get('rotation', 0.) for row in poses}) > 1:
            turning.append(pose)
    own, rig = held[0], held[1:]

    def shown():
        placed = dict(own['transform'], **({parenting.FOLLOW: (rig, 0.)} if rig else {}))
        return side_scale(dict(effects=own['effects'], transform=placed), source_w, source_h, width, height)

    def turned(pose, angle):
        pose['rotation'] = angle
        return shown()
    largest = shown()
    for pose in turning if rig else ():
        largest, angle = max((turned(pose, angle), angle) for angle in range(0, 180, 15))
        pose['rotation'] = angle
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


def for_background(setting, source_w, source_h) -> float:
    """The least a picture may be drawn at that the canvas background (``setting``, None without one) may come from:
    any clip is the lowest one wherever nothing lies under it."""
    if setting is None:
        return 0.
    _left, _top, part_w, part_h = picture_part(source_w, source_h)  # what the background is made from
    if setting['mode'] != 'blur':
        return LEAST/min(part_w, part_h)
    wide, tall = soft_size(part_w, part_h, setting['blur'])
    return max(max(BLURRED*wide, SOFTEST)/part_w, max(BLURRED*tall, SOFTEST)/part_h)


def whole_margins(scale, source_w, source_h) -> float:
    """The next scale from ``scale`` on at which the sheet's margins, a sixth of it a side, are whole pixels. A rim of
    margin and picture mixed would be a dark edge of the background, and without it the background would stand off.
    A two thousandth of a side may be missing, or a sheet that is nearly square would go on to its full size."""
    for wide in range(6*math.ceil(source_w*scale/6), source_w, 6):
        tall = round(source_h*wide/source_w)
        if abs(tall-6*round(tall/6)) <= 6*tall/2000:
            return wide/source_w
    return 1.


def export_scale(clip, source_w, source_h, width, height, background=None) -> float:
    """How much of its picture's size the exporter asks of a clip's puppet, one value for the whole clip.
    ``background``: the setting of the canvas background that is laid under the lowest layer."""
    if keeps_full_size(clip):
        return 1.
    stamps, loops_meet = moments(clip)
    frame = source_w, source_h, width, height
    scale = max(MARGIN*largest_shown(clip, stamps, *frame), for_background(background, source_w, source_h))
    if loops_meet:
        scale = max(scale, all_at_once(clip, stamps, *frame))
    if scale < WORTH and background is not None and background['mode'] == 'blur':
        scale = whole_margins(scale, source_w, source_h)
    return scale if scale < WORTH else 1.
