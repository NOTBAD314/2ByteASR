"""Geometry of the 形状 tools on the picture (2026-12-10, R1-4..R1-7).

Pure helpers shared by the pen (``shape_pen_editor``) and the 选择 / 矩形 / 椭圆 / 星形 tools
(``shape_select_tool``): layer pixels <-> widget pixels, pen path rows, and where the handles of a
rectangle, an ellipse or a star are and what dragging one makes of it. Every reach is in screen
pixels; every value the tools write is in layer pixels (``content_shapes``).
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainterPath, QPainterPathStroker, QTransform

from ..timeline import content_shapes as cs
from .crop_shape_editor import GRAB, LINE_GRAB

LINKED = math.sin(math.radians(2.))     # two handles this close to one line move as one
STEP = math.pi/4                        # Shift: 45°
RADIUS_LEAD = 8.                        # screen px: a corner-radius dot sits this far inside its corner's radius
RADIUS_INSET = 14.                      # screen px: and never nearer its corner (clear of the 12 px size handle)
RADIUS_ROOM = 48.                       # screen px: no radius dots on a rectangle shorter than this
ROTATE_REACH = 26.                      # screen px: the star's rotation dot beyond its outer handle
ROTATE_STEP = 15.                       # Shift: degrees
BOX_HANDLES = ((-1, -1), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0))
CORNERS = ((-1, -1), (1, -1), (1, 1), (-1, 1))


# ---------------------------------------------------------------- pen path rows
def corner(row):
    x, y = row[0], row[1]
    return abs(row[2]-x) < 1e-6 and abs(row[3]-y) < 1e-6 and abs(row[4]-x) < 1e-6 and abs(row[5]-y) < 1e-6


def still(row, side):
    """The handle at ``side`` (2: incoming, 4: outgoing) sits on its vertex: it does nothing, it is not shown."""
    return abs(row[side]-row[0]) < 1e-6 and abs(row[side+1]-row[1]) < 1e-6


def copy_path(path):
    return dict(closed=bool(path['closed']), pts=[list(row) for row in path['pts']])


def neighbours(count, index, closed):
    found = []
    if index > 0 or (closed and count > 1):
        found.append((index-1) % count)
    if index < count-1 or (closed and count > 1):
        found.append((index+1) % count)
    return found


def smoothed(path, index):
    """Vertex ``index`` made smooth: handles along the line through its neighbours, a third of the way to each."""
    points = path['pts']
    row = points[index]
    x, y = row[0], row[1]
    around = neighbours(len(points), index, path['closed'])
    before = points[around[0]] if around and (index > 0 or path['closed']) else None
    after = points[around[-1]] if around and (index < len(points)-1 or path['closed']) else None
    if before is not None and after is not None:
        dx, dy = after[0]-before[0], after[1]-before[1]
    elif after is not None:
        dx, dy = after[0]-x, after[1]-y
    elif before is not None:
        dx, dy = x-before[0], y-before[1]
    else:
        return list(row)
    length = math.hypot(dx, dy)
    if length < 1e-9 and after is not None:         # neighbours on top of each other: across the vertex
        dx, dy = -(after[1]-y), after[0]-x
        length = math.hypot(dx, dy)
    if length < 1e-9:
        return list(row)
    ux, uy = dx/length, dy/length
    reach_in = math.hypot(x-before[0], y-before[1])/3 if before is not None else math.hypot(after[0]-x, after[1]-y)/3
    reach_out = math.hypot(after[0]-x, after[1]-y)/3 if after is not None else reach_in
    return [x, y, x-ux*reach_in, y-uy*reach_in, x+ux*reach_out, y+uy*reach_out]


def linked(row):
    """Both handles out and on one line through the vertex, pointing apart."""
    if still(row, 2) or still(row, 4):
        return False
    ax, ay = row[2]-row[0], row[3]-row[1]
    bx, by = row[4]-row[0], row[5]-row[1]
    lengths = math.hypot(ax, ay)*math.hypot(bx, by)
    return ax*bx+ay*by < 0 and abs(ax*by-ay*bx) <= LINKED*lengths


def snapped(origin, target, keep_length):
    """``target`` (screen) on the nearest 45° line from ``origin``; its length kept or projected."""
    dx, dy = target[0]-origin[0], target[1]-origin[1]
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return target
    angle = round(math.atan2(dy, dx)/STEP)*STEP
    ux, uy = math.cos(angle), math.sin(angle)
    reach = length if keep_length else dx*ux+dy*uy
    return origin[0]+ux*reach, origin[1]+uy*reach


class Space:
    """Layer pixels <-> widget pixels for one event or one paint."""
    __slots__ = ('transform', 'inverse', 'affine', 'm')

    def __init__(self, local, matrix, size):
        width, height = max(1e-9, float(size[0])), max(1e-9, float(size[1]))
        self.transform = QTransform(local.width()/width, 0., 0., local.height()/height, local.x(), local.y())*matrix
        inverse, ok = self.transform.inverted()
        self.inverse = inverse if ok else QTransform()
        self.affine = self.transform.isAffine()
        t = self.transform
        self.m = (t.m11(), t.m12(), t.m21(), t.m22(), t.dx(), t.dy())

    def screen(self, x, y):
        if self.affine:
            m11, m12, m21, m22, dx, dy = self.m
            return m11*x+m21*y+dx, m12*x+m22*y+dy
        point = self.transform.map(QPointF(x, y))
        return point.x(), point.y()

    def point(self, x, y):
        return QPointF(*self.screen(x, y))

    def layer(self, x, y):
        point = self.inverse.map(QPointF(x, y))
        return point.x(), point.y()

    def scale(self):
        """Screen pixels per layer pixel (the mean of the two axes)."""
        m11, m12, m21, m22 = self.m[:4]
        return max(1e-9, math.sqrt(abs(m11*m22-m12*m21)))

    def key(self):
        return self.m, self.affine, (self.transform.m13(), self.transform.m23(), self.transform.m33())


def near(spot, x, y, reach=GRAB):
    """Chebyshev distance of ``spot`` from (x, y) when within ``reach`` (as the crop editor's handles), else None."""
    distance = max(abs(spot[0]-x), abs(spot[1]-y))
    return distance if distance <= reach else None


def qpath(path):
    """``path`` (layer pixels) as a QPainterPath in layer pixels."""
    points = path['pts']
    drawn = QPainterPath()
    if not points:
        return drawn
    drawn.moveTo(points[0][0], points[0][1])
    count = len(points)
    for index in range(cs.segment_count(path)):
        a, b = points[index], points[(index+1) % count]
        drawn.cubicTo(a[4], a[5], b[2], b[3], b[0], b[1])
    if path['closed'] and count > 1:
        drawn.closeSubpath()
    return drawn


def line_at(space, path, x, y):
    """(segment, t) of the point of ``path`` nearest to (x, y) within LINE_GRAB screen pixels, or None.
    The segment is mapped to the screen first (an affine map keeps a cubic and its t), so the reach
    does not change with zoom; a segment whose control box is out of reach is skipped."""
    points = path['pts']
    count = len(points)
    best = None
    for index in range(cs.segment_count(path)):
        a, b = points[index], points[(index+1) % count]
        p0, p1 = space.screen(a[0], a[1]), space.screen(a[4], a[5])
        p2, p3 = space.screen(b[2], b[3]), space.screen(b[0], b[1])
        xs, ys = (p0[0], p1[0], p2[0], p3[0]), (p0[1], p1[1], p2[1], p3[1])
        if not (min(xs)-LINE_GRAB <= x <= max(xs)+LINE_GRAB and min(ys)-LINE_GRAB <= y <= max(ys)+LINE_GRAB):
            continue
        screen = dict(closed=False, pts=[[*p0, *p0, *p1], [*p3, *p2, *p3]])
        t, distance = cs.nearest_on_segment(screen, 0, x, y)
        if distance <= LINE_GRAB and (best is None or distance < best[2]):
            best = index, t, distance
    return None if best is None else best[:2]


def moved_path(path, du, dv):
    return dict(closed=path['closed'], pts=[[value+(dv if i % 2 else du) for i, value in enumerate(row)] for row in path['pts']])


# ---------------------------------------------------------------- rectangles and ellipses: a box
def box_of(source):
    """(cx, cy, w, h) of a rectangle, or of an ellipse's bounding box."""
    if source['type'] == 'rect':
        return source['cx'], source['cy'], source['w'], source['h']
    return source['cx'], source['cy'], 2*source['rx'], 2*source['ry']


def with_box(source, cx, cy, w, h):
    out = dict(source, cx=cx, cy=cy)
    if source['type'] == 'rect':
        out.update(w=w, h=h)
    else:
        out.update(rx=w/2, ry=h/2)
    return out


def box_spot(box, handle):
    cx, cy, w, h = box
    return cx+handle[0]*w/2, cy+handle[1]*h/2


def resized_box(box, handle, u, v, shift=False, alt=False):
    """``box`` with its ``handle`` (-1, 0, 1 per axis) dragged to (u, v), layer pixels. The opposite side
    stays (Alt: the centre stays); Shift keeps the proportions (a side handle scales the other side
    about its middle). Dragging past the opposite side turns the box over."""
    cx, cy, w, h = box
    hx, hy = handle
    ax = cx-hx*w/2
    ay = cy-hy*h/2
    if alt:
        nw = abs(u-cx)*2 if hx else w
        nh = abs(v-cy)*2 if hy else h
    else:
        nw = abs(u-ax) if hx else w
        nh = abs(v-ay) if hy else h
    if shift and w > 1e-9 and h > 1e-9:
        if hx and hy:
            factor = max(nw/w, nh/h)
        elif hx:
            factor = nw/w
        else:
            factor = nh/h
        nw, nh = w*factor, h*factor
    if alt:
        return cx, cy, nw, nh
    sx = (1 if u >= ax else -1) if hx else 0
    sy = (1 if v >= ay else -1) if hy else 0
    return (ax+sx*nw/2 if hx else cx), (ay+sy*nh/2 if hy else cy), nw, nh


def radius_shown(source):
    """The radius the rectangle is drawn with (the kernel clamps it to half the short side)."""
    return max(0., min(source['r'], source['w']/2, source['h']/2))


def radius_spot(source, corner_, space):
    """Where the corner-radius dot of ``corner_`` (signs of the corner) is, layer pixels; None when the
    rectangle is too small on the screen for the dots. It sits RADIUS_LEAD screen px further in than the
    radius (the draft: radius 18, dot 26 px in), so once the radius is past the least inset a drag keeps
    the dot under the pointer."""
    cx, cy, w, h = box_of(source)
    scale = space.scale()
    if min(w, h)*scale < RADIUS_ROOM:
        return None
    inset = min(max(radius_shown(source)+RADIUS_LEAD/scale, RADIUS_INSET/scale), min(w, h)/2)
    sx, sy = corner_
    return cx+sx*w/2-sx*inset, cy+sy*h/2-sy*inset


def radius_reach(source, corner_, u, v):
    """How far (u, v) is in from ``corner_`` along its diagonal, layer pixels (the mean of the two axes)."""
    cx, cy, w, h = box_of(source)
    sx, sy = corner_
    return ((cx+sx*w/2-u)*sx+(cy+sy*h/2-v)*sy)/2


def dragged_radius(source, start_radius, start_reach, reach):
    """Toward the centre is a bigger radius; never past half the short side."""
    return max(0., min(start_radius+reach-start_reach, source['w']/2, source['h']/2))


# ---------------------------------------------------------------- stars
def star_angle(source):
    """Angle of the first outer point (radians, screen y down): straight up at rotation 0."""
    return math.radians(source['rotation'])-math.pi/2


def star_spots(source, space):
    """name -> layer point of the star's handles: 'outer', 'inner' (not on a polygon), 'rotate'."""
    cx, cy = source['cx'], source['cy']
    angle = star_angle(source)
    ux, uy = math.cos(angle), math.sin(angle)
    spots = {'outer': (cx+ux*source['outer'], cy+uy*source['outer'])}
    if not source['polygon']:
        between = angle+math.pi/max(3, int(source['points']))
        spots['inner'] = (cx+math.cos(between)*source['inner'], cy+math.sin(between)*source['inner'])
    reach = source['outer']+ROTATE_REACH/space.scale()
    spots['rotate'] = (cx+ux*reach, cy+uy*reach)
    return spots


def dragged_star(source, part, start, u, v, shift=False):
    """``source`` with handle ``part`` dragged to (u, v) (layer pixels); ``start`` is the star and the
    pointer's angle when the drag began."""
    cx, cy = source['cx'], source['cy']
    if part == 'rotate':
        turn = math.degrees(math.atan2(v-cy, u-cx)-start['angle'])
        rotation = start['source']['rotation']+turn
        if shift:
            rotation = round(rotation/ROTATE_STEP)*ROTATE_STEP
        rotation = (rotation+180.) % 360.-180.
        return dict(source, rotation=round(rotation, 4))
    reach = math.hypot(u-cx, v-cy)
    if part == 'inner':
        return dict(source, inner=reach)
    out = dict(source, outer=reach)
    first = start['source']
    if shift and first['outer'] > 1e-9:
        out['inner'] = first['inner']*reach/first['outer']
    return out


# ---------------------------------------------------------------- new shapes from a drag
def drawn_source(kind, start, end, size, shift=False, alt=False, clicked=False):
    """The rectangle, ellipse or star a drag from ``start`` to ``end`` draws (layer pixels); a click puts
    the default size at ``start``."""
    width, height = size
    if clicked:
        source = dict(rect=cs.rect_source, ellipse=cs.ellipse_source, star=cs.star_source)[kind](width, height)
        return dict(source, cx=start[0], cy=start[1])
    dx, dy = end[0]-start[0], end[1]-start[1]
    if kind == 'star':
        if alt:
            cx, cy, outer = start[0], start[1], math.hypot(dx, dy)
        else:
            outer = min(abs(dx), abs(dy))/2
            cx = start[0]+math.copysign(outer, dx or 1.)
            cy = start[1]+math.copysign(outer, dy or 1.)
        return dict(cs.star_source(width, height), cx=cx, cy=cy, outer=outer, inner=outer*.45)
    if shift:
        side = max(abs(dx), abs(dy))
        dx, dy = math.copysign(side, dx or 1.), math.copysign(side, dy or 1.)
    if alt:
        cx, cy, w, h = start[0], start[1], 2*abs(dx), 2*abs(dy)
    else:
        cx, cy, w, h = start[0]+dx/2, start[1]+dy/2, abs(dx), abs(dy)
    if kind == 'rect':
        return dict(type='rect', cx=cx, cy=cy, w=w, h=h, r=0.)
    return dict(type='ellipse', cx=cx, cy=cy, rx=w/2, ry=h/2)


# ---------------------------------------------------------------- what a click on the picture lands on
def item_paths(item, ms):
    """The item's sources as pen paths at ``ms`` (layer pixels)."""
    return [cs.sample_path(source, ms) if source['type'] == 'path' else cs.source_to_path(source)
            for source in item['paths']]


def item_region(item, paths, space, ms):
    """(outline, inside, band) of ``item`` on the screen: ``outline`` to draw it; a click takes it within
    ``inside`` (its fill, as its fill rule fills it) or ``band`` (along a stroke or an open path, never
    thinner than the line reach). An item with neither fill nor stroke is taken by its inside."""
    outline = QPainterPath()
    for path in paths:
        outline.addPath(space.transform.map(qpath(path)))
    fill_on, stroke_on = item['fill']['on'], item['stroke']['on']
    inside = band = None
    if fill_on or not stroke_on:
        inside = QPainterPath(outline)
        inside.setFillRule(Qt.FillRule.OddEvenFill if item['fill']['rule'] == 'evenodd' else Qt.FillRule.WindingFill)
    if stroke_on or any(not path['closed'] for path in paths):
        width = cs.sample_number(item['keys'].get('stroke.width'), ms, item['stroke']['width']) if stroke_on else 0.
        stroker = QPainterPathStroker()
        stroker.setWidth(max(width*space.scale(), 2*LINE_GRAB))
        band = stroker.createStroke(outline)
    return outline, inside, band


def region_holds(region, point):
    _outline, inside, band = region
    return bool((inside is not None and inside.contains(point)) or (band is not None and band.contains(point)))
