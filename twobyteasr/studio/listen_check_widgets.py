"""The parts of 智能听校 that are drawn: the item list, its rows, the strip under the picture.

The list is model / view with one painting delegate, never a widget per item: ten thousand
items cost what the visible rows cost. Colours, fonts and the pill / keycap / chip looks are
the workbench's own (theme definition, tray colours, the review strip's style rules).
"""
from __future__ import annotations

import html

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit,
                               QListView, QPushButton, QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from ..subtitle_rules import listen_candidates as candidates, listen_label_set as label_set
from ..timeline import listen_commands as commands
from .review_strip_widgets import ReviewPillButton

ROW_HEIGHT = 134
ITEM_ROLE = Qt.ItemDataRole.UserRole + 1
DECISION_ORDER = ('confirm_extra', 'keep_spoken', 'correct', 'move_prev', 'move_next', 'editing_choice', 'unsure', 'skip')
DECISION_SHORT = {'confirm_extra': '确认多字', 'keep_spoken': '确实有说', 'correct': '修改', 'move_prev': '移至前一句',
                  'move_next': '移至后一句', 'editing_choice': '剪辑需要', 'unsure': '不确定', 'skip': '跳过'}
DECISION_DONE = {'confirm_extra': '已确认多字', 'keep_spoken': '已确认有说', 'correct': '已修改', 'move_prev': '已移到前一句',
                 'move_next': '已移到后一句', 'editing_choice': '剪辑需要', 'unsure': '不确定', 'skip': '已跳过'}
DECISION_ICON = {'confirm_extra': 'fa5s.eraser', 'keep_spoken': 'fa5s.check', 'correct': 'fa5s.pen',
                 'move_prev': 'fa5s.arrow-up', 'move_next': 'fa5s.arrow-down', 'editing_choice': 'fa5s.cut',
                 'unsure': 'fa5s.question', 'skip': 'fa5s.forward'}
EDITOR_INTENTS = (('ASR_SUBSTITUTION', '说的是另一个字'), ('ASR_INSERTION', '没说，识别多写了'), ('ASR_DELETION', '说了，识别漏了'),
                  ('TERMINOLOGY', '术语写法'), ('NUMBER_FORMAT', '数字写法'), ('PUNCTUATION', '标点'),
                  ('CREATIVE_EDIT', '说了，但我不要'))
SCOPE_LABELS = (('suspect', '疑点'), ('line', '整句'), ('neighbours', '前后句'))
RATE_LABELS = ((1.0, '1.0×'), (0.75, '0.75×'), (0.5, '0.5×'))
STATE_FILTERS = ('done', 'open', 'skipped', 'learned', 'unlearned')    # behind 「更多」; the kinds are chips


def theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


def _blend(base, overlay, amount):
    from ..design.ui_theme import blend_hex
    return blend_hex(base, overlay, amount)


def _font(base, pixels, *, weight=None, mono=False):
    font = QFont(base)
    if mono:
        from ..design.typography import MONO_FONT_STACK
        font.setFamilies([name.strip(" '\"") for name in MONO_FONT_STACK.split(',') if name.strip()])
    font.setPixelSize(int(pixels))
    if weight is not None:
        font.setWeight(weight)
    return font


def stamp(ms):
    ms = max(0, int(ms or 0))
    return f'{ms//60000:02}:{ms % 60000/1000:04.1f}'


def suggestion_text(item):
    """What the program proposes, in a few words; '' when it proposes nothing."""
    suggestion = item.get('suggestion') or {}
    action, word = suggestion.get('action'), str(suggestion.get('text') or '')
    program = (item.get('evidence') or {}).get('action')
    if program == 'remove' or program == 'dedupe':
        return tr('已去掉，按「确实有说」放回') if _removed(item) else ''
    if program == 'move':
        return tr('已移到后一句，按「移至前一句」移回') if item.get('moved') else ''
    if action == 'remove' and word:
        return tr('建议去掉「{word}」', word=word)
    if action == 'move_next' and word:
        return tr('建议把「{word}」移到后一句', word=word)
    if action == 'move_prev' and word:
        return tr('建议把「{word}」移到前一句', word=word)
    if action == 'replace' and word:
        return tr('建议改成「{word}」', word=word)
    if action == 'insert' and word:
        return tr('建议补上「{word}」', word=word)
    return ''


def _removed(item):
    span = item.get('span')
    return bool(span is not None and span[0] == span[1])


def state_text(item):
    """(text, tone) for the right end of a row's first line; tone is ok / mute / accent / ''."""
    name = item.get('decision_name')
    if name:
        text = tr(DECISION_DONE.get(name, name))
        learn = item.get('learn')
        tail = (tr('已学习') if learn == 'learned' else tr('未学习') if learn == 'excluded'
                else tr('没核对原声，未学习') if learn == 'unheard' else '')
        return (f'{text} · {tail}' if tail else str(text)), ('mute' if name in ('skip', 'unsure') else 'ok')
    if (item.get('evidence') or {}).get('action') in ('remove', 'move', 'dedupe'):
        return str(tr('程序已改，待确认')), 'accent'
    return '', ''


