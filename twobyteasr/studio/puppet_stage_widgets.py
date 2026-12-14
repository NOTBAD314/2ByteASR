"""The painted pieces of a character's 「木偶」 card: her portrait with the places that can be clicked, the sliders of a
place, the faces, and the line of what she does now.

Sizes are the pixels of the picture the user chose (``tmp/puppet-card-drafts/draft-1.png``), colours the theme's
(``shape_card_widgets.look``). As in ``puppet_card_widgets`` everything is painted from its own attributes, so a name the
user gave is never taken for a word of the app.

Nothing here changes a puppet: a piece shows what it is given and says what was done to it. Who does is
``puppet_stage_card``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QWidget

from ..i18n import bind_text, tr
from .puppet_card_widgets import EXPANDING, FIXED, BoxedValue, NumberLine, Scale, SwayBox, _button, _painter, paint_glyph
from .shape_canvas_tools import ui_font
from .shape_card_parts import mix
from .shape_card_widgets import CleanSpin, KeyDiamond, Text, _alpha, _hover, look

LEFT, ACROSS, RIGHT = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignVCenter, Qt.AlignmentFlag.AlignRight
CENTRE, ELIDED = Qt.AlignmentFlag.AlignCenter, Qt.TextElideMode.ElideRight
OWN = {'手', '中', '更多'}
ROW = 29                                # px a line of the place's has


def said(word):
    """A short word in the language of the app; some are written otherwise elsewhere (small, or of something else)."""
    return tr(word + '{label}', label='') if word in OWN else tr(word)


def lit():
    """(the accent that stands out on the card, what is written on it)."""
    from ..design.studio_theme import _active_theme
    c = look()
    return (c.g, c.on_g) if c.light else (_active_theme(None).accent_text, c.input)


def wide(words, size=12, bold=True) -> float:
    return QFontMetricsF(ui_font(size, bold)).horizontalAdvance(words)


def cut(words, room, size=12, bold=True) -> str:
    return QFontMetricsF(ui_font(size, bold)).elidedText(words, ELIDED, room)


# ---------------------------------------------------------------- her portrait
# The side a place's label stands on, and where in its box the line ends (from the side's own edge, from the top): the hair
# and the head go round the face, their middles are the face's.
AT_LEFT = 'ear', 'hair', 'tail', 'hands'
ENDS = {'hair': (.05, .55), 'head': (.2, .08)}
AIR = 7.                                # px round her
ARM = 14.                               # px of a leader line before it turns


@dataclass
class Spot:
    """A place's label on the plate."""
    kind: str
    words: str
    left: bool                          # on the left side
    end: tuple                          # canvas pixels
    box: QRectF | None = None


