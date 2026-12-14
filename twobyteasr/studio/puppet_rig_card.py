"""The page 「骨架和图层」 of a character's 「木偶」 card: what one needs when she is built, not every day.

``above`` the card's own list of pins and sway chains: 骨骼, with the numbers of the chosen bone, and 图层; then 摆动和图钉,
which is the head of that list; ``below`` it 动画和参数. ``PuppetCard`` makes one ``RigSections`` and shows it when 「改骨架」
is pressed; until then, and for a document without any of this, nothing is built. Everything is written through the page's
``puppet_session``, as the card does it; what a change is, is ``puppet/skeleton.py``'s, ``parameters.py``'s and
``weights.py``'s business.

The bones and the layers are painted lists (``RowList``), a row costs no widget: an imported character has dozens. The
lines of the parameters are widgets; they are made a few at a time and used again for another character. While the
playhead moves only numbers are set, and only of the lines that can be seen.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QScrollArea, QToolTip, QVBoxLayout, QWidget

from ..i18n import bind_text, tr, user_text
from .puppet_canvas_tools import BOUND, PART_COLOURS
from .puppet_card_widgets import (EXPANDING, FIXED, BinButton, DetailsHead, IconFlat, Label, NameEdit, NumberLine, Scale, SwayBox,
                                  SCALES, _button, _halves, _painter, draw_words, paint_glyph)
from .shape_canvas_tools import ICONS, ui_font
from .shape_card_parts import mix
from .shape_card_widgets import _hover, look

LEFT, ACROSS = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignVCenter
MOST = 8.5                              # rows of a list before it scrolls: the half one says that there are more
SPEED = Scale(10, 400, unit='%', typed=(1, 1000), **_halves(100, 10, 400))
AFTER = {True: '循环', False: '放一遍'}
NEAR = .08                              # of a layer's size: bones this far outside it still count for 自动权重


# ---------------------------------------------------------------- what is read
def rigged(document) -> bool:
    """Whether the document has anything this module shows."""
    return document is not None and (len(document['parts']) > 1 or any(
        document.get(section) for section in ('bones', 'parameters', 'expressions', 'animations')))


def keys_of(record, channel) -> list:
    rows = (record.get('keys') or {}).get(channel)
    return rows if isinstance(rows, (list, tuple)) else []


def without_key(record, channel, ms) -> dict:
    """The record without the key of one channel at ``ms``."""
    keys, left = dict(record.get('keys') or {}), [row for row in keys_of(record, channel) if row[0] != ms]
    keys.pop(channel, None)
    if left:
        keys[channel] = left
    out = {name: value for name, value in record.items() if name != 'keys'}
    return dict(out, keys=keys) if keys else out


def _played(record, **changes) -> dict:
    """The record whose named animation is played another way."""
    from ..puppet import parameters
    now = record['animation']
    options = {'start_ms': now.get('start_ms', 0), 'speed': now.get('speed', 1.), 'loop': now.get('loop', True)}
    return parameters.with_animation(record, now['id'], **options | changes)


def in_order(bones) -> list:
    """[(bone, how deep)]: each bone under its parent, in the document's order."""
    known, under = {bone['id'] for bone in bones}, {}
    for bone in bones:
        under.setdefault(bone.get('parent') if bone.get('parent') in known else None, []).append(bone)
    out, left = [], [(bone, 0) for bone in reversed(under.get(None, ()))]
    while left:
        bone, depth = left.pop()
        out.append((bone, depth))
        left += [(child, depth + 1) for child in reversed(under.get(bone['id'], ()))]
    return out


def carried_by(document, part) -> list:
    """The ids of the bones that move a layer: those of its mesh's weights, else the one it hangs on."""
    for mesh in document['meshes']:
        if mesh['part'] == part['id'] and mesh.get('weights'):
            return list(mesh['weights']['bones'])
    return [part['bone']] if part.get('bone') else []


def weighted(document, part_id) -> bool:
    return any(mesh['part'] == part_id and mesh.get('weights') for mesh in document['meshes'])


def bones_near(document, part) -> list:
    """The ids of the bones that pass through a layer or close by it; the nearest one when none does."""
    x, y, wide, high = part['rect']
    reach = NEAR * max(wide, high)

    def away(bone):
        """How far the bone is outside the layer's box at its nearest, looked at in steps."""
        (hx, hy), (tx, ty) = bone['head'], bone['tail']
        spots = [(hx + (tx - hx) * k / 16, hy + (ty - hy) * k / 16) for k in range(17)]
        return min(math.hypot(max(x - px, 0, px - x - wide), max(y - py, 0, py - y - high)) for px, py in spots)
    found = sorted((away(bone), index, bone['id']) for index, bone in enumerate(document.get('bones') or ()))
    return [bone for far, _index, bone in found if far <= reach] or [bone for _far, _index, bone in found[:1]]


# ---------------------------------------------------------------- the pieces
class SectionHead(QAbstractButton):
    """The name of a section with how many it has; a click folds what is under it."""

    def __init__(self, words, parent=None):
        super().__init__(parent)
        self.words, self.note, self.open = '', '', True
        _button(self, 28)
        self.setSizePolicy(EXPANDING, FIXED)
        bind_text(self, words, property='words')

    def setWords(self, words):
        self.words = words
        self.setAccessibleName(words)
        self.update()

    def show_state(self, note, opened):
        if (note, opened) != (self.note, self.open):
            self.note, self.open = note, opened
            self.update()

    def sizeHint(self):
        return QSize(120, 28)

    minimumSizeHint = sizeHint

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        box = QRectF(self.rect())
        if self.underMouse():
            _hover(painter, box.adjusted(0, 2, 0, -2), 7, c)
        paint_glyph(painter, 'fa5s.chevron-down' if self.open else 'fa5s.chevron-right', QPointF(8, box.center().y()), 9, c.mu)
        small, bold = ui_font(12), ui_font(13, True)
        wide = QFontMetricsF(small).horizontalAdvance(self.note) if self.note else 0
        painter.setFont(small)
        painter.setPen(QColor(c.mu))
        painter.drawText(box.adjusted(0, 0, -6, 0), ACROSS | Qt.AlignmentFlag.AlignRight, self.note)
        painter.setFont(bold)
        painter.setPen(QColor(c.tx))
        room = self.width() - 22 - wide - 14
        painter.drawText(QRectF(22, 0, room, self.height()), ACROSS | LEFT,
                         QFontMetricsF(bold).elidedText(self.words, Qt.TextElideMode.ElideRight, room))
        painter.end()


