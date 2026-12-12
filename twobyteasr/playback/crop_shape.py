"""Crop shapes other than the plain rectangle: an ellipse or a pen path, kept or cut out (2026-12-10).

User: 边缘羽化 should also come as a circle or a pen path one draws, not only a box.
``clip.effects['crop']`` gains three optional keys, read by ``layer_crop``:

* ``shape``: ``'ellipse'`` (inside the box of the four edges) or ``'pen'``; absent is the rectangle;
* ``path``: the pen's closed contour, ``[x, y, in_x, in_y, out_x, out_y]`` per point in fractions
  of the picture, handles absolute (as the object masks' pen). The four edges then hold the
  contour's bounding box, so 铺满画布, the selection box and the anchor work as before;
* ``invert``: True keeps what lies outside the shape.

Like the rectangle, a shape only lowers alpha at the picture's own pixels, in every painter: the
paused monitor, the playback thread (whose picture then goes to Direct3D 11 effects or the 3D
composer as it is), the colour snapshot and the export. The mask is a pure function of the crop
and the picture's size and is kept for the next frame.

Feather goes from the outline into what stays (inwards, or outwards from a hole) over feather ×
half the shorter side of the shape's box, the rectangle's own measure. The picture's border is
never softened: only a cut edge is.

While the crop is dragged (``layer_crop.DRAFT``, preview only) a feathered shape is worked out on a
picture 2–3 times smaller and enlarged: about a quarter of the work, an edge a pixel or two softer.
What is written on release, and so every export, takes the exact mask (2026-12-10, user: a drag
must stay smooth).
"""
from __future__ import annotations

from functools import lru_cache
import math

import numpy as np

GHOST = 77             # alpha left outside the shape while it is edited on the canvas (30 %)
MOST_KNOTS = 512
KAPPA = .5522847498     # cubic handles of a quarter circle
_REACH = 2.             # how far outside the picture a point or handle may lie (fractions)


def _number(value, low, high):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('not a number')
    return round(min(high, max(low, number)), 5)


def clean_path(raw):
    """The knots of a stored path made safe; malformed knots are dropped, never raised."""
    knots = []
    for item in raw if isinstance(raw, (list, tuple)) else ():
        try:
            values = [float(value) for value in item][:6]
            if len(values) not in (2, 6):
                continue
            x, y = (_number(value, 0., 1.) for value in values[:2])
            handles = [_number(value, -_REACH, 1+_REACH) for value in values[2:]] or [x, y, x, y]     # a corner
        except (TypeError, ValueError):
            continue
        knots.append((x, y, *handles))
        if len(knots) == MOST_KNOTS:
            break
    return tuple(knots)


def _segments(knots, steps=24):
    """Points along each cubic of the closed contour (``steps`` per segment), shape (n*steps, 2)."""
    points = np.asarray(knots, dtype=np.float64)
    after = np.roll(points, -1, axis=0)
    t = np.linspace(0., 1., steps, endpoint=False)[None, :, None]
    p0, p1, p2, p3 = points[:, None, 0:2], points[:, None, 4:6], after[:, None, 2:4], after[:, None, 0:2]
    curve = (1-t)**3*p0 + 3*(1-t)**2*t*p1 + 3*(1-t)*t**2*p2 + t**3*p3
    return curve.reshape(-1, 2)


def path_bounds(knots):
    """(left, top, right, bottom) of the contour itself (not its handles), inside the picture."""
    if not knots:
        return 0., 0., 1., 1.
    points = np.clip(_segments(knots), 0., 1.)
    low, high = points.min(axis=0), points.max(axis=0)
    return float(low[0]), float(low[1]), float(high[0]), float(high[1])


# ---------------------------------------------------------------- knots, for the editor
def knot(x, y):
    return (float(x), float(y)) * 3


def is_corner(item):
    return all(abs(item[i]-item[i % 2]) < 1e-9 for i in range(2, 6))


def cornered(item):
    return knot(item[0], item[1])


def smoothed(knots, index):
    """The knot at ``index`` with handles along the line from its neighbours (a Catmull-Rom tangent)."""
    count = len(knots)
    x, y = knots[index][:2]
    if count < 3:
        return knot(x, y)
    before, after = knots[index-1], knots[(index+1) % count]
    dx, dy = (after[0]-before[0])/6, (after[1]-before[1])/6
    return (x, y, x-dx, y-dy, x+dx, y+dy)


def all_smoothed(knots):
    return tuple(smoothed(knots, index) for index in range(len(knots)))


