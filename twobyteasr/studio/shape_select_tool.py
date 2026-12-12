"""The 形状 card's 选择, 矩形, 椭圆 and 星形 tools on the picture (2026-12-10, R1-5 / R1-7).

选择 (After Effects / Figma): the chosen shape's rectangle has eight size handles, four yellow
corner-radius dots inside its corners (toward the middle is a bigger radius, at most half the short
side) and its size written under it; an ellipse has the eight handles of its box; a star an outer and
an inner radius handle and a rotation dot beyond the outer one. Shift keeps the proportions (a star's
inner radius follows the outer; rotation in 15° steps), Alt resizes about the middle. A drag inside a
shape moves it (pen paths through ``content_shapes.edit_path`` at the playhead, so a keyed path gets a
key); a press on another shape chooses it first, the topmost one under the pointer. On pen paths the
vertices and handles drag as the pen's own (``ShapePenEditor``), without new paths or new vertices.

矩形 / 椭圆 / 星形: a drag draws a new shape (Shift: square / circle; Alt: from the middle), shown
while dragging, written once (``card.add_shape``); a click puts one of the default size there. The tool
then goes back to 选择 with the new shape chosen.

Every drag previews through the card and is one undo step when let go; a click that does not move
writes nothing. Hit tests are in screen pixels.
"""
from __future__ import annotations

import copy
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPen, QPolygonF

from ..i18n import tr
from ..timeline import content_shapes as cs
from . import shape_canvas_geometry as geo
from .shape_canvas_tools import DARK, SEL, TEXT, TIP_EDGE, box_handle, centre_cross, ring_dot, soft_shadow, ui_font

SELECT_KINDS = ('box', 'radius', 'outer', 'inner', 'rotate', 'move', 'draw')
DRAWN = {'rect': '画矩形', 'ellipse': '画椭圆', 'star': '画星形'}
LEAST_DRAG = 4.                 # screen px: a shorter drag of a drawing tool is a click
_RESIZE = (Qt.CursorShape.SizeHorCursor, Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeVerCursor,
           Qt.CursorShape.SizeBDiagCursor)