class ListenListModel(QAbstractListModel):
    """Rows are indexes into the ranked items of one filter; the items are never copied."""

    repaint_wanted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = candidates.ListenItems()
        self.rows = []
        self.filter_key = 'top'

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def item(self, row):
        return self.items.items[self.rows[row]] if 0 <= row < len(self.rows) else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        item = self.item(index.row()) if index.isValid() else None
        if item is None:
            return None
        if role == ITEM_ROLE:
            return item
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return f"{stamp(item.get('time_ms'))} {label_set.kind_text(item)} {item.get('text') or ''}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(candidates.reason_text(item))
        return None

    def set_items(self, items, filter_key=None):
        self.beginResetModel()
        self.items = items
        self.filter_key = filter_key or self.filter_key
        self.rows = list(items.select(self.filter_key))
        self.endResetModel()

    def set_filter(self, key):
        """A filter is a snapshot: a row that was just decided stays where it is until the filter is chosen again."""
        self.beginResetModel()
        self.filter_key = key
        self.rows = list(self.items.select(key))
        self.endResetModel()

    def row_of(self, item_id):
        item = self.items.by_id.get(item_id)
        if item is None:
            return -1
        if getattr(self, '_positions_for', None) is not self.rows:
            place = {id(self.items.items[index]): row for row, index in enumerate(self.rows)}
            self._positions, self._positions_for = place, self.rows
        return self._positions.get(id(item), -1)

    def items_changed(self, item_ids):
        """These items read differently now. The rows are painted from the items themselves, so a
        repaint is all it takes; ``dataChanged`` made the list lay out all its rows again
        (55 ms per decision with ten thousand of them)."""
        if any(self.row_of(item_id) >= 0 for item_id in item_ids):
            self.repaint_wanted.emit()


