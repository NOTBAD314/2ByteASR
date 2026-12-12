"""The pieces of the 形状 card after the user's choice of 2026-12-11 (draft 2, 「数字标在图上」).

The user about the card before it: a box inside a box, the right half empty, notes nobody needs, 「讓每個元素都能
佔滿空間」. So every row here fills the width, a control is one rounded surface straight on the card with no
second box in it, and a number is plain text (``PlainValue``) that is dragged or typed. Sizes are the draft's
own pixels (``tmp/motion-m1-drafts/v2/draft-2.png``, a card 383 px wide), colours the theme's (``look``).

The drawing with the numbers on it is ``shape_diagram``, the keyframe tracks are ``shape_key_tracks``.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QHBoxLayout, QLayout, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from .mask_draft_kit import font_px
from .shape_card_widgets import (FILLED, KIND_ICON, CleanSpin, EaseBox, KeyDiamond, _FieldLabel, _hover, as_label, bare_spin_qss, draw_shape_icon,
                                 look, paint_diamond)

VALUE = 12.5                        # the size of a number, pixels
BUTTON = 33                         # the height of a button, a field, a segment


def mix(first, second, share):
    from ..design.ui_theme import blend_hex
    return blend_hex(first, second, share)


def button_fill(c):
    """The draft's ``#4a453b``: a raised button on the card's own surface."""
    return mix(c.raised, c.bd2, .45)


def scrim(alpha=.8):
    """What a number on a coloured shape stands on, dark in every theme."""
    return QColor(29, 27, 24, round(alpha*255))


ON_SCRIM = SimpleNamespace(tx='#f4efe4', mu='#c9c1ae', sel_edge='#56664c')


def value_font(widget, size=VALUE):
    return font_px(widget.font(), size, True, mono=True)


def hold_box(spin, rect):
    """``spin`` exactly at ``rect``. The panel gives its number boxes a least size (80 x 28), and polishing one with a
    style sheet gives it its own size hint; both push a small number out of its place, so the size is fixed here."""
    if spin.minimumSize() != rect.size() or spin.maximumSize() != rect.size():
        spin.setFixedSize(rect.size())
    if spin.geometry() != rect:
        spin.setGeometry(rect)


# ---------------------------------------------------------------- a number without a box
class PlainValue(QWidget):
    """A number and its unit at the right of their room, no box around them. ``spin`` keeps its behaviour (drag
    sideways, double click to type); ``set_state('on')`` writes it in the keyframe yellow."""

    def __init__(self, parent, spin, unit='', *, size=VALUE, height=24, width=None, colours=None):
        super().__init__(parent)
        self.spin, self.unit, self.state = spin, tr(unit), 'none'
        self.size_px, self.colours = size, colours
        self.setAttribute(Qt.WA_Hover)
        spin.setParent(self)
        spin.installEventFilter(self)
        spin.setButtonSymbols(spin.ButtonSymbols.NoButtons)
        spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        spin.setFrame(False)
        self.setFixedHeight(height)
        if width:
            self.setFixedWidth(width)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.refresh_theme_palette()

    def unit_width(self):
        return math.ceil(QFontMetricsF(value_font(self, self.size_px-1)).horizontalAdvance(' '+self.unit)) if self.unit else 0

    def least(self):
        """Wide enough for the number shown now."""
        metrics = QFontMetricsF(value_font(self, self.size_px))
        return math.ceil(metrics.horizontalAdvance(self.spin.lineEdit().text() or '0'))+6+self.unit_width()

    def sizeHint(self):
        return QSize(max(44, self.least()), self.height())

    def minimumSizeHint(self):
        return QSize(min(self.sizeHint().width(), 44), self.height())

    def _place(self):
        return QRect(0, 0, max(20, self.width()-self.unit_width()), self.height())

    def eventFilter(self, watched, event):
        if watched is self.spin and event.type() in (QEvent.Resize, QEvent.Move) and watched.geometry() != self._place():
            hold_box(watched, self._place())
        return False

    def resizeEvent(self, event):
        hold_box(self.spin, self._place())
        super().resizeEvent(event)

    def set_state(self, state):
        if state != self.state:
            turned = 'on' in (state, self.state)
            self.state = state
            if turned:
                self.refresh_theme_palette()
            self.update()

    def ink(self):
        c = self.colours or look()
        return look().key if self.state == 'on' and self.colours is None else c.tx

    def refresh_theme_palette(self):    # the theme manager calls this on a theme change
        c = self.colours or look()
        inks = SimpleNamespace(tx=self.ink(), mu=c.mu, sel_edge=look().sel_edge)
        self.spin.setStyleSheet(bare_spin_qss(inks, self.height(), size=self.size_px))
        self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.underMouse() and self.isEnabled():
            _hover(painter, QRectF(self.rect()), 6, c)
        if self.unit:
            painter.setOpacity(1. if self.isEnabled() else .5)
            painter.setFont(value_font(self, self.size_px-1))
            painter.setPen(QColor(look().key if self.state == 'on' and self.colours is None else (self.colours or c).mu))
            painter.drawText(QRectF(0, 0, self.width()-1, self.height()), Qt.AlignVCenter | Qt.AlignRight, self.unit)
        painter.end()


class KeyField(QWidget):
    """The draft's ``.f``: one rounded surface with ``◇ label`` at the left and the number at the right; its edge is
    yellow with a key here, dim yellow with keys elsewhere. The label scrubs the number as the number does."""

    def __init__(self, parent, label, spin, unit='', *, key=None):
        super().__init__(parent)
        self.spin, self.state, self.label, self.key = spin, 'none', '', key
        self.value = PlainValue(self, spin, unit, height=26)
        self.label_part = _FieldLabel(self)
        if key is not None:
            key.setParent(self)
        self.setFixedHeight(BUTTON)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bind_text(self, as_label(label), property='labelText')

    def setLabelText(self, text):
        self.label = text
        self._lay()
        self.update()

    def text(self):
        return self.label

    def lead(self):
        return 25 if self.key is not None else 10

    def label_width(self):
        return math.ceil(QFontMetricsF(font_px(self.font(), 12.5, True)).horizontalAdvance(self.label))

    def minimumSizeHint(self):
        return QSize(self.lead()+self.label_width()+8+44+9, BUTTON)

    sizeHint = minimumSizeHint

    def _lay(self):
        if not hasattr(self, 'label_part'):
            return
        if self.key is not None:
            self.key.move(5, (self.height()-self.key.height())//2)
        left = self.lead()+self.label_width()
        self.label_part.setGeometry(self.lead(), 0, self.label_width()+4, self.height())
        room = self.width()-left-6-9
        self.value.setFixedWidth(max(30, room))
        self.value.move(self.width()-9-self.value.width(), (self.height()-self.value.height())//2)

    def resizeEvent(self, event):
        self._lay()
        super().resizeEvent(event)

    def set_state(self, state):
        if self.key is not None:
            self.key.set_state(state)
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.5)
        edge = {'on': (c.key, 1.5), 'anim': (c.key_edge, 1.)}.get(self.state)
        painter.setPen(QPen(QColor(edge[0]), edge[1]) if edge else Qt.NoPen)
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.75, .75, -.75, -.75), 8, 8)
        painter.setFont(font_px(self.font(), 12.5, True))
        painter.setPen(QColor(c.mu))
        painter.drawText(QRectF(self.lead(), 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.label)
        painter.end()


# ---------------------------------------------------------------- buttons
class FlatButton(QAbstractButton):
    """A button that fills its part of the row (``.bt``): icon (or the keyframe diamond) and words in its middle; a
    checkable one is lit when on. ``text()`` of a ``diamond`` one is ◆ / ◇, as of any keyframe diamond."""

    def __init__(self, parent, words, icon=None, tip='', *, checkable=False, diamond=False):
        super().__init__(parent)
        self.icon_name, self.diamond, self.state, self.words = icon, diamond, 'none', ''
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(BUTTON)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bind_text(self, words, property='words')
        if tip:
            bind_text(self, tip, property='toolTip')

    def setWords(self, words):
        self.words = words
        self.setText('◇' if self.diamond else words)
        self.setAccessibleName(words)
        self.updateGeometry()
        self.update()

    def set_state(self, state):
        if state != self.state:
            self.state = state
            self.setText('◆' if state == 'on' else '◇')
            self.update()

    def _lead(self):
        return 22 if self.icon_name or self.diamond else 0

    def minimumSizeHint(self):
        return QSize(math.ceil(QFontMetricsF(font_px(self.font(), 13, True)).horizontalAdvance(self.words))+self._lead()+16, BUTTON)

    sizeHint = minimumSizeHint

    def paintEvent(self, event):
        c = look()
        on = self.isCheckable() and self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.42)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(mix(c.selected, c.g, .4)), 1) if on else Qt.NoPen)
        painter.setBrush(QColor(c.selected if on else button_fill(c)))
        painter.drawRoundedRect(box, 8, 8)
        if (self.underMouse() and self.isEnabled()) or self.isDown():
            _hover(painter, box, 8, c)
        font = font_px(self.font(), 13, True)
        ink = c.gh if on else c.tx
        x = (self.width()-self._lead()-QFontMetricsF(font).horizontalAdvance(self.words))/2
        if self.diamond:
            paint_diamond(painter, QPointF(x+7, self.height()/2), self.state, c)
        elif self.icon_name:
            draw_shape_icon(painter, self.icon_name, x, (self.height()-15)/2, 15, ink, 1.9)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x+self._lead(), 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.words)
        painter.end()


class EaseField(EaseBox):
    """The ease of the key at the playhead as one field: 「这一帧」 at the left, the ease and an arrow at the right."""

    def __init__(self, parent=None, label='这一帧'):
        super().__init__(parent)
        self.label = ''
        self.setFixedHeight(BUTTON)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_Hover)
        bind_text(self, label, property='labelText')

    def setLabelText(self, text):
        self.label = text
        self.update()

    def sizeHint(self):
        return QSize(120, BUTTON)

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.5)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(box, 8, 8)
        if self.underMouse() and self.isEnabled():
            _hover(painter, box, 8, c)
        painter.setFont(font_px(self.font(), 12.5, True))
        painter.setPen(QColor(c.mu))
        painter.drawText(QRectF(10, 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.label)
        painter.setFont(font_px(self.font(), 13, True))
        painter.setPen(QColor(c.tx if self.isEnabled() else c.mu))
        words = self.currentText() if self.isEnabled() else '—'
        painter.drawText(QRectF(0, 0, self.width()-29, self.height()), Qt.AlignVCenter | Qt.AlignRight, words)
        draw_shape_icon(painter, 'down', self.width()-23, (self.height()-13)/2, 13, c.tx2, 2.2)
        painter.end()


# ---------------------------------------------------------------- the shapes of the layer
class TagChip(QAbstractButton):
    """One shape of the layer: its icon in its own colour and its name, as wide as its share of the row."""

    menu_requested = Signal(QPoint)
    HEIGHT = 32

    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind, self.colour, self.filled = 'rect', '', False
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(self.HEIGHT)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda point: self.menu_requested.emit(self.mapToGlobal(point)))

    def set_shape(self, kind, name, colour='', filled=False):
        """``colour``: the shape's own colour for its icon (solid when it is filled, an outline when only stroked)."""
        self.kind, self.colour, self.filled = kind, colour, filled
        self.setText(name)
        self.updateGeometry()
        self.update()

    def words(self):
        return math.ceil(QFontMetricsF(font_px(self.font(), 13, True)).horizontalAdvance(self.text()))

    def minimumSizeHint(self):
        return QSize(22+min(self.words(), 84)+18, self.HEIGHT)

    sizeHint = minimumSizeHint

    def paintEvent(self, event):
        c = look()
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(mix(c.selected, c.g, .4)), 1) if on else Qt.NoPen)
        painter.setBrush(QColor(c.selected if on else c.surface if not c.light else c.input))
        painter.drawRoundedRect(box, 9, 9)
        if self.underMouse() and self.isEnabled() and not on:
            _hover(painter, box, 9, c)
        font = font_px(self.font(), 13, True)
        metrics = QFontMetricsF(font)
        name = metrics.elidedText(self.text(), Qt.ElideRight, self.width()-40)
        x = (self.width()-22-metrics.horizontalAdvance(name))/2
        kind = KIND_ICON.get(self.kind, 'path')
        solid = self.filled and kind in FILLED and kind != 'path'
        ink = c.gh if on else c.tx2
        draw_shape_icon(painter, kind, x, (self.height()-14)/2, 14, self.colour or ink, 2.3, filled=solid)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(x+22, 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, name)
        painter.end()


