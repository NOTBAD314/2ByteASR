"""Geometry of the transform box drawn around the selected clip on the main canvas.

2026-12-05 (user): the old box had one square handle at the bottom right that scaled
width and height by separate amounts, so dragging was never proportional, Shift or not.
Now, like Premiere / Photoshop:

* four small round corner dots scale; proportional by default, Shift frees the ratio,
  and with the 视频 page's 等比 link switched off the two swap;
* the edges (no visible handles) stretch one direction;
* just outside a corner the pointer turns into a rotate arrow; Shift snaps to 15°;
* Alt scales about the middle instead of the opposite corner or edge;
* the small cross shows the anchor (moved with the 3×3 grid on the 视频 page);
* anywhere inside moves the picture, the middle included (Shift keeps it on one axis).

Pure functions on the clip's local rectangle (anchor at the origin, canvas pixels) and
its matrix from ``layer_geometry`` — the compositor only paints and forwards the mouse.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform

LINE = '#7FE3B8'
RING = '#3FA57A'
DOT = 7.0           # corner dot diameter
GRAB = 7.0          # how close to a corner or edge the pointer counts
ROTATE_BAND = 22.0  # outside a corner, this far out turns
MIN_SCALE = .01
ROTATE_SNAP = 15.0

# Corner order of QRectF: top-left, top-right, bottom-right, bottom-left.
EDGES = ('top', 'right', 'bottom', 'left')


@dataclass(frozen=True)
class Hit:
    kind: str           # corner / edge / rotate / move
    index: int = -1     # corner 0..3 or edge 0..3


def corners(local: QRectF) -> list[QPointF]:
    return [local.topLeft(), local.topRight(), local.bottomRight(), local.bottomLeft()]


def _rotation(matrix: QTransform) -> QTransform:
    return QTransform(matrix.m11(), matrix.m12(), matrix.m21(), matrix.m22(), 0., 0.)


def _local(matrix: QTransform, point: QPointF) -> QPointF:
    inverse, ok = matrix.inverted()
    return inverse.map(QPointF(point)) if ok else QPointF(point)


def screen_frame(local: QRectF, matrix: QTransform):
    """The same box with its size in screen pixels: a parent's scale moves from the matrix into the rectangle."""
    wide, high = math.hypot(matrix.m11(), matrix.m12()), math.hypot(matrix.m21(), matrix.m22())
    if (abs(wide-1) < 1e-9 and abs(high-1) < 1e-9) or min(wide, high) < 1e-9:
        return QRectF(local), QTransform(matrix)
    return (QRectF(local.x()*wide, local.y()*high, local.width()*wide, local.height()*high),
            QTransform(matrix.m11()/wide, matrix.m12()/wide, matrix.m21()/high, matrix.m22()/high, matrix.dx(), matrix.dy()))


def hit_test(local: QRectF, matrix: QTransform, point: QPointF) -> Hit | None:
    """What a press at ``point`` (widget pixels) grabs. The matrix keeps pixel size."""
    if local.width() <= 0 or local.height() <= 0:
        return None
    p = _local(matrix, point)
    near = [math.hypot(p.x() - c.x(), p.y() - c.y()) for c in corners(local)]
    nearest = min(range(4), key=near.__getitem__)
    if near[nearest] <= GRAB:
        return Hit('corner', nearest)
    left, top, right, bottom = local.left(), local.top(), local.right(), local.bottom()
    within_x = left - GRAB <= p.x() <= right + GRAB
    within_y = top - GRAB <= p.y() <= bottom + GRAB
    # Thin pictures keep a middle to move by: edges grab at most a quarter of the size.
    reach_x, reach_y = min(GRAB, local.width() / 4), min(GRAB, local.height() / 4)
    for index, distance, span, reach in ((0, abs(p.y() - top), within_x, reach_y),
                                         (1, abs(p.x() - right), within_y, reach_x),
                                         (2, abs(p.y() - bottom), within_x, reach_y),
                                         (3, abs(p.x() - left), within_y, reach_x)):
        if span and distance <= reach:
            return Hit('edge', index)
    if local.contains(p):
        return Hit('move')
    if near[nearest] <= GRAB + ROTATE_BAND:
        return Hit('rotate', nearest)
    return None


def _fixed_point(local: QRectF, hit: Hit, centred: bool) -> QPointF:
    if centred:
        return local.center()
    if hit.kind == 'corner':
        return corners(local)[(hit.index + 2) % 4]
    centre = local.center()
    return {0: QPointF(centre.x(), local.bottom()), 1: QPointF(local.left(), centre.y()),
            2: QPointF(centre.x(), local.top()), 3: QPointF(local.right(), centre.y())}[hit.index]


def _grip_point(local: QRectF, hit: Hit) -> QPointF:
    if hit.kind == 'corner':
        return corners(local)[hit.index]
    centre = local.center()
    return {0: QPointF(centre.x(), local.top()), 1: QPointF(local.right(), centre.y()),
            2: QPointF(centre.x(), local.bottom()), 3: QPointF(local.left(), centre.y())}[hit.index]