class GroupName(QWidget):
    """The name of a group of parameters, small and muted, over its lines."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words = ''
        self.setFixedHeight(20)

    def show_words(self, words):
        if words != self.words:
            self.words = words
            self.update()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        font = ui_font(11, True)
        painter.setFont(font)
        painter.setPen(QColor(c.mu))
        painter.drawText(QRectF(8, 2, self.width() - 12, self.height() - 2), ACROSS | LEFT,
                         QFontMetricsF(font).elidedText(self.words, Qt.TextElideMode.ElideRight, self.width() - 12))
        painter.end()


class ParamName(QWidget):
    """A parameter's name at the left of its line."""

    clicked = Signal()
    NARROW, WIDE = 52, 104

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words = ''
        self.setFixedWidth(self.NARROW)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def wide(self):
        return math.ceil(QFontMetricsF(ui_font(12, True)).horizontalAdvance(self.words)) + 2

    def show_words(self, words):
        self.words = words
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        painter.setOpacity(1. if self.isEnabled() else .5)
        font = ui_font(12, True)
        painter.setFont(font)
        painter.setPen(QColor(c.tx2))
        painter.drawText(QRectF(self.rect()), ACROSS | LEFT,
                         QFontMetricsF(font).elidedText(self.words, Qt.TextElideMode.ElideRight, self.width()))
        painter.end()


class ParamLine(NumberLine):
    """``name ———o——— [ 68 % ] ◇`` of one parameter, whatever its range is: one within -1..1 is shown in per cent."""

    def __init__(self, parent=None):
        super().__init__(parent, '', Scale(0, 100, unit='%'), keys=True, caption=ParamName())
        self.param, self.times, self.lit = None, 1, False
        self.layout().setContentsMargins(8, 0, 2, 0)
        self.layout().setSpacing(8)

    def show_param(self, param, name, *, lit, editable):
        if self.param is None or any(param[key] != self.param[key] for key in ('id', 'min', 'max')):
            low, high = float(param['min']), float(param['max'])
            self.times = 100 if max(abs(low), abs(high)) <= 1 else 1
            low, high = low * self.times, max(high, low + 1e-6) * self.times
            decimals = 0 if high - low >= 50 else 1 if high - low >= 5 else 2
            self.set_scale(Scale(low, high, unit='%' if self.times == 100 else '', grain=10. ** -decimals, decimals=decimals))
            self.forget_typed()
        self.param = param
        self.caption.show_words(name)
        self.caption.setToolTip(name)
        self.bar.setAccessibleName(name)
        self.setEnabled(editable)
        if lit != self.lit:
            self.lit = lit
            self.update()

    def show_raw(self, value):
        self.show_value(value * self.times)

    def raw(self):
        return self.value() / self.times

    def paintEvent(self, event):
        if self.lit:
            c, painter = look(), _painter(self)
            painter.setPen(QPen(QColor(mix(c.selected, c.g, .6)), 1))
            painter.setBrush(QColor(c.selected))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 8, 8)
            painter.end()


@dataclass(frozen=True)
class Row:
    """A line of a ``RowList``."""
    id: str
    name: str
    glyph: str                          # of ``ICONS``
    colour: str
    depth: int = 0
    words: str = ''                     # said at the right, muted
    box: str | None = None              # a choice at the right instead: what it shows
    eye: bool | None = None             # None: it has none
    given: bool = True                  # False: ``name`` is what its kind is called
    lit: bool = False
    faint: bool = False