def ellipse_knots(box):
    """Four knots that draw the ellipse inside ``box`` (left, top, right, bottom)."""
    left, top, right, bottom = box
    cx, cy, rx, ry = (left+right)/2, (top+bottom)/2, (right-left)/2, (bottom-top)/2
    kx, ky = rx*KAPPA, ry*KAPPA
    return ((cx, top, cx-kx, top, cx+kx, top), (right, cy, right, cy-ky, right, cy+ky),
            (cx, bottom, cx+kx, bottom, cx-kx, bottom), (left, cy, left, cy+ky, left, cy-ky))


def rect_knots(box):
    left, top, right, bottom = box
    return tuple(knot(x, y) for x, y in ((left, top), (right, top), (right, bottom), (left, bottom)))


def split(knots, index, t):
    """``knots`` with one more knot on the segment that starts at ``index``, at ``t``; the curve keeps its shape."""
    count = len(knots)
    start, end = knots[index], knots[(index+1) % count]
    p0, p1, p2, p3 = (np.asarray(v, dtype=np.float64) for v in (start[:2], start[4:6], end[2:4], end[:2]))
    a, b, c = p0+(p1-p0)*t, p1+(p2-p1)*t, p2+(p3-p2)*t
    d, e = a+(b-a)*t, b+(c-b)*t
    middle = d+(e-d)*t
    result = list(knots)
    result[index] = (*start[:4], *a)
    result[(index+1) % count] = (*end[:2], *c, *end[4:6])
    result.insert(index+1, (*middle, *d, *e))
    return tuple(tuple(float(v) for v in item) for item in result)


def nearest_on_contour(knots, mapped, point, steps=48):
    """(segment index, t, distance) of the contour point nearest ``point``; ``mapped`` turns an
    (n, 2) array of picture fractions into screen points the same shape."""
    curve = _segments(knots, steps)
    screen = np.asarray(mapped(curve), dtype=np.float64)
    distance = np.hypot(screen[:, 0]-point[0], screen[:, 1]-point[1])
    best = int(distance.argmin())
    return best // steps, (best % steps)/steps, float(distance[best])


# ---------------------------------------------------------------- outline and mask
def outline_path(shape, box, knots, rect):
    """The shape as a QPainterPath where the whole picture covers ``rect`` (a QRectF)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPainterPath
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    x, y, width, height = rect.x(), rect.y(), rect.width(), rect.height()

    def at(u, v):
        return QPointF(x+u*width, y+v*height)
    if shape == 'pen':
        if len(knots) < 2:
            return path
        path.moveTo(at(*knots[0][:2]))
        for start, end in zip(knots, (*knots[1:], knots[0])):
            path.cubicTo(at(*start[4:6]), at(*end[2:4]), at(*end[:2]))
        path.closeSubpath()
        return path
    left, top, right, bottom = box
    area = QRectF(at(left, top), at(right, bottom))
    if shape == 'ellipse':
        path.addEllipse(area)
    else:
        path.addRect(area)
    return path


_CV2 = []


def _cv2():
    """OpenCV when it is installed (requirements-main has it), else None: numpy does the same sums."""
    if not _CV2:
        try:
            import cv2
        except ImportError:
            cv2 = None
        _CV2.append(cv2)
    return _CV2[0]


def _coverage(crop, width, height, region, step=1):
    """Antialiased coverage (0..255) of the shape over ``region`` (x, y, right, bottom) of the picture,
    one value per ``step`` × ``step`` pixels."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter
    x, y, right, bottom = region
    image = QImage(math.ceil((right-x)/step), math.ceil((bottom-y)/step), QImage.Format.Format_Alpha8)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.fillPath(outline_path(crop.shape, crop.outline, crop.path,
                                  QRectF(-x/step, -y/step, width/step, height/step)), QColor(0, 0, 0, 255))
    painter.end()
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width()].copy()


