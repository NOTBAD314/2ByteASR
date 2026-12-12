"""The 羽化 tool on the picture (2026-12-11, M4): where a shape's soft edge ends, and dragging it.

A dashed line runs where the feather reaches zero; every vertex has a thin stalk out to it with a
yellow dot (the colour of the other "value on the picture" dots: corner radius, rotation). Dragging a
dot changes the feather of the whole shape, so a soft edge of one width is one drag; with Shift only
that vertex changes (``content_shapes``: a vertex holds its share of the shape's width). Shift on a
rectangle, ellipse or star makes a pen path of it first, since only a path's vertices can differ.

The line is the envelope of what every point of the outline reaches, as the kernel paints it
(``tb-vector`` ``feather.rs``): points of the outline moved out by their width (leaning toward the
narrower side where the width changes along the edge), less those another point reaches past. With path effects or a trim the picture's outline is not the path, so the line is
left out and only the dots show. Every drag previews through the card and is one undo step.
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainterPath, QPen

from ..i18n import tr
from ..timeline import content_shapes as cs
from . import shape_canvas_geometry as geo
from .shape_canvas_tools import DARK, PEN, TEXT, TIP_EDGE, YELLOW, ring_dot, soft_shadow, ui_font

KIND = 'feather'                # this tool's drag, beside the 选择 tool's kinds
SAMPLES = 900                   # most points the line is worked out from
APART = 11.                     # screen px: dots nearer than this to the one before are left out


def available():
    """The motion kernel knows soft edges (a build from before them refuses such a frame)."""
    from ..playback import gpu_engine
    return bool(getattr(gpu_engine.module(), 'SHAPE_MAX_FEATHER', None))


def _ease(s):
    return s*s*(3.-2.*s)


def _direction(row, side, other):
    """Unit direction of the outline at vertex ``row`` along its handle ``side``, or toward ``other`` without one."""
    x, y = row[side]-row[0], row[side+1]-row[1]
    if math.hypot(x, y) < 1e-6:
        x, y = other[0]-row[0], other[1]-row[1]
    length = math.hypot(x, y)
    return (x/length, y/length) if length > 1e-9 else None


def vertex_normals(path):
    """A unit normal at every vertex (across the mean direction there), None where the path has no direction."""
    points, count, found = path['pts'], len(path['pts']), []
    for index, row in enumerate(points):
        ahead = points[(index+1) % count] if path['closed'] or index < count-1 else None
        behind = points[index-1] if path['closed'] or index else None
        leaving = _direction(row, 4, ahead) if ahead is not None else None
        arriving = _direction(row, 2, behind) if behind is not None else None
        arriving = (-arriving[0], -arriving[1]) if arriving else None
        leaving, arriving = leaving or arriving, arriving or leaving
        if leaving is None:
            found.append(None)
            continue
        x, y = leaving[0]+arriving[0], leaving[1]+arriving[1]
        length = math.hypot(x, y)
        if length < 1e-6:                               # it turns back on itself: straight on
            x, y, length = -arriving[1], arriving[0], 1.
        found.append((-y/length, x/length))
    return found


class Layout:
    """The feather of one item at one moment: its dots and its outer line, in layer pixels."""

    def __init__(self, item, ms):
        self.width = cs.feather_at(item, ms)
        self.paths = geo.item_paths(item, ms)
        stroke = item['stroke']
        self.lead = cs.sample_number(item['keys'].get('stroke.width'), ms, stroke['width'])/2 if stroke['on'] else 0.
        self.plain = not any(op.get('on', True) for op in item.get('ops') or ()) and all(
            abs(cs.sample_number(*(item['keys'].get(f'trim.{side}'), ms, item['trim'][side]))-rest) < 1e-9
            for side, rest in (('start', 0.), ('end', 1.)))
        self.inside = QPainterPath()
        for path in self.paths:
            self.inside.addPath(geo.qpath(path))
        self.inside.setFillRule(Qt.FillRule.OddEvenFill if item['fill']['rule'] == 'evenodd' else Qt.FillRule.WindingFill)
        self.filled = item['fill']['on']
        box = self.inside.boundingRect()
        self.probe = max(1e-3, .004*max(box.width(), box.height()))
        self.dots = {}                  # (path, vertex) -> (vertex point, outward unit normal, width there)
        for index, path in enumerate(self.paths):
            shares = cs.shares_of(path)
            for vertex, normal in enumerate(vertex_normals(path)):
                if normal is None:
                    continue
                x, y = path['pts'][vertex][:2]
                if self.filled and self.inside.contains(QPointF(x+normal[0]*self.probe, y+normal[1]*self.probe)):
                    normal = -normal[0], -normal[1]
                self.dots[index, vertex] = (x, y), normal, self.width*shares[vertex]

    def spot(self, key):
        (x, y), (nx, ny), width = self.dots[key]
        reach = self.lead+width
        return x+nx*reach, y+ny*reach

    def line(self):
        """The outer edge as polylines (lists of points), none when there is no feather or no plain outline."""
        if self.width <= 0 or not self.plain or not self.paths:
            return []
        segments = sum(cs.segment_count(path) for path in self.paths)
        if not segments:
            return []
        steps = max(3, min(32, SAMPLES//segments))
        rows, breaks = [], []           # x, y, normal, width, its slope along every path, one after the other
        for path in self.paths:
            if len(path['pts']) > 1:
                rows.extend(self._along(path, steps))
                breaks.append(len(rows))
        if not rows:
            return []
        data = np.array(rows)
        spots, normals, reach = data[:, :2], data[:, 2:4], data[:, 4]+self.lead
        found = []
        slope = np.clip(data[:, 5], -1., 1.)                # circles growing faster than they move on have no common edge
        onward = np.stack([normals[:, 1], -normals[:, 0]], 1)
        for side in (1., -1.):
            lean = side*normals*np.sqrt(1.-slope*slope)[:, None]-onward*slope[:, None]
            out = spots+lean*reach[:, None]
            # Dropped: what another point of the outline reaches past, and (of a filled shape) what is inside it.
            keep = np.abs(data[:, 5]) < 1.
            for start in range(0, len(out), 256):
                part = out[start:start+256]
                far = np.hypot(part[:, None, 0]-spots[None, :, 0], part[:, None, 1]-spots[None, :, 1])
                keep[start:start+256] &= (far-reach[None, :] > -.02*np.maximum(reach[None, :], 1.)-1e-6).all(1)
            if self.filled:
                keep &= [not self.inside.contains(QPointF(x, y)) for x, y in out]
            first = 0
            for last in breaks:
                found.extend(_runs(out[first:last], keep[first:last], self.paths[breaks.index(last)]['closed']))
                first = last
        return found

    def _along(self, path, steps):
        shares, points = cs.shares_of(path), path['pts']
        rows, before = [], None
        for index in range(cs.segment_count(path)):
            curve = cs._segment(points, index, path['closed'])
            t = np.linspace(0., 1., steps+1)
            at = np.array([cs.cubic_point(curve, value) for value in t])
            ahead = np.gradient(at, axis=0)
            length = np.hypot(ahead[:, 0], ahead[:, 1])
            if not length.any():
                continue
            good = length > 1e-9
            ahead = ahead[good]/length[good][:, None]
            at = at[good]
            done = np.concatenate([[0.], np.cumsum(np.hypot(*np.diff(at, axis=0).T))])
            s = done/done[-1] if done[-1] > 0 else done
            start, end = shares[index], shares[(index+1) % len(points)]
            width = self.width*(start+(end-start)*_ease(s))
            normal = np.stack([-ahead[:, 1], ahead[:, 0]], 1)
            if before is not None:
                rows.extend(_fan(at[0], before, normal[0], width[0]))
            slope = self.width*(end-start)*6.*s*(1.-s)/max(done[-1], 1e-9)
            rows.extend(np.column_stack([at, normal, width, slope]).tolist())
            before = normal[-1]
        if path['closed'] and rows and before is not None:
            first = rows[0]
            rows.extend(_fan(first[:2], before, first[2:4], first[4]))
        return rows


def _fan(at, first, second, width):
    """Normals turning from ``first`` to ``second`` round a corner, 12° at a time."""
    turn = math.atan2(first[0]*second[1]-first[1]*second[0], first[0]*second[0]+first[1]*second[1])
    count = int(abs(turn)/math.radians(12.))
    rows = []
    for step in range(1, count+1):
        angle = turn*step/(count+1)
        cos, sin = math.cos(angle), math.sin(angle)
        rows.append([at[0], at[1], first[0]*cos-first[1]*sin, first[0]*sin+first[1]*cos, width, 0.])
    return rows


def _runs(points, keep, closed):
    """The stretches of ``points`` that are kept, as lists; a closed path's last one goes on into its first."""
    if keep.all():
        rows = points.tolist()
        return [rows+rows[:1]] if closed else [rows]
    runs, run = [], []
    for point, kept in zip(points.tolist(), keep):
        if kept:
            run.append(point)
        elif run:
            runs.append(run)
            run = []
    if run:
        if closed and keep[0] and runs:
            runs[0] = run+runs[0]
        else:
            runs.append(run)
    return [run for run in runs if len(run) > 1]


