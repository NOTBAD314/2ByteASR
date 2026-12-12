"""The pieces of the 「画笔」 card that the 形状 and 文字 cards do not have (2026-12-11, motion workbench M3).

Drawn after the draft ``tmp/motion-m3-drafts/paint-draft.png`` in the look of ``shape_card_widgets``: the
brushes as strokes the paint kernel made, the four ways a stroke appears as small pictures, the colour popover,
the line that says what the controls change, and the two coloured dots of the onion skin.
"""
from __future__ import annotations

import json
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ..i18n import tr
from ..playback import content_layer
from ..playback import paint_store as ps
from ..timeline import content_paint as cp
from .mask_draft_kit import px
from .shape_card_parts import FlatButton
from .shape_card_widgets import FILLED, STROKED, IconButton, Text
from .shape_preset_widgets import PresetTile
from .shape_style_popover import PALETTE, SHADOW, StylePopover, _Colour
from .text_card_widgets import KernelTile

# the draft's solid icons of the tabs, and the small ones of the sheet's buttons
FILLED.update({
    'brush': '<path d="M21.3 2.7c-1-1-2.6-.9-3.5.1l-7.4 8.4 2.9 2.9 8.2-7.6c1-.9 1-2.7-.2-3.8z"/>'
             '<path d="M9 12.6c-2.700 0-4.200 1.800-4.500 4.100-.2 1.500-1 2.300-2.300 2.700 1.200 1.300 3.200 2 5.200 1.800 3-.3 4.900-2.300 4.800-5.200z"/>',
    'film': '<path fill-rule="evenodd" d="M4.500 3.800h15c1 0 1.700.7 1.700 1.700v13c0 1-.7 1.700-1.700 1.700h-15c-1 0-1.700-.7-1.700-1.700v-13'
            'c0-1 .7-1.700 1.700-1.700z M4.800 6v2.200H7V6z M4.800 10.900v2.200H7v-2.200z M4.800 15.800V18H7v-2.200z M17 6v2.200h2.200V6z M17 10.900v2.200h2.200v-2.200z'
            ' M17 15.800V18h2.200v-2.200z M9 5.800v5.200h6V5.800z M9 13v5.200h6V13z"/>',
})
STROKED.update({
    'copy': '<rect x="8.500" y="8.500" width="11" height="11" rx="2"/><path d="M15.500 5.500v-1c0-.6-.4-1-1-1h-9c-.6 0-1 .4-1 1v9c0 .6.4 1 1 1h1"/>',
    'blank': '<rect x="4.500" y="6" width="15" height="12" rx="1.500" stroke-dasharray="2.600 2.400"/>',
    'trash': '<path d="M5 7h14M10 7V4.500h4V7M7 7l.8 12.500h8.400L17 7M10.500 10.500v6M13.500 10.500v6"/>',
})

INK = '#f1ebdc'                     # strokes on a tile's dark ground
WARM, MUTED = QColor('#ffd25a'), QColor('#6b6458')
APPEAR = (('constant', '一直在', '画好就一直在画面上'),
          ('write_on', '边写边出现', '照你画的快慢，从头到尾写出来'),
          ('custom', '一段时间', '从播放头起出现，过一会儿消失'),
          ('single_frame', '只一格', '只在这一格里有，做定格动画用'))
BEFORE, AFTER = QColor('#e8503c'), QColor('#4fae6b')      # the onion skin's two tints, as a person sees them


