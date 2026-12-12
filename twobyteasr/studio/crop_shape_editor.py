"""Draw and change the 裁剪 card's shape on the picture itself (2026-12-10).

While 「在画面上调整」 is on (the card turns it on when 椭圆 or 钢笔 is picked), the selected layer
shows its whole picture (no 铺满) with what the shape cuts away dimmed (``layer_crop.EDITING``, a
preview-only marker), and the compositor paints this editor in place of the transform box and
hands it the mouse and the keys first:

* 矩形 / 椭圆: drag on the picture for a new box (Shift: square / circle, Alt: from the middle); the
  eight handles resize it (Shift keeps its shape at a corner); a drag inside moves it.
* 钢笔: click to add points, press and drag to pull out curve handles; click the first point,
  double-click or press Enter to close. On a closed path: drag points and handles (Alt: the two
  handles of a point apart), double-click a point for smooth / corner, right-click or Delete
  removes a point, a click on the line adds one, a drag inside moves the whole path.

Each drag previews through the card and is one undo step when let go. Esc first drops a path
still being drawn, then leaves the editor. The values are the card's own (``LayerCards``): this
only turns pointer moves into them.
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF

from ..i18n import tr
from ..playback import crop_shape, layer_crop

LINE = '#7FE3B8'        # the transform box's colours (transform_gizmo)
RING = '#3FA57A'
HANDLE = 4.5            # half the side of a square handle, screen pixels
GRAB = 8.               # how near the pointer takes a handle or a point
LINE_GRAB = 6.          # how near it takes the line of a path
LEAST = .01             # the smallest box, a fraction of the picture
MOVED = 2.              # screen pixels a press must travel to count as a drag

HINTS = {
    'rect': '在外面拖出新框 · 拖八个手柄改大小 · 拖里面移动 · Esc 结束',
    'ellipse': '拖出椭圆，按住 Shift 画正圆 · 拖八个手柄改大小 · 拖里面移动 · Esc 结束',
    'draft': '点击加点，按住拖动拉出曲线 · 点第一个点、双击或回车闭合 · Esc 取消',
    'pen': '拖点或手柄改形状 · 双击点切换平滑 / 尖角 · 右键或 Delete 删点 · 点线段加点 · Esc 结束',
}
_KEYS = (Qt.Key.Key_Delete, Qt.Key.Key_Backspace, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape)


def _box_of(value):
    return (value['left']/100, value['top']/100, max(value['left']/100, 1-value['right']/100),
            max(value['top']/100, 1-value['bottom']/100))


def _clamp(value, low=0., high=1.):
    return min(high, max(low, value))


class CropShapeEditor:
    """The pointer side of the 裁剪 card's shape; ``cards`` is the page's ``LayerCards``."""

    def __init__(self, cards):
        self.cards = cards
        self.page = cards.page
        self.active = False
        self.clip_id = None
        self.draft = []             # pen points placed but not closed yet
        self.knots = ()             # the closed pen path being changed
        self.selected = None        # index of the chosen pen point
        self.drag = None
        self.hover = None
        self.pointer = None         # where the pointer is (picture fractions), for the open path's next line
        self.version = 0
        self.message = ''
        scene = self.scene()
        if scene is not None:
            scene.crop_editor = self

    # ---- the compositor's side
    def scene(self):
        return getattr(self.page, 'video_compositor', None)

    def wants(self, clip_id):
        return self.active and clip_id == self.clip_id

    def signature(self):
        return self.version

    def claims_key(self, event):
        return event.key() in _KEYS

    def marker(self, clip_id):
        """What the card's previews add while the shape is edited on the canvas."""
        return {layer_crop.EDITING: True} if self.wants(clip_id) else {}

    # ---- on and off
    def start(self):
        track, clip = self.cards._target()
        if clip is None or not self.cards.canvas_usable(track, clip):
            return False
        button = getattr(self.page, 'object_mask_button', None)
        if button is not None:                  # one tool on the picture at a time
            if button.isChecked():
                button.setChecked(False)
            if not getattr(self, '_watching_masks', False):
                button.toggled.connect(lambda on: on and self.stop())
                self._watching_masks = True
        if self.active and self.clip_id != clip.id:
            self.stop(sync=False)
        self.active, self.clip_id = True, clip.id
        self.draft, self.selected, self.drag, self.hover, self.message = [], None, None, None, ''
        self.load()
        self._mark(True)
        self.cards.editing_started()
        scene = self.scene()
        if scene is not None:       # Esc / Delete / Enter work at once, not only after a click on the picture
            scene.setFocus(Qt.FocusReason.OtherFocusReason)
        self.changed()
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
        return True

    def stop(self, sync=True):
        if not self.active:
            return
        scene = self.scene()
        if self.drag is not None and scene is not None:
            scene.releaseMouse()
        self._mark(False)
        self.active, self.drag, self.draft, self.hover, self.selected = False, None, [], None, None
        self.cards.editing_stopped()
        if scene is not None:
            scene.unsetCursor()
        self.changed()
        if sync and self.page.project is not None:
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))

    def _mark(self, on):
        overrides = self.page._video_effects_preview_overrides
        if on:
            overrides.setdefault(self.clip_id, {})[layer_crop.EDITING] = True
            return
        entry = overrides.get(self.clip_id)
        if entry is not None:
            entry.pop(layer_crop.EDITING, None)
            if not entry:
                overrides.pop(self.clip_id, None)

    def sync(self):
        """The card shows another clip or values: follow it (called from ``LayerCards.refresh``)."""
        if not self.active:
            return
        track, clip = self.cards._target()
        if clip is None or clip.id != self.clip_id or not self.cards.canvas_usable(track, clip):
            self.stop(sync=False)
            return
        if self.drag is None:
            self._mark(True)                    # a write or another tool's preview drops the marker
            self.load()
            self.changed()

    def load(self):
        """The closed path follows the card unless one is being drawn or dragged."""
        if self.drag is not None:
            return
        value = self.cards.crop_value()
        path = tuple(tuple(item) for item in value.get('path', ())) if value.get('shape') == 'pen' else ()
        self.knots = path if len(path) >= 3 else ()
        if self.selected is not None and self.selected >= len(self.knots):
            self.selected = None

    def changed(self):
        self.version += 1
        scene = self.scene()
        if scene is not None:       # the handles are composed with the picture: compose it again, once
            getattr(scene, '_redraw_now', scene.update)()

    # ---- places
    def _space(self):
        scene = self.scene()
        space = scene.crop_space() if scene is not None else None
        if space is None or space[0].width() <= 0 or space[0].height() <= 0:
            return None
        return space

    @staticmethod
    def _screen(space, u, v):
        local, matrix = space
        return matrix.map(QPointF(local.x()+u*local.width(), local.y()+v*local.height()))

    @staticmethod
    def _fraction(space, point):
        local, matrix = space
        inverse, ok = matrix.inverted()
        mapped = inverse.map(QPointF(point)) if ok else QPointF(point)
        return (mapped.x()-local.x())/local.width(), (mapped.y()-local.y())/local.height()

    def _mapped(self, space):
        """Picture fractions (n, 2) to screen points (n, 2), for the nearest point on the path."""
        local, matrix = space

        def mapped(points):
            xs = local.x()+points[:, 0]*local.width()
            ys = local.y()+points[:, 1]*local.height()
            return np.column_stack((matrix.m11()*xs+matrix.m21()*ys+matrix.dx(),
                                    matrix.m12()*xs+matrix.m22()*ys+matrix.dy()))
        return mapped

    @staticmethod
    def _near(a, b, reach=GRAB):
        return abs(a.x()-b.x()) <= reach and abs(a.y()-b.y()) <= reach

    def _shape(self):
        kind = self.cards.shape()
        if kind == 'pen' and not self.knots:
            return 'draft'
        return kind

    # ---- the box (矩形, 椭圆)
    def _box(self):
        return _box_of(self.cards.crop_value())

    def _box_points(self, space, box):
        left, top, right, bottom = box
        middle_x, middle_y = (left+right)/2, (top+bottom)/2
        spots = ((left, top), (right, top), (right, bottom), (left, bottom),
                 (middle_x, top), (right, middle_y), (middle_x, bottom), (left, middle_y))
        return [self._screen(space, u, v) for u, v in spots]

    def _box_hit(self, space, box, point):
        """A handle, ``move`` (inside the shape), or None: a drag there draws a new box. A box as large as
        the picture cannot move, so inside it a drag draws too (the ellipse 椭圆 starts as one)."""
        for index, spot in enumerate(self._box_points(space, box)):
            if self._near(spot, point):
                return 'handle', index
        left, top, right, bottom = box
        if right-left >= 1-1e-6 and bottom-top >= 1-1e-6:
            return None
        u, v = self._fraction(space, point)
        if self.cards.shape() == 'ellipse':
            width, height = max(1e-9, right-left), max(1e-9, bottom-top)
            inside = ((2*u-left-right)/width)**2+((2*v-top-bottom)/height)**2 <= 1
        else:
            inside = left <= u <= right and top <= v <= bottom
        return ('move', -1) if inside else None

    def _aspect(self, space):
        local, matrix = space
        wide = (matrix.m11()**2+matrix.m12()**2)**.5*local.width()
        high = (matrix.m21()**2+matrix.m22()**2)**.5*local.height()
        return wide/max(1e-9, high)

    def _dragged_box(self, space, point, modifiers):
        drag = self.drag
        u, v = self._fraction(space, point)
        start_u, start_v = drag['start']
        left, top, right, bottom = drag['box']
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        if drag['kind'] == 'move':
            du = _clamp(u-start_u, -left, 1-right)
            dv = _clamp(v-start_v, -top, 1-bottom)
            return left+du, top+dv, right+du, bottom+dv
        if drag['kind'] == 'new':
            du, dv = u-start_u, v-start_v
            if shift:                       # a square on the screen: a circle for 椭圆
                aspect = self._aspect(space)
                side = max(abs(du)*aspect, abs(dv))
                du, dv = (side/aspect if du >= 0 else -side/aspect), (side if dv >= 0 else -side)
            if alt:
                box = (start_u-abs(du), start_v-abs(dv), start_u+abs(du), start_v+abs(dv))
            else:
                box = (min(start_u, start_u+du), min(start_v, start_v+dv), max(start_u, start_u+du), max(start_v, start_v+dv))
            return self._fit(box)
        index = drag['index']
        moving = {0: ('left', 'top'), 1: ('right', 'top'), 2: ('right', 'bottom'), 3: ('left', 'bottom'),
                  4: ('top',), 5: ('right',), 6: ('bottom',), 7: ('left',)}[index]
        edges = dict(left=left, top=top, right=right, bottom=bottom)
        du, dv = u-start_u, v-start_v
        for name in moving:
            edges[name] += du if name in ('left', 'right') else dv
        if alt:                             # about the middle: the opposite edge moves the other way
            for name in moving:
                opposite = dict(left='right', right='left', top='bottom', bottom='top')[name]
                edges[opposite] -= du if name in ('left', 'right') else dv
        if shift and index < 4:             # keep the box's shape
            width, height = right-left, bottom-top
            if width > 0 and height > 0:
                new_w, new_h = abs(edges['right']-edges['left']), abs(edges['bottom']-edges['top'])
                scale = max(new_w/width, new_h/height)
                new_w, new_h = width*scale, height*scale
                if 'left' in moving:
                    edges['left'] = edges['right']-new_w
                else:
                    edges['right'] = edges['left']+new_w
                if 'top' in moving:
                    edges['top'] = edges['bottom']-new_h
                else:
                    edges['bottom'] = edges['top']+new_h
        box = (min(edges['left'], edges['right']), min(edges['top'], edges['bottom']),
               max(edges['left'], edges['right']), max(edges['top'], edges['bottom']))
        return self._fit(box)

    @staticmethod
    def _fit(box):
        left, top, right, bottom = (_clamp(value) for value in box)
        if right-left < LEAST:
            right = min(1., left+LEAST)
            left = right-LEAST
        if bottom-top < LEAST:
            bottom = min(1., top+LEAST)
            top = bottom-LEAST
        return left, top, right, bottom

    def _box_value(self, box):
        left, top, right, bottom = box
        return dict(self.cards.crop_value(), left=round(left*100, 1), top=round(top*100, 1),
                    right=round((1-right)*100, 1), bottom=round((1-bottom)*100, 1))

    # ---- the pen
    def _knot_at(self, space, knots, point):
        for index, item in enumerate(knots):
            if self._near(self._screen(space, *item[:2]), point):
                return index
        return None

    def _handle_at(self, space, point):
        if self.selected is None or not self.knots:
            return None
        item = self.knots[self.selected]
        if crop_shape.is_corner(item):
            return None
        for offset in (4, 2):               # the outgoing one first: it is the one just pulled
            if self._near(self._screen(space, *item[offset:offset+2]), point):
                return offset
        return None

    def _inside(self, space, point):
        path = crop_shape.outline_path('pen', None, self.knots, space[0])
        return space[1].map(path).contains(QPointF(point))

    def _write_path(self, knots):
        value = dict(self.cards.crop_value(), shape='pen', path=[list(item) for item in knots])
        self.cards.path = list(knots)
        self.cards.write_crop(value)

    def close_draft(self):
        if len(self.draft) < 3:
            return False
        knots, self.draft = tuple(self.draft), []
        self.knots, self.selected = knots, None
        self._write_path(knots)
        self.changed()
        return True

    def delete_point(self, index):
        if self.draft:
            if index is not None and index < len(self.draft):
                self.draft.pop(index)
                self.changed()
            return True
        if index is None or not self.knots:
            return False
        if len(self.knots) <= 3:
            self.say('路径至少要 3 个点；想重画请点卡片里的「重画」')
            return True
        knots = self.knots[:index]+self.knots[index+1:]
        self.knots, self.selected = knots, None
        self._write_path(knots)
        self.changed()
        return True

    def toggle_point(self, index):
        knots = list(self.knots)
        knots[index] = crop_shape.smoothed(knots, index) if crop_shape.is_corner(knots[index]) else crop_shape.cornered(knots[index])
        self.knots, self.selected = tuple(knots), index
        self._write_path(self.knots)
        self.changed()

    def say(self, text):
        self.message = text
        self.changed()

    # ---- the mouse
    def press(self, event):
        space = self._space()
        if space is None:
            return False
        point = event.position()
        scene = self.scene()
        scene.setFocus(Qt.FocusReason.MouseFocusReason)
        self.message = ''
        kind = self.cards.shape()
        if event.button() == Qt.MouseButton.RightButton:
            if kind == 'pen':
                self.delete_point(self._knot_at(space, self.draft or self.knots, point))
            return True
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        if kind == 'pen':
            started = self._pen_press(space, point)
        else:
            box = self._box()
            hit = self._box_hit(space, box, point)
            start = tuple(_clamp(value) for value in self._fraction(space, point))
            self.drag = dict(kind='new' if hit is None else hit[0], index=-1 if hit is None else hit[1],
                             start=start, box=box, origin=QPointF(point), moved=False)
            started = True
        if started:
            scene.grabMouse()
            self.changed()
        return True

    def _pen_press(self, space, point):
        u, v = (_clamp(value) for value in self._fraction(space, point))
        origin = QPointF(point)
        if not self.knots:                  # drawing: a click adds a point, a drag pulls its curve
            if len(self.draft) >= 3 and self._near(self._screen(space, *self.draft[0][:2]), point):
                self.close_draft()
                return False
            index = self._knot_at(space, self.draft, point)
            if index is not None:
                self.drag = dict(kind='draft-point', index=index, origin=origin, moved=False, before=self.draft[index])
                return True
            self.draft.append(crop_shape.knot(u, v))
            self.drag = dict(kind='pull', index=len(self.draft)-1, origin=origin, moved=False)
            return True
        handle = self._handle_at(space, point)
        if handle is not None:
            self.drag = dict(kind='handle', index=self.selected, offset=handle, origin=origin, moved=False, knots=self.knots)
            return True
        index = self._knot_at(space, self.knots, point)
        if index is not None:
            self.selected = index
            self.drag = dict(kind='point', index=index, origin=origin, moved=False, knots=self.knots)
            return True
        segment, t, distance = crop_shape.nearest_on_contour(self.knots, self._mapped(space), (point.x(), point.y()))
        if distance <= LINE_GRAB:           # a click on the line adds a point there
            self.knots = crop_shape.split(self.knots, segment, t)
            self.selected = segment+1
            self.drag = dict(kind='point', index=self.selected, origin=origin, moved=True, knots=self.knots)
            return True
        if self._inside(space, point):
            self.drag = dict(kind='path', origin=origin, moved=False, knots=self.knots, start=(u, v))
            return True
        self.selected = None
        return False

    def move(self, event):
        space = self._space()
        if space is None:
            return False
        point = event.position()
        drag = self.drag
        if drag is None:
            self._hover(space, point)
            return False
        if not drag['moved'] and self._near(point, drag['origin'], MOVED):
            return True                     # a click that shook a little is still a click
        drag['moved'] = True
        if self.cards.shape() != 'pen':
            box = self._dragged_box(space, point, event.modifiers())
            drag['last'] = box
            self.cards.preview_crop(self._box_value(box))
            self.changed()
            return True
        u, v = self._fraction(space, point)
        kind = drag['kind']
        if kind == 'pull':
            x, y = self.draft[drag['index']][:2]
            self.draft[drag['index']] = (x, y, 2*x-u, 2*y-v, u, v)
            self.changed()
            return True
        if kind == 'draft-point':
            x, y = drag['before'][:2]
            du, dv = _clamp(u)-x, _clamp(v)-y
            self.draft[drag['index']] = tuple(value+(dv if i % 2 else du) for i, value in enumerate(drag['before']))
            self.changed()
            return True
        knots = list(drag['knots'])
        if kind == 'handle':
            index, offset = drag['index'], drag['offset']
            item = list(knots[index])
            item[offset:offset+2] = (u, v)
            if not event.modifiers() & Qt.KeyboardModifier.AltModifier:
                other = 2 if offset == 4 else 4     # the pair stays one smooth curve
                item[other:other+2] = (2*item[0]-u, 2*item[1]-v)
            knots[index] = tuple(item)
        elif kind == 'point':
            index = drag['index']
            item = knots[index]
            du, dv = _clamp(u)-item[0], _clamp(v)-item[1]
            knots[index] = tuple(value+(dv if i % 2 else du) for i, value in enumerate(item))
        else:                               # the whole path
            start_u, start_v = drag['start']
            xs = [item[0] for item in knots]
            ys = [item[1] for item in knots]
            du = _clamp(u-start_u, -min(xs), 1-max(xs))
            dv = _clamp(v-start_v, -min(ys), 1-max(ys))
            knots = [tuple(value+(dv if i % 2 else du) for i, value in enumerate(item)) for item in knots]
        self.knots = tuple(knots)
        self.cards.path = list(self.knots)
        self.cards.preview_crop(dict(self.cards.crop_value(), shape='pen', path=[list(item) for item in self.knots]))
        self.changed()
        return True

    def release(self, event):
        drag, self.drag = self.drag, None
        scene = self.scene()
        if drag is None:
            return event.button() == Qt.MouseButton.RightButton
        scene.releaseMouse()
        if self.cards.shape() != 'pen':
            if drag['moved'] and 'last' in drag:
                self.cards.write_crop(self._box_value(drag['last']))
            self.changed()
            return True
        if drag['kind'] in ('pull', 'draft-point'):
            self.changed()
            return True
        if drag['moved']:
            self._write_path(self.knots)
        self.changed()
        return True

    def double_click(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.cards.shape() != 'pen':
            return True
        space = self._space()
        if space is None:
            return False
        if not self.knots:
            if self.drag is not None:
                self.scene().releaseMouse()
                self.drag = None
            self.close_draft()
            return True
        index = self._knot_at(space, self.knots, event.position())
        if index is not None:
            self.toggle_point(index)
        return True

    def key(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            if self.draft:
                self.draft = []
                self.changed()
            else:
                self.stop()
            return True
        if self.cards.shape() != 'pen':
            return key in _KEYS
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.close_draft()
            return True
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_point(len(self.draft)-1 if self.draft else self.selected)
            return True
        return False

    def _hover(self, space, point):
        scene = self.scene()
        kind = self.cards.shape()
        cursor = Qt.CursorShape.CrossCursor
        hover = None
        if kind != 'pen':
            hit = self._box_hit(space, self._box(), point)
            if hit is not None and hit[0] == 'handle':
                hover = hit
                cursor = (Qt.CursorShape.SizeFDiagCursor if hit[1] in (0, 2) else Qt.CursorShape.SizeBDiagCursor if hit[1] in (1, 3)
                          else Qt.CursorShape.SizeVerCursor if hit[1] in (4, 6) else Qt.CursorShape.SizeHorCursor)
            elif hit is not None:
                cursor = Qt.CursorShape.SizeAllCursor
        elif not self.knots:
            self.pointer = self._fraction(space, point)
            if len(self.draft) >= 3 and self._near(self._screen(space, *self.draft[0][:2]), point):
                hover, cursor = ('close', 0), Qt.CursorShape.PointingHandCursor
            if self.draft:
                self.changed()              # the line to the pointer follows it
        else:
            handle = self._handle_at(space, point)
            index = self._knot_at(space, self.knots, point)
            if handle is not None:
                hover, cursor = ('handle', handle), Qt.CursorShape.PointingHandCursor
            elif index is not None:
                hover, cursor = ('point', index), Qt.CursorShape.PointingHandCursor
            elif crop_shape.nearest_on_contour(self.knots, self._mapped(space), (point.x(), point.y()))[2] <= LINE_GRAB:
                hover = ('line', 0)
            elif self._inside(space, point):
                cursor = Qt.CursorShape.SizeAllCursor
        scene.setCursor(cursor)
        if hover != self.hover:
            self.hover = hover
            self.changed()

    # ---- painting (into the compositor's handle layer)
    def paint(self, painter, local, matrix):
        space = (local, matrix)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        kind = self._shape()
        if kind in ('rect', 'ellipse'):
            self._paint_box(painter, space, kind)
        elif kind == 'pen':
            self._paint_path(painter, space)
        else:
            self._paint_draft(painter, space)
        self._paint_hint(painter, kind)
        painter.restore()

    @staticmethod
    def _stroke(painter, path, dashed=False):
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(0, 0, 0, 90), 3.))
        painter.drawPath(path)
        pen = QPen(QColor(LINE), 1.5)
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawPath(path)

    @staticmethod
    def _square(painter, spot, live=False, filled=False):
        size = HANDLE+(1. if live else 0.)
        rect = QRectF(spot.x()-size, spot.y()-size, 2*size, 2*size)
        painter.setPen(QPen(QColor(0, 0, 0, 80), 3.))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        painter.setPen(QPen(QColor(RING), 1.))
        painter.setBrush(QColor(LINE) if filled or live else QColor('#FFFFFF'))
        painter.drawRect(rect)

    @staticmethod
    def _dot(painter, spot, live=False):
        radius = 3.5+(1. if live else 0.)
        painter.setPen(QPen(QColor(0, 0, 0, 80), 3.))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(spot, radius, radius)
        painter.setPen(QPen(QColor(RING), 1.))
        painter.setBrush(QColor('#FFFFFF') if not live else QColor(LINE))
        painter.drawEllipse(spot, radius, radius)

    def _paint_box(self, painter, space, kind):
        local, matrix = space
        box = self.drag['last'] if self.drag is not None and 'last' in self.drag else self._box()
        frame = QPainterPath()
        frame.addPolygon(QPolygonF([self._screen(space, u, v) for u, v in
                                    ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3]))]))
        frame.closeSubpath()
        if kind == 'ellipse':
            self._stroke(painter, frame, dashed=True)
            self._stroke(painter, matrix.map(crop_shape.outline_path('ellipse', box, (), local)))
        else:
            self._stroke(painter, frame)
        live = self.hover[1] if self.hover and self.hover[0] == 'handle' else None
        if self.drag is not None and self.drag['kind'] == 'handle':
            live = self.drag['index']
        for index, spot in enumerate(self._box_points(space, box)):
            self._square(painter, spot, live == index)

    def _paint_path(self, painter, space):
        local, matrix = space
        self._stroke(painter, matrix.map(crop_shape.outline_path('pen', None, self.knots, local)))
        if self.selected is not None and self.selected < len(self.knots):
            item = self.knots[self.selected]
            if not crop_shape.is_corner(item):
                centre = self._screen(space, *item[:2])
                for offset in (2, 4):
                    spot = self._screen(space, *item[offset:offset+2])
                    painter.setPen(QPen(QColor(LINE), 1.))
                    painter.drawLine(centre, spot)
                    self._dot(painter, spot, self.hover == ('handle', offset))
        for index, item in enumerate(self.knots):
            self._square(painter, self._screen(space, *item[:2]), self.hover == ('point', index), index == self.selected)

    def _paint_draft(self, painter, space):
        if not self.draft:
            return
        local, matrix = space
        path = QPainterPath()
        path.moveTo(self._screen(space, *self.draft[0][:2]))
        for start, end in zip(self.draft, self.draft[1:]):
            path.cubicTo(self._screen(space, *start[4:6]), self._screen(space, *end[2:4]), self._screen(space, *end[:2]))
        self._stroke(painter, path)
        if self.pointer is not None and self.drag is None:
            last = self.draft[-1]
            ahead = QPainterPath()
            ahead.moveTo(self._screen(space, *last[:2]))
            ahead.cubicTo(self._screen(space, *last[4:6]), self._screen(space, *self.pointer), self._screen(space, *self.pointer))
            self._stroke(painter, ahead, dashed=True)
        last = self.draft[-1]
        if not crop_shape.is_corner(last):
            centre = self._screen(space, *last[:2])
            for offset in (2, 4):
                spot = self._screen(space, *last[offset:offset+2])
                painter.setPen(QPen(QColor(LINE), 1.))
                painter.drawLine(centre, spot)
                self._dot(painter, spot)
        closing = self.hover == ('close', 0)
        for index, item in enumerate(self.draft):
            spot = self._screen(space, *item[:2])
            if index == 0 and len(self.draft) >= 3:
                painter.setPen(QPen(QColor(LINE), 1.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(spot, HANDLE+4+(2 if closing else 0), HANDLE+4+(2 if closing else 0))
            self._square(painter, spot, closing and index == 0, index == len(self.draft)-1)

    def _paint_hint(self, painter, kind):
        text = self.message or tr(HINTS[kind])
        device = painter.device()
        width = device.width()/max(1., device.devicePixelRatioF()) if device is not None else 800.
        font = painter.font()
        font.setPixelSize(12)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        room = max(120., width-24.)
        shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room-20)
        box = QRectF(0, 0, metrics.horizontalAdvance(shown)+20, metrics.height()+10)
        box.moveCenter(QPointF(width/2, 10+box.height()/2))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(20, 22, 24, 200))
        painter.drawRoundedRect(box, box.height()/2, box.height()/2)
        painter.setPen(QColor('#FFD27A') if self.message else QColor('#F4F2EC'))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, shown)
