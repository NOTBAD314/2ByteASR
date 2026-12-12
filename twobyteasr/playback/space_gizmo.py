"""The handle of a selected 3D layer or camera on the monitor: three arrows to move it, three rings to turn it.

Red is X, green is Y, blue is Z, as everywhere else. The arrows point where the layer's world axes
go on screen through the camera in use; an axis seen almost end on (Z under the default camera)
is drawn slanting away instead, so it can still be grabbed. The rings are a picture of a gimbal,
always the same on screen: the tall one turns about X (drag up and down), the flat one about Y
(drag left and right), the round one about Z (drag around it).

Only geometry and painting: what a drag means for the project is the caller's business
(``video_compositor``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF

from ..timeline import space_math

MOVE, TURN = 'move', 'turn'
AXES = ('x', 'y', 'z')
COLOURS = dict(x='#ff5f5f', y='#5fd47c', z='#5b9dff')
ARROW, ARROW_FROM, RING, FLAT, ROUND, GRAB = 88., 16., 54., .34, 1.22, 8.
AWAY = (math.sqrt(.5), -math.sqrt(.5))      # how an axis seen end on is drawn: slanting up and away
DEGREES_PER_PIXEL = .5
SNAP = 15.
# Dragging the near side of a ring: the layer turns as a ball under the hand would.
TURN_SIGNS = dict(x=1., y=-1.)


@dataclass(frozen=True)
class Hit:
    kind: str       # MOVE or TURN
    axis: str       # 'x', 'y' or 'z' ('xy' for MOVE: the picture itself, slid across the screen)


@dataclass(frozen=True)
class Shape:
    centre: tuple           # (x, y) on screen
    arrows: tuple           # per axis: ((dx, dy) unit direction on screen, screen pixels per frame pixel along it)

    def arrow(self, axis):
        return self.arrows[AXES.index(axis)]

    def tip(self, axis, length=ARROW):
        (dx, dy), _scale = self.arrow(axis)
        return QPointF(self.centre[0]+dx*length, self.centre[1]+dy*length)


def shape(view, anchor, size):
    """The handle of a layer standing at ``anchor`` (frame pixels) seen through ``view``; None when it is behind the camera.

    Without a ``view`` (a camera's own handle: it is not in its own picture) the handle stands at
    ``anchor`` on screen with the axes drawn plainly.
    """
    if view is None:
        return Shape((float(anchor[0]), float(anchor[1])), (((1., 0.), 1.), ((0., 1.), 1.), (AWAY, 1.)))
    width, height = float(size[0]), float(size[1])

    def on_screen(point):
        x, y, _depth, w = space_math.projected(view, *point)
        if w <= 1e-9:
            return None
        return (x/w+1)/2*width, (1-y/w)/2*height

    centre = on_screen(anchor)
    if centre is None:
        return None
    step = max(1., height*.05)
    found = []
    for index in range(3):
        moved = [float(value) for value in anchor]
        moved[index] += step
        point = on_screen(moved)
        if point is None:
            found.append(None)
            continue
        dx, dy = point[0]-centre[0], point[1]-centre[1]
        found.append((dx, dy, math.hypot(dx, dy)/step))
    largest = max((item[2] for item in found if item is not None), default=0.) or 1.
    arrows = []
    for item in found:
        if item is None or item[2] < .2*largest:            # seen end on: nothing to point along
            arrows.append((AWAY, largest*.5))
        else:
            length = math.hypot(item[0], item[1])
            arrows.append(((item[0]/length, item[1]/length), item[2]))
    return Shape(centre, tuple(arrows))


def _ring_box(axis):
    # The round ring is wider than the other two, so no two rings meet where one would be grabbed.
    return {'x': (RING*FLAT, RING), 'y': (RING, RING*FLAT), 'z': (RING*ROUND, RING*ROUND)}[axis]


def _ring_distance(axis, dx, dy):
    wide, high = _ring_box(axis)
    angle = math.atan2(dy/high, dx/wide)
    return math.hypot(dx-wide*math.cos(angle), dy-high*math.sin(angle))


def hit_test(handle, point) -> Hit | None:
    """What the pointer at ``point`` would grab: an arrow first, then a ring."""
    dx, dy = point.x()-handle.centre[0], point.y()-handle.centre[1]
    best = None
    for axis in AXES:
        (ax, ay), _scale = handle.arrow(axis)
        along = dx*ax+dy*ay
        if ARROW_FROM <= along <= ARROW+GRAB:
            off = abs(dx*ay-dy*ax)
            if off <= GRAB and (best is None or off < best[0]):
                best = (off, Hit(MOVE, axis))
    if best is not None:
        return best[1]
    for axis in AXES:
        distance = _ring_distance(axis, dx, dy)
        if distance <= GRAB and (best is None or distance < best[0]):
            best = (distance, Hit(TURN, axis))
    return best[1] if best is not None else None


def drag(hit, handle, start, point, *, shift=False):
    """What a drag from ``start`` to ``point`` asks for.

    MOVE: frame pixels along the axis. TURN: degrees about it (``shift`` snaps to 15°).
    """
    dx, dy = point.x()-start.x(), point.y()-start.y()
    if hit.kind == MOVE:
        (ax, ay), scale = handle.arrow(hit.axis)
        return (dx*ax+dy*ay)/max(scale, 1e-6)
    if hit.axis == 'z':
        before = math.atan2(start.y()-handle.centre[1], start.x()-handle.centre[0])
        after = math.atan2(point.y()-handle.centre[1], point.x()-handle.centre[0])
        degrees = math.degrees(after-before)
        degrees = (degrees+180.) % 360.-180.
    else:
        degrees = (dy if hit.axis == 'x' else dx)*DEGREES_PER_PIXEL*TURN_SIGNS[hit.axis]
    return round(degrees/SNAP)*SNAP if shift else degrees


def cursor_for(hit):
    if hit is None:
        return None
    if hit.kind == MOVE:
        return Qt.CursorShape.SizeAllCursor if len(hit.axis) > 1 else Qt.CursorShape.PointingHandCursor
    return {'x': Qt.CursorShape.SizeVerCursor, 'y': Qt.CursorShape.SizeHorCursor}.get(hit.axis, Qt.CursorShape.CrossCursor)


def bounds(handle, outline: QPolygonF | None = None) -> QRectF:
    """Everything ``paint`` can touch, with a few pixels to spare: arrows, labels, rings and the outline."""
    reach = ARROW+24.
    area = QRectF(handle.centre[0]-reach, handle.centre[1]-reach, 2*reach, 2*reach)
    if outline is not None and not outline.isEmpty():
        area = area.united(outline.boundingRect())
    return area.adjusted(-4., -4., 4., 4.)


def paint(painter: QPainter, handle, hot: Hit | None = None, outline: QPolygonF | None = None) -> None:
    """Draw the handle; ``hot`` is the part under the pointer or being dragged, ``outline`` the layer's edge."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if outline is not None and not outline.isEmpty():
        painter.setPen(QPen(QColor(255, 255, 255, 170), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolygon(outline)
    centre = QPointF(*handle.centre)
    _paint_rings(painter, centre, hot)
    font = QFont(painter.font())
    font.setPixelSize(11)
    font.setBold(True)
    painter.setFont(font)
    for axis in AXES:
        chosen = hot == Hit(MOVE, axis)
        colour = QColor(COLOURS[axis])
        (ax, ay), _scale = handle.arrow(axis)
        tip, start = handle.tip(axis), handle.tip(axis, ARROW_FROM)
        neck = handle.tip(axis, ARROW-11.)
        head = QPolygonF([tip, QPointF(neck.x()-ay*5.5, neck.y()+ax*5.5), QPointF(neck.x()+ay*5.5, neck.y()-ax*5.5)])
        for pen, brush in ((QPen(QColor(0, 0, 0, 120), (3.4 if chosen else 2.6)+1.8), QColor(0, 0, 0, 120)),
                           (QPen(colour, 3.4 if chosen else 2.6), colour)):
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(start, neck)
            painter.setPen(QPen(brush, 1.))
            painter.setBrush(brush)
            painter.drawPolygon(head)
        label = handle.tip(axis, ARROW+11.)
        painter.setPen(QColor(0, 0, 0, 170))
        painter.drawText(QRectF(label.x()-7, label.y()-6, 16, 16), Qt.AlignmentFlag.AlignCenter, axis.upper())
        painter.setPen(colour)
        painter.drawText(QRectF(label.x()-8, label.y()-7, 16, 16), Qt.AlignmentFlag.AlignCenter, axis.upper())
    painter.setPen(QPen(QColor(0, 0, 0, 150), 1.))
    painter.setBrush(QColor(255, 255, 255))
    painter.drawEllipse(centre, 3.5, 3.5)
    painter.restore()


def _draw_rings(painter, centre, hot):
    for axis in AXES:
        chosen = hot == Hit(TURN, axis)
        colour = QColor(COLOURS[axis])
        colour.setAlpha(255 if chosen else 190)
        wide, high = _ring_box(axis)
        painter.setPen(QPen(QColor(0, 0, 0, 110), (3.2 if chosen else 2.4)+1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(centre, wide, high)
        painter.setPen(QPen(colour, 3.2 if chosen else 2.4))
        painter.drawEllipse(centre, wide, high)


_RINGS: dict = {}
_RING_HALF = int(RING*ROUND)+8          # the widest ring and its shadow pen, from the centre


def _paint_rings(painter, centre, hot):
    """The rings never change shape on screen, so each look (ring in hand, quarter-pixel offset) is
    drawn once and kept: six antialiased ellipses cost 2-4 ms on every frame of a drag (2026-12-10)."""
    from PySide6.QtGui import QImage, QTransform
    held = painter.transform()
    device = painter.device()
    # Kept only where a pixel is a pixel (the handles raster): scaled, the kept picture would be resampled.
    if (held.type().value > QTransform.TransformationType.TxTranslate.value or device is None
            or device.devicePixelRatioF() != 1):
        _draw_rings(painter, centre, hot)
        return
    where = held.map(centre)
    x, y = round(where.x()*4)/4, round(where.y()*4)/4
    left, top = math.floor(x), math.floor(y)
    key = (hot if hot is not None and hot.kind == TURN else None, x-left, y-top)
    image = _RINGS.get(key)
    if image is None:
        side = 2*_RING_HALF+2
        image = QImage(side, side, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        brush = QPainter(image)
        brush.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _draw_rings(brush, QPointF(_RING_HALF+x-left, _RING_HALF+y-top), hot)
        brush.end()
        if len(_RINGS) > 96:
            _RINGS.clear()
        _RINGS[key] = image
    painter.save()
    painter.resetTransform()
    painter.drawImage(QPointF(left-_RING_HALF, top-_RING_HALF), image)
    painter.restore()
