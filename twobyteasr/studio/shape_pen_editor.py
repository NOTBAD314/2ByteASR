"""The 形状 card's tools on the picture (2026-12-10, M1-3, R1-4..R1-8).

``tool`` is one of 图层 ('layer'), 选择, 钢笔, 加点, 删点, 转换点, 羽化, 矩形, 椭圆, 星形 (``set_tool``).
图层 is this editor off: the compositor's own transform box. With any other tool on, the compositor
paints this editor in place of the transform box and hands it the mouse and the keys first
(``scene.shape_editor``, the crop editor's contract). The tool column and the hint bar on the picture
are ``shape_canvas_tools``; 选择 and the drawing tools are ``shape_select_tool``, 羽化 is ``shape_feather_tool``; this module is the
contract, the tool model, the keys, and the pen with its one-action tools. Paths are in layer pixels
(``content_shapes``); every hit test is in screen pixels, so zoom does not change the reach.

* 钢笔, drawing: a click on empty picture starts a path; click = corner, press and drag = smooth vertex
  (outgoing handle under the pointer, incoming mirrored). The first vertex stays a draft; the second
  makes the path (``card.add_path``) and every further vertex is one undo step, so the shape shows
  itself while it is drawn. A click on the first vertex closes it, Enter or a double-click leaves it
  open, Backspace takes the last vertex back (the hint bar has 撤一个点 / 取消 / 完成 too).
* 钢笔, editing (After Effects / Figma): drag a vertex (with its handles) or a handle (a smooth vertex
  keeps its other handle in line, at its own length; Alt: only this handle). Alt-click or double-click
  a vertex: corner / smooth. A click on a line adds a vertex there without changing the outline (in
  every path key too). Shift keeps a drag on 45° steps. Delete removes the chosen vertex.
* 加点 adds on a line, 删点 removes a vertex, 转换点 toggles corner / smooth (a drag from a vertex pulls
  out mirrored handles, a drag of a handle moves only it). The cursor's badge says what a click does.
* Keys while a tool is on and the picture has the focus: V 选择, P 钢笔, + 加点, - 删点, Shift+C 转换点,
  F 羽化, M 矩形, L 椭圆, Shift+L 星形; Esc goes back to 选择, and from 选择 to 图层.

A drag previews through the card (``preview=True``) and is one undo step when let go; a click that
does not move writes nothing. With 路径关键帧 on, the card turns each path edit into a key at the
playhead.
"""
from __future__ import annotations

import copy
import math

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen

from ..timeline import content_shapes as cs
from .crop_shape_editor import MOVED
from .shape_canvas_geometry import (Space, copy_path, corner, line_at, linked, near, neighbours, qpath, smoothed,
                                    snapped, still)
from .shape_feather_tool import KIND as FEATHER, FeatherTool, available as feather_available
from .shape_canvas_tools import (DRAW_TOOLS, HINTS, NAMES, POINT_TOOLS, SEL, CanvasTools, paint_pens, pen_cursor,
                                 tool_for_key)
from .shape_select_tool import SELECT_KINDS, SelectTool

__all__ = ['HINTS', 'NAMES', 'ShapePenEditor', 'smoothed']

_KEYS = (Qt.Key.Key_Delete, Qt.Key.Key_Backspace, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape)
_Space, _qpath, _line_at = Space, qpath, line_at       # the names the tests and the acceptance audit knew


