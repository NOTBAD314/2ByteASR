"""The two lists of the 动效 page's text view: the kinds on the left, the names with a sentence on the right."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetrics, QKeySequence, QPainter
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate

from .effects_list_card import star_icon, theme
from .effects_list_data import FAVOURITE, RECENT

ROW_HEIGHT, HEAD_HEIGHT, PLACE_HEIGHT = 24, 26, 26
ROLE = Qt.ItemDataRole.UserRole
STEPS = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1, Qt.Key.Key_PageUp: -10, Qt.Key.Key_PageDown: 10}


class _Walked(QListWidget):
    """A list that keeps its walking keys while it has the focus. Every other key stays the workbench's: Space plays, the
    side arrows step frames, so an effect can be looked at right after it was put on."""
    KEYS = frozenset({'Up', 'Down', 'PgUp', 'PgDown', 'Return', 'Enter'})

    def owns_shortcut(self, sequence):
        """Asked by the workbench before it runs a shortcut (``_dispatch_shortcut_sequence``)."""
        return sequence in self.KEYS

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride and self.owns_shortcut(
                QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)):
            event.accept()
            return True
        return super().event(event)


def _font(base, pixels, bold=False):
    font = QFont(base)
    font.setPixelSize(pixels)
    font.setBold(bold)
    return font


class _Painter(QStyledItemDelegate):
    def sizeHint(self, _option, index):
        return index.data(Qt.ItemDataRole.SizeHintRole)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw(painter, option, index, option.rect, theme())
        painter.restore()


# ------------------------------------------------------------------ the names

class _RowPainter(_Painter):
    def draw(self, painter, option, index, rect, t):
        view, row = self.parent(), index.data(ROLE)
        if row is None:
            self._heading(painter, option, index.data(ROLE + 1), rect, t)
            return
        if row.ident == view.open_ident:
            return                                        # the opened card stands here
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if hovered or option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.surface_elevated if hovered else t.surface))
            painter.drawRoundedRect(QRectF(rect).adjusted(2, 1, -2, -1), 6, 6)
        self._name(painter, option, view, row, rect, t)
        right = rect.right() - 8
        starred = view.source.prefs.is_favourite(row.card)
        if starred or hovered:
            painter.drawPixmap(right - 14, rect.center().y() - 6, star_icon(starred, 14))
        right -= 20
        if row.ident in view.applied:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.success))
            painter.drawEllipse(QRectF(right - 8, rect.center().y() - 2.5, 7, 7))
        right -= 12
        if not view.narrow:
            painter.setFont(_font(option.font, 12))
            painter.setPen(QColor(t.text_muted))
            left = rect.left() + view.name_width + 22
            says = QRect(left, rect.top(), right - left, rect.height())
            painter.drawText(says, Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(row.hint, Qt.TextElideMode.ElideRight, says.width()))

    @staticmethod
    def _heading(painter, option, told, rect, t):
        title, count = told
        font = _font(option.font, 13, True)
        painter.setFont(font)
        painter.setPen(QColor(t.accent_text))
        line = rect.adjusted(10, 0, -4, 0)
        painter.drawText(line, Qt.AlignmentFlag.AlignVCenter, title)
        painter.setFont(_font(option.font, 11))
        painter.setPen(QColor(t.text_muted))
        line.setLeft(line.left() + QFontMetrics(font).horizontalAdvance(title) + 8)
        painter.drawText(line, Qt.AlignmentFlag.AlignVCenter, str(count))

    @staticmethod
    def _name(painter, option, view, row, rect, t):
        """The name, with what the search matched on a tinted ground."""
        from .palette_match import marks
        painter.setFont(_font(option.font, 13))
        metrics = painter.fontMetrics()
        room = rect.width() - 52 if view.narrow else view.name_width + 4
        text = metrics.elidedText(row.name, Qt.TextElideMode.ElideRight, room)
        line = QRect(rect.left() + 10, rect.top(), room, rect.height())
        hit = {at for at in marks(row.name, view.marked) if at < len(text)} if view.marked else ()
        if hit:
            first, last = min(hit), max(hit) + 1
            left = line.left() + metrics.horizontalAdvance(text[:first])
            wide = metrics.horizontalAdvance(text[:last]) - metrics.horizontalAdvance(text[:first])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent_soft))
            painter.drawRoundedRect(QRectF(left - 2, rect.top() + 3, wide + 4, rect.height() - 6), 4, 4)
        painter.setPen(QColor(t.accent_text if hit else t.text))
        painter.drawText(line, Qt.AlignmentFlag.AlignVCenter, text)


class RowList(_Walked):
    """Headings and rows; the open row is as tall as ``card``, which moves with it."""

    opened = Signal(str)
    closed = Signal()
    used = Signal()
    starred = Signal(object)

    def __init__(self, card, source):
        super().__init__()
        self.setObjectName('fxlRows')
        self.source, self.card = source, card
        self.open_ident, self.applied, self.marked = '', {}, ''
        self.name_width, self.narrow = 60, False
        self._star = None
        self.setItemDelegate(_RowPainter(self))
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)     # opening a row must not re-wrap it
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setDragEnabled(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        card.setParent(self.viewport())
        self.itemClicked.connect(self._open)              # when the button is let go: a drag opens nothing

    # ---- what is listed
    def fill(self, sections):
        """List ``sections``; answers the row that was open."""
        was = self.open_ident
        self.blockSignals(True)
        self.close_item()
        self.clear()
        for title, rows in sections:
            head = QListWidgetItem()
            head.setFlags(Qt.ItemFlag.NoItemFlags)
            head.setData(ROLE + 1, (title, len(rows)))
            head.setData(Qt.ItemDataRole.AccessibleTextRole, f'{title} {len(rows)}')
            head.setSizeHint(QSize(10, HEAD_HEIGHT))
            self.addItem(head)
            for row in rows:
                item = QListWidgetItem()
                item.setData(ROLE, row)
                item.setData(Qt.ItemDataRole.AccessibleTextRole, row.name)
                item.setData(Qt.ItemDataRole.AccessibleDescriptionRole, row.hint)
                item.setSizeHint(QSize(10, ROW_HEIGHT))
                self.addItem(item)
        self.blockSignals(False)
        self.measure()
        return was

    def rows(self):
        return [row for at in range(self.count()) if (row := self.item(at).data(ROLE)) is not None]

    def measure(self):
        metrics = QFontMetrics(_font(self.font(), 13))
        widest = max((metrics.horizontalAdvance(row.name) for row in self.rows()), default=60)
        self.name_width = min(widest, round(self.viewport().width() * .44))

    def item_of(self, ident):
        return next((item for at in range(self.count()) if (item := self.item(at)).data(ROLE) is not None
                     and item.data(ROLE).ident == ident), None)

    # ---- the open row
    def _open(self, item):
        row = item.data(ROLE)
        if row is not None and row.ident != self.open_ident:
            self.opened.emit(row.ident)

    def _open_height(self):
        return QSize(10, self.card.fit(self.viewport().width() - 4) + 4)

    def open_item(self, ident):
        """Give ``ident`` the card's height. It stays where it was on the screen though another row closes above it."""
        item = self.item_of(ident)
        if item is None:
            return False
        bar, top = self.verticalScrollBar(), self.visualItemRect(item).top()
        self.blockSignals(True)
        self.close_item()
        self.open_ident = ident
        item.setSizeHint(self._open_height())
        self.setCurrentItem(item)
        self.blockSignals(False)
        self.doItemsLayout()
        bar.setValue(bar.value() + self.visualItemRect(item).top() - top)
        box, tall = self.visualItemRect(item), self.viewport().height()
        if box.bottom() > tall:                           # all of it in view when it fits
            bar.setValue(bar.value() + min(box.bottom() - tall + 4, box.top()))
        elif box.top() < 0:
            bar.setValue(bar.value() + box.top())
        self.place()
        self.card.show()
        self.viewport().update()
        return True

    def close_item(self):
        item = self.item_of(self.open_ident) if self.open_ident else None
        if item is not None:
            item.setSizeHint(QSize(10, ROW_HEIGHT))
        self.open_ident = ''
        self.card.hide()

    def refit(self):
        """The card's own height changed, or the list's width did."""
        item = self.item_of(self.open_ident) if self.open_ident else None
        if item is not None:
            item.setSizeHint(self._open_height())
            self.doItemsLayout()
            self.place()

    def place(self):
        item = self.item_of(self.open_ident) if self.open_ident else None
        if item is not None:
            self.card.setGeometry(self.visualItemRect(item).adjusted(2, 2, -2, -2))

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.place()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.measure()
        self.refit()

    # ---- mouse
    def _on_star(self, point):
        item = self.itemAt(point)
        row = item.data(ROLE) if item is not None else None
        return row if row is not None and point.x() >= self.viewport().width() - 26 else None

    def mousePressEvent(self, event):
        self._star = self._on_star(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else None
        if self._star is not None:
            self.starred.emit(self._star)
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._star is None:
            super().mouseReleaseEvent(event)
        self._star = None

    def mouseDoubleClickEvent(self, event):
        # The first click opened a row and may have moved the others: the second one is about that row.
        if event.button() == Qt.MouseButton.LeftButton and self.open_ident and \
                self._on_star(event.position().toPoint()) is None:
            self.used.emit()

    def startDrag(self, _actions):
        from .palette_drop import mime_for
        item = self.currentItem()
        row = item.data(ROLE) if item is not None else None
        mime = mime_for(row.ident) if row else None
        if mime is None:
            return
        drag = QDrag(self)
        drag.setMimeData(mime)
        from ..system.qt_threads import native_action
        native_action(self, lambda: drag.exec(Qt.DropAction.CopyAction))

    # ---- keys
    def owns_shortcut(self, sequence):
        return super().owns_shortcut(sequence) or sequence == 'Esc' and bool(self.open_ident)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.open_ident:
            self.used.emit()
        elif key == Qt.Key.Key_Escape and self.open_ident:
            self.closed.emit()
        elif key in STEPS:
            self._walk(STEPS[key])
        else:
            event.ignore()                                # letters stay the workbench's shortcuts

    def _walk(self, step):
        """The row ``step`` further on. Qt's own walk goes by where rows stand, and the open one is ten rows tall."""
        rows = self.rows()
        idents = [row.ident for row in rows]
        here = self.currentItem()
        here = here.data(ROLE) if here is not None else None
        at = idents.index(here.ident) if here is not None and here.ident in idents else -1
        if rows:
            self.opened.emit(idents[max(0, min(len(rows) - 1, at + step))])


# ------------------------------------------------------------------ the kinds

class _PlacePainter(_Painter):
    def draw(self, painter, option, index, rect, t):
        place, view = index.data(ROLE), self.parent()
        if place is None:
            painter.setPen(QColor(t.border))
            painter.drawLine(rect.left() + 10, rect.center().y(), rect.right() - 8, rect.center().y())
            return
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        if chosen or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent_soft if chosen else t.surface))
            painter.drawRoundedRect(QRectF(rect).adjusted(5, 1, -4, -1), 7, 7)
        line = rect.adjusted(12 + 9 * place.level, 0, -10, 0)
        if place.key in (FAVOURITE, RECENT) and not view.narrow:
            import qtawesome as qta
            icon = qta.icon('fa5s.star' if place.key == FAVOURITE else 'fa5s.clock', color=t.accent_text if chosen else t.text_muted)
            painter.drawPixmap(line.left(), rect.center().y() - 6, icon.pixmap(12, 12))
            line.setLeft(line.left() + 18)
        if not view.narrow:
            painter.setFont(_font(option.font, 11))
            painter.setPen(QColor(t.accent_text if chosen else t.text_muted))
            painter.drawText(line, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, str(place.count))
            line.setRight(line.right() - 22)
        painter.setFont(_font(option.font, 13, place.strong or chosen))
        painter.setPen(QColor(t.accent_text if chosen else t.text if place.strong else t.text_secondary))
        painter.drawText(line, Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(place.title, Qt.TextElideMode.ElideRight, line.width()))
        if place.key in view.holding:                     # what the selection has is in here
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.success))
            painter.drawEllipse(QRectF(rect.left() + 5 + 9 * place.level, rect.center().y() - 2, 5, 5))


