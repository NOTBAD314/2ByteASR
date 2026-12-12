"""The preset pieces of the 形状 card (2026-12-11, motion workbench M1, redesign step 2).

``PresetTile`` is one look or one-click animation (the draft's ``.ptile``): a small dark picture of the
effect over its name on one surface, lit while the chosen shape has it. ``AnimRow`` is one applied animation (``.applied``):
its name, its start and end on the timeline (a click sets one to the playhead), its ease and a ✕. The
pictures are the draft's SVGs (``merged.html`` / ``draft-3.html``) drawn with QPainter in the same
64 × 34 box; their colours are the effect's, not the theme's: on a light theme the tile's upper part is dark.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from ..i18n import bind_text
from .mask_draft_kit import font_px, px
from .shape_card_widgets import EaseBox, IconButton, Text, _hover, draw_shape_icon, look

YELLOW, DIM, ARROW = QColor('#ffd25a'), QColor('#3a352d'), QColor('#a59d89')
GROUND = QColor('#1b1916')
BOX_W, BOX_H = 64., 34.


def _pen(colour, width, *, cap=Qt.RoundCap, dash=None, alpha=1.):
    tint = QColor(colour)
    tint.setAlphaF(alpha)
    pen = QPen(tint, width, Qt.SolidLine, cap, Qt.RoundJoin)
    if dash:
        pen.setDashPattern([part / width for part in dash])
    return pen


def _box(painter, rx, *, fill=None, stroke=None, width=0., dash=None, alpha=1., cap=Qt.FlatCap):
    painter.setBrush(Qt.NoBrush if fill is None else _alpha(fill, alpha if stroke is None else 1.))
    painter.setPen(Qt.NoPen if stroke is None else _pen(stroke, width, cap=cap, dash=dash, alpha=alpha))
    painter.drawRoundedRect(QRectF(10, 7, 44, 20), rx, rx)


def _alpha(colour, alpha):
    tint = QColor(colour)
    tint.setAlphaF(alpha)
    return tint


def _star(cx, cy, outer, inner, points=5):
    path = QPainterPath()
    for index in range(points * 2):
        radius = outer if index % 2 == 0 else inner
        angle = -math.pi / 2 + index * math.pi / points
        spot = QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
        path.moveTo(spot) if index == 0 else path.lineTo(spot)
    path.closeSubpath()
    return path


def paint_look(painter, kind):
    """The 外观预设 pictures of ``merged.html`` (``looks``), in the 64 × 34 box."""
    if kind == 'solid':
        _box(painter, 5, fill=YELLOW)
    elif kind == 'outline':
        _box(painter, 5, stroke=YELLOW, width=3.5)
    elif kind == 'dashed':
        _box(painter, 5, stroke=YELLOW, width=3, dash=(6, 4))
    elif kind == 'tag':
        painter.setBrush(QColor('#1d1b18'))
        painter.setPen(_pen('#ffffff', 2))
        painter.drawRoundedRect(QRectF(10, 7, 44, 20), 10, 10)
    elif kind == 'thick':
        path = QPainterPath(QPointF(10, 27))
        path.cubicTo(22, 4, 40, 4, 54, 22)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(_pen('#ffffff', 5))
        painter.drawPath(path)
    elif kind == 'neon':
        _box(painter, 6, stroke='#7fd3ff', width=6, alpha=.35)
        _box(painter, 6, stroke='#dff6ff', width=2)
    elif kind == 'veil':
        _box(painter, 5, fill='#ffffff', alpha=.35)
    elif kind == 'accent':
        _box(painter, 5, fill='#e8503c')


def paint_anim(painter, kind):
    """The 一键动画 pictures (``merged.html`` B, ``draft-3.html``), in the 64 × 34 box."""
    painter.setBrush(Qt.NoBrush)
    if kind == 'draw_on':
        whole = QPainterPath(QPointF(10, 6))
        whole.lineTo(54, 6)
        whole.quadTo(58, 6, 58, 10)
        whole.lineTo(58, 24)
        whole.quadTo(58, 28, 54, 28)
        drawn = QPainterPath(whole)
        whole.lineTo(10, 28)
        whole.quadTo(6, 28, 6, 24)
        whole.lineTo(6, 10)
        whole.quadTo(6, 6, 10, 6)
        painter.setPen(_pen(DIM, 3))
        painter.drawPath(whole)
        painter.setPen(_pen(YELLOW, 3.5))
        painter.drawPath(drawn)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(QPointF(54, 28), 2.4, 2.4)
    elif kind == 'grow_mid':
        painter.setPen(_pen(DIM, 4))
        painter.drawLine(QPointF(8, 17), QPointF(56, 17))
        painter.setPen(_pen(YELLOW, 4))
        painter.drawLine(QPointF(22, 17), QPointF(42, 17))
        painter.setPen(_pen(ARROW, 1.6))
        for x, step in ((17, -1), (47, 1)):
            painter.drawPolyline([QPointF(x - 3 * step, 13), QPointF(x, 17), QPointF(x - 3 * step, 21)])
    elif kind == 'dash_flow':
        path = QPainterPath(QPointF(8, 26))
        path.cubicTo(24, 4, 40, 30, 56, 8)
        painter.setPen(_pen(YELLOW, 3, dash=(6, 5)))
        painter.drawPath(path)
        painter.setPen(_pen(ARROW, 1.6))
        painter.drawPolyline([QPointF(50, 6), QPointF(57, 7), QPointF(54, 13)])
    elif kind == 'fade_in':
        ramp = QLinearGradient(12, 0, 52, 0)
        ramp.setColorAt(0, _alpha(YELLOW, 0.))
        ramp.setColorAt(1, YELLOW)
        painter.setPen(Qt.NoPen)
        painter.setBrush(ramp)
        painter.drawRoundedRect(QRectF(12, 8, 40, 18), 5, 5)
    elif kind == 'morph':
        painter.setPen(Qt.NoPen)
        painter.setBrush(YELLOW)
        painter.drawRoundedRect(QRectF(7, 10, 14, 14), 2.5, 2.5)
        painter.drawPath(_star(50, 17.5, 10, 4.3))
        painter.setPen(_pen(ARROW, 1.6))
        painter.setBrush(Qt.NoBrush)
        painter.drawLine(QPointF(25, 17), QPointF(36, 17))
        painter.drawPolyline([QPointF(33, 14), QPointF(36, 17), QPointF(33, 20)])
    elif kind == 'blink':
        painter.setPen(Qt.NoPen)
        for x, alpha in ((9, .35), (26, 1.), (43, .35)):
            painter.setBrush(_alpha(YELLOW, alpha))
            painter.drawRoundedRect(QRectF(x, 10, 12, 14), 3, 3)


class PresetTile(QAbstractButton):
    """One look, animation or path effect: the picture of what it does, its name under it; lit while the
    chosen shape has it (``set_lit``)."""

    HEIGHT, BAND = 58, 36

    def __init__(self, parent, kind, text, paint, tip=''):
        super().__init__(parent)
        self.kind, self.paint, self.lit = kind, paint, False
        bind_text(self, text)
        if tip:
            bind_text(self, tip, property='toolTip')
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_lit(self, lit):
        if bool(lit) != self.lit:
            self.lit = bool(lit)
            self.update()

    def paintEvent(self, event):
        c = look()
        on = self.lit
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect()).adjusted(.75, .75, -.75, -.75)
        hot = self.underMouse() and self.isEnabled()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.selected if on else c.input))
        painter.drawRoundedRect(box, 9, 9)
        if c.light:                         # white and yellow pictures need a dark ground there
            painter.save()
            painter.setClipRect(QRectF(0, 0, self.width(), self.BAND))
            painter.setBrush(GROUND)
            painter.drawRoundedRect(box, 9, 9)
            painter.restore()
        if hot or self.isDown():
            _hover(painter, box, 9, c)
        if on or hot:
            painter.setPen(QPen(QColor(c.g if on else c.bd2), 1.5 if on else 1.))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box, 9, 9)
        scale = min(58 / BOX_W, (self.BAND - 4) / BOX_H)
        left = (self.width() - BOX_W * scale) / 2
        painter.save()
        painter.translate(left, 4 if not c.light else 2)
        painter.scale(scale, scale)
        painter.setClipRect(QRectF(0, 0, BOX_W, BOX_H))
        self.paint(painter, self.kind)
        painter.restore()
        painter.setFont(font_px(self.font(), 12, True))
        painter.setPen(QColor(c.gh if on else c.tx))
        painter.drawText(QRectF(0, self.BAND, self.width(), self.height() - self.BAND - 3), Qt.AlignCenter, self.text())
        painter.end()


class PlainEase(EaseBox):
    """The ease of an applied animation: its words and an arrow, straight on the row."""

    def sizeHint(self):
        metrics = QFontMetricsF(font_px(self.font(), 13, True))
        widest = max([metrics.horizontalAdvance(self.itemText(index)) for index in range(self.count())] or [0])
        return QSize(round(widest + 28), px(26))

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        if self.underMouse() and self.isEnabled():
            _hover(painter, QRectF(self.rect()), 6, c)
        painter.setFont(font_px(self.font(), 13, True))
        painter.setPen(QColor(c.tx))
        painter.drawText(QRectF(0, 0, self.width() - 21, self.height()), Qt.AlignVCenter | Qt.AlignRight, self.currentText())
        draw_shape_icon(painter, 'down', self.width() - 17, (self.height() - 13) / 2, 13, c.tx2, 2.2)
        painter.end()


class TimeChip(QAbstractButton):
    """A time of an applied animation (``0:01.0``): muted mono text; a click sets it to the playhead."""

    def __init__(self, parent, tip):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(px(22))
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        bind_text(self, tip, property='toolTip')

    def _font(self):
        return font_px(self.font(), 12, True, mono=True)

    def setText(self, text):
        if text != self.text():
            super().setText(text)
            self.updateGeometry()

    def sizeHint(self):
        return QSize(round(QFontMetricsF(self._font()).horizontalAdvance(self.text()) + px(10)), px(22))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        hot = self.underMouse() and self.isEnabled()
        if hot or self.isDown():
            painter.setPen(QPen(QColor(c.g), 1))
            painter.setBrush(QColor(c.raised))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), px(6), px(6))
        painter.setFont(self._font())
        painter.setPen(QColor(c.gh if hot else c.tx2))
        painter.drawText(QRectF(self.rect()), Qt.AlignCenter, self.text())
        painter.end()


class AnimRow(QWidget):
    """One applied animation (``.applied``): brush, name, start → end, its ease, ✕."""

    start_clicked = Signal(str)
    end_clicked = Signal(str)
    ease_chosen = Signal(str, str)
    removed = Signal(str)

    def __init__(self, parent, kind, name, eases):
        super().__init__(parent)
        self.kind = kind
        self.setFixedHeight(36)
        self.setObjectName(f'video_shape_anim_row_{kind}')
        line = QHBoxLayout(self)
        line.setContentsMargins(10, 0, 6, 0)
        line.setSpacing(4)
        self.brush = _Brush(self)
        self.name = Text(name, 'sec', parent=self)
        self.start = TimeChip(self, '点一下：从播放头所在的时刻开始')
        self.start.setObjectName(f'video_shape_anim_start_{kind}')
        self.arrow = Text('→', 'mono', parent=self)
        self.end = TimeChip(self, '点一下：到播放头所在的时刻结束')
        self.end.setObjectName(f'video_shape_anim_end_{kind}')
        self.ease = PlainEase(self)
        self.ease.setObjectName(f'video_shape_anim_ease_{kind}')
        for label, value in eases:
            self.ease.addItem(label, value)
        bind_text(self.ease, '这段动画的缓动', property='toolTip')
        self.close = IconButton(self, 'x', '取消这个动画（关键帧去掉，形状停在它结束时的样子）', size=24)
        self.close.setObjectName(f'video_shape_anim_remove_{kind}')
        for widget in (self.brush, self.name, self.start, self.arrow, self.end):
            line.addWidget(widget)
        line.addStretch(1)
        line.addWidget(self.ease)
        line.addWidget(self.close)
        self.start.clicked.connect(lambda: self.start_clicked.emit(self.kind))
        self.end.clicked.connect(lambda: self.end_clicked.emit(self.kind))
        self.ease.activated.connect(lambda _index: self.ease_chosen.emit(self.kind, self.ease.currentData()))
        self.close.clicked.connect(lambda: self.removed.emit(self.kind))

    def show_anim(self, start_text, end_text, curve):
        self.start.setText(start_text)
        self.end.setText(end_text)
        index = self.ease.findData(curve)
        if index >= 0 and index != self.ease.currentIndex():
            blocked = self.ease.blockSignals(True)
            self.ease.setCurrentIndex(index)
            self.ease.blockSignals(blocked)

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(QRectF(self.rect()), 9, 9)
        painter.end()


class _Brush(QWidget):
    """The draft's yellow paint brush before the name of an applied animation."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(px(16), px(16))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        draw_shape_icon(painter, 'brush', 0, 0, self.width(), look().key, 2.)
        painter.end()
