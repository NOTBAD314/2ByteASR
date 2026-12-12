"""The pieces of the 「文字」 card that the 形状 card does not have (2026-12-11, motion workbench M2).

Drawn after the draft ``tmp/motion-m2-drafts/text-draft.png`` in the look of ``shape_card_widgets`` (the
same colours, sizes and edges): the words box, the line that says what the controls change, the tiles that
the text kernel draws itself (looks, and one-click animations that play under the pointer), picture tiles
for the text paths, the colour bar of a gradient, and a slider for a font's variable axis.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QTextCursor
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QPlainTextEdit, QSizePolicy, QWidget

from ..i18n import bind_text, tr
from .mask_draft_kit import font_px, px
from .shape_card_parts import BUTTON, FlatButton, KeyField
from .shape_card_widgets import FILLED, STROKED, Choice, EaseBox, Text, ThinSlider, _hover, as_label, look, shown_name
from .shape_preset_widgets import AnimRow, PresetTile
from .text_editing import to_points, to_units

STROKED.update({
    'import': '<path d="M12 3.5v10M8 10l4 4 4-4"/><path d="M4 15.5v3.2c0 .9.7 1.6 1.6 1.6h12.8c.9 0 1.6-.7 1.6-1.6v-3.2"/>',
    'shapes': '<path d="M8 3.5l4.4 7.4H3.6z"/><circle cx="17" cy="7.5" r="3.6"/><rect x="4" y="14" width="7" height="6.5" rx="1.2"/><rect x="14" y="14" width="6.5" height="6.5" rx="3.2"/>',
})
FILLED['letter'] = '<path fill-rule="evenodd" d="M10 3.6h4L20.6 20.4h-3.7l-1.5-4.1H8.6l-1.5 4.1H3.4z M9.7 13.3h4.6L12 6.9z"/>'


# ---------------------------------------------------------------- the words
class WordsBox(QPlainTextEdit):
    """The layer's words, as tall as they need (one line to four). It has no history of its own (the project's undo is the one
    people mean); positions are told in code points."""

    edited = Signal()
    moved = Signal(int, int)            # anchor, caret
    undo_wanted = Signal(bool)          # True: redo
    left = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('video_text_words')
        self.setUndoRedoEnabled(False)
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(px(5))
        bind_text(self, '在这里写字，或者直接在画面上打字', property='placeholderText')
        self._quiet = False
        self.textChanged.connect(lambda: None if self._quiet else self.edited.emit())
        self.cursorPositionChanged.connect(self._told)
        self.selectionChanged.connect(self._told)
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self._fit())
        self.refresh_theme_palette()
        self._fit()

    def _fit(self):
        rows = min(4, max(1, round(self.document().size().height())))       # a plain document is measured in lines
        wanted = round(rows * QFontMetricsF(self.font()).lineSpacing()) + 2 * px(5) + px(6)
        if self.minimumHeight() != wanted:
            self.setFixedHeight(wanted)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit()

    def refresh_theme_palette(self):    # the theme manager calls this on a theme change
        c = look()
        self.setStyleSheet(
            f'QPlainTextEdit {{ background: {c.input}; color: {c.tx}; border: 1px solid {c.input}; border-radius: {px(9)}px;'
            f' padding: 0px {px(4)}px; font-size: {round(15 * .9)}px; selection-background-color: {c.sel_edge};'
            f' selection-color: {c.tx}; }} QPlainTextEdit:focus {{ border-color: {c.g}; }}'
            f' QPlainTextEdit:disabled {{ color: {c.mu}; }}')

    def selection(self):
        text, cursor = self.toPlainText(), self.textCursor()
        return to_points(text, cursor.anchor()), to_points(text, cursor.position())

    def _told(self):
        if not self._quiet:
            self.moved.emit(*self.selection())

    def show_words(self, text, anchor, caret):
        """Follow the layer without telling anybody."""
        self._quiet = True
        try:
            if self.toPlainText() != text:
                self.setPlainText(text)
            if self.selection() != (anchor, caret):
                cursor = self.textCursor()
                cursor.setPosition(to_units(text, anchor))
                cursor.setPosition(to_units(text, caret), QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(cursor)
        finally:
            self._quiet = False

    def insertFromMimeData(self, source):       # plain words only, whatever was copied
        if source.hasText():
            self.textCursor().insertText(source.text())

    def event(self, event):
        # The app's shortcuts leave a focused text box alone, so the project's undo is handed on from here.
        if event.type() == QEvent.Type.ShortcutOverride and self._history_key(event) is not None:
            event.accept()
            return True
        return super().event(event)

    @staticmethod
    def _history_key(event):
        if event.matches(QKeySequence.StandardKey.Undo):
            return False
        if event.matches(QKeySequence.StandardKey.Redo) or (
                event.key() == Qt.Key.Key_Z and event.modifiers() == Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return True
        return None

    def keyPressEvent(self, event):
        redo = self._history_key(event)
        if redo is not None:
            self.undo_wanted.emit(redo)
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.left.emit()


class ScopeLine(QWidget):
    """「改：「爬山」」: what the controls below change, at the right of the card's title."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.what = ''
        self.setObjectName('video_text_scope')
        self.setFixedHeight(px(22))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)      # a click folds the card, as on its title

    def text(self):
        return tr('改：') + self.what

    def show_scope(self, words):
        """``words``: the chosen ones, or '' for the whole text."""
        short = words.replace('\n', '↵')
        short = short if len(short) <= 8 else short[:7] + '…'
        what = f'「{short}」' if words else tr('整段')
        if what != self.what:
            self.what = what
            self.setFixedWidth(round(sum(run[3] for run in self._runs())) + px(4))
            self.update()

    def _runs(self):
        c = look()
        plain, bold = font_px(self.font(), 12 * .9), font_px(self.font(), 12 * .9, True)
        return [(words, font, ink, QFontMetricsF(font).horizontalAdvance(words) + 1)
                for words, font, ink in ((tr('改：') + ' ', plain, c.mu), (self.what, bold, c.gh))]

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        x = 0.
        for words, font, ink, width in self._runs():
            painter.setFont(font)
            painter.setPen(QColor(ink))
            painter.drawText(QRectF(x, 0, width, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, words)
            x += width
        painter.end()


# ---------------------------------------------------------------- tiles the kernel draws
class KernelTile(PresetTile):
    """A preset tile whose picture is made by the text kernel. ``make(tile, moment)`` gives a QImage (or None
    while the fonts are on their way); the card asks for the pictures one at a time (``redraw``)."""

    def __init__(self, parent, kind, text, make, tip=''):
        super().__init__(parent, kind, text, self._paint, tip)
        self.make, self.image = make, None

    def picture_size(self):
        """Device pixels of the picture area."""
        ratio = max(1., self.devicePixelRatioF())
        return max(8, round(58 * ratio)), max(8, round(58 * 34 / 64 * ratio))      # as wide as the tile shows it

    def redraw(self, moment=None):
        image = self.make(self, moment)
        if image is not None:
            self.image = image
            self.update()
        return image is not None

    def _paint(self, painter, _kind):
        if self.image is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(QRectF(0, 0, 64., 34.), self.image)


class PlayingTile(KernelTile):
    """A one-click animation: a still of the middle of the effect; the pointer over it plays it, again and again."""

    FRAME_MS = 33

    def __init__(self, parent, kind, text, make, tip=''):
        super().__init__(parent, kind, text, make, tip)
        self.timer = QTimer(self)
        self.timer.setInterval(self.FRAME_MS)
        self.timer.timeout.connect(self._step)
        self.began = 0.

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.isEnabled():
            self.began = time.perf_counter()
            self.timer.start()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.stop()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.stop()

    def stop(self):
        if self.timer.isActive():
            self.timer.stop()
            self.redraw()

    def _step(self):
        self.redraw(round((time.perf_counter() - self.began) * 1000))


class Chip(EaseBox):
    """A choice as one surface of the card, without the drop-down field the panel's sheet paints in it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty('fieldWidth', 'own')       # the window's sweep over combo boxes leaves its width alone
        self.setFixedHeight(BUTTON)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(super().sizeHint().width() + px(6), BUTTON)

    def refresh_theme_palette(self):
        super().refresh_theme_palette()
        c, inner = look(), BUTTON - 2               # said in the sheet: a sheet's height replaces setFixedHeight
        self.setStyleSheet(self.styleSheet() + f' QComboBox {{ min-height: {inner}px; max-height: {inner}px; background: {c.input};'
                           f' border-color: {c.input}; border-radius: 8px; }} QComboBox::drop-down {{ background: transparent; }}')


class Field(KeyField):
    """A number of the card: ``◇ label … value`` on one surface. The label gives way (…) before the number does."""

    def __init__(self, parent, label, spin, unit='', *, key=None):
        self.whole = ''
        super().__init__(parent, label, spin, unit, key=key)

    def setLabelText(self, label):
        self.whole = label
        super().setLabelText(label)
        self.updateGeometry()

    def text(self):
        return self.whole

    def _name_width(self):
        return round(QFontMetricsF(font_px(self.font(), 12.5, True)).horizontalAdvance(self.whole)) + 1

    def sizeHint(self):
        return QSize(self.lead() + self._name_width() + 8 + 44 + 9, BUTTON)

    def minimumSizeHint(self):
        return QSize(self.lead() + min(self._name_width(), 34) + 8 + 40 + 9, BUTTON)

    def _lay(self):
        if not hasattr(self, 'label_part'):
            return
        room = self.width() - self.lead() - 8 - 9 - max(40, self.value.least())
        self.label = QFontMetricsF(font_px(self.font(), 12.5, True)).elidedText(self.whole, Qt.TextElideMode.ElideRight, max(12, room))
        super()._lay()


class RowSlider(ThinSlider):
    """The thin slider on the card itself: its knob has an edge, or the light theme's white one is lost there."""

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(0, 0, 0, 90 if self.isEnabled() else 40), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        side = px(16) - 1
        painter.drawEllipse(QRectF(self._x(self.value()) - side / 2, (self.height() - side) / 2, side, side))
        painter.end()


class Segments(Choice):
    """Small segments on one track (``.icseg``) that share the whole width they are given."""

    def __init__(self, parent, choices, draw):
        super().__init__(parent, choices, draw, style='seg', height=BUTTON - 2 * px(2), expanding=True)

    def paintEvent(self, event):                # the track of the page tabs: no outline
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(look().input))
        painter.drawRoundedRect(QRectF(self.rect()), 8, 8)
        painter.end()