class PlaceList(_Walked):
    to_rows = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName('fxlPlaces')
        self.narrow, self.holding = False, set()
        self.setItemDelegate(_PlacePainter(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def fill(self, places, chosen):
        self.blockSignals(True)
        self.clear()
        for place in places:
            item = QListWidgetItem()
            item.setData(ROLE, place)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, f'{place.title} {place.count}')
            item.setToolTip(place.title)
            item.setSizeHint(QSize(10, PLACE_HEIGHT))
            self.addItem(item)
            if place.key == chosen:
                self.setCurrentItem(item)
            if place.key == RECENT:
                line = QListWidgetItem()
                line.setFlags(Qt.ItemFlag.NoItemFlags)
                line.setSizeHint(QSize(10, 11))
                self.addItem(line)
        self.blockSignals(False)

    def needed(self):
        """The width its longest name asks for."""
        metrics, wide = QFontMetrics(_font(self.font(), 13, True)), 0
        for at in range(self.count()):
            if (place := self.item(at).data(ROLE)) is not None:
                icon = 18 if place.key in (FAVOURITE, RECENT) and not self.narrow else 0
                wide = max(wide, metrics.horizontalAdvance(place.title) + 9 * place.level + icon)
        return wide + 26 + (0 if self.narrow else 24)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.to_rows.emit()
        elif event.key() in STEPS:
            super().keyPressEvent(event)
        else:
            event.ignore()


__all__ = ['PlaceList', 'ROLE', 'RowList']