class _Rows(QWidget):
    """What a ``RowList`` scrolls."""

    def __init__(self, area):
        super().__init__()
        self.area, self.hot, self.naming = area, (None, ''), None
        self.setMouseTracking(True)
        self.setAutoFillBackground(False)

    def _places(self, index):
        """(the row, its box or its words, its eye) in pixels."""
        area, high = self.area, RowList.HIGH
        row, whole = area.rows[index], QRectF(0, index * high, self.width(), high - RowList.GAP)
        eye = QRectF(self.width() - 26, whole.top(), 22, whole.height()) if row.eye is not None else QRectF(self.width() - 4, whole.top(), 0, 0)
        wide = min(150., max(96., self.width() * .4))
        return whole, QRectF(eye.left() - 4 - wide, whole.top() + 2, wide, whole.height() - 4), eye

    def _at(self, spot):
        """(index, 'eye' | 'box' | 'row') under a place, or (None, '')."""
        index = int(spot.y() // RowList.HIGH)
        if not 0 <= index < len(self.area.rows) or not 0 <= spot.x() < self.width():
            return None, ''
        _whole, box, eye = self._places(index)
        row = self.area.rows[index]
        if row.eye is not None and eye.adjusted(-2, 0, 4, 0).contains(spot):
            return index, 'eye'
        return index, 'box' if row.box is not None and box.contains(spot) else 'row'

    def mouseMoveEvent(self, event):
        self._point(self._at(event.position()))

    def leaveEvent(self, event):
        self._point((None, ''))
        super().leaveEvent(event)

    def _point(self, hot):
        if hot != self.hot:
            self.hot = hot
            self.area.hovered.emit(self.area.rows[hot[0]].id if hot[0] is not None else None)
            self.setCursor(Qt.CursorShape.ArrowCursor if hot[0] is None else Qt.CursorShape.PointingHandCursor)
            self.update()

    def mousePressEvent(self, event):
        index, what = self._at(event.position())
        if event.button() != Qt.MouseButton.LeftButton or index is None:
            super().mousePressEvent(event)
            return
        event.accept()
        area, row = self.area, self.area.rows[index]
        if self.naming is not None:
            self.naming.keep()
        if what == 'row':
            area.picked.emit(row.id)
        elif area.editable:
            (area.eye_clicked if what == 'eye' else area.box_clicked).emit(row.id)

    def mouseDoubleClickEvent(self, event):
        index, what = self._at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and index is not None:
            event.accept()
            if what == 'row':
                self.area.name_asked.emit(self.area.rows[index].id)
            else:
                self.mousePressEvent(event)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            index, what = self._at(QPointF(event.pos()))
            words = '' if index is None else self.area.tips.get(what, '') or self.area.rows[index].name
            QToolTip.showText(event.globalPos(), str(words), self)
            return True
        return super().event(event)

    def name_place(self, index):
        """Where the name of a row stands."""
        row, (whole, box, _eye) = self.area.rows[index], self._places(index)
        left = 29. + 13. * min(row.depth, 8)
        if row.box is not None:
            right = box.left()
        elif row.words:
            right = box.right() - min(box.width(), QFontMetricsF(ui_font(12)).horizontalAdvance(row.words) + 2)
        else:
            right = box.right()
        return QRectF(left, whole.top(), max(20., right - 8 - left), whole.height())

    def paintEvent(self, event):
        c, painter = look(), _painter(self)
        area, high = self.area, RowList.HIGH
        bold, plain = ui_font(12, True), ui_font(12)
        for index in range(max(0, event.rect().top() // high), min(len(area.rows), event.rect().bottom() // high + 1)):
            row, (whole, box, eye) = area.rows[index], self._places(index)
            hot = self.hot[1] if self.hot[0] == index else ''
            painter.setOpacity(1.)
            if row.lit:
                painter.setPen(QPen(QColor(mix(c.selected, c.g, .6)), 1))
                painter.setBrush(QColor(c.selected))
                painter.drawRoundedRect(whole.adjusted(.5, .5, -.5, -.5), 8, 8)
            elif hot:
                _hover(painter, whole.adjusted(.5, .5, -.5, -.5), 8, c)
            place = self.name_place(index)
            painter.setOpacity(.45 if row.faint else 1.)
            if row.id in area.images:
                image = area.images[row.id][0]
                w, h = image.width()/2, image.height()/2
                painter.drawImage(QRectF(place.left()-14-w/2, whole.center().y()-h/2, w, h), image)
            else:
                paint_glyph(painter, ICONS[row.glyph], QPointF(place.left() - 13.5, whole.center().y()), 12, row.colour)
            if self.naming is None or self.naming.row != row.id:
                painter.setFont(bold)
                painter.setPen(QColor(c.tx if row.given else c.mu))
                painter.drawText(place, ACROSS | LEFT, QFontMetricsF(bold).elidedText(row.name, Qt.TextElideMode.ElideRight, place.width()))
            painter.setOpacity(1. if area.editable else .5)
            if row.box is not None:
                painter.setPen(QPen(QColor(c.bd2 if hot == 'box' else c.bd), 1))
                painter.setBrush(QColor(c.input))
                painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 7, 7)
                painter.setFont(bold)
                painter.setPen(QColor(c.tx2))
                painter.drawText(box.adjusted(8, 0, -22, 0), ACROSS | LEFT,
                                 QFontMetricsF(bold).elidedText(row.box, Qt.TextElideMode.ElideRight, box.width() - 30))
                paint_glyph(painter, 'fa5s.chevron-down', QPointF(box.right() - 12.5, box.center().y()), 9, c.mu)
            elif row.words:
                painter.setFont(plain)
                painter.setPen(QColor(c.mu))
                painter.drawText(box, ACROSS | Qt.AlignmentFlag.AlignRight,
                                 QFontMetricsF(plain).elidedText(row.words, Qt.TextElideMode.ElideRight, box.width()))
            if row.eye is not None:
                if hot == 'eye':
                    _hover(painter, eye.adjusted(0, 2, 0, -2), 6, c)
                paint_glyph(painter, 'fa5s.eye' if row.eye else 'fa5s.eye-slash', eye.center(), 12, c.mu if row.eye else c.key_dim)
        painter.end()


class RowList(QScrollArea):
    """A painted list: a glyph in a colour, a name under its parent's, something at the right, an eye. More than ``MOST``
    rows scroll; at the end of them the wheel goes on to the page."""

    hovered = Signal(object)
    picked = Signal(str)
    eye_clicked = Signal(str)
    box_clicked = Signal(str)
    name_asked = Signal(str)
    named = Signal(str, str)
    HIGH, GAP = 31, 2

    def __init__(self, tips=None, parent=None):
        super().__init__(parent)
        self.images = {}
        self.rows, self.editable, self.tips = [], True, tips or {}
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(EXPANDING, FIXED)
        self.setStyleSheet('RowList, RowList > QWidget#qt_scrollarea_viewport { background: transparent; border: 0; }')
        self.inner = _Rows(self)
        self.setWidget(self.inner)
        self.inner.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)

    def show_rows(self, rows, editable):
        before = next((row.id for row in self.rows if row.lit), None)
        if [row.id for row in rows] != [row.id for row in self.rows]:
            self.end_naming()
        count = len(rows) != len(self.rows)
        if rows == self.rows and editable == self.editable and not count:
            return
        self.rows, self.editable = rows, editable
        if count:
            self.inner.setMinimumHeight(len(rows) * self.HIGH)
            self.setFixedHeight(round(min(MOST, len(rows)) * self.HIGH))
        self.inner.update()
        lit = next((index for index, row in enumerate(rows) if row.lit), None)
        if lit is not None and rows[lit].id != before:
            self.ensureVisible(0, lit * self.HIGH + self.HIGH // 2, 0, self.HIGH // 2)

    def start_naming(self, row_id):
        self.end_naming()
        index = next((index for index, row in enumerate(self.rows) if row.id == row_id), None)
        if index is None:
            return None
        place, edit = self.inner.name_place(index), NameEdit(self.inner, self.rows[index].name if self.rows[index].given else '')
        edit.row = row_id
        edit.setGeometry(round(place.left()) - 6, round(place.center().y() - 12.5), max(80, min(170, round(place.width()) + 10)), 25)
        edit.done.connect(self._named)
        self.inner.naming = edit
        self.ensureVisible(0, round(place.center().y()), 0, self.HIGH)
        edit.show()
        edit.setFocus(Qt.FocusReason.OtherFocusReason)
        return edit

    def end_naming(self):
        edit, self.inner.naming = self.inner.naming, None
        if edit is not None:
            edit.done.disconnect(self._named)
            edit.hide()
            edit.deleteLater()

    def _named(self, name):
        edit = self.inner.naming
        row = next((row for row in self.rows if row.id == edit.row), None)
        self.end_naming()
        self.inner.update()
        if row is not None and name is not None and name.strip() and (name.strip() != row.name or not row.given):
            self.named.emit(row.id, name.strip())


class _Work(QObject):
    """Something worked out on a thread; ``done(result or the error)`` in the window's own."""

    def __init__(self, parent, what, done):
        super().__init__(parent)
        self._what, self._done, self._result = what, done, []
        self._thread = threading.Thread(target=self._run, name='puppet-weights', daemon=True)
        self._look = QTimer(self, interval=30)
        self._look.timeout.connect(self._ask)
        self._thread.start()
        self._look.start()

    def _run(self):
        try:
            self._result.append(self._what())
        except Exception as error:      # told by the caller
            self._result.append(error)

    def _ask(self):
        if self._result:
            self._look.stop()
            self._done(self._result[0])
            self.deleteLater()


@dataclass
class _Drag:
    line: object                        # the ``NumberLine`` under the hand
    what: str                           # a parameter's id, a bone's, or 'speed'
    name: str
    ms: int
    before: float


# ---------------------------------------------------------------- the sections
class RigSections(QObject):
    """``above`` and ``below`` are the holders over and under the card's own list; both stay hidden without a rig, and while
    the card's other page is shown."""

    def __init__(self, card):
        super().__init__(card)
        self.card, self.page = card, card.page
        self.above, self.below = QWidget(), QWidget()
        for holder, margins in ((self.above, (0, 0, 0, 2)), (self.below, (0, 2, 0, 0))):
            stack = QVBoxLayout(holder)
            stack.setContentsMargins(*margins)
            stack.setSpacing(0)
            holder.hide()
        self.ready = False
        self.heads, self.bodies, self.folded = {}, {}, {'图层', '部位', '动画'}
        self._picked = self._puppet = None  # what was chosen when they were last shown, and whose sections they were
        self.lines, self.groups = [], []
        self._laid = None                   # what the lines of the parameters were last put in order for
        self._drag = self._waiting = self._work = None
        self._bone = None                   # the bone the details were last about
        self._more = QTimer(self, interval=0, singleShot=True)
        self._more.timeout.connect(self._fill_on)
        self._soon = QTimer(self, interval=16, singleShot=True)
        self._soon.timeout.connect(self._show_waiting)

    @property
    def session(self):
        return self.card.session

    def wanted(self) -> bool:
        return rigged(self.session.document())

    # ---------------------------------------------------------------- built when it is first needed
    def construct(self):
        """In short steps: a ``yield`` after each."""
        from ..puppet import parameters, skeleton  # noqa: F401
        yield
        from ..design.soft_widgets import soft_label
        from .text_card_widgets import Segments
        yield
        # ---- 动画和参数
        both = self._section('动画', self.below, '动画和参数')
        self.moves = QWidget()
        both.addWidget(self.moves)
        moves = QVBoxLayout(self.moves)
        moves.setSpacing(0)
        moves.setContentsMargins(8, 0, 2, 8)
        self.animation = SwayBox(None, '选一段动画', 27)
        self.animation.setObjectName('video_puppet_animation')
        self.animation.clicked.connect(lambda: self._pop_up(self.animation, self.animation_menu()))
        self._row(moves, '播放', self.animation)
        self.speed = NumberLine(None, '快慢', SPEED)
        self.speed.setObjectName('video_puppet_speed')
        self._dragged_by(self.speed, lambda: ('speed', ''))
        moves.addWidget(self.speed)
        self.after = Segments(None, ((True, '放完从头再来'), (False, '放一遍，停在最后')), draw_words(AFTER))
        self.after.setObjectName('video_puppet_after')
        self.after.chosen.connect(self._after_chosen)
        self.after_row = self._row(moves, '放完', self.after)
        self.from_here = IconFlat(None, '从播放头开始放', 'fa5s.step-forward')
        self.from_here.setObjectName('video_puppet_from_here')
        self.from_here.clicked.connect(self._from_here)
        moves.addSpacing(3)
        moves.addWidget(self.from_here)
        yield
        self.numbers = QWidget()
        both.addWidget(self.numbers)
        self.params = QVBoxLayout(self.numbers)
        self.params.setSpacing(0)
        self.params.setContentsMargins(0, 0, 0, 0)
        self.calm = IconFlat(None, '回到原样', None, '去掉它的全部关键帧，回到画好时的样子')
        self.calm.setObjectName('video_puppet_param_reset')
        self.calm.clicked.connect(self._calm_clicked)
        yield
        # ---- 骨骼
        bones = self._section('骨骼', self.above)
        self.bones = RowList({'eye': tr('在画面上显示或藏起这根骨骼')})
        self.bones.setObjectName('video_puppet_bones')
        self.bones.picked.connect(lambda bone: self.session.select('bone:' + bone))
        self.bones.eye_clicked.connect(self.session.hide_bone)
        self.bones.name_asked.connect(self.rename)
        self.bones.named.connect(self._bone_named)
        bones.addWidget(self.bones)
        yield
        self.details = QWidget()
        bones.addWidget(self.details)
        inside = QVBoxLayout(self.details)
        inside.setContentsMargins(8, 7, 2, 0)
        inside.setSpacing(0)
        self.head = DetailsHead()
        inside.addWidget(self.head)
        self.bone_fields = {}
        for field, label in (('rotation', '转动'), ('x', 'X'), ('y', 'Y')):
            line = NumberLine(None, label, SCALES[field], keys=True)
            self.bone_fields[line] = field
            line.setObjectName(f'video_puppet_bone_{field}')
            self._dragged_by(line, lambda: ('bone', self.bone()))
            line.key.clicked.connect(lambda _on=False, line=line: self._key_clicked(line))
            self.card.key_menu(line, lambda field=field: f'bone:{self.bone()["id"]}.{field}')
            inside.addWidget(line)
        self.turn = next(iter(self.bone_fields))
        self.turn.setObjectName('video_puppet_bone_turn')
        self.parent_box = SwayBox(None, '它跟着哪根骨骼一起动', 27)
        self.parent_box.setObjectName('video_puppet_bone_parent')
        self.parent_box.clicked.connect(lambda: self._pop_up(self.parent_box, self.parent_menu()))
        self._row(inside, '跟着', self.parent_box)
        self.carries = SwayBox(None, '它带动哪些图层', 27)
        self.carries.setObjectName('video_puppet_bone_layers')
        self.carries.clicked.connect(lambda: self._pop_up(self.carries, self.layers_menu()))
        self._row(inside, '带动', self.carries)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 5, 0, 0)
        buttons.setSpacing(8)
        self.reset = IconFlat(None, '回到原样', None, '去掉它的全部关键帧，回到画好时的样子')
        self.reset.setObjectName('video_puppet_bone_reset')
        self.reset.clicked.connect(self._reset_clicked)
        self.remove = BinButton()
        self.remove.setObjectName('video_puppet_bone_remove')
        self.remove.clicked.connect(lambda: self.session.remove(self.session.selected))
        buttons.addWidget(self.reset)
        buttons.addWidget(self.remove)
        inside.addLayout(buttons)
        yield
        self.weights_note = soft_label('')
        self.weights_note.setContentsMargins(8, 7, 0, 5)
        bones.addWidget(self.weights_note)
        tools = QHBoxLayout()
        tools.setContentsMargins(8, 0, 2, 6)
        tools.setSpacing(8)
        self.draw = IconFlat(None, '画骨骼', 'fa5s.plus', '在画面上拖一笔画一根，从骨骼的梢拖出去就是它的下一节')
        self.draw.setObjectName('video_puppet_draw_bone')
        self.draw.clicked.connect(lambda: self.card.editor.set_tool('bone'))
        self.auto = IconFlat(None, '自动权重', 'fa5s.magic', '按离得近的骨骼，算出这一层每个地方跟着谁动多少')
        self.auto.setObjectName('video_puppet_auto_weights')
        self.auto.clicked.connect(self.auto_weights)
        self.brush = IconFlat(None, '权重笔刷', 'fa5s.paint-brush', '在画面上刷：刷过的地方更跟着选中的骨骼，按住 Alt 擦掉')
        self.brush.setObjectName('video_puppet_weight_brush')
        self.brush.clicked.connect(lambda: self.card.editor.set_tool('weight'))
        for button in (self.draw, self.auto, self.brush):
            tools.addWidget(button)
        bones.addLayout(tools)
        yield
        # ---- 图层
        layers = self._section('图层', self.above)
        self.layers = RowList({'eye': tr('显示或藏起这一层'), 'box': tr('它挂在哪根骨骼上')})
        self.layers.setObjectName('video_puppet_layers')
        self.layers.setToolTip(tr('使用选择工具时，按住 Alt 点画面拾取图层'))
        self._thumbnails = self._solo = None
        self.layers.picked.connect(self._pick_layer)
        self.layers.hovered.connect(self.card.editor.hover_layer)
        self.layers.eye_clicked.connect(self._layer_eye)
        self.layers.box_clicked.connect(self._layer_box)
        layers.addWidget(self.layers)
        controls = QHBoxLayout()
        self.solo = IconFlat(None, '独显', 'fa5s.eye')
        self.solo.clicked.connect(self._only)
        self.split = IconFlat(None, '拆分图层…', 'fa5s.layer-group')
        self.split.clicked.connect(self._split)
        controls.addStretch(1)
        controls.addWidget(self.solo)
        controls.addWidget(self.split)
        layers.addLayout(controls)
        yield
        self.own_head = SectionHead('摆动和图钉')
        self.own_head.clicked.connect(lambda: self._fold('部位'))
        self.heads['部位'] = self.own_head
        self.above.layout().addWidget(self.own_head)
        while self._fill(1):
            yield
        for holder in (self.above, self.below):
            self.card._dress(holder)
            yield
        self.ready = True
        self._words()
        yield

    def _section(self, name, holder, words=None):
        """The layout under a head of its own that says ``words``, ``name`` without."""
        head = self.heads[name] = SectionHead(words or name)
        head.clicked.connect(lambda: self._fold(name))
        body = self.bodies[name] = QWidget()
        stack = QVBoxLayout(body)
        stack.setContentsMargins(0, 0, 0, 4)
        stack.setSpacing(0)
        holder.layout().addWidget(head)
        holder.layout().addWidget(body)
        return stack

    @staticmethod
    def _row(stack, name, widget):
        holder = QWidget()
        inside = QHBoxLayout(holder)
        inside.setContentsMargins(0, 2, 0, 2)
        inside.setSpacing(10)
        inside.addWidget(Label(name))
        inside.addWidget(widget, 1)
        holder.setFixedHeight(max(33, widget.sizeHint().height() + 4))
        stack.addWidget(holder)
        return holder

    # ---------------------------------------------------------------- showing
    def show(self):
        """What the session says now. Nothing of it is there while the document has no rig, or the other page is shown."""
        session = self.session
        document = session.document()
        if not rigged(document) or not self.card.rig_open or not self.ready:
            if self.ready:
                self.stop_solo()
            self._stop_drag()
            for holder in (self.above, self.below):
                holder.hide()
            self.card.show_own(not rigged(document))
            if rigged(document) and self.card.rig_open:
                self.card._build_later(self)
            return
        self._stop_drag()
        editable, has = session.editable(), {
            '动画': len(document.get('animations') or ()) + len(document.get('parameters') or ()),
            '骨骼': len(document.get('bones') or ()),
            '图层': len(document['parts']) if len(document['parts']) > 1 else 0,
            '部位': sum(part.kind not in BOUND for part in session.parts())}
        picked, puppet = self.card.chosen(), session.record()['id']
        if puppet != self._puppet:
            self._puppet = puppet
            if document.get('animations') and not document.get('parameters'):
                self.folded.discard('动画')                 # of another program's project it is what one wants
        if picked is not None and picked.id != self._picked:        # chosen on the picture: its numbers are in the list
            self.folded.discard('部位')
        self._picked = None if picked is None else picked.id
        for name, head in self.heads.items():
            there = has[name] > 0 or name == '骨骼'          # the first one is drawn from there too
            head.setVisible(there)
            head.show_state(str(has[name]), name not in self.folded)
            if name in self.bodies:
                self.bodies[name].setVisible(there and name not in self.folded)
        self.card.show_own('部位' not in self.folded)
        self._fill()
        self._show_params(editable)
        self._show_animation(editable)
        self._show_bones(editable)
        self._show_layers(editable)
        self.above.show()
        self.below.setVisible(has['动画'] > 0)

    def _fold(self, name):
        self.folded ^= {name}
        self.card.keep_names()
        self.show()
        self.show_moment()

    def _fill_on(self):
        if self._fill():
            return
        self._show_params(self.session.editable())
        self.show_moment()

    def _fill(self, most=None) -> bool:
        """Make the lines that are missing, for some milliseconds or ``most`` of them; whether some still are."""
        from ..design.gui_slices import GuiSlice
        document, piece, made = self.session.document(), GuiSlice(6), 0
        while len(self.lines) < len(document.get('parameters') or ()):
            if piece.due() or made == most:
                if most is None:
                    self._more.start()
                return True
            self.lines.append(self._new_line())
            made += 1
        return False

    def _new_line(self):
        line = ParamLine()
        line.setObjectName(f'video_puppet_param_{len(self.lines)}')
        line.hide()
        line.caption.clicked.connect(lambda: self._pick_param(line))
        line.bar.sliderPressed.connect(lambda: self._pick_param(line))
        line.key.clicked.connect(lambda: self._key_clicked(line))
        self.card.key_menu(line, lambda: f'param:{line.param["id"]}')
        self._dragged_by(line, lambda: ('param', line.param))
        self.params.addWidget(line)
        self.card._dress(line)
        self._laid = None
        return line

    def _selected_param(self):
        kind, _colon, own = (self.session.selected or '').partition(':')
        return own if kind == 'param' else None

    def _show_params(self, editable):
        params, chosen = self.session.document().get('parameters') or [], self._selected_param()
        if not params:
            self._laid = None
            for line in self.lines:
                line.hide()
        self.numbers.setVisible(bool(params))
        if not params or '动画' in self.folded:
            return
        groups = []
        for param in params:
            if param.get('group') not in groups:
                groups.append(param.get('group'))
        ordered = [param for group in groups for param in params if param.get('group') == group][:len(self.lines)]
        for line, param in zip(self.lines, ordered):
            line.show_param(param, param['name'] or param['id'], lit=param['id'] == chosen, editable=editable)
        wide = max([ParamName.NARROW, *(line.caption.wide() for line in self.lines[:len(ordered)])])
        for line in self.lines:
            line.caption.setFixedWidth(min(ParamName.WIDE, wide))
        has_keys = chosen is not None and bool(keys_of(self.session.record(), f'param:{chosen}'))
        laid = [(param['id'], param.get('group')) for param in ordered], chosen if has_keys else None
        if laid == self._laid:
            return
        self._laid = laid
        while self.params.count():
            self.params.takeAt(0)
        heads = [group for group in groups if group] if len(groups) > 1 else []
        while len(self.groups) < len(heads):
            self.groups.append(GroupName(self.numbers))
        free, before = iter(self.groups), None
        for line, param in zip(self.lines, ordered):
            group = param.get('group')
            if heads and group and group != before:
                head = next(free)
                head.show_words(group)
                self.params.addWidget(head)
                head.show()
            before = group
            self.params.addWidget(line)
            line.show()
            if has_keys and param['id'] == chosen:
                self.params.addWidget(self.calm)
        self.calm.setVisible(has_keys)
        self.calm.setEnabled(editable)
        for head in free:
            head.hide()
        for line in self.lines[len(ordered):]:
            line.hide()

    def _show_animation(self, editable):
        chosen = self.playing()
        found = next((move for move in self._animations() if chosen is not None and move['id'] == chosen.get('id')), None)
        self.moves.setVisible(bool(self._animations()))
        self.animation.show_words(tr('不放') if found is None else found['name'] or found['id'])
        self.animation.setEnabled(editable)
        for widget in (self.speed, self.after_row, self.from_here):
            widget.setVisible(found is not None)
            widget.setEnabled(editable)
        if found is not None:
            self.speed.show_value(100 * float(chosen.get('speed', 1)))
            self.after.set_value(bool(chosen.get('loop', True)))

    def bone(self):
        """The chosen bone of the document, or None."""
        kind, _colon, own = (self.session.selected or '').partition(':')
        return next((bone for bone in self._bones() if bone['id'] == own), None) if kind == 'bone' else None

    def _bones(self):
        return (self.session.document() or {}).get('bones') or []

    def _animations(self):
        return (self.session.document() or {}).get('animations') or []

    def playing(self):
        """What the record says of the named animation, or None."""
        found = (self.session.record() or {}).get('animation')
        return found if isinstance(found, dict) else None

    def bone_name(self, bone_id):
        bone = next((bone for bone in self._bones() if bone['id'] == bone_id), None)
        return '' if bone is None else bone['name'] or str(tr('骨骼'))

    def _show_bones(self, editable):
        document, session, chosen = self.session.document(), self.session, self.bone()
        bones = document.get('bones') or []
        if '骨骼' in self.folded:
            return
        parts, carries = {part.id: part for part in session.parts()}, {}
        for part in document['parts']:
            for bone in carried_by(document, part):
                carries.setdefault(bone, []).append(part['name'] or part['id'])
        rows = []
        for bone, depth in in_order(bones):
            part = parts.get('bone:' + bone['id'])
            times = len(part.key_times) if part is not None else 0
            rows.append(Row(bone['id'], self.bone_name(bone['id']), 'bone', PART_COLOURS[part.colour if part is not None else 0], depth,
                            words=str(tr('{n} 个关键帧', n=times)) if times else '、'.join(carries.get(bone['id'], ())),
                            eye=bone['id'] not in session.hidden_bones, given=bool(bone['name']), lit=bone is chosen,
                            faint=bone['id'] in session.hidden_bones))
        self.bones.show_rows(rows, editable)
        self.bones.setVisible(bool(rows))
        self.draw.setEnabled(editable)
        self.details.setVisible(chosen is not None)
        if chosen is not None:
            if self._bone != (session.clip().id, chosen['id']):
                self._bone = session.clip().id, chosen['id']
                for line in self.bone_fields:
                    line.forget_typed()
            part = parts.get('bone:' + chosen['id'])
            self.head.show_part(self.bone_name(chosen['id']), PART_COLOURS[part.colour if part is not None else 0])
            self.parent_box.show_words(self.bone_name(chosen['parent']) if chosen.get('parent') else tr('谁也不跟'))
            self.carries.show_words('、'.join(carries.get(chosen['id'], ())) or tr('还没带动图层'))
            for widget in (*self.bone_fields, self.parent_box, self.carries, self.remove):
                widget.setEnabled(editable)
            self.reset.setEnabled(editable and part is not None and bool(part.key_times))
        self._show_weights(editable)

    def _show_weights(self, editable):
        document, layer = self.session.document(), self.session.layer_part()
        if not document.get('bones'):
            bind_text(self.weights_note, '还没有骨骼。点「画骨骼」，在画面上顺着身体拖一笔。')
        elif self._work is not None:
            bind_text(self.weights_note, '正在算权重…')
        elif layer is None:
            bind_text(self.weights_note, '想让一层弯着跟骨骼动：先在「图层」里选它，再点「自动权重」。')
        elif weighted(document, layer['id']):
            bind_text(self.weights_note, '「{name}」按 {n} 根骨骼的权重动', name=layer['name'], n=len(carried_by(document, layer)))
        elif layer.get('bone'):
            bind_text(self.weights_note, '「{name}」整个跟着「{bone}」动', name=layer['name'], bone=self.bone_name(layer['bone']))
        else:
            bind_text(self.weights_note, '「{name}」还没跟着骨骼，点「自动权重」就会跟着', name=layer['name'])
        self.auto.setEnabled(editable and layer is not None and bool(document.get('bones')) and self._work is None)
        self.brush.setEnabled(editable and layer is not None and weighted(document, layer['id']) and self._work is None)

    def _show_layers(self, editable):
        document = self.session.document()
        if len(document['parts']) < 2 or '图层' in self.folded:
            self.card.editor.hover_layer(None)
            self.stop_solo()
            return
        self._load_thumbnails(document)
        selected = self.session.layer
        for button in (self.solo, self.split):
            button.setEnabled(editable and selected is not None)
        bind_text(self.solo, '恢复显示' if self._isolated() and selected == self._solo[1] else '独显', property='words')
        rows, chosen, bones = [], self.session.layer, document.get('bones')
        colours = {part.id.partition(':')[2]: part.colour for part in self.session.parts() if part.kind == 'bone'}
        for part in self.session.layers():
            held = carried_by(document, part)
            box = None
            if bones:
                box = str(tr('{n} 根骨骼', n=len(held))) if weighted(document, part['id']) else \
                    self.bone_name(held[0]) if held else str(tr('谁也不跟'))
            rows.append(Row(part['id'], part['name'] or part['id'], 'layer_row',
                            PART_COLOURS[colours.get(held[0], 0)] if held else look().mu,
                            box=box, eye=part['visible'], lit=part['id'] == chosen, faint=not part['visible']))
        self.layers.show_rows(rows, editable)

    def show_moment(self):
        """What depends on the playhead. Called about ten times a second while the film plays."""
        session = self.session
        document, record = session.document(), session.record()
        if not self.ready or document is None or self.above.isHidden():
            return
        from ..puppet import parameters
        ms, values = session.source_ms(), {}

        def value(param):
            if param not in values:
                values[param] = parameters.value_at(document, record, param, ms)
            return values[param]
        if '动画' not in self.folded:
            for line in self.lines:
                if line.param is None or line.isHidden():
                    continue
                if (self._drag is None or self._drag.line is not line) and not line.typing():
                    line.show_raw(value(line.param['id']))
                self._show_key(line, f'param:{line.param["id"]}', ms)
        bone = self.bone()
        if bone is not None and '骨骼' not in self.folded:
            from ..puppet import skeleton
            values = skeleton.bone_values(document, record, bone['id'], ms)
            for line, field in self.bone_fields.items():
                if (self._drag is None or self._drag.line is not line) and not line.typing():
                    line.show_value(values[field])
                self._show_key(line, f'bone:{bone["id"]}.{field}', ms)
            self.head.show_note(self.card.said_time())

    def _show_key(self, line, channel, ms):
        rows = keys_of(self.session.record(), channel)
        line.key.set_state('none' if not rows else 'on' if any(row[0] == ms for row in rows) else 'anim')

    # ---------------------------------------------------------------- numbers
    def _dragged_by(self, line, what):
        """``what()``: ('param', it), ('bone', it) or ('speed', '')."""
        line.moved.connect(lambda: self._moved(line, *what()))
        line.let_go.connect(lambda: self._let_go(line))
        line.left.connect(self.show_moment)

    def _pick_param(self, line):
        if self.session.selected != 'param:' + line.param['id']:
            self.card.keep_names()
            self.session.select('param:' + line.param['id'])

    def _changed(self, drag, value):
        """``change`` for the session: the number that is being set."""
        def change(document, record):
            from ..puppet import parameters, skeleton
            if drag.line is self.speed:
                return document, _played(record, speed=value / 100)
            if drag.line in self.bone_fields:
                return document, skeleton.bone_keyed(record, drag.what, drag.ms, **{self.bone_fields[drag.line]: value})
            return document, parameters.param_keyed(document, record, drag.what, drag.ms, value / drag.line.times)
        return change

    def _moved(self, line, kind, item):
        session = self.session
        if self._drag is None:
            if item is None or not session.editable():
                return
            name = '' if kind == 'speed' else item['name'] or item['id']
            self._drag = _Drag(line, '' if kind == 'speed' else item['id'], name, session.source_ms(), line.stored())
        if self._drag.line is line:
            self._waiting = line.value()
            if not self._soon.isActive():
                self._soon.start()

    def _show_waiting(self):
        if self._drag is not None and self._waiting is not None:
            self.session.preview(self._changed(self._drag, self._waiting)(self.session.document(), self.session.record())[1])

    def _let_go(self, line):
        drag = self._drag
        self._soon.stop()
        self._drag = self._waiting = None
        if drag is None:
            return
        value = line.value()
        label = tr('调动画的快慢') if line is self.speed else tr('转动「{name}」' if line is self.turn else '调「{name}」', name=drag.name)
        if value == drag.before or not self.session.edit(label, self._changed(drag, value)):
            self.session.drop_preview()
            self._show_animation(self.session.editable())
            self.show_moment()

    def _stop_drag(self):
        if self._drag is None:
            return
        line, self._drag, self._waiting = self._drag.line, None, None
        self._soon.stop()
        line.stop()
        self.session.drop_preview()

    def stop(self):
        """The clip is left."""
        self._stop_drag()
        if self.ready:
            self.stop_solo()
            self.bones.end_naming()

    def keep_name(self):
        """A bone's name half typed is kept."""
        if self.ready and self.bones.inner.naming is not None:
            self.bones.inner.naming.keep()

    def number_lines(self):
        return [*self.lines, self.speed, *self.bone_fields] if self.ready else []

    def unfold_own(self):
        """The card's own list in sight."""
        if '部位' in self.folded:
            self._fold('部位')

    def _key_clicked(self, line):
        """Add the key of one number at the playhead, or take it away."""
        ms, record = self.session.source_ms(), self.session.record()
        if line in self.bone_fields:
            bone = self.bone()
            channel, what, name = f'bone:{bone["id"]}.{self.bone_fields[line]}', bone['id'], self.bone_name(bone['id'])
        else:
            channel, what, name = f'param:{line.param["id"]}', line.param['id'], line.param['name'] or line.param['id']
        here = any(row[0] == ms for row in keys_of(record, channel))

        def change(document, record):
            from ..puppet import parameters, skeleton
            if here:
                return document, without_key(record, channel, ms)
            if line in self.bone_fields:
                field = self.bone_fields[line]
                return document, skeleton.bone_keyed(record, what, ms, **{field: skeleton.bone_values(document, record, what, ms)[field]})
            return document, parameters.param_keyed(document, record, what, ms, parameters.value_at(document, record, what, ms))
        if not self.session.edit(tr('删掉「{name}」的关键帧' if here else '给「{name}」打关键帧', name=name), change):
            self.show_moment()

    def _calm_clicked(self):
        if self._selected_param() is not None:
            self.session.remove(self.session.selected)

    # ---------------------------------------------------------------- animations
    def animation_menu(self):
        chosen = (self.playing() or {}).get('id')
        return self._menu(self.animation, [(None, tr('不放'))] + [(move['id'], move['name'] or move['id']) for move in self._animations()],
                          {chosen}, self.play)

    def play(self, animation):
        """Play a named animation from the clip's start, or none."""
        from ..puppet import parameters
        before = self.playing()
        if animation == (before or {}).get('id'):
            return
        name = next((move['name'] or move['id'] for move in self._animations() if move['id'] == animation), '')
        options = {} if animation is None else {
            'start_ms': int(self.session.clip().source_in_ms) if before is None else before.get('start_ms', 0),
            'speed': (before or {}).get('speed', 1), 'loop': (before or {}).get('loop', True)}
        self.session.edit(tr('放动画：{name}', name=name) if animation else tr('不放动画'),
                          lambda document, record: (document, parameters.with_animation(record, animation, **options)))

    def _after_chosen(self, loop):
        playing = self.playing()
        if playing is not None and loop != playing.get('loop', True):
            self.session.edit(tr('动画循环播放') if loop else tr('动画放一遍'), lambda document, record: (
                document, _played(record, loop=loop)))

    def _from_here(self):
        ms = self.session.source_ms()
        if self.playing() is not None:
            self.session.edit(tr('动画从播放头开始'), lambda document, record: (document, _played(record, start_ms=ms)))

    # ---------------------------------------------------------------- menus
    def _menu(self, box, choices, chosen, take):
        """``choices``: [(what ``take`` is given, its words)]; the app's own words come with None."""
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(box)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for what, words in choices:
            action = menu.addAction(words.replace('&', '&&') if what else words, lambda what=what: take(what))
            if what:
                user_text(action)
            action.setCheckable(True)
            action.setChecked(what in chosen)
        return menu

    @staticmethod
    def _pop_up(box, menu):
        box.show_words(box.words, opened=True)
        menu.aboutToHide.connect(lambda: box.show_words(box.words, opened=False))
        menu.setMinimumWidth(box.width())
        menu.popup(box.mapToGlobal(box.rect().bottomLeft()))

    # ---------------------------------------------------------------- bones
    def rename(self, bone_id):
        """Write the bone's name in its row; the picture asks for it too."""
        from .puppet_session import LOCKED
        session = self.session
        self.card.keep_names()
        session.select('bone:' + bone_id)
        if not session.editable():
            session.say(LOCKED)
            return
        if '骨骼' in self.folded:
            self._fold('骨骼')
        edit = self.bones.start_naming(bone_id)
        if edit is not None:
            QTimer.singleShot(0, self.bones, lambda: self.card.into_view(self.bones))

    def _bone_named(self, bone_id, name):
        from ..puppet import skeleton
        self.session.edit(tr('给「{name}」改名', name=self.bone_name(bone_id)),
                          lambda document, record: (skeleton.bone_renamed(document, bone_id, name), record))

    def _reset_clicked(self):
        from ..puppet import rig
        chosen = self.session.selected
        if self.bone() is not None:
            self.session.edit(tr('「{name}」回到原样', name=self.bone_name(chosen.partition(':')[2])),
                              lambda document, record: (document, rig.cleared(document, record, chosen)))

    def parent_menu(self):
        """Every bone that does not go with this one already."""
        bone, parents = self.bone(), {other['id']: other.get('parent') for other in self._bones()}

        def below(other):
            seen = set()
            while other is not None and other not in seen:
                if other == bone['id']:
                    return True
                seen.add(other)
                other = parents.get(other)
            return False
        return self._menu(self.parent_box, [(None, tr('谁也不跟'))] + [
            (other['id'], self.bone_name(other['id'])) for other, _depth in in_order(self._bones()) if not below(other['id'])],
            {bone.get('parent')}, self.follow_bone)

    def follow_bone(self, parent):
        from ..puppet import skeleton
        bone = self.bone()
        if bone is None or parent == bone.get('parent'):
            return
        name = self.bone_name(bone['id'])
        label = tr('「{name}」跟着「{other}」', name=name, other=self.bone_name(parent)) if parent else tr('「{name}」谁也不跟', name=name)
        self.session.edit(label, lambda document, record: (skeleton.bone_parented(document, bone['id'], parent), record))

    def layers_menu(self):
        """The layers, ticked when they hang on the chosen bone; a click hangs one on it, or takes it off."""
        bone = self.bone()['id']
        held = {part['id'] for part in self.session.layers()
                if part.get('bone') == bone and not weighted(self.session.document(), part['id'])}
        return self._menu(self.carries, [(part['id'], part['name'] or part['id']) for part in self.session.layers()], held,
                          lambda part: self.hang(part, None if part in held else bone))

    # ---------------------------------------------------------------- layers
    def _load_thumbnails(self, document):
        from . import puppet_layer_guide
        fingerprint = (tuple((item['id'], item['sha256']) for item in document['textures']),
                       tuple((p['id'], p['texture']) for p in document['parts']))
        if fingerprint == self._thumbnails:
            return
        self._thumbnails = fingerprint
        self.card.editor.layer_images = self.layers.images = {}

        def show(images):
            if fingerprint == self._thumbnails and isinstance(images, dict):
                self.card.editor.layer_images = self.layers.images = images
                self.layers.inner.update()
                self.card.editor._redraw()
        _Work(self, lambda: puppet_layer_guide.pictures(document), show)

    def _pick_layer(self, part_id):
        if self._isolated() and self._solo[1] != part_id:
            self.stop_solo()
        self.session.select_layer(part_id)
        if not self.card.editor.active and self.session.editable():
            self.card.editor.set_tool('select')

    def _isolated(self):
        return self._solo is not None and self.session.shown() is self._solo[0]

    def stop_solo(self):
        if self._isolated():
            self.session.drop_preview()
        self._solo = None
        bind_text(self.solo, '独显', property='words')

    def _only(self):
        from ..puppet import store
        layer = self.session.layer_part()
        if not layer or not self.session.editable():
            return
        chosen = layer['id']
        if self._isolated() and self._solo[1] == chosen:
            self.stop_solo()
            return
        doc = self.session.document()
        preview = dict(doc, parts=[dict(p, visible=p['id'] == chosen) for p in doc['parts']])
        try:
            record = dict(self.session.record(), doc=store.put_document(preview))
        except (OSError, store.PuppetStoreError):
            self.session.say('读写文件失败，请检查磁盘空间和文件权限')
            return
        self._solo = record, chosen
        self.session.preview(record)
        bind_text(self.solo, '恢复显示', property='words')

    def _split(self):
        from . import puppet_decompose
        part = self.session.layer_part()
        if part and self.session.editable():
            puppet_decompose.open_dialog(self.page, self.session.clip().id, layer_id=part['id'])

    def _layer_eye(self, part_id):
        part = next(part for part in self.session.layers() if part['id'] == part_id)
        label = tr('藏起「{name}」' if part['visible'] else '显示「{name}」', name=part['name'] or part_id)
        self.session.edit(label, lambda document, record: (dict(document, parts=[
            dict(other, visible=not other['visible']) if other['id'] == part_id else other for other in document['parts']]), record))

    def _layer_box(self, part_id):
        self.session.select_layer(part_id)
        menu, inner = self.bones_menu(part_id), self.layers.inner
        index = next(index for index, row in enumerate(self.layers.rows) if row.id == part_id)
        place = inner._places(index)[1]
        menu.setMinimumWidth(round(place.width()))
        menu.popup(inner.mapToGlobal(place.bottomLeft().toPoint()))

    def bones_menu(self, part_id):
        """The bones a layer can hang on."""
        document = self.session.document()
        part = next(part for part in document['parts'] if part['id'] == part_id)
        now = {None} if weighted(document, part_id) else {part.get('bone')}
        return self._menu(self.layers, [(None, tr('谁也不跟'))] + [
            (bone['id'], self.bone_name(bone['id'])) for bone, _depth in in_order(self._bones())],
            now if not weighted(document, part_id) else set(), lambda bone: self.hang(part_id, bone))

    def hang(self, part_id, bone):
        """A layer goes with one bone as a whole, or with none."""
        from ..puppet import skeleton
        name = next((part['name'] or part_id for part in self.session.layers() if part['id'] == part_id), '')
        label = tr('「{name}」跟着「{other}」', name=name, other=self.bone_name(bone)) if bone else tr('「{name}」谁也不跟', name=name)
        self.session.edit(label, lambda document, record: (skeleton.attached(document, part_id, bone), record))

    def auto_weights(self):
        """Every place of the chosen layer goes with the bones near it: worked out on a thread, one undo step."""
        session = self.session
        document, layer = session.document(), session.layer_part()
        if layer is None or self._work is not None or not document.get('bones') or not session.editable():
            return
        clip = session.clip().id
        bones = bones_near(document, layer)
        sha = next(texture['sha256'] for texture in document['textures'] if texture['id'] == layer['texture'])

        def work():
            from ..puppet import weights
            from .puppet_canvas import read_alpha
            return weights.auto_weights(document, layer['id'], bones, read_alpha(sha))

        def done(result):
            self._work = None
            now = session.clip()
            if now is not None and now.id == clip and not isinstance(result, Exception):
                if session.document() is document:
                    session.edit(tr('算「{name}」的权重', name=layer['name'] or layer['id']), lambda _document, record: (result, record))
                else:
                    session.say('木偶刚改过，再点一次「自动权重」')
            elif isinstance(result, Exception):
                import logging
                logging.getLogger(__name__).warning('Automatic weights failed: %r', result)
                session.say('这一层算不出权重，图片可能读不出来')
            if self.ready and session.document() is not None:
                self._show_weights(session.editable())
        self._work = _Work(self, work, done)
        self._show_weights(session.editable())

    # ---------------------------------------------------------------- the language
    def _words(self):
        for name, table in ((self.bones, {'eye': '在画面上显示或藏起这根骨骼'}), (self.layers, {'eye': '显示或藏起这一层', 'box': '它挂在哪根骨骼上'})):
            name.tips = {what: tr(words) for what, words in table.items()}

    def retranslate(self):
        if self.ready:
            self._laid = None
            self._words()