class TextAnimRow(AnimRow):
    """An applied one-click animation, as the 形状 card's row."""

    def __init__(self, parent, key, name, eases):
        super().__init__(parent, key, shown_name(name), eases)
        self.title = name
        self.ease.setProperty('fieldWidth', 'own')
        bind_text(self.close, '取消这个动画', property='toolTip')
        for part, widget in (('row', self), ('start', self.start), ('end', self.end), ('ease', self.ease), ('remove', self.close)):
            widget.setObjectName(f'video_text_anim_{part}_{key}')


class GlyphTile(QAbstractButton):
    """A small picture over its name (``.tt``): the text paths."""

    def __init__(self, parent, kind, text, draw, tip=''):
        super().__init__(parent)
        self.kind, self.draw = kind, draw
        bind_text(self, text)
        if tip:
            bind_text(self, tip, property='toolTip')
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFixedHeight(px(48))
        self.setMinimumWidth(px(40))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        c = look()
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect()).adjusted(.75, .75, -.75, -.75)
        hot = self.underMouse() and self.isEnabled()
        painter.setPen(QPen(QColor(c.g if on else c.bd2), 1.5 if on else 1.) if on or hot else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c.selected if on else c.input))
        painter.drawRoundedRect(box, px(9), px(9))
        if self.isDown():
            _hover(painter, box, px(9), c)
        font = font_px(self.font(), 11 * .9, True)
        height = QFontMetricsF(font).height()
        top = (self.height() - px(18) - px(1) - height) / 2
        self.draw(painter, QRectF((self.width() - px(18)) / 2, top, px(18), px(18)), self.kind, QColor(c.gh if on else c.tx))
        painter.setFont(font)
        painter.setPen(QColor(c.gh if on else c.tx2))
        painter.drawText(QRectF(0, top + px(19), self.width(), height), Qt.AlignmentFlag.AlignCenter, self.text())
        painter.end()


