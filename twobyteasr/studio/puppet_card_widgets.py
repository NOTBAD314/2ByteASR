"""The painted pieces of the 「木偶」 card: a part's row, the tiles of the ways to sway, and the lines of the details.

Sizes are the pixels of the picture the user chose (``tmp/puppet-animation/m15-drafts/merged.png``, a card 383 px
wide), colours the theme's (``shape_card_widgets.look``); a part's own colour and the picture of its kind are the
canvas tools' (``puppet_canvas_tools``), so the picture, this card and the timeline agree. Everything is painted from
its own attributes, never from ``text()``: a name the user gave is not for the app's translation pass. Words are in
the interface's two faces (``ui_font``), as the picture has them.

Nothing here knows a puppet: a row is given a ``rig.Part`` to show and says what was done to it.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QHBoxLayout, QLineEdit, QSizePolicy, QWidget

from ..design import ui_motion
from ..design.themed_icons import paint_cached_icon
from ..i18n import bind_text, tr
from .mask_draft_kit import font_px
from .puppet_canvas_tools import PART_COLOURS
from .shape_canvas_tools import ICONS, ui_font
from .shape_card_parts import BUTTON, FlatButton, PlainValue, button_fill, hold_box, mix, value_font
from .shape_card_widgets import CleanSpin, KeyDiamond, Text, ThinSlider, _hover, as_label, look

EXPANDING, FIXED = QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
STEPS = 1000                            # of every slider here

# The ways a chain can sway, in the order of their tiles.
WAYS = {'breeze': '微风飘动', 'gale': '大风', 'long_hair': '柔顺长发', 'ahoge': '呆毛弹跳', 'skirt': '裙摆摆动', 'breath': '自然呼吸',
        'inertia': '跟随惯性'}


def paint_glyph(painter, name, centre, size, colour):
    """A Font Awesome glyph whose type is ``size`` pixels, as the page's own icons are drawn."""
    side = round(size / .875)
    paint_cached_icon(painter, name, QColor(colour).name(), QRect(round(centre.x() - side / 2), round(centre.y() - side / 2), side, side))


def _painter(widget):
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    return painter


def _button(widget, height=None):
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setAttribute(Qt.WidgetAttribute.WA_Hover)
    if height:
        widget.setFixedHeight(height)


# ---------------------------------------------------------------- what stands in a row
class SwayBox(QAbstractButton):
    """A choice as a small dark box: its words and an arrow, up and edged in the accent while what it opens is open."""

    def __init__(self, parent, tip='', height=25):
        super().__init__(parent)
        self.words, self.opened = '', False
        _button(self, height)
        self.setSizePolicy(EXPANDING, FIXED)
        if tip:
            bind_text(self, tip, property='toolTip')

    def show_words(self, words, opened=None):
        opened = self.opened if opened is None else opened
        if (words, opened) != (self.words, self.opened):
            self.words, self.opened = words, opened
            self.setAccessibleName(words)
            self.update()

    def sizeHint(self):
        return QSize(60, self.height())

    minimumSizeHint = sizeHint

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .5)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(c.g if self.opened else c.bd2 if self.underMouse() and self.isEnabled() else c.bd), 1))
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(box, 7, 7)
        font = ui_font(12, True)
        painter.setFont(font)
        painter.setPen(QColor(c.tx2))
        room = self.width() - 8 - 22
        painter.drawText(QRectF(8, 0, room, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(font).elidedText(self.words, Qt.TextElideMode.ElideRight, room))
        paint_glyph(painter, 'fa5s.chevron-up' if self.opened else 'fa5s.chevron-down',
                    QPointF(self.width() - 12.5, self.height() / 2), 9, c.mu)
        painter.end()


class PartSlider(ThinSlider):
    """A line and a round knob; the line runs over the whole width and is filled, in ``colour`` or the accent, up to
    the knob: from the left, or from ``rest`` (a position of its own), where a small mark stands. The wheel goes past it
    to the page."""

    def __init__(self, parent=None, *, knob=15, colour=None):
        super().__init__(parent)
        self.knob, self.colour, self.rest = knob, colour, None
        self.setRange(0, STEPS)
        self.setSingleStep(10)
        self.setPageStep(100)
        self.setFixedHeight(25)

    def _ends(self):
        return self.knob / 2, self.width() - self.knob / 2

    def show_position(self, position):
        blocked = self.blockSignals(True)
        self.setValue(position)
        self.blockSignals(blocked)
        self.update()

    def let_go(self):
        """End a drag without telling anybody."""
        blocked = self.blockSignals(True)
        self.setSliderDown(False)
        self.blockSignals(blocked)

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .45)
        middle, here = self.height() / 2, self._x(self.value())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c.bd if c.light else c.input))
        painter.drawRoundedRect(QRectF(0, middle - 2.5, self.width(), 5), 2.5, 2.5)
        start = 0.
        if self.rest is not None:
            start = self._x(self.rest)
            painter.setBrush(QColor(c.bd2))
            painter.drawRect(QRectF(start - .5, middle - 5.5, 1, 11))
        painter.setBrush(QColor(self.colour or c.g))
        painter.drawRoundedRect(QRectF(min(start, here), middle - 2.5, abs(here - start), 5), 2.5, 2.5)
        side = self.knob - 1
        painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
        painter.setBrush(QColor(c.knob))
        painter.drawEllipse(QRectF(here - side / 2, middle - side / 2, side, side))
        painter.end()


