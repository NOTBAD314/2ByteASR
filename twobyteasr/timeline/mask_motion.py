"""Bake tracked outlines into ordinary, editable 2D transform keys."""
import math

from . import parenting
from .clip_time_mapper import source_to_project
from .layer_placement import placement, point, then
from .object_masks import _alpha_crop, _shape_bounds
from .video_keyframes import sampled_transform


def _measure(shape, matrix, rotation):
    """Area scale and major axis. Near-circular outlines have no reliable angle."""
    left, top, right, bottom = _shape_bounds(shape)
    if right <= left or bottom <= top:
        return None
    a, b, c, d, _, _ = matrix
    area = (right-left)*(bottom-top)
    theta = None
    if rotation and shape.kind in ("bitmap", "pen"):
        import numpy as np
        if shape.kind == "bitmap":
            image = _alpha_crop(shape)
            if image is None:
                return None
            # Bound the moment calculation even on a 4K alpha crop.
            from PIL import Image
            image = image.copy()
            image.thumbnail((112, 112), Image.Resampling.BOX)
            weights = np.asarray(image, dtype=float).ravel()
            if not weights.sum():
                return None

            y, x = np.indices((image.height, image.width), dtype=float)
            x, y = x.ravel()*(right-left)/image.width, y.ravel()*(bottom-top)/image.height
        else:
            x, y = np.asarray(shape.coords)[:, :2].T
            weights = None

        xx, xy, _, yy = np.cov([a*x+c*y, b*x+d*y], aweights=weights, ddof=0).ravel()
        if math.hypot(xx-yy, 2*xy) > .22*(xx+yy):
            theta = math.degrees(math.atan2(2*xy, xx-yy))/2
    elif rotation:
        theta = math.degrees(math.atan2(b, a))
    return math.sqrt(area*abs(a*d-b*c)), theta


def transform_keys(project, clip_id, mask, *, position=True, scale=True, rotation=False):
    """Return absolute timeline start and key lists relative to that start."""
    family = parenting.Family.of(project)
    clip = family.clips[clip_id]
    aspect = parenting.canvas_aspect(project)
    link = family._link(dict(kind="clip", clip_id=clip_id, rest={}))
    parents = family.rig(clip.effects.get(parenting.KEY))
    found = {}
    prev = None
    for key in mask.keys:
        stamp = source_to_project(clip, key.ms)
        if stamp is None or not mask.active_at(key.ms):
            continue
        effects = link["effects"]
        pose = sampled_transform(link["transform"], effects, key.ms)
        matrix = then(placement(aspect, pose, effects, *link["source"]), parenting.carry(parents, stamp, aspect))
        measurement = _measure(key.shape, matrix, rotation)
        if not measurement:
            continue
        size, angle = measurement
        if angle is not None:
            prev = angle if prev is None else prev + (angle-prev+90) % 180 - 90
        l, t, r, b = _shape_bounds(key.shape)
        x, y = point(matrix, (l+r)/2, (t+b)/2)
        found[stamp] = (stamp, x/aspect, y, size, prev)
    rows = list(found.values())
    if len(rows) < 2:
        raise ValueError("片段内至少要有两帧可用的追踪轮廓")
    first = rows[0][0]
    initial = next((r[4] for r in rows if r[4] is not None), 0.)
    rows = [(*r[:4], r[4] if r[4] is not None else initial) for r in rows]
    curves = {}
    for name, index, enabled in (("position_x", 1, position), ("position_y", 2, position),
                                  ("scale_x", 3, scale), ("rotation", 4, rotation)):
        if enabled:
            values = parenting._steadied(rows, index)
            if index == 3:
                values = [max(.01, min(100., v/values[0])) for v in values]
            elif index == 4:
                values = [v-initial for v in values]
            curves[name] = [[row[0]-first, float(v), "linear"] for row, v in zip(rows, values)]
    if scale:
        curves["scale_y"] = [p[:] for p in curves["scale_x"]]
    if not curves:
        raise ValueError("请至少选一项变换")
    return first, curves
