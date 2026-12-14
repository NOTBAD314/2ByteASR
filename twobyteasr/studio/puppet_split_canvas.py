"""The picture side of 「AI 拆层」 (2026-12-13; the user picked draft ③ with draft ①'s tools and ranges).

``SplitCanvas`` shows the picture with every piece's range: the chosen piece filled and outlined, the others outlined
only, or, with 「只看这一块」, everything but the chosen piece dimmed. Each piece has a label pinned to it by a line: a
click on the label chooses the piece, dragging the dot at the end of the line to another place asks SAM 2.1 there.
The tools sit on the picture: 点选 (left 是这里, right 不是这里, a drag frames), 不是这里, 框选, 套索, 擦掉, undo, redo
and 加一块. The wheel zooms round the pointer, the middle button moves the picture, 「适合窗口」 shows all of it.

The masks are the window's. This module draws them (``looks`` makes what it draws from a mask) and says what the
pointer did, in places of the picture.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QToolTip, QWidget

from ..design.themed_icons import paint_cached_icon
from ..i18n import tr

SEEN_SIDE = 1400                # the picture and its masks are shown from copies no larger
DRAG = 6                        # pixels the pointer goes before a click is a drag
ZOOM = (1., 12.)                # times the size that shows the whole picture
BRUSH = .012                    # the eraser's radius, of the picture's longer side
TOOLS = (('point', 'fa5s.mouse-pointer', '点选', 'V'), ('not', 'fa5s.minus-circle', '不是这里', 'X'),
         ('box', 'fa5s.vector-square', '框选', 'B'), ('lasso', 'fa5s.draw-polygon', '套索', 'L'),
         ('erase', 'fa5s.eraser', '擦掉', 'E'))
HINTS = {'point': '左键「是这里」 · 右键「不是这里」 · 按住拖动框住', 'not': '点一下「不是这里」，它就不再算进这一块',
         'box': '拖一个框把这一块框住', 'lasso': '按住画一圈，圈里的加进这一块',
         'erase': '按住涂掉这一块里多出来的地方'}


def small(pixels):
    """A copy no larger than ``SEEN_SIDE``."""
    import cv2
    share = min(1., SEEN_SIDE/max(pixels.shape[:2]))
    if share == 1:
        return pixels
    return cv2.resize(pixels, (max(1, round(pixels.shape[1]*share)), max(1, round(pixels.shape[0]*share))),
                      interpolation=cv2.INTER_AREA)


def image(rgba) -> QImage:
    import numpy as np
    rgba = np.ascontiguousarray(rgba)
    return QImage(rgba.data, rgba.shape[1], rgba.shape[0], rgba.shape[1]*4, QImage.Format.Format_RGBA8888).copy()


def looks(mask, colour) -> dict:
    """What the canvas draws of a mask: ``overlay`` (the range in the piece's colour), ``path`` (its outline in places of
    the picture, holes included) and ``anchor`` (the place deepest inside it, where its label points), None when empty."""
    import cv2
    import numpy as np
    shrunk, colour = small(mask), QColor(colour)
    rgba = np.empty((*shrunk.shape, 4), np.uint8)
    rgba[..., :3] = colour.red(), colour.green(), colour.blue()
    rgba[..., 3] = shrunk
    inside = (shrunk > 127).astype(np.uint8)
    path, anchor = QPainterPath(), None
    path.setFillRule(Qt.FillRule.OddEvenFill)
    if inside.any():
        back = mask.shape[1]/shrunk.shape[1]
        contours, _tree = cv2.findContours(inside, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            line = cv2.approxPolyDP(contour, .7, True)[:, 0].astype(float)*back
            if len(line) >= 3:
                path.addPolygon(QPolygonF([QPointF(x, y) for x, y in line]))
                path.closeSubpath()
        depth = cv2.distanceTransform(np.pad(inside, 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
        y, x = np.unravel_index(int(np.argmax(depth)), depth.shape)
        anchor = ((x+.5)*back, (y+.5)*back)
    return dict(overlay=image(rgba), path=path, anchor=anchor)


class Pill(QWidget):
    """A row of small painted buttons on the picture. ``items``: (key, glyph, words, tip) or None for a gap; ``group``:
    the keys of which one is on."""
    pressed = Signal(str)

    def __init__(self, parent, items, group=()):
        super().__init__(parent)
        self.items, self.group, self.on, self.disabled, self._rects, self._hover = list(items), set(group), None, set(), [], None
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def _font(self):
        from .shape_canvas_tools import ui_font
        return ui_font(12, True)

    def _layout(self):
        metrics, x, rects = QFontMetricsF(self._font()), 4., []
        for item in self.items:
            if item is None:
                x += 9
                continue
            key, glyph, words, _tip = item
            wide = (16 if glyph else 0) + (metrics.horizontalAdvance(str(tr(words))) + (6 if glyph else 0) if words else 0) + 16
            rects.append((key, QRectF(x, 4, wide, 26)))
            x += wide + 2
        self._rects = rects
        return QSize(math.ceil(x + 2), 34)

    def sizeHint(self):
        return self._layout()

    def set_on(self, key):
        self.on = key
        self.update()

    def set_disabled(self, keys):
        self.disabled = set(keys)
        self.update()

    def _at(self, position):
        return next((key for key, rect in self._rects if rect.contains(position)), None)

    def mousePressEvent(self, event):
        key = self._at(event.position())
        if key is not None and key not in self.disabled and event.button() == Qt.MouseButton.LeftButton:
            if key in self.group:
                self.set_on(key)
            self.pressed.emit(key)
        event.accept()

    def mouseMoveEvent(self, event):
        key = self._at(event.position())
        if key != self._hover:
            self._hover = key
            self.update()

    def leaveEvent(self, _event):
        self._hover = None
        self.update()

    def event(self, event):
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.Type.ToolTip:
            key = self._at(event.position() if hasattr(event, 'position') else QPointF(event.pos()))
            tip = next((item[3] for item in self.items if item and item[0] == key), '')
            tip = tip() if callable(tip) else str(tr(tip)) if tip else ''
            QToolTip.showText(event.globalPos(), tip, self) if tip else QToolTip.hideText()
            return True
        return super().event(event)

    def paintEvent(self, _event):
        from .shape_card_widgets import look
        self._layout()
        c, painter = look(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(c.bd), 1))
        painter.setBrush(QColor(c.raised if c.light else '#1b171e'))
        painter.setOpacity(.94)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 10, 10)
        painter.setOpacity(1)
        painter.setFont(self._font())
        gaps = [index for index, item in enumerate(self.items) if item is None]
        if gaps:
            painter.setPen(QPen(QColor(c.bd), 1))
            seen = 0
            for index, item in enumerate(self.items):
                if item is None and seen:
                    x = self._rects[seen-1][1].right() + 5
                    painter.drawLine(QPointF(x, 9), QPointF(x, 25))
                elif item is not None:
                    seen += 1
        for (key, rect), item in zip(self._rects, [item for item in self.items if item is not None]):
            _key, glyph, words, _tip = item
            on, off = key == self.on, key in self.disabled
            if on or (key == self._hover and not off):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(c.g) if on else (QColor(0, 0, 0, 18) if c.light else QColor(255, 255, 255, 16)))
                if on:
                    painter.setOpacity(.28)
                painter.drawRoundedRect(rect, 7, 7)
                painter.setOpacity(1)
            ink = c.gh if on else (c.mu if off else c.tx)
            x = rect.x() + 8
            if glyph:
                paint_cached_icon(painter, glyph, ink, QRect(round(x), round(rect.center().y()-7), 14, 14),
                                  state='disabled' if off else 'normal')
                x += 20
            if words:
                painter.setPen(QColor(ink))
                painter.drawText(QRectF(x, rect.y(), rect.right()-x-6, rect.height()), Qt.AlignmentFlag.AlignVCenter,
                                 str(tr(words)))
        painter.end()


class SplitCanvas(QWidget):
    """The picture, the ranges, the labels and the tools. ``pieces`` is the window's list, read when painting."""
    pointed = Signal(float, float, bool)        # a place of the picture, and whether it belongs to the chosen piece
    framed = Signal(list)                       # [left, top, right, bottom]
    lassoed = Signal(list)                      # [(x, y), …]
    erased = Signal(list, float)                # the stroke [(x, y), …] and the brush's radius
    moved = Signal(int, float, float)           # a piece's label dot dropped at a place
    picked = Signal(int)                        # a piece's label clicked
    command = Signal(str)                       # 'undo', 'redo', 'add'
    tool_changed = Signal(str)

    def __init__(self, dialog):
        super().__init__()
        self.setObjectName('puppetDecomposeCanvas')
        self.dialog, self.picture, self.size_of = dialog, None, (1, 1)
        self.tool, self.view, self.zoom, self.centre = 'point', 'all', 1., None
        self._from = self._to = None
        self._stroke = self._pin = self._pan = None
        self._hover = None
        self.setMinimumSize(380, 360)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.tools = Pill(self, [*((key, glyph, words, _tip(words, key_name)) for key, glyph, words, key_name in TOOLS), None,
                                 ('undo', 'fa5s.undo', '', '撤销（Ctrl+Z）'), ('redo', 'fa5s.redo', '', '重做（Ctrl+Shift+Z）'), None,
                                 ('add', 'fa5s.plus', '加一块', '加一个要拆出来的部分')],
                          group=[key for key, *_rest in TOOLS])
        self.tools.setObjectName('puppetSplitTools')
        self.tools.set_on('point')
        self.tools.pressed.connect(self._tool_pressed)
        self.zoomer = Pill(self, [('out', 'fa5s.search-minus', '', '缩小'), ('share', None, '100%', '现在的缩放'),
                                  ('in', 'fa5s.search-plus', '', '放大'), None, ('fit', None, '适合窗口', '显示整张图')])
        self.zoomer.setObjectName('puppetSplitZoom')
        self.zoomer.pressed.connect(self._zoom_pressed)
        self.viewer = Pill(self, [('all', None, '叠在原图上', '每一块都描边，选中的上色'),
                                  ('only', None, '只看这一块', '其余的压暗')], group=('all', 'only'))
        self.viewer.setObjectName('puppetSplitView')
        self.viewer.set_on('all')
        self.viewer.pressed.connect(self.set_view)

    # ---------------------------------------------------------------- what it shows
    def show_picture(self, rgba):
        self.size_of = rgba.shape[1], rgba.shape[0]
        self.picture = QPixmap.fromImage(image(small(rgba)))
        self.fit()

    def set_tool(self, tool):
        self.tool = tool
        self.tools.set_on(tool)
        self.setCursor(Qt.CursorShape.ArrowCursor if tool == 'erase' else Qt.CursorShape.CrossCursor)
        self.tool_changed.emit(tool)
        self.update()

    def set_view(self, view):
        self.view = view
        self.viewer.set_on(view)
        self.update()

    def fit(self):
        self.zoom, self.centre = 1., None
        self._zoom_words()
        self.update()

    def zoom_by(self, factor, around=None):
        if self.picture is None:
            return
        around = QPointF(self.width()/2, self.height()/2) if around is None else around
        spot = self._place(around)
        self.zoom = min(max(self.zoom*factor, ZOOM[0]), ZOOM[1])
        share = self._share()
        middle = QPointF(self.width()/2, self.height()/2)
        self.centre = (spot[0]-(around.x()-middle.x())/share, spot[1]-(around.y()-middle.y())/share)
        if self.zoom == 1:
            self.centre = None
        self._zoom_words()
        self.update()

    def _zoom_words(self):
        items = self.zoomer.items
        items[1] = ('share', None, f'{round(self._share()*100)}%', '现在的缩放')
        self.zoomer.adjustSize()
        self._place_controls()
        self.zoomer.update()

    def _share(self):
        wide, high = self.size_of
        return max(1e-6, min((self.width()-24)/wide, (self.height()-24)/high))*self.zoom

    def area(self) -> QRectF:
        """Where the picture is on the canvas."""
        wide, high = self.size_of
        share = self._share()
        x, y = self.centre or (wide/2, high/2)
        return QRectF(self.width()/2-x*share, self.height()/2-y*share, wide*share, high*share)

    def _place(self, position):
        area = self.area()
        share = area.width()/self.size_of[0]
        return (position.x()-area.x())/share, (position.y()-area.y())/share

    def at(self, position) -> tuple[float, float] | None:
        """The place of the picture under the pointer, None off it."""
        area = self.area()
        if self.picture is None or not area.adjusted(-8, -8, 8, 8).contains(position):
            return None
        x, y = self._place(position)
        return min(max(x, 0.), self.size_of[0]-1.), min(max(y, 0.), self.size_of[1]-1.)

    def screen(self, x, y) -> QPointF:
        area = self.area()
        share = area.width()/self.size_of[0]
        return QPointF(area.x()+x*share, area.y()+y*share)

    def brush(self) -> float:
        return max(3., BRUSH*max(self.size_of))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._zoom_words()

    def _place_controls(self):
        for pill in (self.tools, self.zoomer, self.viewer):
            pill.resize(pill.sizeHint())
        self.tools.move(10, 10)
        self.zoomer.move(10, self.height()-self.zoomer.height()-10)
        self.viewer.move(self.width()-self.viewer.width()-10, self.height()-self.viewer.height()-10)

    def _tool_pressed(self, key):
        if key in ('undo', 'redo', 'add'):
            self.command.emit(key)
        else:
            self.set_tool(key)

    def _zoom_pressed(self, key):
        if key == 'fit':
            self.fit()
        elif key in ('in', 'out'):
            self.zoom_by(1.25 if key == 'in' else 1/1.25)

    # ---------------------------------------------------------------- labels
    def labels(self) -> list[tuple[int, QRectF, QPointF]]:
        """(piece's index, its label, the dot it points at) for every piece with a range."""
        from .shape_canvas_tools import ui_font
        if self.picture is None:
            return []
        metrics = QFontMetricsF(ui_font(12, True))
        found = [(index, self.screen(*piece['anchor'])) for index, piece in enumerate(self.dialog.pieces) if piece.get('anchor')]
        middle = self.area().center().x()
        out = []
        for left in (True, False):
            column = sorted([item for item in found if (item[1].x() < middle) == left], key=lambda item: item[1].y())
            tops, bottom = [], 48.
            for _index, dot in column:
                top = max(dot.y()-12, bottom)
                tops.append(top)
                bottom = top + 30
            over = (tops[-1] + 24) - (self.height()-52) if tops else 0
            if over > 0:                        # pushed past the bottom: pull the column up, keeping the gaps
                tops = [top - over for top in tops]
            for (index, dot), top in zip(column, tops):
                wide = metrics.horizontalAdvance(self.dialog.pieces[index]['name']) + 30
                x = 10 if left else self.width()-10-wide
                out.append((index, QRectF(x, max(46., top), wide, 24), dot))
        return out

    # ---------------------------------------------------------------- the pointer
    def mousePressEvent(self, event):
        position = event.position()
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan = position
            return
        if self.picture is None:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            for index, label, dot in self.labels():
                if label.contains(position):
                    self.picked.emit(index)
                    return
                if math.hypot(dot.x()-position.x(), dot.y()-position.y()) <= 9 and self.dialog.can_point():
                    self._pin = (index, position)
                    return
        if not self.dialog.can_point() or self.at(position) is None:
            return
        tool = self.tool
        if event.button() == Qt.MouseButton.RightButton:
            if tool in ('point', 'not'):
                self.pointed.emit(*self.at(position), False)
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if tool == 'not':
            self.pointed.emit(*self.at(position), False)
        elif tool in ('lasso', 'erase'):
            self._stroke = [position]
        else:
            self._from = self._to = position
        self.update()

    def mouseMoveEvent(self, event):
        position = event.position()
        self._hover = position
        if self._pan is not None:
            share, (x, y) = self._share(), self.centre or (self.size_of[0]/2, self.size_of[1]/2)
            moved = position - self._pan
            self.centre, self._pan = (x - moved.x()/share, y - moved.y()/share), position
            self.update()
            return
        if self._stroke is not None and (position-self._stroke[-1]).manhattanLength() >= 2:
            self._stroke.append(position)
        elif self._from is not None:
            self._to = position
        self.update()

    def mouseReleaseEvent(self, event):
        position = event.position()
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan = None
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._pin is not None:
            (index, start), self._pin = self._pin, None
            spot = self.at(position)
            if (position-start).manhattanLength() >= DRAG and spot is not None:
                self.moved.emit(index, *spot)
            else:
                self.picked.emit(index)
            self.update()
            return
        if self._stroke is not None:
            stroke, self._stroke = self._stroke, None
            places = [self._place(point) for point in stroke]
            if self.tool == 'erase':
                self.erased.emit(places, self.brush())
            elif len(places) >= 3:
                self.lassoed.emit(places)
            self.update()
            return
        if self._from is None:
            return
        start, self._from, self._to = self._from, None, None
        self.update()
        if (position-start).manhattanLength() < DRAG:
            if self.tool == 'point':
                self.pointed.emit(*self.at(start), True)
            return
        area = self.area()
        frame = QRectF(start, position).normalized().intersected(area)
        if min(frame.width(), frame.height()) >= DRAG:
            (left, top), (right, bottom) = self._place(frame.topLeft()), self._place(frame.bottomRight())
            self.framed.emit([round(left, 1), round(top, 1), round(right, 1), round(bottom, 1)])

    def leaveEvent(self, _event):
        self._hover = None
        self.update()

    def wheelEvent(self, event):
        steps = event.angleDelta().y()/120
        if steps:
            self.zoom_by(1.18**steps, event.position())

    # ---------------------------------------------------------------- painted
    def paintEvent(self, _event):
        from .shape_card_widgets import look
        c, painter = look(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#E9ECEF') if c.light else QColor('#202329'))
        painter.drawRoundedRect(QRectF(self.rect()), 12, 12)
        if self.picture is None:
            painter.setPen(QColor(c.mu))
            painter.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, str(tr('正在看这张图…')))
            painter.end()
            return
        painter.save()
        painter.setClipPath(_rounded(self.rect()))
        area, chosen = self.area(), self.dialog.chosen()
        share = area.width()/self.size_of[0]
        _checker(painter, area, c.light)
        painter.drawPixmap(area, self.picture, QRectF(self.picture.rect()))
        pieces = self.dialog.pieces
        if self.view == 'only' and chosen is not None and chosen.get('path') is not None:
            dim = QPainterPath()
            dim.setFillRule(Qt.FillRule.OddEvenFill)
            dim.addRect(QRectF(self.rect()))
            dim.addPath(_on_screen(chosen['path'], area, share))
            painter.fillPath(dim, QColor(10, 8, 14, 175))
        for piece in pieces:
            if piece is chosen or piece.get('path') is None or self.view == 'only':
                continue
            pen = QPen(QColor(piece['colour']), 1.3)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setOpacity(.9)
            painter.drawPath(_on_screen(piece['path'], area, share))
        painter.setOpacity(1)
        if chosen is not None and chosen.get('overlay') is not None:
            painter.setOpacity(.42)
            painter.drawImage(area, chosen['overlay'])
            painter.setOpacity(1)
            path = _on_screen(chosen['path'], area, share)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(chosen['colour']), 4.2))
            painter.setOpacity(.45)
            painter.drawPath(path)
            painter.setOpacity(1)
            painter.setPen(QPen(QColor('#FFFFFF'), 1.6))
            painter.drawPath(path)
        if chosen is not None:
            self._paint_prompts(painter, chosen, area, share)
        painter.restore()
        self._paint_labels(painter, c)
        self._paint_gesture(painter, c)
        painter.end()

    def _paint_prompts(self, painter, chosen, area, share):
        colour = QColor(chosen['colour'])
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if chosen.get('box'):
            left, top, right, bottom = chosen['box']
            painter.setPen(QPen(colour, 1.6, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(QRectF(area.x()+left*share, area.y()+top*share, (right-left)*share, (bottom-top)*share), 4, 4)
        for x, y, inside in chosen.get('points') or ():
            spot = QPointF(area.x()+x*share, area.y()+y*share)
            painter.setPen(QPen(QColor('#FFFFFF'), 2))
            painter.setBrush(colour if inside else QColor('#30343B'))
            painter.drawEllipse(spot, 6.5, 6.5)
            painter.drawLine(spot-QPointF(3, 0), spot+QPointF(3, 0))
            if inside:
                painter.drawLine(spot-QPointF(0, 3), spot+QPointF(0, 3))

    def _paint_labels(self, painter, c):
        from .shape_canvas_tools import ui_font
        chosen = self.dialog.chosen()
        painter.setFont(ui_font(12, True))
        for index, label, dot in self.labels():
            piece = self.dialog.pieces[index]
            colour, on = QColor(piece['colour']), piece is chosen
            if self._pin is not None and self._pin[0] == index and self._hover is not None:
                dot = self._hover
            end = QPointF(label.right() if label.center().x() < dot.x() else label.left(), label.center().y())
            pen = QPen(colour, 1.4, Qt.PenStyle.SolidLine if on else Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            painter.setOpacity(1 if on else .78)
            painter.drawLine(end, dot)
            painter.setPen(QPen(QColor('#FFFFFF'), 1.6))
            painter.setBrush(colour)
            painter.drawEllipse(dot, 4.6, 4.6)
            painter.setOpacity(1)
            painter.setPen(QPen(QColor('#FFFFFF') if on else QColor(c.bd2), 1.4 if on else 1))
            painter.setBrush(colour if on else QColor(c.raised if c.light else '#1b171e'))
            painter.drawRoundedRect(label, 8, 8)
            if not on:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(colour)
                painter.drawEllipse(QPointF(label.x()+12, label.center().y()), 3.6, 3.6)
            painter.setPen(QColor('#3a1224') if on else QColor(c.tx))
            painter.drawText(label.adjusted(20 if not on else 0, 0, 0, 0), Qt.AlignmentFlag.AlignCenter, piece['name'])

    def _paint_gesture(self, painter, c):
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self._from is not None and self._to is not None and (self._to-self._from).manhattanLength() >= DRAG:
            painter.setPen(QPen(QColor('#FFFFFF'), 1.6, Qt.PenStyle.DashLine))
            painter.drawRect(QRectF(self._from, self._to).normalized())
        if self._stroke:
            if self.tool == 'erase':
                radius = self.brush()*self.area().width()/self.size_of[0]
                pen = QPen(QColor(255, 255, 255, 150), radius*2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                           Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.drawPolyline(QPolygonF(self._stroke))
            else:
                painter.setPen(QPen(QColor('#FFFFFF'), 1.6, Qt.PenStyle.DashLine))
                painter.drawPolygon(QPolygonF(self._stroke))
        if self.tool == 'erase' and self._hover is not None and self.at(self._hover) is not None:
            radius = self.brush()*self.area().width()/self.size_of[0]
            painter.setPen(QPen(QColor('#FFFFFF'), 1.2))
            painter.drawEllipse(self._hover, radius, radius)
            painter.setPen(QPen(QColor(0, 0, 0, 120), 1))
            painter.drawEllipse(self._hover, radius+1.2, radius+1.2)


def _tip(words, key):
    return lambda: str(tr('{tool}（{key}）', tool=tr(words), key=key))


def _on_screen(path, area, share) -> QPainterPath:
    from PySide6.QtGui import QTransform
    return QTransform(share, 0, 0, share, area.x(), area.y()).map(path)


def _rounded(rect) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), 12, 12)
    return path


def _checker(painter, area, light):
    """Squares behind the picture, so that what it leaves clear shows as clear."""
    tile = 12
    painter.save()
    painter.setClipRect(area)
    painter.fillRect(area, QColor('#d9dde2') if light else QColor('#2a2e35'))
    dark = QColor('#c9ced5') if light else QColor('#23262c')
    left, top = math.floor(area.left()), math.floor(area.top())
    for row, y in enumerate(range(top, math.ceil(area.bottom()), tile)):
        for column, x in enumerate(range(left, math.ceil(area.right()), tile)):
            if (row + column) % 2:
                painter.fillRect(QRect(x, y, tile, tile), dark)
    painter.restore()
