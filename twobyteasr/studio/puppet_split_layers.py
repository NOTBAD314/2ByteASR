"""The layer side of 「AI 拆层」 (2026-12-13; the user picked draft ③ 「对照」).

``trial`` splits the picture in memory, on the window's thread: the layers ``ai_layers.decompose`` makes from the masks
the window has, and, for a whole character, the bones ``auto_rig`` gives them. Nothing is filed: the window shows what
it would put in and files it only on 「放进时间轴」. For each layer it notes how much of the character it is, how much of
it was hidden and painted in, and small pictures of it.

``LayerGrid`` shows the layers back to front as cards, or with what was painted in marked (``mode`` 'filled');
``BonesView`` the character put together again with its bones.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..i18n import tr

LARGE = .45                     # a layer that is more of the character than this is marked: it may have taken too much
CARD = QSize(118, 156)
GAP = 10
THUMB = 150                     # pixels of the longer side of a card's picture
BIG = 320                       # of the one in the details
FLAT = 560                      # of the character put together again
PAINTED = (232, 62, 140)        # what was painted in, in the 「补出来的部分」 pictures


def _fit(pixels, side):
    import cv2
    share = min(1., side/max(pixels.shape[:2]))
    if share == 1:
        return pixels.copy()
    return cv2.resize(pixels, (max(1, round(pixels.shape[1]*share)), max(1, round(pixels.shape[0]*share))),
                      interpolation=cv2.INTER_AREA)


def trial(rgba, pieces, masks, name, *, rig=True, progress=lambda share, words: None, stopped=lambda: False,
          seams=True, made=None) -> dict:
    """The layers the window would make, in memory (see the module's text). ``pieces`` in drawing order, back first, with
    a mask each (``masks``); ``seams`` as ``decompose`` takes it. Raises what ``decompose`` raises. ``made(progress,
    stopped)``, when given, makes the layers instead (See-through's, with no pieces)."""
    import numpy as np
    from ..puppet import ai_layers, layers as layering
    began = time.perf_counter()
    cut = made(progress, stopped) if made is not None else ai_layers.decompose(
        rgba, [ai_layers.piece(piece) for piece in pieces], masks=masks, progress=progress, stopped=stopped, seams=seams)
    high, wide = rgba.shape[:2]
    drawn = max(1, int(np.count_nonzero(rgba[..., 3] > 8)))
    front, found = np.zeros((high, wide), bool), []
    cursor = len(pieces)-1                      # pieces left to match, from the front; one that came to nothing is skipped
    for layer in reversed(cut):                 # front first: what lies in front of a layer is known when it comes
        if stopped():
            raise InterruptedError
        x, y = layer.x, layer.y
        box = np.s_[y:y+layer.rgba.shape[0], x:x+layer.rgba.shape[1]]
        solid = layer.rgba[..., 3] > 8
        hidden = solid & front[box]
        painted = layer.rgba.copy()
        tint = painted[hidden, :3].astype(np.float32)*.42 + np.array(PAINTED, np.float32)*.58
        painted[hidden, :3] = tint.astype(np.uint8)
        painted[hidden, 3] = np.maximum(painted[hidden, 3], 200)
        piece = next((index for index in range(cursor, -1, -1) if _same(pieces[index], layer)), None)
        if piece is not None:                   # None: what nobody asked for
            cursor = piece-1
        found.append(dict(name=layer.name, tag=layer.tag, piece=piece, box=[x, y, layer.rgba.shape[1], layer.rgba.shape[0]],
                          share=float(np.count_nonzero(solid & ~front[box]))/drawn,
                          filled=float(np.count_nonzero(hidden))/max(1, int(np.count_nonzero(solid))),
                          thumb=_fit(layer.rgba, THUMB), painted=_fit(painted, THUMB), big=_fit(layer.rgba, BIG)))
        front[box] |= solid
    found.reverse()
    flat = np.zeros((high, wide, 4), np.float32)
    for layer in cut:
        box = np.s_[layer.y:layer.y+layer.rgba.shape[0], layer.x:layer.x+layer.rgba.shape[1]]
        over = layer.rgba.astype(np.float32)/255
        under = flat[box]
        alpha = over[..., 3:]+under[..., 3:]*(1-over[..., 3:])
        under[..., :3] = (over[..., :3]*over[..., 3:]+under[..., :3]*under[..., 3:]*(1-over[..., 3:]))/np.maximum(alpha, 1e-6)
        under[..., 3:] = alpha
    flat = np.clip(flat*255+.5, 0, 255).astype(np.uint8)
    bones, notes = [], list(cut.notes)
    if rig:
        progress(1., tr('正在绑定骨骼'))
        from ..puppet import auto_rig
        try:
            made = layering.document_from(cut, name, (wide, high), source='ai')
            rigged = auto_rig.rigged(made.document, layering.alphas(made.document, made.textures))
            bones = [(bone['head'], bone['tail'], bone.get('parent')) for bone in rigged.get('bones') or ()]
        except InterruptedError:
            raise
        except Exception:               # the layers are good; the window says the bones are not there
            import logging
            logging.getLogger(__name__).exception('the trial layers could not be rigged')
            notes.append(str(tr('没能自动绑好骨骼，角色先按图层放进去')))
    return dict(cut=cut, layers=found, flat=_fit(flat, FLAT), size=(wide, high), bones=bones, notes=notes,
                filled_by=cut.filled_by, seconds=time.perf_counter()-began)


def _same(piece, layer) -> bool:
    return str(piece.get('name') or '').strip() == layer.name and str(piece.get('tag') or '') == layer.tag


def image(pixels):
    from .puppet_split_canvas import image as made
    return made(pixels)


def checker(painter, rect, light, tile=8):
    painter.save()
    painter.setClipRect(rect)
    painter.fillRect(rect, QColor('#e1e4e8') if light else QColor('#2b2f36'))
    dark = QColor('#d0d4da') if light else QColor('#24272d')
    for row in range(math.ceil(rect.height()/tile)+1):
        for column in range(math.ceil(rect.width()/tile)+1):
            if (row+column) % 2:
                painter.fillRect(QRectF(rect.x()+column*tile, rect.y()+row*tile, tile, tile), dark)
    painter.restore()


def fitted(size, room: QRectF) -> QRectF:
    """``size`` (w, h) as large as fits in ``room``, in its middle."""
    share = min(room.width()/max(1, size[0]), room.height()/max(1, size[1]))
    wide, high = size[0]*share, size[1]*share
    return QRectF(room.center().x()-wide/2, room.center().y()-high/2, wide, high)


class LayerGrid(QWidget):
    """The layers as cards, back to front. ``picked(index)`` when one is clicked."""
    picked = Signal(int)

    def __init__(self):
        super().__init__()
        self.setObjectName('puppetSplitLayers')
        self.layers, self.images, self.mode, self.chosen, self.stale = [], [], 'cards', None, False
        self.setMouseTracking(True)
        self._hover = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set_layers(self, layers):
        self.layers = layers
        self.images = [(image(layer['thumb']), image(layer['painted'])) for layer in layers]
        self.updateGeometry()
        self.update()

    def set_mode(self, mode):
        self.mode = mode
        self.update()

    def set_chosen(self, index):
        self.chosen = index
        self.update()

    def set_stale(self, stale):
        self.stale = stale
        self.update()

    def _columns(self):
        return max(1, (self.width()-GAP+4)//(CARD.width()+GAP))

    def heightForWidth(self, width):
        columns = max(1, (width-GAP+4)//(CARD.width()+GAP))
        rows = max(1, math.ceil(len(self.layers)/columns))
        return 26 + rows*(CARD.height()+GAP)

    def hasHeightForWidth(self):
        return True

    def sizeHint(self):
        return QSize(3*(CARD.width()+GAP), self.heightForWidth(3*(CARD.width()+GAP)))

    def minimumSizeHint(self):
        return QSize(CARD.width()+2*GAP, CARD.height()+30)

    def card(self, index) -> QRectF:
        columns = self._columns()
        used = columns*(CARD.width()+GAP)-GAP
        left = max(0., (self.width()-used)/2)
        row, column = divmod(index, columns)
        return QRectF(left+column*(CARD.width()+GAP), 24+row*(CARD.height()+GAP), CARD.width(), CARD.height())

    def _at(self, position):
        return next((index for index in range(len(self.layers)) if self.card(index).contains(position)), None)

    def mousePressEvent(self, event):
        index = self._at(event.position())
        if index is not None and event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(index)

    def mouseMoveEvent(self, event):
        index = self._at(event.position())
        if index != self._hover:
            self._hover = index
            self.setCursor(Qt.CursorShape.PointingHandCursor if index is not None else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _event):
        self._hover = None
        self.update()

    def paintEvent(self, _event):
        from .shape_canvas_tools import ui_font
        from .shape_card_widgets import look
        c, painter = look(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setFont(ui_font(11, False))
        painter.setPen(QColor(c.mu))
        words = tr('从后到前，共 {n} 层', n=len(self.layers)) if self.layers else tr('拆好后，一张张图层会排在这里')
        if self.mode == 'filled' and self.layers:
            words = tr('粉色是被挡住、补出来的部分')
        painter.drawText(QRectF(4, 0, self.width()-8, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(words))
        if self.stale and self.layers:
            painter.setOpacity(.55)
        for index, layer in enumerate(self.layers):
            self._paint_card(painter, c, index, layer)
        painter.end()

    def _paint_card(self, painter, c, index, layer):
        from .shape_canvas_tools import ui_font
        rect, on = self.card(index), index == self.chosen
        painter.setPen(QPen(QColor(c.g) if on else QColor(c.bd), 2 if on else 1))
        painter.setBrush(QColor(c.selected) if on else (QColor(c.raised) if index == self._hover else QColor(c.surface)))
        painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), 10, 10)
        room = QRectF(rect.x()+7, rect.y()+7, rect.width()-14, 98)
        painter.save()
        from PySide6.QtGui import QPainterPath
        clip = QPainterPath()
        clip.addRoundedRect(room, 7, 7)
        painter.setClipPath(clip)
        checker(painter, room, c.light)
        picture = self.images[index][1 if self.mode == 'filled' else 0]
        painter.drawImage(fitted((picture.width(), picture.height()), room.adjusted(4, 4, -4, -4)), picture)
        painter.restore()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 120))
        painter.drawRoundedRect(QRectF(room.x()+4, room.y()+4, 20, 16), 5, 5)
        painter.setPen(QColor('#FFFFFF'))
        painter.setFont(ui_font(10, True))
        painter.drawText(QRectF(room.x()+4, room.y()+4, 20, 16), Qt.AlignmentFlag.AlignCenter, str(index+1))
        if layer['share'] > LARGE:
            badge = QRectF(room.right()-22, room.y()+4, 18, 18)
            painter.setPen(QPen(QColor('#3a2a00'), 1))
            painter.setBrush(QColor('#F5B83D'))
            painter.drawEllipse(badge)
            painter.setPen(QColor('#3a2a00'))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, '!')
        painter.setFont(ui_font(12, True))
        painter.setPen(QColor(c.tx))
        metrics = QFontMetricsF(painter.font())
        name = metrics.elidedText(layer['name'], Qt.TextElideMode.ElideRight, rect.width()-16)
        painter.drawText(QRectF(rect.x()+8, rect.y()+110, rect.width()-16, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        painter.setFont(ui_font(11, False))
        painter.setPen(QColor('#C98A12') if layer['share'] > LARGE else QColor(c.mu))
        line = (tr('补了 {p}%', p=round(100*layer['filled'])) if self.mode == 'filled' else
                tr('占角色 {p}%', p=_percent(layer['share'])))
        painter.drawText(QRectF(rect.x()+8, rect.y()+130, rect.width()-16, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(line))


def _percent(share) -> str:
    return f'{100*share:.1f}' if share < .1 else str(round(100*share))


class BonesView(QWidget):
    """The character put together again, with its bones."""

    def __init__(self):
        super().__init__()
        self.setObjectName('puppetSplitBones')
        self.flat, self.size_of, self.bones, self.stale = None, (1, 1), [], False
        self.setMinimumSize(240, 240)

    def set_trial(self, found):
        self.flat = image(found['flat']) if found else None
        self.size_of, self.bones = (found['size'], found['bones']) if found else ((1, 1), [])
        self.update()

    def set_stale(self, stale):
        self.stale = stale
        self.update()

    def paintEvent(self, _event):
        from .shape_canvas_tools import ui_font
        from .shape_card_widgets import look
        c, painter = look(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        room = QRectF(self.rect()).adjusted(4, 26, -4, -4)
        painter.setFont(ui_font(11, False))
        painter.setPen(QColor(c.mu))
        words = (tr('拼回去的样子和 {n} 根骨骼', n=len(self.bones)) if self.bones else
                 tr('这次没有骨骼') if self.flat is not None else tr('拆好后在这里看骨骼'))
        painter.drawText(QRectF(4, 0, self.width()-8, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, str(words))
        if self.flat is None:
            painter.end()
            return
        area = fitted(self.size_of, room)
        checker(painter, area, c.light, 10)
        if self.stale:
            painter.setOpacity(.55)
        painter.drawImage(area, self.flat)
        painter.setOpacity(1)
        share = area.width()/max(1, self.size_of[0])
        spot = lambda point: QPointF(area.x()+point[0]*share, area.y()+point[1]*share)    # noqa: E731
        for head, tail, _parent in self.bones:
            painter.setPen(QPen(QColor(0, 0, 0, 150), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(spot(head), spot(tail))
            painter.setPen(QPen(QColor('#7CE0FF'), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(spot(head), spot(tail))
        for head, _tail, _parent in self.bones:
            painter.setPen(QPen(QColor('#FFFFFF'), 1.6))
            painter.setBrush(QColor('#1E88B5'))
            painter.drawEllipse(spot(head), 4.2, 4.2)
        painter.end()


class Preview(QWidget):
    """One layer, large, on squares."""

    def __init__(self):
        super().__init__()
        self.setObjectName('puppetSplitPreview')
        self.picture = None
        self.setFixedSize(132, 132)

    def set_picture(self, pixels):
        self.picture = None if pixels is None else image(pixels)
        self.update()

    def paintEvent(self, _event):
        from PySide6.QtGui import QPainterPath
        from .shape_card_widgets import look
        c, painter = look(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        room = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        clip = QPainterPath()
        clip.addRoundedRect(room, 9, 9)
        painter.setClipPath(clip)
        checker(painter, room, c.light, 10)
        if self.picture is not None:
            painter.drawImage(fitted((self.picture.width(), self.picture.height()), room.adjusted(6, 6, -6, -6)), self.picture)
        painter.setClipping(False)
        painter.setPen(QPen(QColor(c.bd), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(room, 9, 9)
        painter.end()