class EyeButton(QAbstractButton):
    """Whether the part takes part: an eye, crossed out when it does not."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setCheckable(True)
        _button(self)
        self.setFixedSize(22, 25)
        bind_text(self, '关掉这个部位，或者再打开', property='toolTip')

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .45)
        if self.underMouse() and self.isEnabled():
            _hover(painter, QRectF(self.rect()).adjusted(0, 1, 0, -1), 6, c)
        paint_glyph(painter, 'fa5s.eye' if self.isChecked() else 'fa5s.eye-slash', QRectF(self.rect()).center(), 12,
                    c.mu if self.isChecked() else c.key_dim)
        painter.end()


class NameEdit(QLineEdit):
    """A part's name while it is written, in the row. Enter or a click elsewhere keeps it, Esc leaves it."""

    done = Signal(object)               # the name, or None

    def __init__(self, parent, name):
        super().__init__(name, parent)
        self._over = False
        self.refresh_theme_palette()
        self.setMaxLength(40)
        self.selectAll()

    def refresh_theme_palette(self):    # the theme manager calls this on a theme change
        c = look()
        self.setStyleSheet(f'QLineEdit {{ background: {c.input}; color: {c.tx}; border: 1px solid {c.g}; border-radius: 6px;'
                           f' padding: 0 5px; min-height: 0px; max-height: 23px; min-width: 0px; font-weight: 700; font-size: 12px; }}')

    def keep(self):
        self._end(self.text())

    def _end(self, name):
        if not self._over:
            self._over = True
            self.done.emit(name)

    def event(self, event):             # the keys are this box's, not the page's shortcuts
        if event.type() == QEvent.Type.ShortcutOverride and event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._end(None)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.keep()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:       # its own right-click menu
            self.keep()