class Portrait(QWidget):
    """Her, as she stands now, on a quiet plate; a labelled spot with a line to it for each place. A click on a label or on
    her chooses the place."""

    chosen = Signal(str)                # a place's kind
    seen = Signal()                     # it came into sight, or has another size: another picture may be wanted
    HEIGHT, LABEL = 170, 25

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(EXPANDING, FIXED)
        self.setMouseTracking(True)
        self.document = self.around = self.picture = self.kind = self.hot = None
        self.places, self.spots = [], []

    def show_places(self, document, places, around):
        """``places``: ``anatomy.places``'s without the one that has no spot; ``around``: ``anatomy.drawn_box``."""
        self.document, self.places, self.around, self.hot = document, places, around, None
        sides = {True: [], False: []}
        for place in places:
            if place.boxes:
                sides[place.kind in AT_LEFT].append(place)
        for full in (True, False):      # at most four a side while the other one has room
            while len(sides[full]) > 4 and len(sides[not full]) < 4:
                sides[not full].append(sides[full].pop())
        self.spots = []
        for left, found in sides.items():
            spots = [Spot(place.kind, said(place.title), left, self._end(place, left)) for place in found]
            self.spots += sorted(spots, key=lambda spot: spot.end[1])
        self._lay_out()
        self.update()

    @staticmethod
    def _end(place, left):
        box = min(place.boxes) if left else max(place.boxes, key=lambda box: box[2])
        x, y = ENDS.get(place.kind, (.5, .5))
        return box[0] + (box[2] - box[0]) * (x if left else 1 - x), box[1] + (box[3] - box[1]) * y

    def _lay_out(self):
        """The labels of a side one under the other, over the whole height when there are three or more."""
        for left in (True, False):
            mine = [spot for spot in self.spots if spot.left == left]
            first, last = (12, self.height() - 12 - self.LABEL) if len(mine) > 2 else (36, self.height() - 36 - self.LABEL)
            for index, spot in enumerate(mine):
                across = math.ceil(wide(spot.words)) + 20
                y = first + (last - first) * index / (len(mine) - 1) if len(mine) > 1 else (first + last) / 2
                spot.box = QRectF(8 if left else self.width() - 8 - across, round(y), across, self.LABEL)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._lay_out()
        self.seen.emit()

    def showEvent(self, event):
        super().showEvent(event)
        self.seen.emit()

    def set_kind(self, kind):
        if kind != self.kind:
            self.kind = kind
            self.update()

    def show_picture(self, image):
        """``image``: of the whole stage, or None."""
        if image is not self.picture:
            self.picture = image
            self.update()

    # ---- where what is
    def _fit(self):
        """(pixels of a canvas pixel, the canvas point in the middle)."""
        left, top, right, bottom = self.around
        beside = max([spot.box.width() for spot in self.spots] or [0]) + 8 + ARM
        return (min((self.height() - 2 * AIR) / max(1., bottom - top), max(60., self.width() - 2 * beside) / max(1., right - left)),
                (left + right) / 2, (top + bottom) / 2)

    def _point(self, at) -> QPointF:
        scale, x, y = self._fit()
        return QPointF(self.width() / 2 + (at[0] - x) * scale, self.height() / 2 + (at[1] - y) * scale)

    def stage_height(self) -> int:
        """How high a picture of the whole stage has to be to be sharp here."""
        if self.document is None:
            return 0
        return min(1000, round(self._fit()[0] * self.document['stage']['height'] * self.devicePixelRatioF()))

    def at(self, spot) -> str | None:
        """The place under a point of the widget."""
        label = next((one.kind for one in self.spots if one.box.adjusted(-3, -3, 3, 3).contains(spot)), None)
        if label is not None or self.document is None:
            return label
        from ..puppet import anatomy
        scale, x, y = self._fit()
        return anatomy.place_at(self.document, self.places, (
            x + (spot.x() - self.width() / 2) / scale, y + (spot.y() - self.height() / 2) / scale), 5 / scale)

    # ---- the pointer
    def _point_at(self, kind):
        if kind != self.hot:
            self.hot = kind
            self.setCursor(Qt.CursorShape.ArrowCursor if kind is None else Qt.CursorShape.PointingHandCursor)
            self.update()

    def mouseMoveEvent(self, event):
        self._point_at(self.at(event.position()) if self.isEnabled() else None)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._point_at(None)

    def mousePressEvent(self, event):
        kind = self.at(event.position())
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        event.accept()
        if kind is not None:
            self.chosen.emit(kind)

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        plate, middle = QRectF(self.rect()), QPointF(self.width() / 2, self.height() * .46)
        round_, glow = QPainterPath(), QRadialGradient(middle, max(self.width(), self.height()) * .62)
        round_.addRoundedRect(plate, 10, 10)
        glow.setColorAt(0, QColor(mix(mix(c.raised, c.g, .1), c.tx, .17)))
        glow.setColorAt(.55, QColor(mix(c.raised, c.bd2, .3)))
        glow.setColorAt(1, QColor(mix(c.surface, c.raised, .45)))
        painter.setClipPath(round_)
        painter.fillRect(plate, glow)
        if self.document is None:
            painter.end()
            return
        if self.picture is not None:
            stage = self.document['stage']
            painter.setRenderHint(painter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(QRectF(self._point((stage['x'], stage['y'])),
                                     self._point((stage['x'] + stage['width'], stage['y'] + stage['height']))), self.picture)
        for spot in sorted(self.spots, key=lambda spot: (spot.kind == self.kind, spot.kind == self.hot)):
            self._line(painter, c, spot)
        painter.setFont(ui_font(12, True))
        for spot in self.spots:
            on, hot = spot.kind == self.kind, spot.kind == self.hot
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(lit()[0]) if on else _alpha(mix(c.input, c.tx, .12) if hot else c.input, .84))
            painter.drawRoundedRect(spot.box, 7, 7)
            painter.setPen(QColor(lit()[1] if on else c.tx if hot else c.tx2))
            painter.drawText(spot.box, CENTRE, spot.words)
        painter.end()

    def _line(self, painter, c, spot):
        on, hot = spot.kind == self.kind, spot.kind == self.hot
        end, y = self._point(spot.end), spot.box.center().y()
        start = spot.box.right() if spot.left else spot.box.left()
        path = QPainterPath(QPointF(start, y))
        path.lineTo(start + (ARM if spot.left else -ARM), y)
        path.lineTo(end)
        ink = QColor(lit()[0] if on else c.tx if hot else c.tx2)
        ink.setAlphaF(1. if on else .85 if hot else .5)
        painter.setPen(QPen(ink, 1.8 if on else 1.2 if hot else 1.))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setPen(QPen(QColor(0, 0, 0, 90), 1) if on or hot else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(lit()[0] if on else c.tx if hot else c.tx2))
        size = 4. if on else 3.2 if hot else 2.4
        painter.drawEllipse(end, size, size)


