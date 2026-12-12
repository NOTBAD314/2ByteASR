"""The exposure sheet in the 「画笔」 card (2026-12-11, motion workbench M3): one cell per entry with a small
picture of its drawing and the frames it is held, on top of the card's pages while 逐帧 is on.

It sits in the card and not under the picture: the picture keeps its whole room, and the strip is there on all
three pages, next to the controls it belongs to. A click goes to a cell, dragging a cell moves it, the dashed
cell at the end adds a drawing; the buttons below work on the marked cell. What each of them does to the
document is ``paint_sheet_model``; every one is a single undo step through the card.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QToolTip, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from ..playback import content_layer
from ..playback import paint_store as ps
from ..timeline import content_paint as cp
from . import paint_sheet_model as sheets
from .mask_draft_kit import font_px, px
from .shape_card_parts import FlatButton, KeyField
from .shape_card_widgets import IconButton, draw_shape_icon, look, shown_name

GROUND, PAPER = QColor('#1b1916'), QColor('#cfc9bb')     # under light strokes, and under dark ones (pencil lines)
THUMBS = 400                        # small pictures kept


def drawing_picture(layer, drawing, width, height):
    """All of a drawing's strokes in ``width`` × ``height`` device pixels, or None when they cannot be drawn."""
    kernel = content_layer.module('render_paint')
    if kernel is None:
        return None
    strokes = [stroke for stroke in ps.get_strokes(drawing['strokes']) if stroke['tool'] != 'clone']     # no time here, so no source
    frame = dict(v=cp.FRAME_VERSION, size=list(layer['doc']['size']), strokes=[ps.stroke_key(stroke) for stroke in strokes])
    data = kernel.render_paint(json.dumps(frame, separators=(',', ':')), width, height, 'bgra_premul')
    return QImage(data, width, height, width * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()


def is_dark(image):
    """Whether most of what is drawn would not show on the dark ground."""
    import numpy as np
    pixels = np.frombuffer(image.constBits(), np.uint8).reshape(-1, 4).astype(float)
    cover = pixels[:, 3].sum()
    return cover > 0 and float((pixels[:, :3] @ (.0722, .7152, .2126)).sum()) / cover < .38


class CellStrip(QWidget):
    """The cells, scrolled sideways; only those in view are painted and only theirs get a picture."""

    went = Signal(int)
    moved = Signal(int, int)            # a cell, the cell it is put before
    added = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('video_paint_cells')
        self.layer, self.current = None, None
        self.offset = 0.
        self.hot = self.drag = None
        self.thumbs, self.failed = {}, set()
        self.setMouseTracking(True)
        self.setFixedHeight(px(46))
        self.setMinimumWidth(px(120))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timer = QTimer(self, interval=0, singleShot=True)
        self.timer.timeout.connect(self._draw_thumb)

    # ---- the cells
    def cells(self):
        return self.layer['doc']['sheet']['cells'] if self.layer is not None and self.layer['doc']['sheet'] else []

    def rects(self):
        """[QRectF] of every cell, then the ``+`` cell, in widget pixels."""
        found, x, high = [], -self.offset, self.height()
        for cell in self.cells():
            width = float(px(44 + 7 * min(8, cell['frames'])))
            found.append(QRectF(x, 0, width, high))
            x += width + px(5)
        found.append(QRectF(x, 0, max(px(46), self.width() - x), high))         # up to the edge of the card
        return found

    def at(self, point):
        """The index under ``point`` (``len(cells)``: the ``+``), or None."""
        return next((index for index, rect in enumerate(self.rects()) if rect.contains(point)), None)

    def show_layer(self, layer, current):
        if layer is not self.layer:
            self.layer = layer
            self.failed.clear()
            self._bound()
            self.update()
            self.timer.start()
        self.show_current(current)

    def show_current(self, current):
        if current != self.current:
            self.current = current
            if current is not None and self.drag is None:
                self.reveal(current)
            self.update()

    def _bound(self):
        rects = self.rects()
        whole = rects[-1].right() + self.offset
        self.offset = min(max(0., self.offset), max(0., whole - self.width()))

    def reveal(self, index):
        rects = self.rects()
        if index >= len(rects):
            return
        rect, room = rects[index], px(24)
        if rect.left() < room:
            self.offset += rect.left() - room
        elif rect.right() > self.width() - room:
            self.offset += rect.right() - self.width() + room
        self._bound()
        self.update()
        self.timer.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._bound()
        self.timer.start()

    # ---- small pictures, one per turn of the event loop
    def _size(self):
        width, height = self.layer['doc']['size']
        ratio, tall = self.devicePixelRatioF(), self.height() - 2
        scale = min(px(50) / width, tall / height) * ratio
        return max(2, round(width * scale)), max(2, round(height * scale))

    def _drawing(self, cell):
        return cp.drawing_of(self.layer, cell['drawing']) if cell['drawing'] is not None else None

    def _draw_thumb(self):
        if self.layer is None or not self.isVisible():
            return
        size = self._size()
        for rect, cell in zip(self.rects(), self.cells()):
            drawing = self._drawing(cell)
            if drawing is None or drawing['strokes'] is None or rect.right() < 0 or rect.left() > self.width():
                continue
            key = drawing['strokes'], size
            if key in self.thumbs or key in self.failed:
                continue
            try:
                image = drawing_picture(self.layer, drawing, *size)
            except Exception as error:          # strokes gone or damaged: the cell says so with a mark
                content_layer._warn('thumb', error)
                image = None
            if image is None:
                self.failed.add(key)
            else:
                while len(self.thumbs) >= THUMBS:
                    self.thumbs.pop(next(iter(self.thumbs)))
                self.thumbs[key] = image, PAPER if is_dark(image) else GROUND
            self.update()
            self.timer.start()
            return

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()

    # ---- the pointer
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            return
        index = self.at(event.position())
        if index is not None and index < len(self.cells()):
            self.drag = dict(index=index, x=event.position().x(), to=None)

    def mouseMoveEvent(self, event):
        x = event.position().x()
        if self.drag is None:
            hot = self.at(event.position())
            if hot != self.hot:
                self.hot = hot
                self.update()
            return
        if self.drag['to'] is None and abs(x - self.drag['x']) < px(8):
            return
        rects = self.rects()[:-1]
        self.drag['to'] = next((index for index, rect in enumerate(rects) if x < rect.center().x()), len(rects))
        if x < px(16) or x > self.width() - px(16):
            self.offset += -px(10) if x < px(16) else px(10)
            self._bound()
        self.update()

    def mouseReleaseEvent(self, event):
        drag, self.drag = self.drag, None
        if event.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            return
        if drag is None:
            if self.at(event.position()) == len(self.cells()):
                self.added.emit()
        elif drag['to'] is None:
            self.went.emit(drag['index'])
        elif drag['to'] not in (drag['index'], drag['index'] + 1):
            self.moved.emit(drag['index'], drag['to'])
        self.update()

    def wheelEvent(self, event):
        step = event.angleDelta().x() or event.angleDelta().y()
        before = self.offset
        self.offset -= step / 120 * px(60)
        self._bound()
        if self.offset == before:
            event.ignore()                      # nothing to scroll here: the panel scrolls
            return
        self.update()
        self.timer.start()
        event.accept()

    def leaveEvent(self, event):
        self.hot = None
        self.update()

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            index, cells = self.at(QPointF(event.pos())), self.cells()
            if index is None:
                QToolTip.hideText()
            elif index == len(cells):
                QToolTip.showText(event.globalPos(), tr('在最后新画一张'), self)
            else:
                drawing = self._drawing(cells[index])
                name = shown_name(drawing['name']) if drawing is not None else tr('空白')
                QToolTip.showText(event.globalPos(), tr('{name}：停 {frames} 格。点一下过去，拖动换顺序；逗号和句号翻前一张、后一张').format(
                    name=name, frames=cells[index]['frames']), self)
            return True
        return super().event(event)

    # ---- painting
    def paintEvent(self, event):
        c, cells = look(), self.cells()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if not self.isEnabled():
            painter.setOpacity(.5)
        rects, size = self.rects(), self._size() if self.layer is not None else (2, 2)
        radius = px(7)
        for index, rect in enumerate(rects):
            if rect.right() < 0 or rect.left() > self.width():
                continue
            box = rect.adjusted(1, 1, -1, -1)
            if index == len(cells):
                pen = QPen(QColor(c.g if self.hot == index else c.bd2), 1.2)
                pen.setDashPattern([3., 3.])
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(box, radius, radius)
                side = px(14)
                draw_shape_icon(painter, 'plus', box.center().x() - side / 2, box.center().y() - side / 2, side, c.tx2, 2.2)
                continue
            cell, on = cells[index], index == self.current
            if self.drag is not None and self.drag['to'] is not None and index == self.drag['index']:
                painter.setOpacity(.45)
            self._paint_cell(painter, box, radius, cell, size)
            painter.setPen(QPen(QColor(c.g if on else c.bd2 if self.hot == index else c.bd), 2 if on else 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box, radius, radius)
            painter.setOpacity(1. if self.isEnabled() else .5)
        if self.drag is not None and self.drag['to'] is not None:
            x = rects[self.drag['to']].left() - px(2.5)
            painter.setPen(QPen(QColor(c.g), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(x, 3), QPointF(x, self.height() - 3))
        painter.end()

    def _paint_cell(self, painter, box, radius, cell, size):
        shape = QPainterPath()
        shape.addRoundedRect(box, radius, radius)
        painter.save()
        painter.setClipPath(shape)
        painter.fillRect(box, GROUND)
        drawing = self._drawing(cell)
        if drawing is None:                     # a blank: hatched
            painter.setPen(QPen(QColor(255, 255, 255, 26), 3))
            x = box.left() - box.height()
            while x < box.right():
                painter.drawLine(QPointF(x, box.bottom()), QPointF(x + box.height(), box.top()))
                x += px(9)
        else:
            key = drawing['strokes'], size
            image, ground = self.thumbs.get(key) or (None, GROUND)
            if image is not None:
                painter.fillRect(box, ground)
                ratio = self.devicePixelRatioF()
                width, height = image.width() / ratio, image.height() / ratio
                painter.drawImage(QRectF(box.center().x() - width / 2, box.center().y() - height / 2, width, height), image)
            elif key in self.failed:
                painter.setPen(QColor('#e8503c'))
                painter.setFont(font_px(self.font(), 15 * .9, True))
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, '!')
        painter.restore()
        font = font_px(self.font(), 10.5 * .9, True, mono=True)
        painter.setFont(font)
        words = str(cell['frames'])
        wide = painter.fontMetrics().horizontalAdvance(words) + px(7)
        badge = QRectF(box.right() - wide - 2, box.bottom() - px(14) - 2, wide, px(14))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 170))
        painter.drawRoundedRect(badge, px(4), px(4))
        painter.setPen(QColor('#f1ebdc'))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, words)