class PartRow(QWidget):
    """One part: its kind's picture in its colour, its name, and for a chain the way it sways with a short slider, for
    a pin what is to be said of it; and the eye."""

    picked = Signal()
    name_asked = Signal()               # a double click beside the controls
    named = Signal(str)
    HEIGHT, LEFT, NAME_AT, GAP, NARROW, WIDE = 36, 8, 31, 8, 66, 104

    def __init__(self, parent=None):
        super().__init__(parent)
        self.part, self.title, self.words, self.lit, self.naming = None, '', '', False, None
        self.name_width = self.NARROW
        self.box = SwayBox(self, '换一种摆法')
        self.mini = PartSlider(self, knob=12)
        self.mini.setFixedWidth(56)
        self.eye = EyeButton(self)
        self.line = QHBoxLayout(self)
        self.line.setContentsMargins(0, 0, 4, 0)
        self.line.setSpacing(self.GAP)
        self.line.addWidget(self.box, 1)
        self.line.addWidget(self.mini)
        self.line.addStretch(0)
        self.line.addWidget(self.eye)
        self.setFixedHeight(self.HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def title_width(self):
        return math.ceil(QFontMetricsF(ui_font(12, True)).horizontalAdvance(self.title)) + 1

    def show_part(self, part, title, words, *, lit, opened, editable):
        """``words``: the way it sways, or what is said of the part instead of the box and the slider."""
        if part != self.part or title != self.title:
            self.end_naming()
        sways = part.kind == 'chain' and not part.baked
        self.part, self.title, self.words, self.lit = part, title, words, lit
        self.mini.colour = PART_COLOURS[part.colour]
        self.box.show_words(words if sways else '', opened)
        for widget in (self.box, self.mini):
            if widget.isHidden() == sways:
                widget.setVisible(sways)
            widget.setEnabled(editable)
        self.eye.setChecked(not part.off)
        self.eye.setEnabled(editable)
        self.setToolTip(title if self.title_width() > self.name_width else '')
        self.setAccessibleName(title)
        self.update()

    def set_name_width(self, width):
        """Every row's name has the same room, so the boxes stand under each other."""
        self.name_width = width
        left = self.NAME_AT + width + self.GAP
        if self.line.contentsMargins().left() != left:
            self.line.setContentsMargins(left, 0, 4, 0)
            self.update()

    # ---- the name
    def start_naming(self):
        self.end_naming()
        self.naming = NameEdit(self, self.title)
        self.naming.setGeometry(self.NAME_AT - 6, (self.height() - 25) // 2, self.name_width + 10, 25)
        self.naming.done.connect(self._named)
        self.naming.show()
        self.naming.setFocus(Qt.FocusReason.OtherFocusReason)

    def end_naming(self):
        if self.naming is not None:
            edit, self.naming = self.naming, None
            edit.done.disconnect(self._named)
            edit.hide()
            edit.deleteLater()

    def _named(self, name):
        before = self.title
        self.end_naming()
        if name is not None and name.strip() and name.strip() != before:
            self.named.emit(name.strip())

    # ---- the pointer
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.name_asked.emit()
            event.accept()

    def paintEvent(self, event):
        if self.part is None:
            return
        c, painter = look(), _painter(self)
        box, middle = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), self.height() / 2
        if self.lit:
            painter.setPen(QPen(QColor(mix(c.selected, c.g, .6)), 1))
            painter.setBrush(QColor(c.selected))
            painter.drawRoundedRect(box, 8, 8)
        elif self.underMouse():
            _hover(painter, box, 8, c)
        painter.setOpacity(.45 if self.part.off else 1.)
        paint_glyph(painter, ICONS[self.part.kind], QPointF(self.LEFT + 7.5, middle), 12, PART_COLOURS[self.part.colour])
        left, across = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignVCenter
        if self.naming is None:
            font = ui_font(12, True)
            painter.setFont(font)
            painter.setPen(QColor(c.tx if self.part.name else c.mu))
            painter.drawText(QRectF(self.NAME_AT, 0, self.name_width + 2, self.height()), across | left,
                             QFontMetricsF(font).elidedText(self.title, Qt.TextElideMode.ElideRight, self.name_width + 1))
        if self.box.isHidden():
            font = ui_font(12)
            painter.setFont(font)
            painter.setPen(QColor(c.mu))
            start = self.NAME_AT + self.name_width + self.GAP
            room = self.eye.x() - start - 4
            painter.drawText(QRectF(start, 0, room + 2, self.height()), across | left,
                             QFontMetricsF(font).elidedText(self.words, Qt.TextElideMode.ElideRight, room))
        painter.end()


# ---------------------------------------------------------------- the ways to sway
# How the strands of a tile are drawn: how far they swing, how many bends, how many there are, how fast they run.
SWAYS = {'breeze': (5., .6, 3, 2.2), 'gale': (17., 1., 3, 6.), 'long_hair': (9., 2.2, 3, 3.), 'ahoge': (13., 0., 1, 9.),
         'skirt': (10., .8, 5, 3.4), 'breath': (2.5, .5, 3, 1.6), 'inertia': (13., 1.6, 2, 5.5)}
POINTS = 14                             # of a strand


def strand(way, index, moment):
    """The points of one strand of a tile in the draft's 78 x 46 box, root first. ``moment``: seconds it has been
    moving; at 0 it is as the draft draws it still."""
    swing, waves, count, speed = SWAYS[way]
    out = []
    if way == 'ahoge':                  # flicks to the other side and comes to rest, again and again
        push = math.cos(speed * moment) * (.3 + .7 * abs(math.cos(1.1 * moment)))
        for k in range(POINTS):
            t = k / (POINTS - 1)
            out.append((39 + swing * math.sin(2.4 * t) * push, 37 - 33 * t + 10 * t * t))
        return out
    root = 39 + (index - (count - 1) / 2) * (11 if count > 3 else 13)
    run = speed * (1 + .07 * index) * moment
    push, stretch, lean = 1., 1., 0.
    if way == 'inertia':                # thrown aside as a whole, then it settles
        run, push = 0., math.cos(speed * moment) * (.35 + .65 * abs(math.cos(1.3 * moment)))
    elif way == 'breath':
        run, stretch = 0., 1 + .05 * math.sin(speed * moment)
    elif way == 'gale':
        lean = 15 + 4 * math.sin(2.3 * moment)
    for k in range(POINTS):
        t = k / (POINTS - 1)
        x = root + swing * math.sin(t * math.pi * waves * .9 - run) * t * push + lean * t * t
        if way == 'skirt':
            x += (index - 2) * 3.4 * t
        out.append((x, 3 + 34 * t * stretch))
    return out


def _through(points, place):
    path = QPainterPath(place(*points[0]))
    for point in points[1:]:
        path.lineTo(place(*point))
    return path


class SwayTile(QAbstractButton):
    """One way to sway: a few strands, its name under them; with ``way`` None 「自己调」. ``moment`` is how long the
    strands have been moving in seconds, None while they are still."""

    HEIGHT = 68
    hovering = Signal()

    def __init__(self, parent, way):
        super().__init__(parent)
        self.way, self.words, self.lit, self.hovered, self.moment = way, '', False, False, None
        _button(self, self.HEIGHT)
        self.setSizePolicy(EXPANDING, FIXED)
        self.setMinimumWidth(40)
        bind_text(self, WAYS[way] if way else '自己调', property='words')

    def setWords(self, words):
        self.words = words
        self.setAccessibleName(words)
        self.update()

    def moves(self):
        return self.way is not None and (self.lit or self.hovered)

    def set_hovered(self, hovered):
        if hovered != self.hovered:
            self.hovered = hovered
            self.hovering.emit()
            self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.set_hovered(self.isEnabled())

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.set_hovered(False)

    def _name_font(self):
        """12 px, smaller when the name is too long for the tile."""
        for size in (12, 11, 10, 9):
            font = ui_font(size, True)
            if QFontMetricsF(font).horizontalAdvance(self.words) <= self.width() - 6:
                break
        return font

    def words_width(self):
        return QFontMetricsF(self._name_font()).horizontalAdvance(self.words)

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .45)
        box = QRectF(self.rect()).adjusted(.75, .75, -.75, -.75)
        painter.setPen(QPen(QColor(c.g), 1.5) if self.lit else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(mix(c.input, c.selected, .55) if self.lit else c.input))
        painter.drawRoundedRect(box, 9, 9)
        if self.hovered and not self.lit:
            _hover(painter, box, 9, c)
        ink = QColor(c.gh if self.lit else c.mu if self.way is None else c.tx2)
        if self.way is None:
            paint_glyph(painter, 'fa5s.sliders-h', QPointF(self.width() / 2, 25), 17, ink)
        else:
            self._strands(painter, ink)
        font = self._name_font()
        painter.setFont(font)
        painter.setPen(QColor(c.tx if self.lit else c.mu if self.way is None else c.tx2))
        painter.drawText(QRectF(2, self.height() - 22, self.width() - 4, 18), Qt.AlignmentFlag.AlignCenter,
                         QFontMetricsF(font).elidedText(self.words, Qt.TextElideMode.ElideRight, self.width() - 4))
        painter.end()

    def _strands(self, painter, ink):
        scale = 44 / 46

        def place(x, y):
            return QPointF(self.width() / 2 + (x - 39) * scale, 4 + y * scale)

        def pen(width, opacity, dashed=False):
            colour = QColor(ink)
            colour.setAlphaF(opacity)
            made = QPen(colour, width * scale)
            made.setCapStyle(Qt.PenCapStyle.RoundCap)
            made.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            if dashed:
                made.setDashPattern([1., 3.])
            return made
        painter.setBrush(Qt.BrushStyle.NoBrush)
        moment = self.moment or 0.
        if self.way == 'breath':                # the chest under them
            painter.setPen(pen(2, .45))
            chest = QPainterPath(place(18, 37))
            chest.quadTo(place(39, 44 + 2 * math.sin(SWAYS['breath'][3] * moment)), place(60, 37))
            painter.drawPath(chest)
        for index in range(SWAYS[self.way][2]):
            points = strand(self.way, index, moment)
            if self.way == 'ahoge' and self.moment is None:         # where it goes to
                painter.setPen(pen(1.6, .5, dashed=True))
                for side in (-7, 7):
                    painter.drawPath(_through([(x + side * (k / (POINTS - 1)) ** 2, y) for k, (x, y) in enumerate(points)], place))
            painter.setPen(pen(3.2 if self.way == 'ahoge' else 2.6, 1 - .16 * index))
            painter.drawPath(_through(points, place))