# ---------------------------------------------------------------- brushes
def brush_sample(entry, width, height):
    """``entry`` (a brush of ``PenSettings.brushes``) drawn by the kernel as an S, ``width`` × ``height`` device px, or None."""
    kernel = content_layer.module('render_paint')
    if kernel is None:
        return None
    wide, tall = 128., 68.
    size = min({'airbrush': 26., 'watercolor': 30.}.get(entry['id'], float(entry['size'])), 26.)
    samples = []
    for number in range(50):
        at = number / 49
        x, y = 15 + (wide - 30) * at, tall / 2 - 16 * math.sin(2 * math.pi * at)
        samples.append([round(x * 64), round(y * 64), round((.25 + .75 * math.sin(math.pi * at) ** .7) * 1024), 15, -25, 0, 9 if number else 0])
    stroke = cp.clean_stroke(dict(tool=entry['tool'], preset=entry['preset'], ink=entry['ink'], color=INK, size=size, seed=7, samples=samples))
    under = []
    if entry.get('smudge'):         # it needs something to smear: bars of ink, and the stroke across them
        under = [cp.clean_stroke(dict(tool='ink', color=INK, size=11., ink=dict(cp.DEFAULT_INK, thinning=0.), samples=[
            [x * 64, y * 64, 512, 0, 0, 0, 9] for y in range(6, 63, 4)])) for x in (26, 50, 74, 98)]
    try:
        frame = dict(v=cp.FRAME_VERSION, size=[wide, tall], strokes=[ps.stroke_key(one) for one in (*under, stroke)])
        data = kernel.render_paint(json.dumps(frame), width, height, 'bgra_premul')
    except Exception as error:      # an imported brush whose file went away: a plain tile
        content_layer._warn('brush_sample', error)
        return None
    return QImage(data, width, height, width * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()


class BrushTile(KernelTile):
    """A brush as the stroke it makes."""

    def __init__(self, parent, entry, tip=''):
        super().__init__(parent, entry['id'], entry['name'], lambda tile, _moment: brush_sample(entry, *tile.picture_size()), tip)
        self.setMinimumWidth(px(58))


# ---------------------------------------------------------------- how a stroke appears
def _wave(left, right, middle, high):
    path = QPainterPath(QPointF(left, middle + high * .7))
    third = (right - left) / 3
    path.cubicTo(left + third * .55, middle - high * 1.5, left + third, middle - high * 1.5, left + third * 1.5, middle)
    path.cubicTo(left + third * 2, middle + high * 1.5, left + third * 2.45, middle + high * .9, right, middle - high * .7)
    return path


def draw_appear(painter, kind):
    """A picture in the tile's 64 × 34 box."""
    pen = QPen(WARM, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    dim = QPen(MUTED, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if kind == 'constant':
        painter.setPen(pen)
        painter.drawPath(_wave(9, 55, 17, 8))
    elif kind == 'write_on':
        whole = _wave(9, 55, 17, 8)
        painter.setPen(QPen(MUTED, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(whole)
        done = QPainterPath(whole.pointAtPercent(0))
        for step in range(1, 31):
            done.lineTo(whole.pointAtPercent(.62 * step / 30))
        painter.setPen(pen)
        painter.drawPath(done)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(done.currentPosition(), 2.7, 2.7)
    elif kind == 'custom':
        painter.setPen(pen)
        painter.drawPath(_wave(18, 46, 12, 6))
        painter.setPen(dim)
        painter.drawLine(QPointF(7, 27), QPointF(57, 27))
        painter.setPen(QPen(QColor('#ffffff'), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(18, 27), QPointF(46, 27))
        for x in (18, 46):
            painter.drawLine(QPointF(x, 24), QPointF(x, 30))
    else:
        painter.setPen(dim)
        for x in (5, 43):
            painter.drawRoundedRect(QRectF(x, 9, 16, 16), 2, 2)
        painter.setPen(QPen(WARM, 1.8))
        painter.drawRoundedRect(QRectF(23.5, 8, 17, 18), 2.5, 2.5)
        pen.setWidthF(2.)
        painter.setPen(pen)
        painter.drawPath(_wave(27, 37, 17, 4))


class AppearTile(PresetTile):
    def __init__(self, parent, kind, text, tip):
        super().__init__(parent, kind, text, draw_appear, tip)


# ---------------------------------------------------------------- lines and dots
class PaintScope(QWidget):
    """While strokes are chosen: how many, back to the pen, and away with them."""

    def __init__(self, back, remove, parent=None):
        super().__init__(parent)
        self.setObjectName('video_paint_scope')
        self.what = ''
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(px(7))
        self.words = Text('', 'lab')
        self.back = FlatButton(self, '改回新画的笔')
        self.back.setObjectName('video_paint_scope_back')
        self.back.clicked.connect(lambda _on=False: back())
        self.remove = IconButton(self, 'trash', '删除选中的笔画', size=30)
        self.remove.setObjectName('video_paint_scope_remove')
        self.remove.clicked.connect(lambda _on=False: remove())
        for widget in (self.words, self.back, self.remove):
            row.addWidget(widget)

    def show_scope(self, count):
        self.setVisible(count > 0)
        self.what = tr('选中的 {count} 笔').format(count=count) if count else ''
        self.words.setText(self.what)


class Dot(QWidget):
    """The colour a neighbouring drawing has in the onion skin."""

    def __init__(self, colour, parent=None):
        super().__init__(parent)
        self.colour = colour
        self.setFixedSize(px(11), px(11))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1. if self.isEnabled() else .45)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.colour)
        painter.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))


# ---------------------------------------------------------------- the colour
class PaintPopover(StylePopover):
    """What the colour chip opens: the palette of the other cards, and the full colour window behind ``+``."""

    def __init__(self, card):
        QWidget.__init__(self, card.card, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.card, self.section = card, 'colour'
        self.setObjectName('video_paint_colour_popover')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(px(268) + 2 * SHADOW)
        stack = QVBoxLayout(self)
        stack.setContentsMargins(SHADOW + px(12), SHADOW + px(10), SHADOW + px(12), SHADOW + px(12))
        stack.setSpacing(px(7))
        top = QHBoxLayout()
        self.code = Text('', 'mono')
        top.addWidget(Text('颜色', 'sec'))
        top.addStretch(1)
        top.addWidget(self.code)
        stack.addLayout(top)
        grid = QGridLayout()
        grid.setHorizontalSpacing(max(0, px(5) - 6))
        grid.setVerticalSpacing(0)
        self.colours = []
        for index, colour in enumerate((*PALETTE, None)):
            chip = _Colour(self, colour)
            chip.clicked.connect(lambda _on=False, colour=colour: self._chosen(colour))
            grid.addWidget(chip, 0, index)
            self.colours.append(chip)
        stack.addLayout(grid)

    def _chosen(self, colour):
        self.hide()
        if colour is None:
            self.card.pick_colour()
        else:
            self.card.set_colour(colour)

    def refresh(self):
        now = self.card.colour()
        self.code.setText(now)
        for chip in self.colours:
            lit = chip.colour == now
            if lit != chip.lit:
                chip.lit = lit
                chip.update()