class AddButton(QAbstractButton):
    """The ＋ at the end of the tags; alone in the row it fills it and says what it adds."""

    def __init__(self, parent, words, tip):
        super().__init__(parent)
        self.words, self.alone = '', False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(TagChip.HEIGHT)
        bind_text(self, words, property='words')
        bind_text(self, tip, property='toolTip')

    def setWords(self, words):
        self.words = words
        self.update()

    def set_alone(self, alone):
        if alone != self.alone:
            self.alone = alone
            self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.surface if not c.light else c.input))
        painter.drawRoundedRect(box, 9, 9)
        if (self.underMouse() and self.isEnabled()) or self.isDown():
            _hover(painter, box, 9, c)
        font = font_px(self.font(), 13, True)
        words = QFontMetricsF(font).horizontalAdvance(self.words)+7 if self.alone else 0.
        x = (self.width()-15-words)/2
        draw_shape_icon(painter, 'plus', x, (self.height()-15)/2, 15, c.tx, 2.)
        if self.alone:
            painter.setFont(font)
            painter.setPen(QColor(c.tx))
            painter.drawText(QRectF(x+22, 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.words)
        painter.end()


class TagLayout(QLayout):
    """The tags share each line evenly, so the row is always full; the ＋ (the last item) ends the last line."""

    GAP, PLUS = 7, 36

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientation.Horizontal

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._place(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._place(rect, apply=True)

    def minimumSize(self):
        return QSize(self.PLUS, TagChip.HEIGHT)

    sizeHint = minimumSize

    def _lines(self, width):
        """The tags of each line: as many as fit by their own widths, the lines about equally full."""
        tags = self.items[:-1]
        if not tags:
            return []
        widest = max(item.sizeHint().width() for item in tags)
        room = max(1, int((width+self.GAP)//(widest+self.GAP)))
        last = max(1, int((width-self.PLUS)//(widest+self.GAP)))
        if len(tags) <= last:
            return [tags]
        count = 2
        while (count-1)*room+last < len(tags):
            count += 1
        lines, left = [], list(tags)
        for line in range(count, 1, -1):
            take = min(room, max(len(left)-(line-2)*room-last, -(-len(left)//line)))
            lines.append(left[:take])
            left = left[take:]
        return [*lines, left] if left else lines

    def _place(self, rect, apply):
        if not self.items:
            return 0
        lines, plus = self._lines(rect.width()), self.items[-1]
        height, y = TagChip.HEIGHT, rect.y()
        if not lines and apply:
            plus.setGeometry(QRect(rect.x(), y, rect.width(), height))
        for number, line in enumerate(lines):
            last = number == len(lines)-1
            room = rect.width()-(self.PLUS+self.GAP if last else 0)-self.GAP*(len(line)-1)
            x = float(rect.x())
            for item in line:
                width = room/len(line)
                if apply:
                    item.setGeometry(QRect(round(x), y, round(x+width)-round(x), height))
                x += width+self.GAP
            if last and apply:
                plus.setGeometry(QRect(rect.right()+1-self.PLUS, y, self.PLUS, height))
            y += height+self.GAP
        return max(height, y-self.GAP-rect.y())


# ---------------------------------------------------------------- the kinds
class KindTile(QAbstractButton):
    """A kind on the strip: its solid icon; the chosen one is wider and says its name."""

    def __init__(self, parent, kind, text):
        super().__init__(parent)
        self.kind = kind
        bind_text(self, text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(34)
        self.setMinimumWidth(34)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):
        c = look()
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect())
        if on:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(c.selected))
            painter.drawRoundedRect(box, 8, 8)
        elif self.underMouse() and self.isEnabled():
            _hover(painter, box, 8, c)
        font = font_px(self.font(), 12.5, True)
        words = QFontMetricsF(font).horizontalAdvance(self.text())+7 if on else 0.
        ink = c.gh if on else c.tx2
        x = (self.width()-17-words)/2
        draw_shape_icon(painter, KIND_ICON.get(self.kind, self.kind), x, (self.height()-17)/2, 17, ink, filled=True)
        if on:
            painter.setFont(font)
            painter.setPen(QColor(ink))
            painter.drawText(QRectF(x+24, 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        painter.end()


class KindStrip(QWidget):
    """The five kinds on one track."""

    chosen = Signal(str)

    def __init__(self, parent, kinds):
        super().__init__(parent)
        self.line = QHBoxLayout(self)
        self.line.setContentsMargins(3, 3, 3, 3)
        self.line.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.tiles = {}
        for kind, text in kinds:
            tile = KindTile(self, kind, text)
            tile.clicked.connect(lambda _on=False, kind=kind: self.chosen.emit(kind))
            tile.toggled.connect(lambda _on: self._share())
            self.group.addButton(tile)
            self.line.addWidget(tile, 10)
            self.tiles[kind] = tile
        self.setFixedHeight(40)

    def _share(self):
        for index, tile in enumerate(self.tiles.values()):
            self.line.setStretch(index, 17 if tile.isChecked() else 10)

    def show_kind(self, kind):
        """``kind`` lit (none for a shape with no path)."""
        if kind in self.tiles:
            self.tiles[kind].setChecked(True)
            return
        self.group.setExclusive(False)
        for tile in self.tiles.values():
            tile.setChecked(False)
        self.group.setExclusive(True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(look().input))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)
        painter.end()


# ---------------------------------------------------------------- colours
def ramp_of(gradient, box):
    """A document's gradient as a Qt one across ``box``."""
    middle = box.center()
    if gradient['type'] == 'radial':
        ramp = QRadialGradient(middle, max(box.width(), box.height())/2)
    else:
        angle = math.radians(gradient['angle'])
        ux, uy = math.sin(angle), -math.cos(angle)
        along = QPointF(ux, uy)*((abs(ux)*box.width()+abs(uy)*box.height())/2)
        ramp = QLinearGradient(middle-along, middle+along)
    for at, colour, opacity in gradient['stops']:
        tint = QColor(colour)
        tint.setAlphaF(opacity)
        ramp.setColorAt(at, tint)
    return ramp


class ColourBand(QAbstractButton):
    """The upper part of a colour card: the fill as a full area, the stroke as a line in its own look (width, dashes,
    ends); a part that is not shown has an empty band that says so."""

    HEIGHT = 54

    def __init__(self, parent, section, tip):
        super().__init__(parent)
        self.section, self.colour, self.lit, self.gradient = section, '#ffffff', True, None
        self.line = dict(width=4., dash=(), cap='round')
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bind_text(self, tip, property='toolTip')

    def set_colour(self, colour, lit):
        if (colour, lit) != (self.colour, self.lit):
            self.colour, self.lit = colour, lit
            self.update()

    def set_gradient(self, gradient):
        if gradient != self.gradient:
            self.gradient = gradient
            self.update()

    def set_line(self, width, dash, cap):
        line = dict(width=width, dash=tuple(dash), cap=cap)
        if line != self.line:
            self.line = line
            self.update()

    def paintEvent(self, event):
        c = look()
        card = self.parentWidget()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.5)
        box = QRectF(self.rect())
        outline = QPainterPath()
        outline.addRoundedRect(QRectF(0, 0, self.width(), self.height()+20), 10, 10)     # square at the foot
        painter.save()
        painter.setClipRect(box)
        painter.setPen(Qt.NoPen)
        if not self.lit:
            painter.setPen(QColor(c.mu))
            painter.setFont(font_px(self.font(), 12.5, True))
            painter.drawText(box, Qt.AlignCenter, tr('没有填充' if self.section == 'fill' else '没有描边'))
        elif self.section == 'fill':
            if self.gradient:
                painter.fillPath(outline, QColor('#8a8578'))        # under its see-through colours
                painter.fillPath(outline, ramp_of(self.gradient, box))
            else:
                painter.fillPath(outline, QColor(self.colour))
        else:
            width = min(16., max(2., self.line['width']))
            brush = ramp_of(self.gradient, box.adjusted(16, 0, -16, 0)) if self.gradient else QColor(self.colour)
            pen = QPen(brush, width)
            pen.setCapStyle(dict(butt=Qt.FlatCap, round=Qt.RoundCap, square=Qt.SquareCap).get(self.line['cap'], Qt.FlatCap))
            dash = [value for value in self.line['dash']]
            if dash and max(dash) > 0:
                shrink = width/max(.1, self.line['width'])
                dash = dash if len(dash) % 2 == 0 else dash*2
                pen.setDashPattern([max(.01, value*shrink/width) for value in dash])
            painter.setPen(pen)
            if QColor(self.colour).lightness() < 60 and not c.light:    # a dark line on the dark ground
                painter.fillPath(outline, QColor('#cfc8b8'))
            elif QColor(self.colour).lightness() > 200 and c.light:
                painter.fillPath(outline, QColor('#3a352d'))
            y = box.center().y()
            painter.drawLine(QPointF(17, y), QPointF(self.width()-17, y))
        painter.restore()
        if self.underMouse() and self.isEnabled():
            painter.setClipRect(box)
            painter.fillPath(outline, QColor(255, 255, 255, 18) if not c.light else QColor(0, 0, 0, 14))
        if getattr(card, 'lit', False):
            painter.setClipRect(box)
            painter.setPen(QPen(QColor(c.g), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(card.rect()).adjusted(.75, .75, -.75, -.75), 10, 10)
        painter.end()


class ColourCard(QWidget):
    """One part of the look: the band over one line of ``◇ name … value 👁``; lit while its window is open."""

    def __init__(self, parent, name, band, key, value, eye):
        super().__init__(parent)
        self.lit, self.name, self.eye = False, '', eye
        stack = QVBoxLayout(self)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        stack.addWidget(band)
        band.setParent(self)
        foot = QHBoxLayout()
        foot.setContentsMargins(5, 0, 5, 0)
        foot.setSpacing(3)
        foot.addWidget(key)
        self.caption = Caption(name, parent=self)
        foot.addWidget(self.caption)
        foot.addWidget(value, 1)
        foot.addWidget(eye)
        self.foot = QWidget(self)
        self.foot.setLayout(foot)
        self.foot.setFixedHeight(34)
        stack.addWidget(self.foot)
        value.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_lit(self, lit):
        if lit != self.lit:
            self.lit = lit
            self.update()
            for child in self.findChildren(ColourBand):
                child.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(c.g), 1.5) if self.lit else Qt.NoPen)
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.75, .75, -.75, -.75) if self.lit else QRectF(self.rect()), 10, 10)
        painter.end()


class Caption(QWidget):
    """A bold name (13 px) in the colour of ordinary text."""

    def __init__(self, text, *, size=13, muted=False, parent=None):
        super().__init__(parent)
        self.label, self.size_px, self.muted = '', size, muted
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        bind_text(self, as_label(text))

    def text(self):
        return self.label

    def setText(self, text):
        self.label = text
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        metrics = QFontMetricsF(font_px(self.font(), self.size_px, True))
        return QSize(math.ceil(metrics.horizontalAdvance(self.label))+3, math.ceil(metrics.height())+2)

    minimumSizeHint = sizeHint

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing)
        if not self.isEnabled():
            painter.setOpacity(.5)
        painter.setFont(font_px(self.font(), self.size_px, True))
        painter.setPen(QColor(c.mu if self.muted else c.tx))
        painter.drawText(QRectF(self.rect()), Qt.AlignVCenter | Qt.AlignLeft, self.label)
        painter.end()


class SoftBar(QWidget):
    """The soft edge as a picture: the shape's colour up to its edge (a thin mark), then fading out to the knob.
    ``moved(width, done)`` while the knob is dragged and when it is let go. The reach grows with the square, so that a
    few pixels are as easy to set as a hundred."""

    moved = Signal(float, bool)
    EDGE, REACH = .34, 200.

    def __init__(self, parent=None):
        super().__init__(parent)
        self.colour, self.width_now, self.dragging = '#e8503c', 0., False
        self.setFixedHeight(26)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.SizeHorCursor)

    def show_width(self, width, colour):
        if (width, colour) != (self.width_now, self.colour):
            self.width_now, self.colour = width, colour
            self.update()

    def _ends(self):
        return self.width()*self.EDGE, self.width()-3.

    def knob(self):
        edge, end = self._ends()
        return edge+(end-edge)*math.sqrt(min(1., max(0., self.width_now/self.REACH)))

    def _follow(self, x, done):
        edge, end = self._ends()
        share = min(1., max(0., (x-edge)/max(1., end-edge)))
        width = round(self.REACH*share*share, 1)
        self.width_now = width
        self.update()
        self.moved.emit(width, done)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.dragging = True
            self._follow(event.position().x(), False)
        event.accept()

    def mouseMoveEvent(self, event):
        if self.dragging:
            self._follow(event.position().x(), False)
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.dragging and event.button() == Qt.LeftButton:
            self.dragging = False
            self._follow(event.position().x(), True)
        event.accept()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        edge, knob = self._ends()[0], self.knob()
        box = QRectF(0, 4, self.width(), self.height()-8)
        clip = QPainterPath()
        clip.addRoundedRect(box, 5, 5)
        painter.setPen(Qt.NoPen)
        painter.fillPath(clip, QColor(mix(c.input, c.bd2, .35)))
        ramp = QLinearGradient(edge, 0, max(edge+.5, knob), 0)
        gone = QColor(self.colour)
        gone.setAlphaF(0.)
        ramp.setColorAt(0., QColor(self.colour))
        ramp.setColorAt(1., gone)
        painter.save()
        painter.setClipRect(QRectF(0, 0, max(edge+.5, knob), self.height()))
        painter.fillPath(clip, ramp)
        painter.restore()
        tone = '#ffffff' if not c.light else c.tx
        painter.setBrush(QColor(tone))
        painter.setOpacity(painter.opacity()*.55)
        painter.drawRoundedRect(QRectF(edge-.75, 4, 1.5, self.height()-8), .7, .7)
        painter.setOpacity(1. if self.isEnabled() else .45)
        painter.drawRoundedRect(QRectF(knob-2, 1, 4, self.height()-2), 2, 2)
        painter.end()


class Surface(QWidget):
    """One rounded surface of the card with a line of widgets on it (羽化)."""

    def __init__(self, parent=None, *, height=40, margins=(5, 0, 5, 0), spacing=7):
        super().__init__(parent)
        self.lit = False
        self.line = QHBoxLayout(self)
        self.line.setContentsMargins(*margins)
        self.line.setSpacing(spacing)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_lit(self, lit):
        if lit != self.lit:
            self.lit = lit
            self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(c.g), 1.5) if self.lit else Qt.NoPen)
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.75, .75, -.75, -.75), 10, 10)
        painter.end()