class SwayTiles(QWidget):
    """The eight tiles, two rows of four; they stand under the row whose box was opened. One clock moves the chosen one
    and the one under the pointer while the board can be seen, unless the system asks for less motion."""

    chosen = Signal(object)             # a way, or None: 自己调
    FRAME_MS = 33

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tiles, self._began = {}, {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 5, 0, 4)
        grid.setSpacing(7)
        for index, way in enumerate((*WAYS, None)):
            tile = self.tiles[way] = SwayTile(self, way)
            tile.clicked.connect(lambda _on=False, way=way: self.chosen.emit(way))
            tile.hovering.connect(self._look)
            grid.addWidget(tile, index // 4, index % 4)
        self.timer = QTimer(self, interval=self.FRAME_MS)
        self.timer.timeout.connect(self._step)

    def show_choice(self, way, changed, editable):
        """``changed``: the numbers are no longer those of ``way``."""
        for key, tile in self.tiles.items():
            lit = key == (None if changed else way)
            if lit != tile.lit:
                tile.lit = lit
                tile.update()
            tile.setEnabled(editable)
        self._look()

    def showEvent(self, event):
        super().showEvent(event)
        self._look()

    def hideEvent(self, event):
        super().hideEvent(event)
        for tile in self.tiles.values():
            tile.hovered = False
        self._look()

    def _look(self):
        """Who moves now."""
        moving = [tile for tile in self.tiles.values() if tile.moves()] if self.isVisible() and not ui_motion.reduced_motion() else []
        for tile in self.tiles.values():
            if tile not in moving:
                self._began.pop(tile, None)
                if tile.moment is not None:
                    tile.moment = None
                    tile.update()
            elif tile not in self._began:
                self._began[tile] = time.perf_counter()
        if not moving:
            self.timer.stop()
        elif not self.timer.isActive():
            self.timer.start()

    def _step(self):
        now = time.perf_counter()
        for tile, began in self._began.items():
            tile.moment = now - began
            tile.update()


# ---------------------------------------------------------------- the details
class Label(Text):
    """The name of a line of the details; ``text_card_widgets.fit_words`` makes all of them as wide as the widest."""

    def __init__(self, words):
        super().__init__(words, 'lab', width=52 / .9)

    def _font(self):
        return ui_font(12, True)


def draw_words(table):
    """``text_card_widgets.words`` in this card's face."""
    def draw(painter, box, value, ink):
        painter.setPen(ink)
        painter.setFont(ui_font(12, True))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, as_label(table[value]))
    draw.table = table
    return draw