class ListenDelegate(QStyledItemDelegate):
    """One row: time and kind, the line with the suspect characters marked, its neighbours, the proposal."""

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_HEIGHT)

    @staticmethod
    def _marked(painter, rect, text, span, font, colour, mark, mark_text, *, ghost=''):
        """Draw ``text`` on one line with ``span`` on a soft ground; a removed word shows as a struck ghost."""
        metrics = QFontMetricsF(font)
        painter.setFont(font)
        if span is None or not text and not ghost:
            painter.setPen(colour)
            painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             metrics.elidedText(text, Qt.TextElideMode.ElideRight, rect.width()))
            return
        start, end = max(0, span[0]), max(span[0], span[1])
        before, middle, after = text[:start], (text[start:end] or ghost), text[end:]
        width, pad = rect.width(), 3.0
        need = metrics.horizontalAdvance(middle)+2*pad
        room = max(0.0, width-need)
        if metrics.horizontalAdvance(before)+metrics.horizontalAdvance(after) > room:
            share = min(metrics.horizontalAdvance(after), max(room*0.35, room-metrics.horizontalAdvance(before)))
            after = metrics.elidedText(after, Qt.TextElideMode.ElideRight, share) if after else ''
            rest = max(0.0, room-metrics.horizontalAdvance(after))
            if metrics.horizontalAdvance(before) > rest:
                before = metrics.elidedText(before, Qt.TextElideMode.ElideLeft, rest)
        x, flags = rect.x(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.setPen(colour)
        painter.drawText(QRectF(x, rect.y(), width, rect.height()), flags, before)
        x += metrics.horizontalAdvance(before)
        box = QRectF(x, rect.y()+(rect.height()-metrics.height())/2-1, need, metrics.height()+2)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if end > start:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(mark)
            painter.drawRoundedRect(box, 5, 5)
            painter.setPen(mark_text)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, middle)
        else:                                               # the program took this word out: where it would go back
            pen = QPen(mark_text, 1, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 5, 5)
            struck = QFont(font)
            struck.setStrikeOut(True)
            painter.setFont(struck)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, middle)
            painter.setFont(font)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        x += need
        painter.setPen(colour)
        painter.drawText(QRectF(x, rect.y(), max(0.0, rect.right()-x), rect.height()), flags, after)

    def paint(self, painter, option, index):
        item = index.data(ITEM_ROLE)
        if item is None:
            return
        colours = theme()
        from ..design.tray_colours import tray_colours
        tray = tray_colours(colours)
        rect = QRect(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        card = QRectF(rect.adjusted(6, 3, -6, -3))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(tray.accent if selected else tray.card_line), 1.4 if selected else 1))
        painter.setBrush(QColor(tray.accent_wash if selected else tray.card))
        painter.drawRoundedRect(card.adjusted(.5, .5, -.5, -.5), 10, 10)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        inner = rect.adjusted(18, 11, -18, -11)
        ink, soft, mute = QColor(tray.ink), QColor(tray.ink_soft), QColor(tray.ink_mute)
        group = item.get('group')
        tone = QColor({'extra': colours.warning, 'missing': colours.accent, 'dispute': colours.danger}.get(group, colours.text_secondary))
        base = option.font
        # first line: time, kind, state
        y = inner.y()
        small = _font(base, 12, mono=True)
        painter.setFont(small)
        painter.setPen(mute)
        time_text = stamp(item.get('time_ms'))
        time_width = int(QFontMetricsF(small).horizontalAdvance(time_text))+2
        painter.drawText(QRect(inner.x(), y, time_width, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, time_text)
        tag_font = _font(base, 12, weight=QFont.Weight.DemiBold)
        label = str(tr(label_set.kind_text(item)))
        tag_width = int(QFontMetricsF(tag_font).horizontalAdvance(label))+16
        tag = QRectF(inner.x()+time_width+8, y+1, tag_width, 18)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_blend(tray.card, tone.name(), 0.16)))
        painter.drawRoundedRect(tag, 9, 9)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setFont(tag_font)
        painter.setPen(tone)
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)
        state, state_tone = state_text(item)
        if state:
            painter.setFont(_font(base, 12, weight=QFont.Weight.Medium))
            painter.setPen(QColor({'ok': colours.success, 'accent': tray.accent_text}.get(state_tone, tray.ink_mute)))
            left = int(tag.right())+8
            painter.drawText(QRect(left, y, inner.right()-left, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             QFontMetricsF(painter.font()).elidedText(state, Qt.TextElideMode.ElideLeft, inner.right()-left))
        # neighbours in a quieter tone, the line itself large
        quiet = _font(base, 13)
        y += 24
        moved = item.get('moved') if (item.get('evidence') or {}).get('action') == 'move' else None
        self._marked(painter, QRectF(inner.x(), y, inner.width(), 18), item.get('prev_text') or '', None, quiet, mute, None, None)
        y += 20
        line = _font(base, 17, weight=QFont.Weight.DemiBold)
        text = item.get('text') or ''
        if item.get('cue_id') is None:
            heard = str((item.get('suggestion') or {}).get('text') or '')
            text = str(tr('（这里没有字幕）')) if not heard else str(tr('（没有字幕）听到：{heard}', heard=heard))
            self._marked(painter, QRectF(inner.x(), y, inner.width(), 28), text, None, line, soft, None, None)
        else:
            span = item.get('span')
            ghost = str((item.get('suggestion') or {}).get('text') or '') if _removed(item) else ''
            self._marked(painter, QRectF(inner.x(), y, inner.width(), 28), text, span, line, ink,
                         QColor(_blend(tray.card, tone.name(), 0.22)), tone, ghost=ghost)
        y += 30
        self._marked(painter, QRectF(inner.x(), y, inner.width(), 18), item.get('next_text') or '',
                     moved.get('span') if moved else None, quiet, mute, QColor(_blend(tray.card, tray.accent, 0.18)),
                     QColor(tray.accent_text))
        # last line: what is proposed, and why
        y += 22
        proposal, reason = str(suggestion_text(item)), str(tr_reason(item))
        x = inner.x()
        if proposal:
            strong = _font(base, 13, weight=QFont.Weight.DemiBold)
            painter.setFont(strong)
            painter.setPen(QColor(tray.accent_text))
            width = min(inner.width(), int(QFontMetricsF(strong).horizontalAdvance(proposal))+2)
            painter.drawText(QRect(x, y, width, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             QFontMetricsF(strong).elidedText(proposal, Qt.TextElideMode.ElideRight, width))
            x += width+10
        if reason and inner.right()-x > 40:
            painter.setFont(quiet)
            painter.setPen(soft)
            painter.drawText(QRect(x, y, inner.right()-x, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             QFontMetricsF(quiet).elidedText(reason, Qt.TextElideMode.ElideRight, inner.right()-x))
        painter.restore()


def tr_reason(item, *, full=False):
    """The item's one short reason, translated through its template.

    A case of a label set says only its number: what the rules did with the word is the thing the
    person's answer will be compared with, so it is not shown before they answer. ``full`` (the
    details, opened on purpose) gives the whole sentence."""
    if item.get('label_case') and not full:
        return str(item['label_case'].get('id') or '')
    worded = candidates.reason_text(item)
    template, values = getattr(worded, 'template', None), getattr(worded, 'values', None)
    if template:
        try:
            return tr(template, **{key: _worded_value(value) for key, value in (values or {}).items()})
        except Exception:
            pass
    return str(worded)


def _worded_value(value):
    """A value that is itself a templated phrase (句尾, 句首) is translated too, not pasted in as written."""
    template = getattr(value, 'template', None)
    if template:
        try:
            return tr(template, **{key: _worded_value(inner) for key, inner in (getattr(value, 'values', None) or {}).items()})
        except Exception:
            pass
    return str(value)


class ListenListView(QListView):
    """The item list. Its keys are the ``studio.listen`` bindings and work only while it has the focus."""

    key_action = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('listenList')
        self.bindings = {}
        self.binding_source = None                      # () -> {portable key: action id}; the page's own bindings
        self.blocked = lambda: False
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setTabKeyNavigation(False)
        self.setItemDelegate(ListenDelegate(self))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, False)
        self.verticalScrollBar().setSingleStep(ROW_HEIGHT//4)
        self.setStyleSheet('QListView#listenList { background: transparent; border: 0; outline: 0; }')

    @staticmethod
    def sequence_of(event):
        from .shortcut_registry import normalize
        if event.key() == Qt.Key.Key_Backtab:
            return 'Shift+Tab'
        if event.key() in (Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_unknown):
            return ''
        return normalize(QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText))

    def bound(self):
        return self.binding_source() if self.binding_source is not None else self.bindings

    def owns_shortcut(self, sequence):
        """The workbench leaves the listen keys to this list while it has the focus."""
        return sequence in self.bound() and not self.blocked()

    def focusNextPrevChild(self, _next):
        return False                                       # Tab / Shift+Tab walk the items, not the widgets

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride and self.owns_shortcut(self.sequence_of(event)):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        sequence = self.sequence_of(event)
        action = self.bound().get(sequence) if sequence else None
        if action and not self.blocked():
            event.accept()
            if not event.isAutoRepeat() or action in ('listen.next', 'listen.previous'):
                self.key_action.emit(action)
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            self.key_action.emit('listen.play')
            return
        super().keyPressEvent(event)


class FlowLayout(QLayout):
    """Children left to right, wrapping; the strip must never hold the picture column wide."""

    def __init__(self, parent=None, *, spacing=6, line_spacing=6):
        super().__init__(parent)
        self._items, self._gap, self._line_gap = [], spacing, line_spacing
        self._filler, self._filler_minimum = None, 0
        self.setContentsMargins(0, 0, 0, 0)

    def set_filler(self, widget, minimum):
        """This child takes what is left of its line when that is at least ``minimum`` wide, else a line of its own."""
        self._filler, self._filler_minimum = widget, int(minimum)
        self.invalidate()

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._place(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._place(rect, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, rect, move):
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if self._filler is not None and item.widget() is self._filler:
                if x > rect.x() and rect.right()+1-x < self._filler_minimum:
                    x, y, line = rect.x(), y+line+self._line_gap, 0
                height = max(line, hint.height())
                if move:
                    item.setGeometry(QRect(x, y, max(1, rect.right()+1-x), height))
                x, line = rect.right()+1+self._gap, height
                continue
            if x > rect.x() and x+hint.width() > rect.right()+1:
                x, y, line = rect.x(), y+line+self._line_gap, 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width()+self._gap
            line = max(line, hint.height())
        return y+line-rect.y()


def chip(text, key=None):
    button = QPushButton()
    button.setObjectName('filterChip')
    button.setCheckable(True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    bind_text(button, text)
    if key is not None:
        button.setProperty('listenKey', key)
    return button


def capsule(pairs, *, name):
    """A small exclusive group in one frame, like the caption list's filter track."""
    frame = QFrame()
    frame.setObjectName('cueFilterTrack')
    frame.setProperty('listenGroup', name)
    row = QHBoxLayout(frame)
    row.setContentsMargins(3, 3, 3, 3)
    row.setSpacing(3)
    group = QButtonGroup(frame)
    group.setExclusive(True)
    buttons = {}
    for key, label in pairs:
        button = chip(label, key)
        group.addButton(button)
        row.addWidget(button)
        buttons[key] = button
    frame.group, frame.buttons = group, buttons
    frame.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    return frame


class WaveStrip(QWidget):
    """Peaks of the clip being heard, the suspect stretch on a soft ground, a thin playhead."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('listenWave')
        self.setFixedHeight(34)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.peaks, self.suspect, self.head = [], None, None

    def set_wave(self, data):
        self.peaks = list((data or {}).get('peaks') or ())
        self.suspect = (data or {}).get('suspect')
        self.head = None
        self.update()

    def set_head(self, fraction):
        self.head = None if fraction is None else max(0.0, min(1.0, float(fraction)))
        self.update()

    def paintEvent(self, _event):
        from ..design.tray_colours import tray_colours
        colours = theme()
        tray = tray_colours(colours)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        area = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(tray.capsule_line), 1))
        painter.setBrush(QColor(tray.capsule))
        painter.drawRoundedRect(area, 8, 8)
        inner = area.adjusted(6, 4, -6, -4)
        if self.suspect and self.peaks:
            low, high = self.suspect
            mark = QRectF(inner.x()+inner.width()*low, inner.y(), max(3.0, inner.width()*(high-low)), inner.height())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(_blend(tray.capsule, colours.warning, 0.34)))
            painter.drawRoundedRect(mark, 3, 3)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if self.peaks:
            painter.setPen(QPen(QColor(tray.ink_soft), 1))
            step = inner.width()/len(self.peaks)
            middle = inner.center().y()
            for index, peak in enumerate(self.peaks):
                half = max(.5, float(peak)*inner.height()/2)
                x = inner.x()+index*step+step/2
                painter.drawLine(int(x), int(middle-half), int(x), int(middle+half))
        if self.head is not None:
            painter.setPen(QPen(QColor(tray.accent), 2))
            x = int(inner.x()+inner.width()*self.head)
            painter.drawLine(x, int(inner.y()), x, int(inner.bottom()))
        painter.end()


class ListenPanel(QWidget):
    """The list side: filter chips, the virtual list, one quiet line with the position."""

    filter_chosen = Signal(str)
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('listenPanel')
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 9, 8, 8)                 # the caption list's own margins
        box.setSpacing(7)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName('sectionTitle')
        bind_text(self.title, '智能听校')
        head.addWidget(self.title)
        head.addStretch(1)
        self.back_button = QPushButton()
        self.back_button.setObjectName('filterChip')
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bind_text(self.back_button, '返回字幕列表')
        self.back_button.clicked.connect(self.back_requested.emit)
        head.addWidget(self.back_button)
        box.addLayout(head)
        chips = QWidget()
        flow = FlowLayout(chips, spacing=4, line_spacing=4)
        self.chips, self.labels, self.counts, self.filter_key = {}, dict(candidates.FILTERS), {}, None
        for key, label in candidates.FILTERS:
            if key in STATE_FILTERS:
                continue
            button = chip(label, key)
            button.clicked.connect(lambda _checked=False, value=key: self.pick(value))
            flow.addWidget(button)
            self.chips[key] = button
        # What was decided, skipped or learned: one button, so the list keeps its height.
        self.more = chip('更多')
        self.more.clicked.connect(self._show_more)
        flow.addWidget(self.more)
        box.addWidget(chips)
        self.listener_notice = QLabel()
        self.listener_notice.setObjectName('listenFooter')
        self.listener_notice.setWordWrap(True)
        self.listener_notice.hide()
        box.addWidget(self.listener_notice)
        self.model = ListenListModel(self)
        self.view = ListenListView(self)
        self.view.setModel(self.model)
        self.model.repaint_wanted.connect(self.view.viewport().update)
        box.addWidget(self.view, 1)
        self.empty = QLabel()
        self.empty.setObjectName('listenEmpty')
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bind_text(self.empty, '这一类里没有要听的地方')
        self.empty.hide()
        box.addWidget(self.empty, 1)
        self.footer = QLabel()
        self.footer.setObjectName('listenFooter')
        box.addWidget(self.footer)
        self.restyle()

    def restyle(self):
        colours = theme()
        self.setStyleSheet(
            f'QLabel#listenFooter {{ color: {colours.text_muted}; font-size: 12px; padding: 0 4px 2px 4px; }}'
            f'QLabel#listenEmpty {{ color: {colours.text_muted}; font-size: 14px; padding: 24px; }}')

    def refresh_theme_palette(self):
        """Called by the theme manager when the user picks another theme."""
        self.restyle()
        self.view.viewport().update()

    def pick(self, key):
        """The user chose this filter (a chip, or a line of 更多)."""
        self.filter_chosen.emit(key)

    def filter_text(self, key):
        return f'{tr(self.labels[key])} {int(self.counts.get(key, 0))}'

    def more_menu(self):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self)
        for key in STATE_FILTERS:
            action = menu.addAction(self.filter_text(key))
            action.setCheckable(True)
            action.setChecked(key == self.filter_key)
            action.setData(key)
            action.triggered.connect(lambda _checked=False, value=key: self.pick(value))
        return menu

    def _show_more(self):
        self._mark()                                        # the click toggled it; the filter decides
        self.more_menu().exec(self.more.mapToGlobal(QPoint(0, self.more.height()+4)))

    def _mark(self):
        for key, button in self.chips.items():
            button.setText(self.filter_text(key))
            button.setChecked(key == self.filter_key)
        chosen = self.filter_key in STATE_FILTERS
        self.more.setText(f'{self.filter_text(self.filter_key)} ▾' if chosen else f"{tr('更多')} ▾")
        self.more.setChecked(chosen)

    def show_counts(self, counts):
        self.counts = dict(counts)
        self._mark()

    def show_filter(self, key):
        self.filter_key = key
        self._mark()
        empty = not self.model.rows
        self.view.setVisible(not empty)
        self.empty.setVisible(empty)


class IntentEditor(QWidget):
    """Type what was said; the kind of edit is shown and can be changed before saving."""

    saved = Signal(str, str)            # text, edit intent
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('listenEditor')
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.input = QLineEdit()
        self.input.setObjectName('listenEditorInput')
        self.input.setMinimumHeight(36)
        bind_text(self.input, '写下实际说的话', property='placeholderText')
        self.input.installEventFilter(self)
        self.input.textChanged.connect(self._typed)
        top.addWidget(self.input, 1)
        self.save_button = ReviewPillButton('保存', 'fa5s.check', key='Enter', primary=True)
        self.save_button.clicked.connect(self.save)
        top.addWidget(self.save_button)
        self.cancel_button = ReviewPillButton('取消', None, key='Esc')
        self.cancel_button.clicked.connect(self.cancelled.emit)
        top.addWidget(self.cancel_button)
        box.addLayout(top)
        holder = QWidget()
        flow = FlowLayout(holder, spacing=4, line_spacing=4)
        self.caption = QLabel()
        self.caption.setObjectName('reviewLegendText')
        bind_text(self.caption, '这次修改是')
        flow.addWidget(self.caption)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.intents = {}
        for intent, label in EDITOR_INTENTS:
            button = chip(label, intent)
            button.clicked.connect(lambda _checked=False, value=intent: self._picked(value))
            self.group.addButton(button)
            flow.addWidget(button)
            self.intents[intent] = button
        self.caption.setMinimumHeight(button.sizeHint().height())
        # What saving will do, said beside the kinds when there is room, else on the next line.
        from ..design.elided_label import ElidedLabel
        self.hint = ElidedLabel('', mode=Qt.TextElideMode.ElideRight, minimum=40)
        self.hint.setObjectName('listenEditorHint')
        self.hint.setMinimumHeight(button.sizeHint().height())
        flow.addWidget(self.hint)
        flow.set_filler(self.hint, 320)
        box.addWidget(holder)
        self.original, self.terms, self._manual, self.fixed = '', (), False, None

    def open(self, original, *, prefill=None, select=None, terms=(), fixed=None):
        self.original, self.terms, self._manual, self.fixed = str(original or ''), tuple(terms), False, fixed
        self.input.blockSignals(True)
        self.input.setText(self.original if prefill is None else str(prefill))
        self.input.blockSignals(False)
        self._choose(fixed)
        for button in self.intents.values():
            button.setEnabled(fixed is None)
        self._typed(self.input.text())
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if select and select[1] > select[0]:
            self.input.setSelection(select[0], select[1]-select[0])
        else:
            self.input.selectAll() if prefill is not None else self.input.end(False)

    def intent(self):
        button = self.group.checkedButton()
        return button.property('listenKey') if button is not None else None

    def _choose(self, intent):
        self.group.setExclusive(False)
        for key, button in self.intents.items():
            button.setChecked(key == intent)
        self.group.setExclusive(True)

    def _picked(self, intent):
        self._manual = True
        self._choose(intent)
        self._say()

    def _typed(self, text):
        if self.fixed is not None:
            self._say()
            return
        if text == self.original and not self._manual:
            self._choose(None)
            self._say()
            return
        if not self._manual:
            found = commands.classify_intent(self.original, text, glossary_terms=self.terms)
            self._choices = found.get('choices') or ()
            self._choose(found.get('intent'))
        self._say()

    def _say(self):
        text, intent = self.input.text(), self.intent()
        if self.fixed is None and text == self.original:
            bind_text(self.hint, '改成实际说的话，再按 Enter 保存。')
        elif intent is None:
            bind_text(self.hint, '少掉的是重复或语气的字：是没说（识别多写了），还是说了但你不要？选一个再保存。')
        elif intent == 'CREATIVE_EDIT':
            bind_text(self.hint, '按剪辑改写保存：只改字幕，不会用来学习。')
        elif intent in ('NUMBER_FORMAT', 'PUNCTUATION'):
            bind_text(self.hint, '只是写法不同，不算听错：不会当作声音上的错误学习。')
        elif intent == 'TERMINOLOGY':
            bind_text(self.hint, '按术语写法保存：以后相同场合会作为建议出现。')
        else:
            bind_text(self.hint, '按识别错误保存：会记成一条确认过的样本。')
        self.hint.setProperty('tone', 'warn' if intent is None and text != self.original else '')
        self.hint.style().unpolish(self.hint)
        self.hint.style().polish(self.hint)

    def warn(self, text):
        """Why the save was refused, where the user is looking."""
        self.hint.setText(str(text or ''))
        self.hint.setProperty('tone', 'warn')
        self.hint.style().unpolish(self.hint)
        self.hint.style().polish(self.hint)

    def save(self):
        text, intent = self.input.text(), self.intent()
        if (self.fixed is None and text == self.original) or intent is None:
            self._say()
            return
        self.saved.emit(text, intent)

    def eventFilter(self, watched, event):
        if watched is self.input and event.type() == QEvent.Type.KeyPress and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            if event.key() == Qt.Key.Key_Escape:
                self.cancelled.emit()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.save()
                return True
        return super().eventFilter(watched, event)


def _rows(pairs):
    cells = ''.join(f'<tr><td style="padding:1px 14px 1px 0; white-space:nowrap;">{html.escape(str(name))}</td>'
                    f'<td style="padding:1px 0;">{value}</td></tr>' for name, value in pairs)
    return f'<table cellspacing="0" cellpadding="0">{cells}</table>'


def _number(value):
    if isinstance(value, bool):
        return str(tr('是')) if value else str(tr('否'))
    if isinstance(value, float):
        return f'{value:.3g}'
    return html.escape(str(value))


def detail_html(item):
    """Everything known about one item, only values that exist. No score is made up here."""
    evidence = item.get('evidence') or {}
    colours = theme()
    mono = 'font-family: Consolas, "Cascadia Mono", monospace;'
    pairs = []
    primary = evidence.get('primary') or {}
    if primary.get('text'):
        name = ' · '.join(str(v) for v in (primary.get('model'), primary.get('version')) if v)
        pairs.append((tr('主识别原文') + (f'（{name}）' if name else ''), html.escape(str(primary['text']))))
    if (evidence.get('program') or {}).get('before'):
        program = evidence['program']
        pairs.append((tr('程序改动'), html.escape(f"{program.get('before')} → {program.get('after')}")))
    if (evidence.get('firered') or {}).get('text'):
        pairs.append(('FireRed', html.escape(str(evidence['firered']['text']))))
    for other in evidence.get('others') or ():
        if other.get('text'):
            pairs.append((str(other.get('model') or tr('其他模型')), html.escape(str(other['text']))))
    words = [w for w in evidence.get('words') or () if w.get('start') is not None]
    if words:
        low, high = item['source_range']
        near = [w for w in words if w['end'] >= low-1.5 and w['start'] <= high+1.5][:14]
        cells = '  '.join(f"{html.escape(str(w.get('text')))} {w['start']:.2f}–{w['end']:.2f}" for w in near)
        source = primary.get('timing_source') or next((w.get('timing_source') for w in near if w.get('timing_source')), '')
        pairs.append((tr('词级时间') + (f'（{html.escape(str(source))}）' if source else ''), f'<span style="{mono}">{cells}</span>'))
    pairs.append((tr('声音位置'), f'<span style="{mono}">{item["source_range"][0]:.2f}–{item["source_range"][1]:.2f} s</span> '
                  + html.escape(str(tr('（识别素材的时间）') if item.get('clock') != 'timeline' else tr('（时间轴的时间）')))
                  + (html.escape(str(tr('，位置是估的'))) if evidence.get('range_basis') == 'estimated' else '')))
    vad = evidence.get('vad') or {}
    if vad:
        pairs.append((tr('人声检测'), f'<span style="{mono}">' + '  '.join(f'{html.escape(str(k))} {_number(v)}' for k, v in vad.items()) + '</span>'))
    for key, title in (('sound', tr('本地声音数值')), ('second', tr('第二个声音见证')), ('main', tr('本地识别在这里')),
                       ('recheck', tr('局部补听'))):
        value = evidence.get(key)
        if isinstance(value, dict) and value:
            pairs.append((title, f'<span style="{mono}">' + '  '.join(
                f'{html.escape(str(k))} {_number(v)}' for k, v in value.items() if not isinstance(v, (dict, list))) + '</span>'))
    if evidence.get('signs'):
        pairs.append((tr('文字上的迹象'), html.escape('、'.join(str(s) for s in evidence['signs']))))
    if evidence.get('policy') or evidence.get('action'):
        pairs.append((tr('句边字核对'), html.escape(' · '.join(str(v) for v in (evidence.get('policy'), evidence.get('action')) if v))))
    if evidence.get('merged'):
        pairs.append((tr('合并的提示'), html.escape('、'.join(str(tr(candidates.kind_label(k))) for k in evidence['merged']))))
    if item.get('label_case'):
        pairs.append((tr('现行规则当时的判断'), html.escape(str(tr_reason(item, full=True)))))
    learned = evidence.get('learned') or {}
    if learned:
        basis = '；'.join(str(b) for b in (*(learned.get('basis') or ()), *(learned.get('hints') or ())))
        parts = [html.escape(basis)] if basis else []
        if learned.get('protect'):
            parts.append(html.escape(str(tr('这个字你确认过确实有说，受保护'))))
        shadow = learned.get('shadow')
        if isinstance(shadow, dict) and shadow:
            parts.append(html.escape(str(tr('影子模型（只影响排序）：'))) + f'<span style="{mono}">' + '  '.join(
                f'{html.escape(str(k))} {_number(v)}' for k, v in shadow.items() if not isinstance(v, (dict, list))) + '</span>')
        if parts:
            pairs.append((tr('个人学习依据'), '<br>'.join(parts)))
    return (f'<div style="color:{colours.text_secondary}; font-size:12px;">{_rows(pairs)}</div>'
            if pairs else '')


class ListenStrip(QWidget):
    """Under the picture: what is being heard, the sound controls, the decisions, the folded details."""

    decided = Signal(str)
    language_changed = Signal()
    play_requested = Signal()
    exit_requested = Signal()
    scope_chosen = Signal(str)
    rate_chosen = Signal(float)
    loop_toggled = Signal(bool)
    options_requested = Signal()
    details_toggled = Signal(bool)

    def __init__(self, keys, parent=None):
        super().__init__(parent)
        self.setObjectName('listenStrip')
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(7)
        # what is being heard
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName('reviewIssueSummary')
        self.title.setProperty('tone', 'ok')
        bind_text(self.title, '智能听校')
        head.addWidget(self.title)
        from ..design.elided_label import ElidedLabel
        self.reason = ElidedLabel('', mode=Qt.TextElideMode.ElideRight, minimum=40)
        self.reason.setObjectName('reviewReason')
        head.addWidget(self.reason, 1)
        self.position = QLabel()
        self.position.setObjectName('reviewQueueCount')
        head.addWidget(self.position)
        self.apply_after_play = QPushButton()
        self.apply_after_play.setObjectName('reviewPill')
        self.apply_after_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_after_play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.apply_after_play.hide()
        head.addWidget(self.apply_after_play)
        self.trace_button = ReviewPillButton('追溯', None)
        head.addWidget(self.trace_button)
        self.details_button = ReviewPillButton('详情', 'fa5s.info-circle')
        self.details_button.setCheckable(True)
        self.details_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.details_button.toggled.connect(self.details_toggled.emit)
        head.addWidget(self.details_button)
        self.options_button = ReviewPillButton('选项', 'fa5s.sliders-h')
        self.options_button.clicked.connect(self.options_requested.emit)
        head.addWidget(self.options_button)
        self.exit_button = ReviewPillButton('退出听校', None, key=keys.get('listen.exit') or '—')
        self.exit_button.clicked.connect(self.exit_requested.emit)
        head.addWidget(self.exit_button)
        box.addLayout(head)
        # the sound
        sound = QHBoxLayout()
        sound.setSpacing(8)
        self.play_button = ReviewPillButton('听原声', 'fa5s.volume-up', key=keys.get('listen.play') or '—', primary=True)
        self.play_button.clicked.connect(self.play_requested.emit)
        sound.addWidget(self.play_button)
        self.scope_group = capsule(SCOPE_LABELS, name='scope')
        for key, button in self.scope_group.buttons.items():
            button.clicked.connect(lambda _checked=False, value=key: self.scope_chosen.emit(value))
        sound.addWidget(self.scope_group)
        self.rate_group = capsule(RATE_LABELS, name='rate')
        for key, button in self.rate_group.buttons.items():
            button.clicked.connect(lambda _checked=False, value=key: self.rate_chosen.emit(float(value)))
        sound.addWidget(self.rate_group)
        self.loop_group = capsule((('loop', '循环'),), name='loop')
        self.loop_group.group.setExclusive(False)
        self.loop_button = self.loop_group.buttons['loop']
        self.loop_button.clicked.connect(lambda checked=False: self.loop_toggled.emit(bool(checked)))
        sound.addWidget(self.loop_group)
        self.wave = WaveStrip()
        sound.addWidget(self.wave, 1)
        box.addLayout(sound)
        self.sound_note = QLabel()
        self.sound_note.setObjectName('listenSoundNote')
        self.sound_note.setWordWrap(True)
        box.addWidget(self.sound_note)
        # the decisions
        self.decisions = QWidget()
        flow = FlowLayout(self.decisions, spacing=8, line_spacing=6)
        self.buttons = {}
        for name in DECISION_ORDER:
            button = ReviewPillButton(DECISION_SHORT[name], DECISION_ICON[name], key=keys.get('listen.'+name) or '—')
            button.setProperty('listenDecision', name)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _checked=False, value=name: self.decided.emit(value))
            flow.addWidget(button)
            self.buttons[name] = button
        # One quiet line: what just happened, else what the personal learning holds. It takes the
        # rest of the last line of decisions when there is room, so the strip stays low.
        self.quiet = QWidget()
        self.quiet.setMinimumHeight(self.buttons['skip'].sizeHint().height())
        foot = QHBoxLayout(self.quiet)
        foot.setContentsMargins(6, 0, 2, 0)
        foot.setSpacing(8)
        self.message = ElidedLabel('', mode=Qt.TextElideMode.ElideRight, minimum=40)
        self.message.setObjectName('listenMessage')
        self.message.hide()
        foot.addWidget(self.message, 1)
        self.stats = ElidedLabel('', mode=Qt.TextElideMode.ElideRight, minimum=40)   # the counts come first
        self.stats.setObjectName('reviewLegendText')
        self.stats.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        foot.addWidget(self.stats, 1)
        flow.addWidget(self.quiet)
        flow.set_filler(self.quiet, 280)
        box.addWidget(self.decisions)
        self.editor = IntentEditor()
        self.editor.hide()
        box.addWidget(self.editor)
        self.details = QLabel()
        self.details.setObjectName('listenDetails')
        self.details.setTextFormat(Qt.TextFormat.RichText)
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.details_scroll = QScrollArea()
        self.details_scroll.setObjectName('listenDetailsScroll')
        self.details_scroll.setWidgetResizable(True)
        self.details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.details_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.details_scroll.setFixedHeight(118)
        self.details_scroll.setWidget(self.details)
        self.details_scroll.hide()
        box.addWidget(self.details_scroll)
        for control in (self.trace_button, self.play_button, self.options_button, self.exit_button, self.loop_button,
                        *self.scope_group.buttons.values(), *self.rate_group.buttons.values()):
            control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.restyle()

    def restyle(self):
        colours = theme()
        self.setStyleSheet(
            f'QLabel#listenSoundNote {{ color: {colours.text_muted}; font-size: 12px; padding: 0 2px; }}'
            f'QLabel#listenSoundNote[tone="warn"] {{ color: {colours.warning}; font-size: 13px; font-weight: 600; }}'
            f'QLabel#listenMessage {{ color: {colours.text_secondary}; font-size: 13px; padding: 0 2px; }}'
            f'QLabel#listenMessage[tone="warn"] {{ color: {colours.warning}; font-weight: 600; }}'
            f'QLabel#listenMessage[tone="ok"] {{ color: {colours.success}; }}'
            f'QLabel#listenEditorHint {{ color: {colours.text_muted}; font-size: 12px; padding: 0 2px; }}'
            f'QLabel#listenEditorHint[tone="warn"] {{ color: {colours.warning}; font-weight: 600; }}'
            f'QLineEdit#listenEditorInput {{ font-size: 17px; padding: 2px 10px; border-radius: 10px; }}'
            f'QScrollArea#listenDetailsScroll, QScrollArea#listenDetailsScroll > QWidget > QWidget {{ background: transparent; }}'
            f'QLabel#listenDetails {{ padding: 2px 4px; }}'
            f'QPushButton#reviewPill:disabled {{ color: {colours.disabled}; }}'
            f'QPushButton#reviewPill:checked {{ background: {colours.selected}; border-color: {colours.border_strong}; }}')

    def refresh_theme_palette(self):
        self.restyle()
        self.wave.update()

    def retranslate_ui(self):
        """The interface language changed with the mode open. Called before the app rewrites the
        bound texts, so the work waits one turn: the key caps are measured in their new words."""
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._after_language)

    def _after_language(self):
        try:
            for button in self.findChildren(ReviewPillButton):
                button._sync_key_space()                    # 空格 and Space are not the same width
            self.language_changed.emit()
        except RuntimeError:                                # the strip went away with its page
            pass

    def set_keys(self, keys):
        """The key caps follow the user's bindings; an unbound command shows a dash."""
        for name, button in self.buttons.items():
            button.set_key(keys.get('listen.'+name) or '—')
        self.play_button.set_key(keys.get('listen.play') or '—')
        self.exit_button.set_key(keys.get('listen.exit') or '—')

    @staticmethod
    def _tone(label, tone):
        if label.property('tone') != tone:
            label.setProperty('tone', tone)
            label.style().unpolish(label)
            label.style().polish(label)

    def say(self, text, tone=''):
        self.message.setText(str(text or ''))
        self.message.setToolTip(str(text or ''))
        self._tone(self.message, tone)
        self.message.setVisible(bool(text))
        self.stats.setVisible(not text)                     # one thing at a time on the quiet line

    def say_sound(self, text, tone=''):
        self.sound_note.setText(str(text or ''))
        self.sound_note.setVisible(bool(text))
        self._tone(self.sound_note, tone)

    def show_editor(self, shown):
        self.editor.setVisible(shown)
        self.decisions.setVisible(not shown)