def drag(values: dict, local: QRectF, matrix: QTransform, hit: Hit, start: QPointF, point: QPointF,
         canvas: tuple[float, float], *, shift=False, alt=False, linked=True) -> dict:
    """New transform values for a drag from ``start`` to ``point`` that began on ``hit``.

    ``values``, ``local`` and ``matrix`` are the clip as it was when the press began.
    """
    out = dict(values)
    width, height = max(1., float(canvas[0])), max(1., float(canvas[1]))
    if hit.kind == 'move':
        dx, dy = point.x() - start.x(), point.y() - start.y()
        if shift:
            dx, dy = (dx, 0.) if abs(dx) >= abs(dy) else (0., dy)
        out['position_x'] = float(values.get('position_x', .5)) + dx / width
        out['position_y'] = float(values.get('position_y', .5)) + dy / height
        return out
    if hit.kind == 'rotate':
        pivot = matrix.map(QPointF(0., 0.))
        before = math.atan2(start.y() - pivot.y(), start.x() - pivot.x())
        after = math.atan2(point.y() - pivot.y(), point.x() - pivot.x())
        angle = float(values.get('rotation', 0.)) + math.degrees(after - before)
        if shift:
            angle = round(angle / ROTATE_SNAP) * ROTATE_SNAP
        out['rotation'] = round(angle, 2)
        return out
    # corner / edge: scale about the opposite side (or the middle with Alt).
    fixed = _fixed_point(local, hit, alt)
    grip = _grip_point(local, hit)
    mouse = _local(matrix, point)
    span = QPointF(grip.x() - fixed.x(), grip.y() - fixed.y())
    moved = QPointF(mouse.x() - fixed.x(), mouse.y() - fixed.y())
    kx = moved.x() / span.x() if abs(span.x()) > 1e-6 else 1.
    ky = moved.y() / span.y() if abs(span.y()) > 1e-6 else 1.
    sx0 = max(MIN_SCALE, float(values.get('scale_x', 1.)))
    sy0 = max(MIN_SCALE, float(values.get('scale_y', 1.)))
    if hit.kind == 'edge':
        kx, ky = (1., ky) if hit.index in (0, 2) else (kx, 1.)
    elif linked != bool(shift):
        # Proportional: the pointer's progress along the diagonal; both sides keep their ratio at the floor.
        length = span.x() ** 2 + span.y() ** 2
        k = (moved.x() * span.x() + moved.y() * span.y()) / length if length > 1e-9 else 1.
        kx = ky = max(k, MIN_SCALE / sx0, MIN_SCALE / sy0)
    kx, ky = max(kx, MIN_SCALE / sx0), max(ky, MIN_SCALE / sy0)
    sx, sy = sx0 * kx, sy0 * ky
    out['scale_x'], out['scale_y'] = sx, sy
    # Local points scale about the anchor; move the anchor so the fixed point stays put.
    world_fixed = matrix.map(fixed)
    turned = _rotation(matrix).map(QPointF(fixed.x() * kx, fixed.y() * ky))
    out['position_x'] = (world_fixed.x() - turned.x()) / width
    out['position_y'] = (world_fixed.y() - turned.y()) / height
    return out


# ------------------------------------------------------------ pointer and paint


_ROTATE_CURSOR = None


def _rotate_cursor() -> QCursor:
    global _ROTATE_CURSOR
    if _ROTATE_CURSOR is None:
        pixmap = QPixmap(24, 24)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        arc = QPainterPath()
        arc.arcMoveTo(QRectF(5, 5, 14, 14), 200)
        arc.arcTo(QRectF(5, 5, 14, 14), 200, -230)
        for colour, width in ((QColor(0, 0, 0, 170), 4.), (QColor('#FFFFFF'), 1.8)):
            painter.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPath(arc)
        end = arc.currentPosition()
        head = QPolygonF([end + QPointF(-4.5, -1.), end + QPointF(2.5, -3.5), end + QPointF(1., 4.)])
        painter.setPen(QPen(QColor(0, 0, 0, 170), 1.2))
        painter.setBrush(QColor('#FFFFFF'))
        painter.drawPolygon(head)
        painter.end()
        _ROTATE_CURSOR = QCursor(pixmap, 12, 12)
    return _ROTATE_CURSOR


def _resize_shape(angle_degrees: float) -> Qt.CursorShape:
    angle = angle_degrees % 180.
    shapes = (Qt.CursorShape.SizeHorCursor, Qt.CursorShape.SizeFDiagCursor,
              Qt.CursorShape.SizeVerCursor, Qt.CursorShape.SizeBDiagCursor)
    return shapes[int(((angle + 22.5) % 180.) // 45.)]


def cursor_for(hit: Hit | None, local: QRectF, matrix: QTransform):
    if hit is None:
        return None
    if hit.kind == 'rotate':
        return _rotate_cursor()
    if hit.kind == 'move':
        return QCursor(Qt.CursorShape.SizeAllCursor)
    centre = matrix.map(local.center())
    grip = matrix.map(_grip_point(local, hit))
    angle = math.degrees(math.atan2(grip.y() - centre.y(), grip.x() - centre.x()))
    return QCursor(_resize_shape(angle))


def paint(painter: QPainter, local: QRectF, matrix: QTransform) -> None:
    """The box: a 1 px line with a faint dark edge, four small dots and the anchor cross."""
    polygon = matrix.map(QPolygonF(local))
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(0, 0, 0, 72), 3.))
    painter.drawPolygon(polygon)
    painter.setPen(QPen(QColor(LINE), 1.))
    painter.drawPolygon(polygon)
    radius = DOT / 2
    for corner in corners(local):
        spot = matrix.map(corner)
        painter.setPen(QPen(QColor(0, 0, 0, 64), 3.))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(spot, radius + .5, radius + .5)
        painter.setPen(QPen(QColor(RING), 1.))
        painter.setBrush(QColor('#FFFFFF'))
        painter.drawEllipse(spot, radius, radius)
    anchor = matrix.map(QPointF(0., 0.))
    for colour, width in ((QColor(0, 0, 0, 90), 3.), (QColor(LINE), 1.)):
        painter.setPen(QPen(colour, width))
        painter.drawLine(anchor + QPointF(-4.5, 0), anchor + QPointF(4.5, 0))
        painter.drawLine(anchor + QPointF(0, -4.5), anchor + QPointF(0, 4.5))
    painter.restore()