class SheetBox(QWidget):
    """The strip and its buttons, straight on the card."""

    def __init__(self, card):
        super().__init__()
        self.card = card
        self.setObjectName('video_paint_sheet')
        stack = QVBoxLayout(self)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(px(7))
        self.strip = CellStrip(self)
        self.strip.went.connect(card.go_cell)
        self.strip.moved.connect(self._moved)
        self.strip.added.connect(lambda: self._new(None))
        stack.addWidget(self.strip)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(px(6))
        self.new = FlatButton(self, '新画一张', 'plus')
        self.copy = IconButton(self, 'copy', '复制这一张，接着改', size=30)
        self.blank = IconButton(self, 'blank', '在后面空一格', size=30)
        self.hold = KeyField(self, '停留', card.spin('hold'), '格')
        self.remove = IconButton(self, 'trash', '删除这一格', size=30)
        for button, name, tip, does in ((self.new, 'new', '在这一格后面新画一张', lambda: self._new(self.index())),
                                        (self.copy, 'copy', None, self._copy), (self.blank, 'blank', None, self._blank),
                                        (self.remove, 'remove', None, self._remove)):
            button.setObjectName(f'video_paint_cell_{name}')
            if tip:
                bind_text(button, tip, property='toolTip')
            button.clicked.connect(lambda _on=False, does=does: does())
        bind_text(self.hold, '这一格停留几格：越大停得越久', property='toolTip')
        for widget, share in ((self.new, 1), (self.copy, 0), (self.blank, 0), (self.hold, 1), (self.remove, 0)):
            line.addWidget(widget, share)
        stack.addLayout(line)

    def index(self):
        layer = self.card.stored_layer()
        return None if layer is None or layer['doc']['sheet'] is None else sheets.current(layer, self.card.source_ms())

    def refresh(self, layer, usable):
        index = self.index()
        self.strip.setEnabled(usable)
        self.strip.show_layer(layer, index)
        for widget in (self.copy, self.remove, self.hold):
            widget.setEnabled(usable and index is not None)
        self.copy.setEnabled(usable and index is not None and layer['doc']['sheet']['cells'][index]['drawing'] is not None)
        self.new.setEnabled(usable)
        self.blank.setEnabled(usable)

    # ---- the buttons: one undo step each, then the playhead goes to the cell it made
    def _does(self, change, label):
        made = {}

        def edit(layer):
            layer, made['index'] = change(layer)
            return layer
        if self.card.edited(edit, label):
            self.card.go_cell(made['index'])

    def _new(self, after):
        self._does(lambda layer: sheets.new_drawing(layer, after), '新画一张')

    def _copy(self):
        index = self.index()
        if index is not None:
            self._does(lambda layer: sheets.new_drawing(layer, index, layer['doc']['sheet']['cells'][index]['drawing']), '复制这张')

    def _blank(self):
        self._does(lambda layer: sheets.new_blank(layer, self.index()), '空一格')

    def _remove(self):
        index = self.index()
        if index is not None:
            self._does(lambda layer: sheets.removed(layer, index), '删除这一格')

    def _moved(self, index, to):
        self._does(lambda layer: (sheets.moved(layer, index, to), to - 1 if to > index else to), '调整画稿顺序')