def resize_cursor(centre, spot):
    """The resize cursor for a handle at ``spot`` of a shape whose middle is ``centre`` (screen)."""
    angle = math.degrees(math.atan2(spot[1]-centre[1], spot[0]-centre[0])) % 180.
    return _RESIZE[int((angle+22.5)//45) % 4]


class SelectTool:
    """The 选择 and drawing tools of one ``ShapePenEditor`` (``editor``)."""

    def __init__(self, editor):
        self.editor = editor
        self._regions = None

    # ---- what is where
    def regions(self, space):
        """[(item index, (outline, inside, band))] of the shown shapes, bottom first, on the screen."""
        editor = self.editor
        key = editor.stamp, space.key()
        if self._regions is None or self._regions[0] != key:
            found = []
            layer = editor.layer_value
            for index, item in enumerate(layer['doc']['items'] if layer else ()):
                if item.get('visible', True) and item['paths']:
                    found.append((index, geo.item_region(item, geo.item_paths(item, editor.ms), space, editor.ms)))
            self._regions = key, found
        return self._regions[1]

    def item_at(self, space, point):
        """The topmost shape under ``point`` (screen), or None."""
        for index, region in reversed(self.regions(space)):
            if geo.region_holds(region, point):
                return index
        return None

    @staticmethod
    def spots(space, index, source):
        """(layer point, hit) of each handle of the chosen shape's rectangle, ellipse or star ``index``."""
        if source['type'] in ('rect', 'ellipse'):
            box = geo.box_of(source)
            for handle in geo.BOX_HANDLES:
                yield geo.box_spot(box, handle), ('box', index, *handle)
            if source['type'] == 'rect':
                for corner in geo.CORNERS:
                    spot = geo.radius_spot(source, corner, space)
                    if spot is not None:
                        yield spot, ('radius', index, *corner)
        else:
            for part, spot in geo.star_spots(source, space).items():
                yield spot, (part, index)

    def handle_at(self, space, x, y):
        best = None
        for index, source in self.editor.shapes.items():
            for spot, hit in self.spots(space, index, source):
                distance = geo.near(space.screen(*spot), x, y)
                if distance is not None and (best is None or distance < best[0]):
                    best = distance, hit
        return None if best is None else best[1]

    def hit(self, space, point):
        """What a press at ``point`` takes: a handle of the chosen shape, a vertex or handle of its pen
        paths, a shape ('item', index) -- the topmost under the pointer, a line of the chosen pen path
        counting as the chosen shape -- or None."""
        editor = self.editor
        x, y = point.x(), point.y()
        found = self.handle_at(space, x, y)
        if found is not None:
            return found
        pen = editor._hit(space, x, y) if editor.pens else None
        if pen is not None and pen[0] in ('vertex', 'handle'):
            return pen
        index = self.item_at(space, point)
        if index is not None:
            return 'item', index
        if pen is not None:
            return 'item', editor.card.item_index
        return None

    def hover(self, space, point):
        """(hover, cursor, hint key) for the pointer at ``point``."""
        hit = self.hit(space, point)
        if hit is None:
            return None, Qt.CursorShape.ArrowCursor, None
        kind = hit[0]
        if kind in ('vertex', 'handle'):
            return (hit[:4] if kind == 'handle' else hit[:3]), Qt.CursorShape.PointingHandCursor, None
        if kind == 'item':
            chosen = hit[1] == self.editor.card.item_index
            return hit, (Qt.CursorShape.SizeAllCursor if chosen else Qt.CursorShape.ArrowCursor), ('move' if chosen else 'pick')
        source = self.editor.shapes[hit[1]]
        centre = space.screen(source['cx'], source['cy'])
        if kind == 'box':
            spot = space.screen(*geo.box_spot(geo.box_of(source), hit[2:4]))
            return hit, resize_cursor(centre, spot), 'resize'
        if kind in ('outer', 'inner'):
            spot = space.screen(*geo.star_spots(source, space)[kind])
            return hit, resize_cursor(centre, spot), kind
        return hit, Qt.CursorShape.PointingHandCursor, kind

    # ---- 选择: the mouse
    def press(self, space, point, modifiers):
        editor = self.editor
        hit = self.hit(space, point)
        if hit is None:
            if editor.selected is not None:
                editor.selected = None
                editor._tell_card()
            return False
        kind = hit[0]
        if kind in ('vertex', 'handle'):
            return editor._press_point(hit, space, point, modifiers)
        u, v = space.layer(point.x(), point.y())
        origin = QPointF(point)
        if kind == 'item':
            index = hit[1]
            if index != editor.card.item_index:
                editor.card.choose_item(index)
            base = editor.card.stored_layer()
            if base is None or not 0 <= index < len(base['doc']['items']):
                return False
            editor.drag = dict(kind='move', origin=origin, moved=False, start=(u, v), base=copy.deepcopy(base), item=index,
                               layer=None, label='移动形状')
            return True
        source = editor.shapes[hit[1]]
        drag = dict(kind=kind, index=hit[1], origin=origin, moved=False, source=dict(source), new=None)
        if kind == 'box':
            box = geo.box_of(source)
            spot = geo.box_spot(box, hit[2:4])
            drag.update(handle=hit[2:4], box=box, grab=(spot[0]-u, spot[1]-v), label='调整形状大小')
        elif kind == 'radius':
            corner = hit[2:4]
            drag.update(corner=corner, radius=geo.radius_shown(source), reach=geo.radius_reach(source, corner, u, v),
                        label='调整圆角')
        elif kind == 'rotate':
            drag.update(angle=math.atan2(v-source['cy'], u-source['cx']), label='旋转星形')
        else:
            spot = geo.star_spots(source, space)[kind]
            drag.update(grab=(spot[0]-u, spot[1]-v), label='调整星形半径')
        editor.drag = drag
        return True

    def move(self, space, point, modifiers):
        """One step of a drag of the 选择 or a drawing tool: one preview write."""
        editor = self.editor
        drag = editor.drag
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        u, v = space.layer(point.x(), point.y())
        kind = drag['kind']
        if kind == 'draw':
            origin = drag['origin']
            drag['big'] = max(abs(point.x()-origin.x()), abs(point.y()-origin.y())) >= LEAST_DRAG
            drag['source'] = geo.drawn_source(drag['tool'], drag['start'], (u, v), editor.size, shift, alt)
            base = drag['base']
            items = list(base['doc']['items'])
            items.append(cs.new_item(dict(drag['source']), len(items)+1))
            editor.card.write_layer(dict(base, doc=dict(base['doc'], items=items)), DRAWN[drag['tool']], preview=True)
            editor.changed()
            return True
        if kind == 'move':
            du, dv = u-drag['start'][0], v-drag['start'][1]
            if shift:                                   # along one axis, the one it went further on
                if abs(du) >= abs(dv):
                    dv = 0.
                else:
                    du = 0.
            drag['layer'] = self._moved(drag, du, dv)
            editor.card.write_layer(drag['layer'], drag['label'], preview=True)
        else:
            source = drag['source']
            if kind == 'box':
                box = geo.resized_box(drag['box'], drag['handle'], u+drag['grab'][0], v+drag['grab'][1], shift, alt)
                drag['new'] = geo.with_box(source, *box)
            elif kind == 'radius':
                reach = geo.radius_reach(source, drag['corner'], u, v)
                drag['new'] = dict(source, r=geo.dragged_radius(source, drag['radius'], drag['reach'], reach))
            else:
                grab = drag.get('grab', (0., 0.))
                drag['new'] = geo.dragged_star(source, kind, drag, u+grab[0], v+grab[1], shift)
            editor.card.write_source(drag['index'], drag['new'], drag['label'], preview=True)
        editor.load()
        editor.changed()
        return True

    def _moved(self, drag, du, dv):
        """The stored layer with shape ``drag['item']`` moved by (du, dv) layer pixels."""
        base, index = drag['base'], drag['item']
        ms = self.editor.card.source_ms()
        item = dict(base['doc']['items'][index])
        paths = []
        for source in item['paths']:
            if source['type'] == 'path':
                paths.append(cs.edit_path(source, ms, geo.moved_path(cs.sample_path(source, ms), du, dv)))
            else:
                paths.append(dict(source, cx=source['cx']+du, cy=source['cy']+dv))
        item['paths'] = paths
        items = list(base['doc']['items'])
        items[index] = item
        return dict(base, doc=dict(base['doc'], items=items))

    def release(self, drag):
        editor = self.editor
        if drag['kind'] == 'draw':
            return self._drawn(drag)
        if drag['moved']:
            if drag['kind'] == 'move':
                if drag['layer'] is not None:
                    editor.card.write_layer(drag['layer'], drag['label'])
            elif drag['new'] is not None:
                editor.card.write_source(drag['index'], drag['new'], drag['label'])
        editor._reload()
        return True

    # ---- 矩形 / 椭圆 / 星形
    def press_draw(self, space, point, modifiers):
        editor = self.editor
        base = editor.card.stored_layer()
        if base is None:
            return False
        editor.drag = dict(kind='draw', tool=editor.tool, origin=QPointF(point), moved=False, big=False,
                           start=space.layer(point.x(), point.y()), base=copy.deepcopy(base), source=None)
        return True

    def _drawn(self, drag):
        editor = self.editor
        tool = drag['tool']
        if drag['moved'] and editor.clip_id is not None:
            editor.page._video_effects_preview_overrides.pop(editor.clip_id, None)
        source = drag['source'] if drag['moved'] and drag['big'] and drag['source'] is not None else \
            geo.drawn_source(tool, drag['start'], drag['start'], editor.size, clicked=True)
        index = editor.card.add_shape(source, DRAWN[tool])
        if index is None:
            editor._reload()
            return True
        editor.set_tool('select')
        return True

    # ---- painting (the draft's ``rectHandles``: a sage box, white square handles, yellow-ring dots, a centre cross)
    def paint(self, painter, space):
        """选择: the shape under the pointer outlined, the chosen shape's handles and its size."""
        editor = self.editor
        hover, drag = editor.hover, editor.drag
        if drag is None and hover and hover[0] == 'item' and hover[1] != editor.card.item_index:
            region = next((region for index, region in self.regions(space) if index == hover[1]), None)
            if region is not None:
                _outline(painter, region[0], 200)
        live = None
        if drag is not None and drag['kind'] in ('box', 'radius', 'outer', 'inner', 'rotate'):
            live = (drag['kind'], drag['index'], *drag.get('handle', drag.get('corner', ())))
        elif hover is not None:
            live = hover
        for index, source in editor.shapes.items():
            if source['type'] in ('rect', 'ellipse'):
                box = geo.box_of(source)
                frame = QPolygonF([space.point(*geo.box_spot(box, corner)) for corner in geo.CORNERS])
                if source['type'] == 'ellipse':     # the ellipse itself, faint, inside its box
                    _outline(painter, space.transform.map(geo.qpath(cs.source_to_path(source))), 130, 1.)
                painter.setPen(QPen(SEL, 1.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolygon(frame)
                if source['type'] == 'rect':
                    for corner in geo.CORNERS:
                        spot = geo.radius_spot(source, corner, space)
                        if spot is not None:
                            ring_dot(painter, space.point(*spot), live == ('radius', index, *corner))
                for handle in geo.BOX_HANDLES:
                    box_handle(painter, space.point(*geo.box_spot(box, handle)), live == ('box', index, *handle))
            else:
                _outline(painter, space.transform.map(geo.qpath(cs.source_to_path(source))))
                spots = geo.star_spots(source, space)
                painter.setPen(QPen(SEL, 1.5))
                painter.drawLine(space.point(*spots['outer']), space.point(*spots['rotate']))
                ring_dot(painter, space.point(*spots['rotate']), live == ('rotate', index))
                for part in ('outer', 'inner'):
                    if part in spots:
                        box_handle(painter, space.point(*spots[part]), live == (part, index))
            centre_cross(painter, space.point(source['cx'], source['cy']))
        first = next(iter(editor.shapes.values()), None)
        if first is not None:
            self.paint_label(painter, space, first)

    def paint_drawing(self, painter, space):
        """矩形 / 椭圆 / 星形: what the drag draws, outlined, with its size."""
        drag = self.editor.drag
        if drag is None or drag['kind'] != 'draw' or drag['source'] is None or not drag['big']:
            return
        _outline(painter, space.transform.map(geo.qpath(cs.source_to_path(drag['source']))))
        self.paint_label(painter, space, drag['source'])

    @staticmethod
    def label_text(source):
        kind = source['type']
        if kind == 'rect':
            return tr('{w} × {h} px · 圆角 {r}').format(w=round(source['w']), h=round(source['h']), r=round(geo.radius_shown(source)))
        if kind == 'ellipse':
            return tr('{w} × {h} px').format(w=round(2*source['rx']), h=round(2*source['ry']))
        if source['polygon']:
            return tr('半径 {outer} px · {turn}°').format(outer=round(source['outer']), turn=round(source['rotation']))
        return tr('外 {outer} · 内 {inner} px · {turn}°').format(outer=round(source['outer']), inner=round(source['inner']),
                                                                turn=round(source['rotation']))

    def paint_label(self, painter, space, source):
        """The size of ``source`` in the draft's dark tip just under it (above it at the bottom of the picture)."""
        bounds = space.transform.map(geo.qpath(cs.source_to_path(source))).boundingRect()
        text = self.label_text(source)
        font = ui_font(13)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        box = QRectF(0, 0, round(metrics.horizontalAdvance(text))+22, 28)
        device = painter.device()
        height = device.height()/max(1., device.devicePixelRatioF()) if device is not None else 1e9
        top = bounds.bottom()+10                # clear of the size handles
        if top+box.height() > height-4:
            top = bounds.top()-10-box.height()
        box.moveTopLeft(QPointF(round(bounds.center().x()-box.width()/2), round(top)))
        soft_shadow(painter, box, 8., 3., 6., .4)
        painter.setPen(QPen(TIP_EDGE, 1.))
        painter.setBrush(DARK)
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 7.5, 7.5)
        painter.setPen(TEXT)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


def _outline(painter, path, alpha=255, width=1.5):
    colour = QColor(SEL)
    colour.setAlpha(alpha)
    painter.setPen(QPen(colour, width))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
