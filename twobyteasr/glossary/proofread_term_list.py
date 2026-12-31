"""The proofread page's list of terms, kept on Qt's side of the fence (2026-12-07).

Before, every term was a ``QListWidgetItem``: four Qt calls to build one and two to filter it.
Next to a running check the window's thread gets the interpreter only in short turns, so
11,600 terms froze the window 3.2 s on every typed letter and longer on opening (6 s in the
user's report). Even a plain Python pass over the terms took 0.5 s there, and a Python model
was asked for its row count twice per row on every layout.

So the terms' spellings sit in a ``QStringListModel`` behind a ``QSortFilterProxyModel``:
filtering, counting and laying out the rows never enter Python. A term itself is a small Python
object, looked up for the few rows on screen.

``item(row)``, ``count()`` and ``currentItem()`` keep the meaning they had on the list widget:
rows count every term, hidden ones included.

2026-12-10 (user: delete polluting terms easily): several terms can be selected
(``selected_items``), and terms worth a second look are marked (``set_marked``) and can be
shown alone (``show_marked_only``). A mark is one more line in the term's search string, so
showing only marked terms is still a filter on Qt's side.
"""
from __future__ import annotations

from PySide6.QtCore import (QEvent, QModelIndex, QRegularExpression, QSortFilterProxyModel, QStringListModel, Qt,
                            Signal)
from PySide6.QtWidgets import QAbstractItemView, QListView, QToolTip

from ..i18n import tr

RECORD = Qt.ItemDataRole.UserRole + 1
MARK = '\x01'       # never typed into the filter, never part of a spelling


class TermItem:
    __slots__ = ('record', 'fresh', 'spellings', '_needle', 'marked')

    def __init__(self, record, fresh, needle, marked=False):
        self.record, self.fresh, self._needle, self.marked = record, fresh, needle, marked
        # One string to search: a line per spelling, so a needle never matches across two.
        self.spellings = '\n'.join((record.canonical, *record.aliases)).casefold()

    def text(self):
        return self.record.canonical

    def key(self):
        return self.record.library_id, self.record.canonical

    def isHidden(self):
        return self._needle[0] not in self.spellings or (self._needle[1] and not self.marked)

    def toolTip(self):
        record = self.record
        return (tr("词库：{library}\n规范词：{canonical}\n别名：{aliases}", library=record.library_name,
                   canonical=record.canonical, aliases="、".join(record.aliases) or tr("无"))
                + ("\n" + tr("内置参考") if record.builtin else "")
                + ("\n" + tr("已停用：留在词库里，不再用来纠错") if not getattr(record, 'enabled', True) else ""))

    def data(self, role):
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.UserRole):
            return self.record.canonical
        return self.record if role == RECORD else None


class TermList(QListView):
    itemClicked = Signal(object)
    itemDoubleClicked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        # The needle (and whether only marked terms show) is shared with every item.
        self._items, self._needle, self._order = [], ['', False], {}
        self.reasons = {}                                   # (library id, canonical) -> reason texts
        self._source = QStringListModel(self)
        self._shown = QSortFilterProxyModel(self)
        self._shown.setSourceModel(self._source)
        self.setModel(self._shown)
        self.setUniformItemSizes(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.clicked.connect(lambda index: self.itemClicked.emit(self.item_at(index)))
        self.doubleClicked.connect(lambda index: self.itemDoubleClicked.emit(self.item_at(index)))

    def item_at(self, index):
        """The term of a row on screen (an index of the view's model)."""
        row = self._shown.mapToSource(index).row() if index.isValid() else -1
        return self._items[row] if 0 <= row < len(self._items) else None

    def count(self):
        return len(self._items)

    def item(self, row):
        return self._items[row] if 0 <= row < len(self._items) else None

    def currentItem(self):
        return self.item_at(self.currentIndex())

    def selected_items(self):
        """The selected terms that are shown, top to bottom."""
        model = self.selectionModel()
        rows = sorted(model.selectedRows(), key=lambda index: index.row()) if model is not None else ()
        return [item for item in map(self.item_at, rows) if item is not None and not item.isHidden()]

    def setCurrentItem(self, item):
        row = next((n for n, value in enumerate(self._items) if value is item), -1)
        index = self._shown.mapFromSource(self._source.index(row)) if row >= 0 else QModelIndex()
        if index.isValid():
            self.setCurrentIndex(index)
        else:
            self.selectionModel().clear()

    def setCurrentRow(self, row):
        self.setCurrentItem(self.item(row))

    def clear(self):
        self.set_terms((), ())

    def set_terms(self, records, fresh):
        """Replace the terms; the selected one stays selected when it is still there."""
        current = self.currentItem()
        keep = None if current is None else current.key()
        self._items = [TermItem(record, record.canonical in fresh, self._needle,
                                (record.library_id, record.canonical) in self.reasons) for record in records]
        self._order = {}
        self._publish(keep)

    def lead(self, hits):
        """The words this film needs first (``{canonical: times}``), the rest in the order of the libraries."""
        self._order = places = self._order or {item: place for place, item in enumerate(self._items)}
        ordered = sorted(self._items, key=lambda item: (-hits.get(item.record.canonical, 0), places[item]))
        if ordered != self._items:
            self._items = ordered
            self._publish()

    def _publish(self, keep=...):
        if keep is ...:
            current = self.currentItem()
            keep = None if current is None else current.key()
        self._source.setStringList([item.spellings + ('\n' + MARK if item.marked else '') for item in self._items])
        if keep is not None:
            self.setCurrentItem(next((item for item in self._items if item.key() == keep), None))

    def set_marked(self, reasons):
        """Mark the terms worth a second look: ``{(library id, canonical): [reason texts]}``.
        Returns how many listed terms are marked."""
        self.reasons = dict(reasons)
        changed = False
        for item in self._items:
            marked = item.key() in self.reasons
            if marked != item.marked:
                item.marked, changed = marked, True
        if changed:
            self._publish()
        self.viewport().update()
        return sum(item.marked for item in self._items)

    def show_marked_only(self, only):
        if bool(only) != self._needle[1]:
            self._needle[1] = bool(only)
            self._apply_filter()
        return self._shown.rowCount()

    def marked_only(self):
        return self._needle[1]

    def _apply_filter(self):
        needle = self._needle[0]
        if self._needle[1]:
            self._shown.setFilterRegularExpression(QRegularExpression(
                '(?=[\\s\\S]*' + MARK + ')[\\s\\S]*' + QRegularExpression.escape(needle)))
        else:
            self._shown.setFilterFixedString(needle)

    def filter(self, needle):
        """Show the terms with ``needle`` (case-folded) in a spelling; returns how many."""
        if needle != self._needle[0]:
            self._needle[0] = needle
            self._apply_filter()
        return self._shown.rowCount()

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            item = self.item_at(self.indexAt(event.pos()))
            if item is not None:
                reasons = self.reasons.get(item.key())
                text = item.toolTip() + ("\n" + tr("可疑：{reasons}", reasons="；".join(reasons)) if reasons else "")
                QToolTip.showText(event.globalPos(), text, self)
                return True
        return super().viewportEvent(event)