# ---------------------------------------------------------------- small buttons
class TextButton(QAbstractButton):
    """A word that can be clicked, nothing round it; ``lit``: what it stands for is shown now."""

    def __init__(self, words, tip='', parent=None, *, size=12):
        super().__init__(parent)
        self.words, self.size_px, self.lit = '', size, False
        _button(self, 24)
        self.setSizePolicy(FIXED, FIXED)
        bind_text(self, words, property='words')
        if tip:
            bind_text(self, tip, property='toolTip')

    def setWords(self, words):
        if words != self.words:
            self.words = words
            self.setAccessibleName(words)
            self.updateGeometry()
            self.update()

    def set_lit(self, lit):
        if lit != self.lit:
            self.lit = lit
            self.update()

    def sizeHint(self):
        return QSize(math.ceil(wide(self.words, self.size_px)) + 10, 24)

    minimumSizeHint = sizeHint

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .4)
        hot = self.isEnabled() and (self.underMouse() or self.isDown())
        if hot:
            _hover(painter, QRectF(self.rect()).adjusted(0, 1, 0, -1), 6, c)
        painter.setFont(ui_font(self.size_px, True))
        painter.setPen(QColor(lit()[0] if self.lit else c.tx if hot else c.mu))
        painter.drawText(QRectF(self.rect()), CENTRE, self.words)
        painter.end()


class GlyphButton(QAbstractButton):
    """A small icon that can be clicked; ``dot``: something wants it to be."""

    def __init__(self, glyph, tip, parent=None, *, size=12, across=24, high=26):
        super().__init__(parent)
        self.glyph, self.size_px, self.dot = glyph, size, False
        _button(self, high)
        self.setFixedWidth(across)
        self.tell(tip)

    def tell(self, tip):
        bind_text(self, tip, property='toolTip')
        bind_text(self, tip, property='accessibleName')

    def set_dot(self, dot):
        if dot != self.dot:
            self.dot = dot
            self.update()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .35)
        hot, middle = self.isEnabled() and (self.underMouse() or self.isDown()), QRectF(self.rect()).center()
        if hot:
            _hover(painter, QRectF(self.rect()).adjusted(0, 1, 0, -1), 6, c)
        paint_glyph(painter, self.glyph, middle, self.size_px, c.tx if hot else c.tx2 if self.dot else c.mu)
        if self.dot:
            painter.setPen(QPen(QColor(c.surface), 1.5))
            painter.setBrush(QColor(c.key))
            painter.drawEllipse(QPointF(middle.x() + 7, middle.y() - 7), 3.8, 3.8)
        painter.end()


class KeyStrip(QWidget):
    """◀ ◆ ▶: to the moments before and after in which something moves this place, and whether it is so here."""

    def __init__(self, parent=None):
        super().__init__(parent)
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        self.before = GlyphButton('fa5s.caret-left', '上一处动它的地方', size=14, across=20)
        self.key = KeyDiamond(None, tip='在播放头处给它摆一段，或者从这一段里拿掉')
        self.after = GlyphButton('fa5s.caret-right', '下一处动它的地方', size=14, across=20)
        for widget in (self.before, self.key, self.after):
            line.addWidget(widget)


