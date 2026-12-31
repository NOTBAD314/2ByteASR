"""Virtual preview rows and the small, editable ordered rule list."""
from __future__ import annotations

from dataclasses import replace
from difflib import SequenceMatcher
from html import escape

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor

from ..i18n import tr
from .batch_edit_rules import KINDS
from .batch_edit_source import STATES
from .studio_text_tools import clock_ms

Role = Qt.ItemDataRole
Flags = Qt.ItemFlag


class RuleModel(QAbstractTableModel):
    edited = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.rules = []
        self.invalid = 0

    def set_rules(self, rules):
        self.beginResetModel()
        self.rules = list(rules)
        self.invalid = 0
        self.endResetModel()
        self.edited.emit()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rules)

    def columnCount(self, parent=QModelIndex()):
        return 3

    def headerData(self, section, orientation, role=Role.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Role.DisplayRole:
            return tr(('启用 / 顺序', '规则', '内容 · 双击编辑')[section])

    def flags(self, index):
        if not index.isValid():
            return Flags.NoItemFlags
        return super().flags(index) | (Flags.ItemIsUserCheckable if index.column() == 0 else Flags.NoItemFlags)

    def data(self, index, role=Role.DisplayRole):
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        rule = self.rules[row]
        if role == Role.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if rule.enabled else Qt.CheckState.Unchecked
        if role == Role.ForegroundRole:
            if self.invalid == row + 1:
                return QColor(self.parent().theme.danger)
            if not rule.enabled:
                return QColor(self.parent().theme.text_muted)
        if role in (Role.DisplayRole, Role.ToolTipRole):
            if col == 0:
                return str(row + 1)
            if col == 1:
                return tr(KINDS[rule.kind])
            if rule.kind in ('regex', 'literal', 'name'):
                return rule.find + ' → ' + (rule.replace or tr('〈删去〉'))
            if rule.kind == 'repeat':
                return rule.find + ' · ' + tr('只保留一次')
            return tr('整句')

    def setData(self, index, value, role=Role.EditRole):
        if role != Role.CheckStateRole or index.column() != 0 or not index.isValid():
            return False
        rule = self.rules[index.row()]
        self.rules[index.row()] = replace(rule, enabled=Qt.CheckState(value) == Qt.CheckState.Checked)
        self.dataChanged.emit(index, index.siblingAtColumn(2))
        self.edited.emit()
        return True

    def mark_invalid(self, number):
        old, self.invalid = self.invalid, number
        for key in (old, number):
            if 1 <= key <= len(self.rules):
                self.dataChanged.emit(self.index(key - 1, 0), self.index(key - 1, 2))


def _pairs(pairs, arrow):
    return '、'.join(f'#{a}{arrow}#{b}' for a, b in pairs)


def message(item):
    result = item.result
    if result.conflicts:
        return tr('冲突') + ' ' + _pairs(result.conflicts, ' / ')
    if result.reason:
        return tr(result.reason)
    if result.chains:
        return tr('连锁') + ' ' + _pairs(result.chains, ' → ')
    return '  '.join(f'#{i} ×{n}' if n > 1 else f'#{i}' for i, n in result.hits)


def _highlight(before, after, theme):
    """Escape caption markup. Bound the detailed diff for very long or repetitive rows."""
    def mark(s, changed, colour):
        s = escape(s).replace('\t', '⇥').replace('\r', '␍').replace('\n', '↵<br>')
        if changed:
            if not s.strip():
                s = s.replace(' ', '·').replace('　', '□')
            return f'<span style="color:{colour}; font-weight:700">{s}</span>'
        return s

    if max(len(before), len(after)) <= 600:
        spans = SequenceMatcher(None, before, after, autojunk=False).get_opcodes()
    else:
        start, end = 0, 0
        stop = min(len(before), len(after))
        while start < stop and before[start] == after[start]:
            start += 1
        while end < stop - start and before[-1-end] == after[-1-end]:
            end += 1
        a, b = len(before) - end, len(after) - end
        spans = [('equal', 0, start, 0, start), ('replace', start, a, start, b),
                 ('equal', a, len(before), b, len(after))]
    left, right = [], []
    for tag, i, j, k, l in spans:
        left.append(mark(before[i:j], tag != 'equal', theme.danger))
        right.append(mark(after[k:l], tag != 'equal', theme.accent_text))
    return ''.join(left), ''.join(right)


class ComparisonModel(QAbstractTableModel):
    checked = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.filter = 'all'
        self.bind(None)

    def bind(self, preview):
        self.beginResetModel()
        self.preview = preview
        self.groups = {'all': [], 'change': [], 'conflict': [], 'skip': []}
        self.endResetModel()

    def show_group(self, name):
        self.beginResetModel()
        self.filter = name
        self.endResetModel()

    def append(self, rows, items):
        first = len(rows)
        groups = {name: [] for name in self.groups}
        for i, item in enumerate(items, first):
            groups['all'].append(i)
            groups['change' if item.allowed else 'skip'].append(i)
            if item.result.conflicts or item.result.chains:
                groups['conflict'].append(i)
        added = len(groups[self.filter])
        if added:
            start = self.rowCount()
            self.beginInsertRows(QModelIndex(), start, start + added - 1)
        rows.extend(items)
        for key, indices in groups.items():
            self.groups[key].extend(indices)
        if added:
            self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.groups[self.filter])

    def columnCount(self, parent=QModelIndex()):
        return 4

    def headerData(self, section, orientation, role=Role.DisplayRole):
        if role == Role.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return tr(('采用 / 时间', '修改前', '修改后', '命中或跳过原因')[section])

    def item(self, index):
        return self.preview.rows[self.groups[self.filter][index.row()]]

    def flags(self, index):
        if not index.isValid():
            return Flags.NoItemFlags
        flags = Flags.ItemIsSelectable | Flags.ItemIsEnabled
        if index.column() == 0 and self.item(index).allowed and not self.preview.sample:
            flags |= Flags.ItemIsUserCheckable
        return flags

    def data(self, index, role=Role.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        item = self.item(index)
        line, result = item.line, item.result
        if role == Role.CheckStateRole and col == 0 and item.allowed and not self.preview.sample:
            excluded = self.groups[self.filter][index.row()] in self.preview.excluded
            return Qt.CheckState.Unchecked if excluded else Qt.CheckState.Checked
        if role == Role.ForegroundRole:
            theme = self.parent().theme
            if col == 3 and (result.conflicts or result.chains):
                return QColor(theme.warning)
            if not item.allowed:
                return QColor(theme.text_muted)
            if col == 2:
                return QColor(theme.accent_text)
        if role in (Role.DisplayRole, Role.ToolTipRole):
            if col == 0:
                return clock_ms(line.start_ms)
            if col == 3:
                return message(item)
            value = line.text if col == 1 else result.after if item.allowed else '—'
            # The detail pane holds the full text. Do not lay out 64k characters per paint.
            return value[:500].replace('\n', ' ↵ ') + ('…' if len(value) > 500 else '')

    def setData(self, index, value, role=Role.EditRole):
        if role != Role.CheckStateRole or not (self.flags(index) & Flags.ItemIsUserCheckable):
            return False
        self.preview.choose(self.groups[self.filter][index.row()], Qt.CheckState(value) == Qt.CheckState.Checked)
        self.dataChanged.emit(index, index, [Role.CheckStateRole])
        self.checked.emit()
        return True

    def choose_visible(self, include):
        if self.preview and not self.preview.sample and self.rowCount():
            for i in self.groups[self.filter]:
                self.preview.choose(i, include)
            self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount()-1, 0), [Role.CheckStateRole])
            self.checked.emit()

    def detail(self, index):
        if not self.preview or not index.isValid():
            return ''
        item = self.item(index)
        line, result = item.line, item.result
        theme = self.parent().theme
        title = ' · '.join((clock_ms(line.start_ms) + ' – ' + clock_ms(line.end_ms),
                            self.preview.source.names.get(line.speaker, line.speaker),
                            tr('原文') if line.target.layer == 'original' else tr('译文'),
                            line.target.language or tr('未标注语言'), tr(STATES[line.state])))
        info = escape(title) + '　' + escape(message(item))
        if result.conflicts or result.chains or result.reason:
            info += '　' + ' '.join(f'#{k} ×{n}' for k, n in result.hits)
        before, after = _highlight(line.text, result.after, theme)
        return (f'<div style="color:{theme.text_secondary}">{info}</div>'
                f'<div style="white-space:pre-wrap">{tr("原句")}　{before}</div>'
                f'<div style="white-space:pre-wrap">{tr("改为")}　{after if item.allowed else tr("保留原句")}</div>')