class DetailsHead(QWidget):
    """The name of the chosen part beside a dot of its colour, and a muted note at the right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.title, self.note, self.colour = '', '', '#ffffff'
        self.setFixedHeight(22)

    def show_part(self, title, colour):
        if (title, colour) != (self.title, self.colour):
            self.title, self.colour = title, colour
            self.update()

    def show_note(self, note):
        if note != self.note:
            self.note = note
            self.update()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        middle = self.height() / 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.colour))
        painter.drawEllipse(QRectF(0, middle - 4.5, 9, 9))
        small, bold = ui_font(12), ui_font(12, True)
        wide = QFontMetricsF(small).horizontalAdvance(self.note) if self.note else 0
        painter.setFont(small)
        painter.setPen(QColor(c.mu))
        painter.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.note)
        painter.setFont(bold)
        painter.setPen(QColor(c.tx2))
        room = self.width() - 16 - wide - 8
        painter.drawText(QRectF(16, 0, room, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(bold).elidedText(self.title, Qt.TextElideMode.ElideRight, room))
        painter.end()


class BoxedValue(PlainValue):
    """A number and its unit in a small dark box."""

    EDGE = 7

    def __init__(self, parent, spin, unit):
        self.source = unit
        super().__init__(parent, spin, unit, size=12, height=25, width=60)

    def _unit_font(self):
        return font_px(self.font(), 11, mono=True)

    def unit_width(self):               # the number's own box leaves 2 px at its right
        return math.ceil(QFontMetricsF(self._unit_font()).horizontalAdvance(self.unit)) + 2 + self.EDGE

    def say(self):
        """The unit again, in the language of now."""
        self.unit = tr(self.source)
        self.resizeEvent(None)
        self.update()

    def resizeEvent(self, event):
        hold_box(self.spin, self._place())

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .5)
        hot = self.isEnabled() and (self.underMouse() or self.spin.hasFocus())
        painter.setPen(QPen(QColor(c.bd2 if hot else c.bd), 1))
        painter.setBrush(QColor(c.input))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 7, 7)
        painter.setFont(self._unit_font())
        painter.setPen(QColor(c.mu))
        painter.drawText(QRectF(0, 0, self.width() - self.EDGE, self.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.unit)
        painter.end()


class BareValue(PlainValue):
    """A number and its unit at the right end of a line, no box round them."""

    def __init__(self, parent, spin, unit):
        self.source = unit
        super().__init__(parent, spin, unit, size=12, height=25, width=46)

    def unit_width(self):
        return math.ceil(QFontMetricsF(value_font(self, self.size_px - 1)).horizontalAdvance(self.unit)) + 1 if self.unit else 0

    def ink(self):
        return look().tx2

    def say(self):
        """The unit again, in the language of now."""
        self.unit = tr(self.source) if self.source else ''
        hold_box(self.spin, self._place())
        self.update()


class Scale:
    """How a number lies on its slider: ``to`` gives the share 0..1 of the way for a number, ``back`` the number;
    ``grain``: what a drag rounds to (typing may be finer)."""

    def __init__(self, low, high, *, unit, grain=1., decimals=0, typed=None, to=None, back=None):
        self.low, self.high, self.unit, self.grain, self.decimals = low, high, unit, grain, decimals
        self.typed = typed or (low, high)
        self.to = to or (lambda value: (value - low) / (high - low))
        self.back = back or (lambda share: low + (high - low) * share)

    def position(self, value):
        return round(STEPS * min(1., max(0., self.to(min(max(value, self.low), self.high)))))

    def value(self, position):
        return round(self.back(position / STEPS) / self.grain) * self.grain


def _halves(middle, low, high):
    """``middle`` in the middle of the slider and the same step of it the same factor, on either side."""
    def to(value):
        return .5 + .5 * math.log(value / middle) / (math.log(high / middle) if value >= middle else math.log(middle / low))

    def back(share):
        return middle * (high / middle) ** (2 * share - 1) if share >= .5 else middle * (middle / low) ** (2 * share - 1)
    return dict(to=to, back=back)


def _powers(low, high):
    return dict(to=lambda value: math.log(value / low) / math.log(high / low), back=lambda share: low * (high / low) ** share)


SCALES = {
    'soft': Scale(0, 100, unit='%'), 'bounce': Scale(0, 100, unit='%'), 'wind': Scale(0, 100, unit='%'),
    # A breath is a few hundredths of the length: the small numbers have most of the slider.
    'depth': Scale(0, 50, unit='%', decimals=1, grain=.5, to=lambda value: math.sqrt(value / 50), back=lambda share: 50 * share ** 2),
    'period': Scale(.5, 60, unit='秒', decimals=1, grain=.1, **_powers(.5, 60)),
    'x': Scale(-4096, 4096, unit='px', decimals=1, typed=(-65536, 65536)),
    'y': Scale(-4096, 4096, unit='px', decimals=1, typed=(-65536, 65536)),
    'rotation': Scale(-180, 180, unit='°', decimals=1, typed=(-3600, 3600)),
    'scale': Scale(10, 400, unit='%', decimals=1, typed=(1, 10000), **_halves(100, 10, 400))}


class NumberLine(QWidget):
    """``name ———o——— [ 68 % ]``, with ``keys`` also the diamond of the key at the playhead.

    ``moved`` while the number is being changed, ``let_go`` when that is over. ``left`` when the number box was left or
    Enter pressed, changed or not. ``show_value`` shows what is stored and tells nobody. ``caption``: a widget that stands
    for the name, when the name is none of the app's words. ``boxed`` False: no box round the number."""

    moved = Signal()
    let_go = Signal()
    left = Signal()

    def __init__(self, parent, words, scale, *, keys=False, caption=None, boxed=True):
        super().__init__(parent)
        self.scale, self._home, self._quiet = scale, (0, 0.), False
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.caption = caption or Label(words)
        self.bar = PartSlider(self)
        if caption is None:
            bind_text(self.bar, words, property='accessibleName')
        self.spin = CleanSpin(self)
        self.spin.setDecimals(scale.decimals)
        self.spin.setRange(*scale.typed)
        self.spin.setSingleStep(scale.grain)
        self.spin.setKeyboardTracking(False)
        self.spin.setProperty('fieldWidth', 'own')      # the window's sweep over number boxes leaves its width alone
        self.number = (BoxedValue if boxed else BareValue)(self, self.spin, scale.unit)
        self.key = KeyDiamond(self) if keys else None
        row.addWidget(self.caption)
        row.addWidget(self.bar, 1)
        row.addWidget(self.number)
        if keys:
            self.key.setFixedWidth(22)
            row.addWidget(self.key)
        self.setFixedHeight(31)
        self.bar.valueChanged.connect(self._slid)
        self.bar.sliderReleased.connect(self.let_go)
        self.spin.valueChanged.connect(self._spun)
        self.spin.scrubFinished.connect(self.let_go)
        self.spin.editingFinished.connect(self._typed)

    def set_scale(self, scale):
        """Another number than before stands in this line."""
        self.scale, self._quiet = scale, True
        self.spin.setDecimals(scale.decimals)
        self.spin.setRange(*scale.typed)
        self.spin.setSingleStep(scale.grain)
        self._quiet = False
        self.number.source = scale.unit
        self.number.say()

    def value(self):
        return self.spin.value()

    def typing(self):
        """A number is being typed that is not written yet."""
        return self.spin.hasFocus() and self.spin.lineEdit().isModified()

    def forget_typed(self):
        """What was typed is written, or no longer wanted. Qt keeps the mark of it when the box is left without Enter."""
        self.spin.lineEdit().setModified(False)

    def stored(self):
        """The number ``show_value`` was last told, as it is shown."""
        return self._home[1]

    def show_value(self, value):
        value = round(value, self.scale.decimals)
        self._put(value, self.scale.position(value))
        self._home = self.bar.value(), self.value()

    def _put(self, value, position):
        self._quiet = True
        self.spin.setValue(value)
        self.bar.show_position(position)
        self._quiet = False

    def lead(self, position):
        """As if the knob were dragged there."""
        # Where it was: the very number that stood there, not the rounded one of the place.
        self._put(self._home[1] if position == self._home[0] else self.scale.value(position), position)
        self.moved.emit()

    def stop(self):
        """End a drag without telling anybody."""
        self.bar.let_go()
        blocked = self.spin.blockSignals(True)
        self.spin._cancel_scrub()
        self.spin.blockSignals(blocked)

    def _slid(self, position):
        self.lead(position)
        if not self.bar.isSliderDown():                 # the keyboard
            self.let_go.emit()

    def _typed(self):
        self.forget_typed()
        self.left.emit()

    def _spun(self, value):
        if self._quiet:
            return
        self._put(value, self.scale.position(value))
        self.moved.emit()
        if not self.spin._scrubbing:
            self.let_go.emit()