class FitBox(SwayBox):
    """A choice as a small dark box, as wide as its words."""

    def __init__(self, tip='', height=27, most=130):
        self.most = most
        super().__init__(None, tip, height)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, FIXED)

    def show_words(self, words, opened=None):
        before = self.words
        super().show_words(words, opened)
        if words != before:
            self.updateGeometry()

    def sizeHint(self):
        return QSize(min(self.most, math.ceil(wide(self.words)) + 32), self.height())

    def minimumSizeHint(self):
        return QSize(min(52, self.sizeHint().width()), self.height())


class HeadName(QWidget):
    """The character's name beside the card's title."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words = ''
        self.setFixedHeight(22)
        self.setSizePolicy(EXPANDING, FIXED)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def show_words(self, words):
        if words != self.words:
            self.words = words
            self.update()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setFont(ui_font(13))
        painter.setPen(QColor(c.mu))
        painter.drawText(QRectF(self.rect()), ACROSS | LEFT, cut(self.words, self.width(), 13, False))
        painter.end()


class PlaceName(QWidget):
    """The name of the place that is shown."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words = ''
        self.setFixedHeight(26)
        self.setSizePolicy(EXPANDING, FIXED)

    def show_words(self, words):
        if words != self.words:
            self.words = words
            self.setAccessibleName(words)
            self.update()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setFont(ui_font(14, True))
        painter.setPen(QColor(c.tx))
        painter.drawText(QRectF(self.rect()), ACROSS | LEFT, cut(self.words, self.width(), 14))
        painter.end()