def _distance(inside):
    """Distance of each pixel of ``inside`` (uint8, 1 = in) to the nearest pixel that is out; pixels
    beyond the plane's border count as in, so the picture's own edge is not a cut."""
    cv2 = _cv2()
    if cv2 is not None:
        return cv2.distanceTransform(inside, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    from scipy.ndimage import distance_transform_edt
    if inside.all():
        return np.full(inside.shape, np.inf, np.float32)
    return distance_transform_edt(inside).astype(np.float32)


def _table(values):
    table = np.asarray(values)
    return np.clip(np.rint(table), 0, 255).astype(np.uint8)


_PART = np.arange(256, dtype=np.float64)/255
SMOOTH = _table(_PART*_PART*(3-2*_PART)*255)            # smoothstep, by 1/255 of the ramp
GHOSTED = _table(GHOST+(np.arange(256)*(255-GHOST)+127)//255)


def _soften(kept, reach):
    """``kept`` (0..255) with a smooth ramp over ``reach`` pixels in from where it ends."""
    try:
        distance = _distance((kept >= 128).astype(np.uint8))
    except ImportError:          # neither OpenCV nor SciPy: a hard edge is still the right shape
        return kept
    distance -= .5
    np.maximum(distance, 0., out=distance)
    cv2 = _cv2()
    if cv2 is not None:          # the same sums, a few times faster: round, saturate, look up
        return cv2.min(kept, cv2.LUT(cv2.convertScaleAbs(distance, alpha=255/reach), SMOOTH))
    steps = np.clip(np.rint(distance*(255/reach)), 0, 255).astype(np.uint8)
    return np.minimum(kept, SMOOTH[steps])


def _draft_step(width, height):
    """How much smaller a dragged shape is worked out: 1920 wide by 2, 3840 by 3, small pictures not."""
    return max(1, math.ceil(max(width, height)/1280))


def _enlarged(plane, width, height, step):
    cv2 = _cv2()
    if cv2 is not None:
        plane = cv2.resize(plane, (plane.shape[1]*step, plane.shape[0]*step), interpolation=cv2.INTER_LINEAR)
    else:
        plane = plane.repeat(step, axis=0).repeat(step, axis=1)
    return np.ascontiguousarray(plane[:height, :width])


@lru_cache(maxsize=24)
def mask(crop, width, height):
    """(region (x, y, right, bottom), alpha 0..255 over the region, the alpha everywhere else)."""
    left, top, right, bottom = crop.outline
    reach = crop.feather*.5*min((right-left)*width, (bottom-top)*height)
    grow = 2+(math.ceil(reach) if crop.invert else 0)
    x, y = max(0, math.floor(left*width)-grow), max(0, math.floor(top*height)-grow)
    end_x, end_y = min(width, math.ceil(right*width)+grow), min(height, math.ceil(bottom*height)+grow)
    outside = 255 if crop.invert else 0
    if end_x <= x or end_y <= y:
        plane = np.zeros((0, 0), np.uint8)
        x = y = end_x = end_y = 0
    else:
        # The distance field is most of the work; a drag may take it on a smaller picture.
        step = _draft_step(width, height) if crop.draft and reach > 0 else 1
        coverage = _coverage(crop, width, height, (x, y, end_x, end_y), step)
        plane = 255-coverage if crop.invert else coverage
        if reach > 0:
            plane = _soften(plane, reach/step)
        if step > 1:
            plane = _enlarged(plane, end_x-x, end_y-y, step)
    if crop.ghost:
        plane = _looked_up(plane, GHOSTED)
        outside = 255 if crop.invert else GHOST
    plane.flags.writeable = False
    return (x, y, end_x, end_y), plane, outside


def _looked_up(plane, table):
    cv2 = _cv2()
    return cv2.LUT(plane, table) if cv2 is not None and plane.strides[-1] == 1 else table[plane]


def _scale(target, factor):
    """``target`` × ``factor`` / 255 in place, rounded to nearest: (a·f + 127) // 255."""
    cv2 = _cv2()
    if cv2 is not None and target.strides[-1] == 1:
        target[...] = cv2.multiply(target, factor, scale=1/255)     # the same rounding, a few times faster
    else:
        target[...] = (target.astype(np.uint16)*factor+127)//255


def cut_alpha(alpha, crop):
    """Apply a shaped crop to an alpha plane in place."""
    height, width = alpha.shape
    (x, y, right, bottom), plane, outside = mask(crop, width, height)
    if outside != 255:
        dimmed = None if not outside else _table((np.arange(256)*outside+127)//255)
        for part in (alpha[:y], alpha[bottom:], alpha[y:bottom, :x], alpha[y:bottom, right:]):
            if part.size:
                if dimmed is None:
                    part[...] = 0
                else:
                    part[...] = _looked_up(part, dimmed)
    if plane.size:
        _scale(alpha[y:bottom, x:right], plane)
    return alpha


def cut_pixels(pixels, crop):
    """Apply a shaped crop to the alpha of BGRA ``pixels`` (height, width, 4) in place. The alpha is
    taken out as one plane first: the sums on a plane every fourth byte were most of the time."""
    cv2 = _cv2()
    if cv2 is None or not pixels.flags.c_contiguous:
        cut_alpha(pixels[..., 3], crop)
        return pixels
    alpha = cv2.extractChannel(pixels, 3)
    cut_alpha(alpha, crop)
    cv2.insertChannel(alpha, pixels, 3)          # in place, into the picture's own buffer
    return pixels