class IconFlat(FlatButton):
    """The cards' button with one of the page's own icons (Font Awesome)."""

    def __init__(self, parent, words, glyph, tip=''):
        self.glyph = None
        super().__init__(parent, words, None, tip)
        self.set_glyph(glyph)

    def set_glyph(self, glyph):
        self.glyph = glyph
        self.updateGeometry()
        self.update()

    def _wide(self):
        return QFontMetricsF(ui_font(13, True)).horizontalAdvance(self.words) + (21 if self.glyph else 0)

    def minimumSizeHint(self):
        return QSize(math.ceil(self._wide()) + 16, BUTTON)

    sizeHint = minimumSizeHint

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .42)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(button_fill(c)))
        painter.drawRoundedRect(box, 9, 9)
        if (self.underMouse() and self.isEnabled()) or self.isDown():
            _hover(painter, box, 9, c)
        start = (self.width() - self._wide()) / 2
        if self.glyph:
            paint_glyph(painter, self.glyph, QPointF(start + 7, self.height() / 2), 13, c.tx)
            start += 21
        painter.setFont(ui_font(13, True))
        painter.setPen(QColor(c.tx))
        painter.drawText(QRectF(start, 0, self.width(), self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.words)
        painter.end()


class BinButton(QAbstractButton):
    """Deletes the part: a bin in an edge, as wide as its row with its name when nothing else stands there."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words, self.alone = '', None
        _button(self, BUTTON)
        bind_text(self, '删掉', property='words')
        bind_text(self, '删掉这个部位', property='toolTip')
        self.set_alone(False)

    def setWords(self, words):
        self.words = words
        self.setAccessibleName(words)
        self.update()

    def set_alone(self, alone):
        if alone != self.alone:
            self.alone = alone
            self.setMinimumWidth(44)
            self.setMaximumWidth(16777215 if alone else 44)
            self.setSizePolicy(EXPANDING if alone else FIXED, FIXED)
            self.updateGeometry()

    def sizeHint(self):
        return QSize(44, BUTTON)

    minimumSizeHint = sizeHint

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .42)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(c.bd2), 1))
        painter.setBrush(QColor(button_fill(c)) if self.isDown() else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 9, 9)
        if self.underMouse() and self.isEnabled():
            _hover(painter, box, 9, c)
        font = ui_font(13, True)
        wide = QFontMetricsF(font).horizontalAdvance(self.words) + 8 if self.alone else 0
        start = (self.width() - 13 - wide) / 2
        paint_glyph(painter, 'fa5s.trash-alt', QPointF(start + 6.5, self.height() / 2), 13, c.tx2)
        if self.alone:
            painter.setFont(font)
            painter.setPen(QColor(c.tx))
            painter.drawText(QRectF(start + 21, 0, self.width(), self.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.words)
        painter.end()