class FeatherTool:
    """羽化 on the picture, for one ``ShapePenEditor`` (``editor``)."""

    def __init__(self, editor):
        self.editor = editor
        self._kept = None

    def layout(self):
        editor = self.editor
        item = editor.card.item(editor.layer_value) if editor.layer_value is not None else None
        if item is None or not item['paths']:
            return None
        key = editor.stamp, editor.version if editor.drag is not None else None, id(editor.layer_value)
        if self._kept is None or self._kept[0] != key:
            self._kept = key, Layout(item, editor.ms), {}
        return self._kept[1]

    def shown(self, space):
        """The dots with room for them, in order: {(path, vertex): screen spot}."""
        layout = self.layout()
        found, last, current = {}, None, None
        for key in layout.dots if layout is not None else ():
            spot = space.screen(*layout.spot(key))
            if key[0] == current and last is not None and math.hypot(spot[0]-last[0], spot[1]-last[1]) < APART:
                continue
            found[key], last, current = spot, spot, key[0]
        return found

    def hit(self, space, x, y):
        best = None
        for key, spot in self.shown(space).items():
            distance = geo.near(spot, x, y)
            if distance is not None and (best is None or distance < best[0]):
                best = distance, key
        return None if best is None else best[1]

    def hover(self, space, point):
        hit = self.hit(space, point.x(), point.y())
        if hit is not None:
            return (KIND, *hit), Qt.CursorShape.SizeAllCursor, 'feather_drag'
        return None, Qt.CursorShape.ArrowCursor, None

    # ---- the mouse
    def press(self, space, point):
        hit = self.hit(space, point.x(), point.y())
        layout = self.layout()
        if hit is None:
            return False
        (x, y), normal, width = layout.dots[hit]
        u, v = space.layer(point.x(), point.y())
        path = layout.paths[hit[0]]
        self.editor.drag = dict(kind=KIND, key=hit, origin=QPointF(point), moved=False, at=(x, y), normal=normal, lead=layout.lead,
                                whole=layout.width, width=width, shares=cs.shares_of(path), now=width, value=None,
                                grab=(u-x)*normal[0]+(v-y)*normal[1]-layout.lead-width)
        return True

    @staticmethod
    def dragged(drag, width, alone):
        """(the shape's width, the path's shares or None for as they were) when the dot is ``width`` out."""
        vertex, shares = drag['key'][1], list(drag['shares'])
        most = cs.MAX_FEATHER
        width = min(max(0., width), most)
        if not alone and shares[vertex] > 0:
            return min(most, width/shares[vertex]), None
        if drag['whole'] > 0:
            shares[vertex] = min(cs.MAX_SHARE, width/drag['whole'])
            return drag['whole'], shares
        return width, [1. if index == vertex else 0. for index in range(len(shares))]

    def move(self, space, point, modifiers):
        editor = self.editor
        drag = editor.drag
        u, v = space.layer(point.x(), point.y())
        (x, y), (nx, ny) = drag['at'], drag['normal']
        width = (u-x)*nx+(v-y)*ny-drag['lead']-drag['grab']
        if width*space.scale() < 2.:                    # near the outline it snaps to none
            width = 0.
        alone = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        drag['value'] = self.dragged(drag, width, alone)
        drag['now'] = min(max(0., width), cs.MAX_FEATHER)
        editor.card.write_feather(drag['key'][0], *drag['value'], preview=True)
        editor.load()
        editor.changed()
        return True

    def release(self, drag):
        if drag['moved'] and drag['value'] is not None:
            self.editor.card.write_feather(drag['key'][0], *drag['value'])
        self.editor._reload()
        return True

    # ---- painting
    def paint(self, painter, space):
        layout = self.layout()
        if layout is None:
            return
        outline = QPen(PEN, 1.5)
        painter.setPen(outline)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for path in layout.paths:
            painter.drawPath(space.transform.map(geo.qpath(path)))
        lines = self._kept[2]
        if 'line' not in lines:
            lines['line'] = layout.line()
        pen = QPen(YELLOW, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
        pen.setDashPattern([4., 8/3])
        for run in lines['line']:
            shape = QPainterPath(space.point(*run[0]))
            for spot in run[1:]:
                shape.lineTo(space.point(*spot))
            painter.strokePath(shape, QPen(QColor(0, 0, 0, 90), 3.))
            painter.strokePath(shape, pen)
        drag, hover = self.editor.drag, self.editor.hover
        live = drag['key'] if drag is not None and drag['kind'] == KIND else hover[1:] if hover and hover[0] == KIND else None
        stalk = QColor(YELLOW)
        stalk.setAlpha(190)
        for key, spot in self.shown(space).items():
            (x, y), _normal, _width = layout.dots[key]
            start, end = space.point(x, y), QPointF(*spot)
            painter.setPen(QPen(stalk, 1.2))
            painter.drawLine(start, end)
            painter.setPen(QPen(PEN, 1.2))
            painter.setBrush(DARK)
            painter.drawEllipse(start, 2.6, 2.6)
            ring_dot(painter, end, key == live)
        if live is not None and live in layout.dots:
            self._tip(painter, space.point(*layout.spot(live)), layout.dots[live][2])

    @staticmethod
    def _tip(painter, spot, width):
        """The width beside the dot held or pointed at, in the dark tip the size label uses."""
        text = tr('羽化 {width} px').format(width=round(width))
        font = ui_font(13)
        painter.setFont(font)
        box = QRectF(round(spot.x())+14, round(spot.y())-34, round(QFontMetricsF(font).horizontalAdvance(text))+20, 26)
        soft_shadow(painter, box, 8., 3., 6., .4)
        painter.setPen(QPen(TIP_EDGE, 1.))
        painter.setBrush(DARK)
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 7.5, 7.5)
        painter.setPen(TEXT)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