class ShapePenEditor:
    """The pointer side of the 形状 card on the picture; ``card`` is the page's ``ShapeCard``."""

    def __init__(self, card):
        self.card = card
        self.page = card.page
        self.tool = 'layer'
        self.active = False         # any tool but 图层
        self.clip_id = None
        self.current = 0            # the active pen path: its index in the chosen shape's paths
        self.selected = None        # the chosen vertex of the active path
        self.drawing = False        # a path is being drawn (its last vertex follows the next click)
        self.local = []             # its vertices while it is still a draft (before the second one)
        self.fresh = False          # the path being drawn made its own shape: closing it fills it
        self.want_new = False       # 添加 → 钢笔路径: the next path is a new shape
        self.drag = None
        self.hover = None
        self.hover_hint = None      # a hint for what is under the pointer (HINTS key), or None
        self.cursor_badge = None    # the pen cursor's badge ('', 'close', 'add', 'delete', 'convert'), None: no pen cursor
        self.pointer = None         # layer pixels, for the line to the next vertex while drawing
        self.inserted = None        # (path, vertex) a click on a line just added: a double-click leaves it
        self.version = 0
        self.size = (1., 1.)
        self.pens = {}              # pen path index -> path at the loaded moment (a drag swaps in its copy)
        self.outlines = []          # the chosen shape's rectangles, ellipses and stars as paths
        self.shapes = {}            # source index -> the chosen shape's rectangle, ellipse or star
        self.kind = None            # the chosen shape's first source type
        self.layer_value = None     # the layer as loaded, and its moment
        self.ms = 0
        self.stamp = None
        self.select = SelectTool(self)
        self.feather = FeatherTool(self)
        self.tools = None
        scene = self.scene()
        if scene is not None:
            scene.shape_editor = self
            self.tools = CanvasTools(self, scene)

    # ---- the compositor's side
    def scene(self):
        return getattr(self.page, 'video_compositor', None)

    def wants(self, clip_id):
        if self.active:
            scene = self.scene()
            crop = getattr(scene, 'crop_editor', None) if scene is not None else None
            if crop is not None and getattr(crop, 'active', False):     # the 裁剪 card took the picture
                QTimer.singleShot(0, self.stop)
                return False
        return self.active and clip_id == self.clip_id

    def signature(self):
        return self.version, self._stamp()

    def blocked(self):
        """The 裁剪 card's editor or the object mask tool has the picture: no shape tool can be on (R1-8)."""
        scene = self.scene()
        crop = getattr(scene, 'crop_editor', None) if scene is not None else None
        button = getattr(self.page, 'object_mask_button', None)
        return bool((crop is not None and getattr(crop, 'active', False)) or (button is not None and button.isChecked()))

    def claims_key(self, event):
        return event.key() in _KEYS or tool_for_key(event) is not None

    # ---- what the card asks
    def selected_vertex(self):
        if self.drawing or self.selected is None or self.current not in self.pens:
            return None
        return self.current, self.selected

    def source_index(self):
        return self.current

    def vertex_moved_to_front(self):
        if self.selected is not None:
            self.selected = 0
        self.load()
        self.changed()

    def hint_key(self):
        tool = self.tool
        if tool in DRAW_TOOLS:
            return tool
        if tool == 'select':
            return self.hover_hint or (f'select_{self.kind}' if self.kind else 'select_none')
        if tool == 'feather':
            return self.hover_hint or 'feather'
        if tool in ('add', 'delete', 'convert'):
            return tool if self.pens else 'no_points'
        if self.hover_hint:
            return self.hover_hint
        if self.drawing:
            return 'draw'
        return 'edit' if self.pens else 'empty'

    def hint(self):
        return HINTS[self.hint_key()]

    def item_changed(self):
        """Another shape is chosen (or the chosen one went away): nothing chosen, nothing being drawn."""
        self._end_drag()
        self.drawing, self.local, self.fresh, self.want_new = False, [], False, False
        self.selected, self.current, self.hover, self.inserted, self.hover_hint = None, 0, None, None, None
        if self.active:
            self.load()
            self.changed()

    # ---- the tools
    def set_tool(self, name):
        """Pick a tool; False when it cannot be on (no editable shape layer shown). 'layer' turns the editor off."""
        if name not in NAMES or name == FEATHER and not feather_available():
            return False
        if name == 'layer':
            self.stop()
            return True
        if self.active and name == self.tool:
            return True
        if self.drawing:                # a path being drawn ends open
            self._finish()
        self._end_drag()
        self.want_new = False
        if not self.active:
            self.tool = name
            if not self._activate():
                self.tool = 'layer'
                return False
        else:
            self.tool = name
            self.hover, self.inserted, self.hover_hint = None, None, None
            self.load()
        self._tool_set()
        return True

    def start(self, new=False):
        """钢笔 on (``new``: 添加 → 钢笔路径, the next path is a new shape)."""
        if self.drawing:
            self._finish()
        was, self.tool = self.tool, 'pen'
        if not self._activate(new):
            self.tool = was if self.active else 'layer'
            return False
        self._tool_set()
        return True

    def _activate(self, new=False):
        track, clip = self.card.target()
        if clip is None or not self.card.editable(track, clip) or self.card.layer() is None:
            return False
        if self.blocked():                      # R1-8: their picture; they stay on
            return False
        scene = self.scene()
        if scene is not None:
            scene.shape_editor = self
        button = getattr(self.page, 'object_mask_button', None)
        if button is not None and not getattr(self, '_watching_masks', False):
            button.toggled.connect(lambda on: on and self.stop())
            self._watching_masks = True
        if self.active and self.clip_id != clip.id:
            tool = self.tool
            self.stop(sync=False)
            self.tool = tool
        self._end_drag()
        newly = not self.active
        self.active, self.clip_id = True, clip.id
        self.drawing, self.local, self.fresh, self.want_new = False, [], False, bool(new)
        self.selected, self.hover, self.inserted, self.hover_hint = None, None, None, None
        self.load()
        if newly:
            self.card.editing_started()
        if scene is not None:       # Esc / Delete / Enter and the tool keys work at once, not only after a click
            scene.setFocus(Qt.FocusReason.OtherFocusReason)
        self.changed()
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
        return True

    def stop(self, sync=True):
        if not self.active:
            self.tool = 'layer'
            return
        self._end_drag()
        self.active, self.drawing, self.local, self.want_new, self.fresh = False, False, [], False, False
        self.hover, self.selected, self.inserted, self.hover_hint, self.cursor_badge = None, None, None, None, None
        self.tool = 'layer'
        self.card.editing_stopped()
        scene = self.scene()
        if scene is not None:
            scene.unsetCursor()
        self._tool_set()
        if sync and self.page.project is not None:
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))

    def _tool_set(self):
        """After every tool change: the cursor, the pieces on the picture, the card."""
        scene = self.scene()
        if scene is not None and self.active:
            if self.tool in POINT_TOOLS:
                self.cursor_badge = ''
                scene.setCursor(pen_cursor('', scene.devicePixelRatioF()))
            else:
                self.cursor_badge = None
                scene.setCursor(Qt.CursorShape.CrossCursor if self.tool in DRAW_TOOLS else Qt.CursorShape.ArrowCursor)
        self.changed()
        if self.tools is not None:
            self.tools.follow()
        told = getattr(self.card, 'tool_changed', None)
        if told is not None:
            told(self.tool)

    def _end_drag(self):
        """A drag cut short: the mouse is let go and its preview taken off the canvas."""
        drag, self.drag = self.drag, None
        if drag is None:
            return
        scene = self.scene()
        if scene is not None:
            scene.releaseMouse()
        if drag.get('moved') and self.clip_id is not None:
            self.page._video_effects_preview_overrides.pop(self.clip_id, None)

    def sync(self):
        """The card shows another clip or values: follow it (called from ``ShapeCard.refresh``)."""
        if not self.active:
            return
        track, clip = self.card.target()
        if clip is None or clip.id != self.clip_id or not self.card.editable(track, clip) or self.card.layer() is None:
            self.stop(sync=False)
            return
        if self.drag is None:
            self.load()
            self.changed()

    def load(self):
        """The chosen shape's paths at the playhead, as the canvas shows them (a dragged value included)."""
        self.stamp = self._stamp()
        layer = self.card.layer()
        self.pens, self.outlines, self.shapes, self.kind = {}, [], {}, None
        self.layer_value = layer
        if layer is None:
            return
        self.size = tuple(layer['doc']['size'])
        item = None if self.want_new else self.card.item(layer)
        self.ms = ms = self.card.source_ms()
        for index, source in enumerate(item['paths'] if item else ()):
            if source['type'] == 'path':
                self.pens[index] = cs.sample_path(source, ms)
            else:
                self.shapes[index] = source
                self.outlines.append(cs.source_to_path(source))
        if item and item['paths']:
            self.kind = item['paths'][0]['type']
        if self.current not in self.pens:
            self.current = next(iter(self.pens), 0)
            self.selected = None
        path = self.pens.get(self.current)
        if self.drawing and not self.local and (path is None or path['closed']):
            self.drawing = False                # the path being drawn went away (an undo, say)
        if self.selected is not None and (path is None or self.selected >= len(path['pts'])):
            self.selected = None

    def _stamp(self):
        """What the shown paths depend on: the moment, the stored and the dragged value, the chosen shape."""
        track, clip = self.card.target()
        if clip is None:
            return None
        stored = (clip.effects or {}).get(cs.KEY)
        shown = self.page._video_effects_preview_overrides.get(clip.id, {}).get(cs.KEY)
        return self.card.source_ms(), id(stored), id(shown), self.card.item_index, self.want_new

    def changed(self):
        self.version += 1
        scene = self.scene()
        if scene is not None:       # the overlay is composed with the picture: compose it again, once
            getattr(scene, '_redraw_now', scene.update)()
        if self.tools is not None:
            self.tools.refresh()

    def _tell_card(self):
        """The card's controls follow what is chosen or drawn (and the editor reloads with it)."""
        self.card.refresh()

    # ---- places
    def _space(self):
        scene = self.scene()
        space = scene.crop_space() if scene is not None else None
        if space is None or space[0].width() <= 0 or space[0].height() <= 0:
            return None
        return Space(space[0], space[1], self.size)

    def _drawn(self):
        """The vertices of the path being drawn (the draft's or the stored path's)."""
        if self.local:
            return self.local
        path = self.pens.get(self.current)
        return path['pts'] if path is not None else []

    def _shown_handles(self):
        """(vertex, side) of the handles on the canvas: the chosen vertex's and its neighbours' (as AE), or
        the last drawn vertex's."""
        path = self.pens.get(self.current)
        if self.drawing:
            points = self._drawn()
            spots = [len(points)-1] if points else []
        elif path is None or self.selected is None or self.selected >= len(path['pts']):
            return []
        else:
            points = path['pts']
            spots = [self.selected, *neighbours(len(points), self.selected, path['closed'])]
        return [(vertex, side) for vertex in dict.fromkeys(spots) for side in (2, 4) if not still(points[vertex], side)]

    def _hit(self, space, x, y):
        """What is under (x, y): ('handle', path, vertex, side), ('vertex', path, vertex),
        ('line', path, segment, t) or None. The nearest handle or vertex wins; on a tie the active path's
        vertex, then a handle, then another path's vertex. Lines only when no handle or vertex is in reach."""
        best = None
        path = self.pens.get(self.current)
        if path is not None:
            for vertex, side in self._shown_handles():
                row = path['pts'][vertex]
                distance = near(space.screen(row[side], row[side+1]), x, y)
                if distance is not None and (best is None or (distance, 1) < best[0]):
                    best = (distance, 1), ('handle', self.current, vertex, side)
        for index in [self.current, *(i for i in self.pens if i != self.current)]:
            if index not in self.pens:
                continue
            rank = 0 if index == self.current else 2
            for vertex, row in enumerate(self.pens[index]['pts']):
                distance = near(space.screen(row[0], row[1]), x, y)
                if distance is not None and (best is None or (distance, rank) < best[0]):
                    best = (distance, rank), ('vertex', index, vertex)
        if best is not None:
            return best[1]
        for index in [self.current, *(i for i in self.pens if i != self.current)]:
            if index in self.pens:
                found = line_at(space, self.pens[index], x, y)
                if found is not None:
                    return ('line', index, *found)
        return None

    # ---- writing
    def _working(self, index):
        """A copy of path ``index`` that a drag changes; the canvas draws it meanwhile."""
        working = copy_path(self.pens[index])
        self.pens[index] = working
        return working

    def _reload(self):
        self.load()
        self.changed()

    def _write(self, index, path, label, preview=False):
        return self.card.write_path(index, path, label, preview=preview)

    def _edit(self, change, label, preview=False):
        """``change(layer, item)`` on a copy of the stored layer's chosen shape, written as one step."""
        layer = copy.deepcopy(self.card.stored_layer())
        items = layer['doc']['items'] if layer else []
        if not 0 <= self.card.item_index < len(items):
            return False
        change(layer, items[self.card.item_index])
        return self.card.write_layer(layer, label, preview=preview)

    def _begin_path(self):
        """The draft's second vertex is down: the path goes into the document (one undo step)."""
        layer = self.card.stored_layer()
        if layer is not None and self.want_new:
            self.card.item_index = len(layer['doc']['items'])       # past the end: add_path makes a new shape
        index = self.card.add_path(dict(closed=False, pts=self.local), '钢笔路径')
        if index is None:
            self.drawing, self.local = False, []
            self._tell_card()
            return
        self.fresh, self.want_new = index == 0, False
        self.current, self.local, self.selected = index, [], None
        self._tell_card()

    def _finish(self):
        """Drawing ends with the path open (a lone draft vertex is dropped)."""
        if not self.drawing:
            return False
        self.drawing, self.local, self.fresh, self.pointer, self.hover_hint = False, [], False, None, None
        self._tell_card()
        return True

    def _close(self, path):
        index = self.current
        path = dict(path, closed=True)
        if self.fresh:              # its own shape, made open (stroked): closed, it is filled as add_path fills one
            ms = self.card.source_ms()

            def change(_layer, item):
                item['paths'][index] = cs.edit_path(item['paths'][index], ms, path)
                item['fill'] = dict(item['fill'], on=True)
                item['stroke'] = dict(item['stroke'], on=False)
            self._edit(change, '闭合路径')
        else:
            self._write(index, path, '闭合路径')
        self.drawing, self.local, self.fresh, self.pointer, self.hover_hint = False, [], False, None, None
        self._tell_card()

    def _take_back(self):
        """Backspace while drawing: the last vertex goes. Back to a lone draft vertex, the path leaves the
        document again (and its own shape with it)."""
        if self.local:
            self.local.pop()
            if not self.local:
                self.drawing = False
            self._tell_card()
            return
        path = self.pens.get(self.current)
        if path is None:
            self._finish()
            return
        if len(path['pts']) > 2:
            self.card.remove_vertex(self.current, len(path['pts'])-1, '删除路径点')
            self._reload()
            return
        index, chosen, fresh = self.current, self.card.item_index, self.fresh

        def change(layer, item):
            del item['paths'][index]
            if fresh and not item['paths']:
                del layer['doc']['items'][chosen]
        # the draft is back before the write: the card reloads this editor while it writes
        self.local, self.fresh = [list(path['pts'][0])], False
        if not self._edit(change, '删除路径点'):
            self.local, self.fresh = [], fresh
        elif fresh:
            self.card.item_index, self.want_new = max(0, chosen-1), True
        self._tell_card()

    # what the hint bar's buttons do (and Backspace / Enter)
    def take_back(self):
        if not self.drawing:
            return False
        self._take_back()
        self.changed()
        return True

    def finish_drawing(self):
        done = self._finish()
        self.changed()
        return done

    def cancel_drawing(self):
        """取消: the path being drawn goes (a draft, or the stored path and its own shape, as one undo step)."""
        if not self.drawing:
            return False
        path = None if self.local else self.pens.get(self.current)
        index, chosen, fresh = self.current, self.card.item_index, self.fresh
        self.drawing, self.local, self.fresh, self.pointer, self.hover_hint = False, [], False, None, None
        if path is not None:
            def change(layer, item):
                if 0 <= index < len(item['paths']):
                    del item['paths'][index]
                if fresh and not item['paths']:
                    del layer['doc']['items'][chosen]
            if self._edit(change, '取消路径') and fresh:
                self.card.item_index = max(0, chosen-1)
            self.selected, self.current = None, 0
        self._tell_card()
        self._reload()
        return True

    def toggle(self, index, vertex):
        """Corner ⇄ smooth (one undo step)."""
        path = copy_path(self.pens[index])
        row = path['pts'][vertex]
        path['pts'][vertex] = smoothed(path, vertex) if corner(row) else [row[0], row[1]]*3
        self.current, self.selected = index, vertex
        self._write(index, path, '切换平滑 / 尖角')
        self._reload()

    def delete_selected(self):
        if self.selected is None or self.current not in self.pens:
            return False
        self.card.remove_vertex(self.current, self.selected, '删除路径点')
        self.selected = None
        self._tell_card()
        return True

    # ---- the mouse
    def press(self, event):
        space = self._space()
        if space is None:
            return False
        scene = self.scene()
        scene.setFocus(Qt.FocusReason.MouseFocusReason)
        if event.button() == Qt.MouseButton.RightButton:
            return True
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        point = event.position()
        modifiers = event.modifiers()
        tool = self.tool
        if tool == 'select':
            started = self.select.press(space, point, modifiers)
        elif tool == 'feather':
            started = self.feather.press(space, point)
        elif tool in DRAW_TOOLS:
            started = self.select.press_draw(space, point, modifiers)
        elif tool != 'pen':
            started = self._press_point_tool(space, point, modifiers)
        elif self.drawing:
            started = self._press_drawing(space, point, modifiers)
        else:
            started = self._press_editing(space, point, modifiers)
        if started:
            scene.grabMouse()
        self.changed()
        return True

    def _press_drawing(self, space, point, modifiers):
        x, y = point.x(), point.y()
        points = self._drawn()
        if not points:
            self.drawing = False
            return self._press_editing(space, point, modifiers)
        if len(points) >= 2 and near(space.screen(*points[0][:2]), x, y) is not None:
            working = self._working(self.current)
            self.drag = dict(kind='close', index=0, origin=QPointF(point), moved=False, working=working)
            return True
        last = points[-1]
        if near(space.screen(*last[:2]), x, y) is not None:
            return False                    # a second click on the last vertex adds nothing
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            x, y = snapped(space.screen(*last[:2]), (x, y), False)
        u, v = space.layer(x, y)
        row = [u, v, u, v, u, v]
        if self.local:
            self.local.append(row)
            self.drag = dict(kind='pull', index=len(self.local)-1, origin=QPointF(point), moved=False, working=None)
            return True
        working = self._working(self.current)
        working['pts'].append(row)
        self._write(self.current, working, '钢笔加点', preview=True)
        self.drag = dict(kind='pull', index=len(working['pts'])-1, origin=QPointF(point), moved=False, working=working)
        return True

    def _press_editing(self, space, point, modifiers):
        x, y = point.x(), point.y()
        self.inserted = None
        hit = self._hit(space, x, y)
        if hit is None:                     # empty picture: a new path starts here
            u, v = space.layer(x, y)
            self.drawing, self.local, self.selected, self.fresh = True, [[u, v, u, v, u, v]], None, False
            self.pointer = (u, v)
            self.drag = dict(kind='pull', index=0, origin=QPointF(point), moved=False, working=None)
            self._tell_card()
            return True
        if hit[0] == 'line' and hit[1] != self.current:   # another path's line: that path becomes the active one
            self.current, self.selected = hit[1], None
            self._tell_card()
            return False
        if hit[0] == 'line':
            return self._insert_on_line(hit, point)
        return self._press_point(hit, space, point, modifiers)

    def _insert_on_line(self, hit, point):
        """A vertex where the line was clicked (one undo step), chosen, and dragged while the button is down."""
        index, segment, t = hit[1:4]
        self.current = index
        if not self.card.insert_vertex(index, segment, t, '路径加点'):
            return False
        self.selected, self.inserted = segment+1, (index, segment+1)
        self._tell_card()
        if self.current not in self.pens or self.selected >= len(self.pens[self.current]['pts']):
            return False
        working = self._working(self.current)
        self.drag = dict(kind='point', index=self.selected, origin=QPointF(point), moved=False, working=working,
                         before=list(working['pts'][self.selected]), label='移动路径点')
        return True

    def _press_point(self, hit, space, point, modifiers, alone=False):
        """A press on a vertex (it is chosen and dragged; Alt: pulls out handles) or on one of the shown handles
        (``alone``: it moves without its partner)."""
        x, y = point.x(), point.y()
        origin = QPointF(point)
        kind, index, vertex = hit[:3]
        if kind == 'handle':                # the chosen vertex's or a neighbour's: the choice stays
            side = hit[3]
            working = self._working(index)
            row = list(working['pts'][vertex])
            u, v = space.layer(x, y)
            self.drag = dict(kind='handle', index=vertex, side=side, origin=origin, moved=False, working=working,
                             before=row, linked=linked(row) and not alone, offset=(row[side]-u, row[side+1]-v),
                             label='调整路径手柄')
            return True
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier) or self.tool == 'convert'
        chosen = (index, vertex) != (self.current, self.selected)
        self.current, self.selected = index, vertex
        working = self._working(index)
        row = list(working['pts'][vertex])
        self.drag = dict(kind='convert' if alt else 'point', index=vertex, origin=origin, moved=False,
                         working=working, before=row, label='拉出路径手柄' if alt else '移动路径点')
        if chosen:
            self._tell_card()
        return True

    def _press_point_tool(self, space, point, modifiers):
        """加点 / 删点 / 转换点: each does its one thing to what is under the pointer."""
        hit = self._hit(space, point.x(), point.y())
        if hit is None:
            return False
        kind, tool = hit[0], self.tool
        if tool == 'add':
            return kind == 'line' and self._insert_on_line(hit, point)
        if tool == 'delete':
            if kind == 'vertex':
                self.current, self.selected = hit[1], None
                self.card.remove_vertex(hit[1], hit[2], '删除路径点')
                self._tell_card()
                self._reload()
            return False
        if kind in ('vertex', 'handle'):    # 转换点
            return self._press_point(hit, space, point, modifiers, alone=True)
        return False

    def move(self, event):
        space = self._space()
        if space is None:
            return False
        point = event.position()
        drag = self.drag
        if drag is None:
            if self._stamp() != self.stamp:     # an undo, say, since the last look
                self.load()
            self._hover(space, point)
            return False
        origin = drag['origin']
        if not drag['moved'] and max(abs(point.x()-origin.x()), abs(point.y()-origin.y())) <= MOVED:
            return True                     # a click that shook a little is still a click
        drag['moved'] = True
        if drag['kind'] in SELECT_KINDS:
            return self.select.move(space, point, event.modifiers())
        if drag['kind'] == FEATHER:
            return self.feather.move(space, point, event.modifiers())
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        x, y = point.x(), point.y()
        kind, index = drag['kind'], drag['index']
        points = self.local if drag['working'] is None else drag['working']['pts']
        if kind in ('pull', 'close', 'convert'):        # out under the pointer, in mirrored
            row = points[index]
            if shift:
                x, y = snapped(space.screen(row[0], row[1]), (x, y), True)
            u, v = space.layer(x, y)
            points[index] = [row[0], row[1], 2*row[0]-u, 2*row[1]-v, u, v]
        elif kind == 'point':
            before = drag['before']
            if shift:
                x, y = snapped((origin.x(), origin.y()), (x, y), False)
            u, v = space.layer(x, y)
            start = space.layer(origin.x(), origin.y())
            du, dv = u-start[0], v-start[1]
            points[index] = [value+(dv if i % 2 else du) for i, value in enumerate(before)]
        else:                                           # a handle
            before, side = drag['before'], drag['side']
            px, py = before[0], before[1]
            u, v = space.layer(x, y)
            u, v = u+drag['offset'][0], v+drag['offset'][1]
            if shift:
                u, v = space.layer(*snapped(space.screen(px, py), space.screen(u, v), True))
            row = list(before)
            row[side:side+2] = [u, v]
            other = 6-side
            if drag['linked'] and not alt:
                reach = math.hypot(before[other]-px, before[other+1]-py)
                length = math.hypot(u-px, v-py)
                if length > 1e-9:
                    row[other:other+2] = [px-(u-px)/length*reach, py-(v-py)/length*reach]
            points[index] = row
        if drag['working'] is not None:
            self._write(self.current, drag['working'], drag.get('label', '钢笔加点'), preview=True)
        else:
            self.pointer = None
        self.changed()
        return True

    def release(self, event):
        drag, self.drag = self.drag, None
        scene = self.scene()
        if drag is None:
            return event.button() == Qt.MouseButton.RightButton
        scene.releaseMouse()
        kind = drag['kind']
        if kind in SELECT_KINDS:
            return self.select.release(drag)
        if kind == FEATHER:
            return self.feather.release(drag)
        if kind == 'pull':
            if drag['working'] is not None:
                self._write(self.current, drag['working'], '钢笔加点')
                self._reload()
            elif len(self.local) >= 2:
                self._begin_path()
            else:
                self.changed()
            return True
        if kind == 'close':
            self._close(drag['working'])
            return True
        if kind == 'convert' and not drag['moved']:
            self.toggle(self.current, drag['index'])
            return True
        if drag['moved']:
            self._write(self.current, drag['working'], drag['label'])
        self._reload()
        return True

    def double_click(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return True
        space = self._space()
        if space is None:
            return False
        if self.drag is not None:
            self.release(event)
        tool = self.tool
        if tool not in ('pen', 'select'):   # the first click of the two did the one thing
            return True
        if self.drawing:                    # the first click of the two placed the last vertex
            self._finish()
            self.changed()
            return True
        point = event.position()
        hit = self._hit(space, point.x(), point.y()) if self.pens else None
        if hit is not None and hit[0] == 'vertex' and (hit[1], hit[2]) != self.inserted:
            self.toggle(hit[1], hit[2])
        elif tool == 'select' and hit is not None and hit[0] == 'line':
            self.set_tool('pen')            # 双击线条进钢笔
        self.inserted = None
        return True

    def key(self, event):
        key = event.key()
        picked = tool_for_key(event)
        if self.drag is not None:
            return key in _KEYS or picked is not None
        if picked is not None:
            self.set_tool(picked)
            return True
        if key == Qt.Key.Key_Escape:        # back to 选择 (a path being drawn stays as it is), from 选择 to 图层
            self.set_tool('layer' if self.tool == 'select' else 'select')
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish_drawing()
            return True
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.drawing:
                self._take_back()
            else:
                self.delete_selected()
            self.changed()
            return True
        return False

    def _hover(self, space, point):
        """What a click here would do: the hover mark, the cursor (the pen's with its badge) and the hint."""
        scene = self.scene()
        x, y = point.x(), point.y()
        tool = self.tool
        hover = hint = badge = cursor = None
        if tool == 'select':
            hover, cursor, hint = self.select.hover(space, point)
        elif tool == 'feather':
            hover, cursor, hint = self.feather.hover(space, point)
        elif tool in DRAW_TOOLS:
            cursor = Qt.CursorShape.CrossCursor
        elif tool == 'pen' and self.drawing:
            badge = ''
            self.pointer = space.layer(x, y)
            points = self._drawn()
            if len(points) >= 2 and near(space.screen(*points[0][:2]), x, y) is not None:
                hover, badge, hint = ('close',), 'close', 'close'
            self.changed()                  # the line to the pointer follows it
        else:
            badge = ''
            hit = self._hit(space, x, y)
            kind = hit[0] if hit is not None else None
            if kind is not None:
                hover = hit[:4] if kind == 'handle' else hit[:3]
            if tool == 'pen':
                if kind == 'line':
                    badge, hint = 'add', 'add_here'
                elif kind is not None:
                    badge, cursor = None, Qt.CursorShape.PointingHandCursor
            elif tool == 'add':
                badge = 'add' if kind == 'line' else ''
                hover = hover if kind == 'line' else None
            elif tool == 'delete':
                badge = 'delete' if kind == 'vertex' else ''
                hover = hover if kind == 'vertex' else None
            else:
                badge = 'convert' if kind in ('vertex', 'handle') else ''
                hover = hover if kind in ('vertex', 'handle') else None
        self.cursor_badge = badge
        scene.setCursor(pen_cursor(badge, scene.devicePixelRatioF()) if badge is not None
                        else (cursor or Qt.CursorShape.ArrowCursor))
        if hover != self.hover or hint != self.hover_hint:
            self.hover, self.hover_hint = hover, hint
            self.changed()

    # ---- painting (into the compositor's handle layer)
    def paint(self, painter, local, matrix):
        if self.drag is None and self._stamp() != self.stamp:
            self.load()
        space = Space(local, matrix, self.size)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.tool == 'feather':
            self.feather.paint(painter, space)
            painter.restore()
            return
        if self.tool == 'select':
            self.select.paint(painter, space)
        else:
            faint = QColor(SEL)
            faint.setAlpha(130)
            for outline in self.outlines:   # rectangles, ellipses, stars: not the pen's to change
                painter.setPen(QPen(faint, 1., Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(space.transform.map(qpath(outline)))
        if self.tool in DRAW_TOOLS:
            self.select.paint_drawing(painter, space)
        else:
            paint_pens(self, painter, space)
        painter.restore()