class PageButton(QAbstractButton):
    """At the right of the card's title: 「改骨架」, and 「完成」 in the accent while that page is open."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words, self.opened = '', None
        _button(self, 28)
        self.setSizePolicy(FIXED, FIXED)
        self.set_opened(False)

    def set_opened(self, opened):
        if opened != self.opened:
            self.opened = opened
            bind_text(self, '完成' if opened else '改骨架', property='words')
            bind_text(self, '回到平常用的那一页' if opened else '骨骼、图层、权重、图钉和动画都在那一页', property='toolTip')

    def setWords(self, words):
        self.words = words
        self.setAccessibleName(words)
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(math.ceil(wide(self.words, 13)) + (24 if self.opened else 33), 28)

    minimumSizeHint = sizeHint

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        box = QRectF(self.rect())
        if self.opened:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(c.g))
            painter.drawRoundedRect(box, 8, 8)
        if self.underMouse() or self.isDown():
            _hover(painter, box, 8, c)
        painter.setFont(ui_font(13, True))
        painter.setPen(QColor(c.on_g if self.opened else c.tx2))
        if self.opened:
            painter.drawText(box, CENTRE, self.words)
        else:
            paint_glyph(painter, 'fa5s.bone', QPointF(13, box.center().y()), 12, c.tx2)
            painter.drawText(box.adjusted(25, 0, 0, 0), ACROSS | LEFT, self.words)
        painter.end()


# ---------------------------------------------------------------- the lines of a place
class Caption(QWidget):
    """The name of a line."""
    NARROW, WIDE = 58, 104

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words = ''
        self.setFixedWidth(self.NARROW)

    def show_words(self, words):
        if words != self.words:
            self.words = words
            self.setToolTip(words if self.needs() > self.WIDE else '')
            self.update()

    def needs(self) -> int:
        return math.ceil(wide(self.words, 13, False)) + 3

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .5)
        painter.setFont(ui_font(13))
        painter.setPen(QColor(c.tx2))
        painter.drawText(QRectF(self.rect()), ACROSS | LEFT, cut(self.words, self.width(), 13, False))
        painter.end()


class PlaceLine(NumberLine):
    """``name ———o——— 60`` of something a place has; filled from where it rests. ``tail``: more at the right end."""

    def __init__(self, parent=None):
        super().__init__(parent, '', Scale(0, 100, unit=''), caption=Caption(), boxed=False, keys=True)
        self.row, self.times = None, 1.
        self.setFixedHeight(ROW)
        self.tail = None

    def set_tail(self, widget):
        if widget is not self.tail:
            if self.tail is not None:
                self.layout().removeWidget(self.tail)
            self.tail = widget
            if widget is not None:
                self.layout().addWidget(widget)

    def show_row(self, row):
        """``row``: ``puppet_stage_card.Row``."""
        if self.row is None or (row.scale, row.times) != (self.row.scale, self.row.times) or row.channel != self.row.channel:
            self.times = row.times
            self.set_scale(row.scale)
            self.forget_typed()
            rest = None if row.rest is None else row.scale.position(row.rest * row.times)
            self.bar.rest = rest if rest else None                  # one that rests at its left end needs no mark
        self.row = row
        self.key.setVisible(row.what in ('param', 'bone') or row.channel in ('feel:wind', 'feel:depth'))
        self.caption.show_words(row.name)
        self.bar.setAccessibleName(row.name)

    def show_raw(self, value):
        self.show_value(value * self.times)

    def raw(self):
        return self.value() / self.times


class Sentence(QWidget):
    """A quiet sentence, smaller when it would not fit, at last over two lines."""

    def __init__(self, parent=None, *, height=ROW):
        super().__init__(parent)
        self.words = ''
        self.setFixedHeight(height)
        self.setSizePolicy(EXPANDING, FIXED)

    def setWords(self, words):
        if words != self.words:
            self.words = words
            self.setAccessibleName(words)
            self.update()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        for size in (12, 11, 10):
            if wide(self.words, size, False) <= self.width():
                break
        painter.setFont(ui_font(size))
        painter.setPen(QColor(c.mu))
        painter.drawText(QRectF(self.rect()), (ACROSS | LEFT).value | Qt.TextFlag.TextWordWrap.value, self.words)
        painter.end()


# ---------------------------------------------------------------- the faces
class FaceTile(QAbstractButton):
    """A face of hers with its name under it; lit while she makes it. ``expression`` None: the plain one."""

    menu_asked = Signal()
    PICTURE, HEIGHT = 46, 64

    def __init__(self, parent=None):
        super().__init__(parent)
        self.expression, self.words, self.image, self.part, self.lit = None, '', None, None, False
        _button(self, self.HEIGHT)
        self.setSizePolicy(EXPANDING, FIXED)
        self.setMinimumWidth(40)

    def show_face(self, expression, words):
        if expression != self.expression:
            self.image = None
        self.expression = expression
        if words != self.words:
            self.words = words
            self.setAccessibleName(words)
        self.update()

    def set_image(self, image, part):
        """``part``: the fractions (left, top, right, bottom) of the picture that are to be seen."""
        if image is not None and (image is not self.image or part != self.part):
            self.image, self.part = image, part
            self.update()

    def set_lit(self, lit):
        if lit != self.lit:
            self.lit = lit
            self.update()

    def contextMenuEvent(self, event):
        event.accept()
        self.menu_asked.emit()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .5)
        box = QRectF(1.5, 1.5, self.width() - 3, self.PICTURE - 1)
        shape = QPainterPath()
        shape.addRoundedRect(box, 9, 9)
        painter.fillPath(shape, QColor(mix(c.raised, c.tx, .1)))
        if self.image is not None:
            left, top, right, bottom = self.part
            across, high = self.image.width(), self.image.height()
            painter.save()
            painter.setClipPath(shape)
            painter.setRenderHint(painter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(box, self.image, QRectF(left * across, top * high, (right - left) * across, (bottom - top) * high))
            painter.restore()
        else:
            paint_glyph(painter, 'fa5s.smile', box.center(), 17, c.mu)
        hot = self.isEnabled() and (self.underMouse() or self.isDown())
        if self.lit or hot:
            painter.setPen(QPen(QColor(lit()[0] if self.lit else c.bd2), 2 if self.lit else 1.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box, 9, 9)
        painter.setFont(ui_font(12, self.lit))
        painter.setPen(QColor(lit()[0] if self.lit else c.tx if hot else c.tx2))
        painter.drawText(QRectF(0, self.PICTURE + 1, self.width(), self.HEIGHT - self.PICTURE - 1), CENTRE,
                         cut(self.words, self.width(), 12, self.lit))
        painter.end()


class PlusTile(QAbstractButton):
    """A narrow plus after the faces: how she stands now becomes one of them."""

    def __init__(self, parent=None):
        super().__init__(parent)
        _button(self, FaceTile.PICTURE + 2)
        self.setFixedWidth(22)
        for name in ('toolTip', 'accessibleName'):
            bind_text(self, '把她现在的样子存成一张脸', property=name)

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .4)
        box, hot = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3), self.isEnabled() and (self.underMouse() or self.isDown())
        pen = QPen(QColor(c.mu if hot else c.bd2), 1.2)
        pen.setDashPattern([2.5, 2.5])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 7, 7)
        paint_glyph(painter, 'fa5s.plus', box.center(), 9, c.tx if hot else c.mu)
        painter.end()


# ---------------------------------------------------------------- what she does now
class Note(Text):
    """A muted word in the card's own face, as wide as it is."""

    def _font(self):
        return ui_font(12)