class ShutterRow(Surface):
    """运动模糊 of a shape or text layer (2026-12-11, M5): the shutter angle, 0 for none. ``moved(angle, done)`` while it
    is dragged and when it is let go."""

    moved = Signal(float, bool)

    def __init__(self, name):
        from .text_card_widgets import RowSlider
        super().__init__(margins=(10, 0, 8, 0))
        self.setObjectName(name)
        self.slider = RowSlider()
        self.slider.setObjectName(name+'_slider')
        self.slider.setRange(0, 360)
        self.slider.setPageStep(90)
        self.slider.setAccessibleName(tr('快门角度'))
        self.spin = CleanSpin()
        self.spin.setObjectName(name+'_angle')
        self.spin.setRange(0., 360.)
        self.spin.setDecimals(0)
        self.value = PlainValue(None, self.spin, '°', width=44)
        for widget in (self, self.spin):
            bind_text(widget, '动得快的地方拖出模糊：0° 没有，180° 接近电影摄影机，360° 最长', property='toolTip')
        for widget in (Caption('运动模糊'), self.slider, self.value):
            self.line.addWidget(widget, int(widget is self.slider))
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(lambda: self.moved.emit(float(self.slider.value()), True))
        self.spin.valueChanged.connect(lambda angle: self._said(angle, False))
        for over in (self.spin.editingFinished, self.spin.scrubFinished):
            over.connect(lambda: self._said(self.spin.value(), True))

    def _slid(self, angle):
        self._put(self.spin, float(angle))
        self.moved.emit(float(angle), not self.slider.isSliderDown())       # the arrow keys: a step each

    def _said(self, angle, done):
        self._put(self.slider, round(angle))
        self.moved.emit(float(angle), done)

    @staticmethod
    def _put(widget, value):
        blocked = widget.blockSignals(True)
        widget.setValue(value)
        widget.blockSignals(blocked)
        widget.update()

    def show_angle(self, angle, usable):
        self.setEnabled(usable)
        if not self.slider.isSliderDown():
            self._put(self.slider, round(angle))
        if abs(self.spin.value()-angle) > 1e-6:
            self._put(self.spin, angle)


def small_key(parent, tip=None):
    """A keyframe diamond as it stands before a name here."""
    return KeyDiamond(parent, tip) if tip else KeyDiamond(parent)