# ---------------------------------------------------------------- glyphs of the choices (24 × 24, as the draft's SVGs)
def _drawn(painter, box, strokes, ink, width=2.1):
    side = min(box.width(), box.height(), px(18))
    painter.save()
    painter.translate(box.center().x() - side / 2, box.center().y() - side / 2)
    painter.scale(side / 24, side / 24)
    painter.setPen(QPen(QColor(ink), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for stroke in strokes:
        painter.drawPath(stroke)
    painter.restore()


def _lines(*rows):
    found = []
    for row in rows:
        path = QPainterPath(QPointF(*row[0]))
        for point in row[1:]:
            path.lineTo(*point) if len(point) == 2 else path.cubicTo(*point)
        found.append(path)
    return found


def _round():
    path = QPainterPath()
    path.addEllipse(QRectF(4.5, 4.5, 15, 15))
    return [path]


ALIGN_GLYPHS = {'start': _lines([(4, 6), (20, 6)], [(4, 12), (14, 12)], [(4, 18), (17, 18)]),
                'center': _lines([(4, 6), (20, 6)], [(7, 12), (17, 12)], [(5.5, 18), (18.5, 18)]),
                'end': _lines([(4, 6), (20, 6)], [(10, 12), (20, 12)], [(7, 18), (20, 18)]),
                'justify': _lines([(4, 6), (20, 6)], [(4, 12), (20, 12)], [(4, 18), (20, 18)])}
VALIGN_GLYPHS = {'top': _lines([(4, 4), (20, 4)], [(9, 8), (15, 8), (15, 17), (9, 17), (9, 8)]),
                 'middle': _lines([(4, 12), (6, 12)], [(18, 12), (20, 12)], [(9, 7), (15, 7), (15, 17), (9, 17), (9, 7)]),
                 'bottom': _lines([(4, 20), (20, 20)], [(9, 7), (15, 7), (15, 16), (9, 16), (9, 7)])}
DIRECTION_GLYPHS = {'horizontal': _lines([(4, 7), (20, 7)], [(4, 12), (20, 12)], [(4, 17), (14, 17)], [(17.5, 14.5), (20, 17), (17.5, 19.5)]),
                    'vertical': _lines([(17, 4), (17, 20)], [(12, 4), (12, 20)], [(7, 4), (7, 14)], [(4.5, 17.5), (7, 20), (9.5, 17.5)])}
PATH_GLYPHS = {'line': _lines([(3, 12), (21, 12)]), 'arc': _lines([(3, 17), (8, 5, 16, 5, 21, 17)]), 'circle': _round(),
               'wave': _lines([(2, 13), (5.5, 4, 8.5, 4, 12, 13), (15.5, 22, 18.5, 22, 22, 13)]),
               'shape': _lines([(4, 18), (7, 6, 12, 6, 13.5, 12), (15, 18, 19, 17, 20, 6)])}
COVER_GLYPHS = {'square': _lines([(4, 18), (4, 7), (20, 7), (20, 18)]), 'ramp_up': _lines([(4, 18), (20, 6), (20, 18)]),
                'ramp_down': _lines([(4, 18), (4, 6), (20, 18)]), 'triangle': _lines([(4, 18), (12, 6), (20, 18)]),
                'round': _lines([(4, 18), (4, 10, 7, 6, 12, 6), (17, 6, 20, 10, 20, 18)]),
                'smooth': _lines([(4, 18), (9, 18, 9, 6, 12, 6), (15, 6, 15, 18, 20, 18)])}


def glyphs(table, turned=lambda: False):
    """The drawing function a ``Choice`` or ``GlyphTile`` wants, over a table of strokes; a quarter to the right
    while ``turned()``: what is at the left end of lines is at the top of columns."""
    def draw(painter, box, value, ink):
        painter.save()
        if turned():
            painter.translate(box.center())
            painter.rotate(90)
            painter.translate(-box.center())
        _drawn(painter, box, table[value], ink)
        painter.restore()
    return draw


def words(table):
    """As ``glyphs``, for choices that are short words."""
    def draw(painter, box, value, ink):
        painter.setPen(ink)
        painter.setFont(font_px(painter.font(), 12 * .9, True))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, as_label(table[value]))
    draw.table = table              # see fit_words
    return draw


def fit_words(root):
    """Room for the words of another language under ``root``: choices made of words grow to the longest of their
    own, and the labels of a column to the longest of the column (as painted, they do not ask for it)."""
    for choice in root.findChildren(Choice):
        table = getattr(next(iter(choice.buttons.values())).draw, 'table', None)
        if table is None:
            for button in choice.buttons.values() if choice.style_name == 'tiles' else ():
                button.setMinimumWidth(px(30))
            continue
        for value, button in choice.buttons.items():
            if not hasattr(button, 'least_width'):
                button.least_width = button.minimumWidth()
            need = QFontMetricsF(font_px(button.font(), 12 * .9, True)).horizontalAdvance(as_label(table[value])) + px(12)
            if choice.style_name == 'seg' and not isinstance(choice, Segments):
                button.setFixedWidth(max(button.least_width, round(need)))
            elif choice.style_name == 'seg':
                button.setMinimumWidth(max(button.least_width, round(need)))
            else:                       # tiles share the row: each needs only its own words
                button.setMinimumWidth(round(need))
    fit_labels(root)


def fit_labels(root):
    """The labels of each column under ``root`` as wide as the longest of them."""
    columns = {}
    for label in root.findChildren(Text):
        if not hasattr(label, 'least_width') and label.role == 'lab' and label.minimumWidth() == label.maximumWidth():
            label.least_width = label.minimumWidth()
        if hasattr(label, 'least_width'):
            columns.setdefault(label.least_width, []).append(label)
    for least, labels in columns.items():
        wide = max(least, *(label.sizeHint().width() for label in labels))
        for label in labels:
            label.setFixedWidth(wide)


def fit_grids(grids):
    """The small number grids of the 动画 page: three to a row, or two when the names of another language would be cut
    off (pairs that belong together stay side by side)."""
    for grid in grids:
        if not hasattr(grid, 'cells'):
            grid.cells = [(grid.itemAt(index).widget(), *grid.getItemPosition(index)) for index in range(grid.count())]
        fields = [widget for widget, *_place in grid.cells if isinstance(widget, Field)]
        pairs = max(field._name_width() for field in fields) > 36
        order = list(grid.cells)
        if pairs and len(order) > 6:            # x y opacity / width height rotation: opacity goes beside rotation
            order.insert(4, order.pop(2))
        for index, (widget, *place) in enumerate(order):
            grid.addWidget(widget, *((index // 2, index % 2, 1, 1) if pairs else place))
        grid.setColumnStretch(2, 0 if pairs else 1)
        grid.setHorizontalSpacing(px(5))


def retranslate(root):
    """Say the bound texts of the painted parts under ``root`` again: the app's pass over a window reaches Qt's
    own labels and buttons, these are plain widgets to it."""
    for widget in root.findChildren(QWidget):
        for name, (source, arguments) in tuple(getattr(widget, '_i18n_bindings', {}).items()):
            bind_text(widget, source, property=name, **arguments)


# ---------------------------------------------------------------- a gradient's colours
class GradientBar(QWidget):
    """The colours of a gradient on a bar (``.gbar``): drag a knob along it, click the bar for another colour,
    drag a knob down off the bar (or Delete) to take it away. Two always stay."""

    changed = Signal(object, bool)      # the stops, preview
    chosen = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stops, self.index = [[0., '#ffffff', 1.], [1., '#000000', 1.]], 0
        self._drag = None
        self.setFixedHeight(px(38))
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self, '点色条加一个颜色；拖色块改位置，往下拖走就删掉', property='toolTip')

    def show_stops(self, stops):
        if self._drag is None and stops != self.stops:
            self.stops = [list(stop) for stop in stops]
            self.index = min(self.index, len(self.stops) - 1)
            self.update()

    def _ends(self):
        return float(px(8)), float(self.width() - px(8))

    def _x(self, at):
        left, right = self._ends()
        return left + (right - left) * at

    def _at(self, x):
        left, right = self._ends()
        return min(1., max(0., (x - left) / max(1., right - left)))

    def _colour_at(self, at):
        rows = sorted(self.stops, key=lambda stop: stop[0])
        before = max((stop for stop in rows if stop[0] <= at), key=lambda stop: stop[0], default=rows[0])
        after = min((stop for stop in rows if stop[0] >= at), key=lambda stop: stop[0], default=rows[-1])
        share = (at - before[0]) / (after[0] - before[0]) if after[0] > before[0] else 0.
        one, two = QColor(before[1]), QColor(after[1])
        mixed = [one.red() + (two.red() - one.red()) * share, one.green() + (two.green() - one.green()) * share,
                 one.blue() + (two.blue() - one.blue()) * share]
        return QColor(*(round(value) for value in mixed)).name(), before[2] + (after[2] - before[2]) * share

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        x = event.position().x()
        near = [(abs(self._x(stop[0]) - x), index) for index, stop in enumerate(self.stops)]
        distance, index = min(near)
        if distance > px(9):
            from ..timeline.content_text import MAX_STOPS
            if len(self.stops) >= MAX_STOPS:
                return
            at = self._at(x)
            self.stops.append([at, *self._colour_at(at)])
            index = len(self.stops) - 1
        self.index = index
        self._drag = dict(index=index, moved=distance > px(9), gone=None)
        self.chosen.emit(index)
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return
        drag, spot = self._drag, event.position()
        away = spot.y() > self.height() + px(14) or spot.y() < -px(14)
        if away and drag['gone'] is None and len(self.stops) > 2:
            drag['gone'] = self.stops.pop(drag['index'])
            self.index = 0
        elif not away and drag['gone'] is not None:
            self.stops.append(drag['gone'])
            drag['index'] = self.index = len(self.stops) - 1
            drag['gone'] = None
        if drag['gone'] is None:
            self.stops[drag['index']][0] = round(self._at(spot.x()), 4)
        drag['moved'] = True
        self.changed.emit(self.value(), True)
        self.update()

    def value(self):
        return sorted(([*stop] for stop in self.stops), key=lambda stop: stop[0])

    def _settle(self):
        """The stops in their order, the chosen one still chosen."""
        chosen = self.stops[self.index] if self.index < len(self.stops) else None
        self.stops.sort(key=lambda stop: stop[0])
        self.index = next((index for index, stop in enumerate(self.stops) if stop is chosen), 0)

    def mouseReleaseEvent(self, event):
        drag, self._drag = self._drag, None
        self._settle()
        if drag is not None and drag['moved']:
            self.changed.emit(self.value(), False)
        self.chosen.emit(self.index)
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and len(self.stops) > 2:
            self.stops.pop(self.index)
            self.index = min(self.index, len(self.stops) - 1)
            self.changed.emit(self.value(), False)
            self.update()
            event.accept()
            return
        super().keyPressEvent(event)

    def set_colour(self, colour):
        self.stops[self.index][1] = QColor(colour).name()
        self.changed.emit(self.value(), False)
        self.update()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        left, right = self._ends()
        ramp = QLinearGradient(left, 0, right, 0)
        for at, colour, opacity in self.stops:
            tint = QColor(colour)
            tint.setAlphaF(opacity)
            ramp.setColorAt(at, tint)
        bar = QRectF(left, px(3), right - left, px(18))
        painter.setPen(QPen(QColor(255, 255, 255, 50), 1))
        painter.setBrush(ramp)
        painter.drawRoundedRect(bar, px(6), px(6))
        for index, (at, colour, _opacity) in enumerate(self.stops):
            side = px(15) if index == self.index else px(12)
            knob = QRectF(self._x(at) - side / 2, px(22) - side / 2 + px(2), side, side)
            painter.setPen(QPen(QColor(c.g if index == self.index else c.knob), 2.2))
            painter.setBrush(QColor(colour))
            painter.drawRoundedRect(knob, px(4), px(4))
        painter.end()


class PlainSlider(QWidget):
    """``name ——o—— value``: a number without keyframes and without a box (a variable axis of the font)."""

    moved = Signal(float, bool)         # value, preview

    def __init__(self, parent, text, low, high, value, decimals=0, unit=''):
        super().__init__(parent)
        self.low, self.step, self.unit = low, 10 ** -decimals, unit
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(px(8))
        self.caption = Text(text, 'lab', width=52)
        self.slider = RowSlider(self)
        self.slider.setRange(0, max(1, round((high - low) / self.step)))
        self.slider.setAccessibleName(tr(text))
        self.number = Text('', 'mono', width=44, align=Qt.AlignmentFlag.AlignRight)
        for widget, stretch in ((self.caption, 0), (self.slider, 1), (self.number, 0)):
            row.addWidget(widget, stretch)
        self.setFixedHeight(px(30))
        self.show_value(value)
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(lambda: self.moved.emit(self.value(), False))

    def value(self):
        return self.low + self.slider.value() * self.step

    def show_value(self, value):
        blocked = self.slider.blockSignals(True)
        self.slider.setValue(round((value - self.low) / self.step))
        self.slider.blockSignals(blocked)
        self.number.setText(f'{self.value():g}{self.unit}')
        self.slider.update()

    def _slid(self, _value):
        self.number.setText(f'{self.value():g}{self.unit}')
        self.moved.emit(self.value(), self.slider.isSliderDown())