class ActLine(QWidget):
    """The act under the playhead: its name, how long, how strong, what comes after it, and a bin."""

    long = Signal(float, bool)          # seconds; whether the hand let go
    strong = Signal(float, bool)        # per cent
    HEIGHT = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(self.HEIGHT)
        self.words, self._quiet = '', False
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        self.name = QWidget()           # painted here; it takes what room is left
        self.name.setSizePolicy(EXPANDING, FIXED)
        self.name.setMinimumWidth(24)
        line.addWidget(self.name, 1)
        self.seconds, box = self._number('放多久', .2, 600, 1, .1, '秒', 60, self.long)
        self._pair(line, '放多久', box)
        self.percent, box = self._number('多明显', 10, 150, 0, 1, '%', 54, self.strong)
        self._pair(line, '多明显', box)
        self.after = FitBox('放完之后')
        self.after.setObjectName('video_puppet_act_after')
        line.addWidget(self.after)
        self.bin = GlyphButton('fa5s.trash-alt', '拿掉这一段', size=12)
        self.bin.setObjectName('video_puppet_act_remove')
        line.addWidget(self.bin)

    def _number(self, name, low, high, decimals, step, unit, across, told):
        spin = CleanSpin(self)
        spin.setDecimals(decimals)
        spin.setRange(low, high)
        spin.setSingleStep(step)
        spin.setKeyboardTracking(False)
        spin.setProperty('fieldWidth', 'own')
        bind_text(spin, name, property='accessibleName')
        box = BoxedValue(self, spin, unit)
        box.setFixedWidth(across)

        def moved(value):
            if not self._quiet:
                told.emit(value, not spin._scrubbing)
        spin.valueChanged.connect(moved)
        spin.scrubFinished.connect(lambda: told.emit(spin.value(), True))
        return spin, box

    @staticmethod
    def _pair(line, words, box):
        pair = QHBoxLayout()
        pair.setSpacing(4)
        pair.addWidget(Note(words, 'note'))
        pair.addWidget(box)
        line.addLayout(pair)

    def number_boxes(self):
        return [self.seconds.parentWidget(), self.percent.parentWidget()]

    def busy(self):
        """Whether one of its numbers is being changed right now."""
        return any(spin._scrubbing or spin.hasFocus() and spin.lineEdit().isModified() for spin in (self.seconds, self.percent))

    def show_act(self, name, seconds, percent, held, editable):
        if name != self.words:
            self.words = name
            self.setAccessibleName(name)
            self.update()
        if not self.busy():
            self._quiet = True
            self.seconds.setValue(seconds)
            self.percent.setValue(percent)
            self._quiet = False
        self.after.show_words(tr('停着') if held else tr('回到平常'))
        for widget in (*self.number_boxes(), self.after, self.bin):
            widget.setEnabled(editable)

    def paintEvent(self, event):
        painter, room = _painter(self), self.name.geometry()
        painter.setFont(ui_font(13, True))
        painter.setPen(QColor(lit()[0]))
        painter.drawText(QRectF(room.left(), 0, room.width(), self.height()), ACROSS | LEFT, cut(self.words, room.width(), 13))
        painter.end()
