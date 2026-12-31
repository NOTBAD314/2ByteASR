"""「重点时刻」 of the 章节向导's step ①: what 本机分析 found, as a list to walk the film by.

A click (or Enter) on a row puts the picture and the workbench playhead there; the list narrows to one family
(目标和挑战, 对局, …) and marks the moment the playhead has reached. It only reads: nothing here changes a chapter.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout

from ..i18n import bind_text, tr
from . import chapter_content as content
from .chapter_plan_ai import clock


class _List(QListWidget):
    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()                  # Enter goes to the moment, not on to the window's buttons


class MomentList(QFrame):
    seek = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('cwMoments')
        self.rows: list[content.Moment] = []
        self.shown: list[content.Moment] = []
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        line = QHBoxLayout()
        title = QLabel()
        title.setObjectName('cwHeading')
        bind_text(title, '重点时刻')
        line.addWidget(title)
        hint = QLabel()
        hint.setObjectName('cwMuted')
        bind_text(hint, '点一条，画面跳过去')
        line.addWidget(hint, 1)
        self.family = QComboBox()
        self.family.setObjectName('chapter_wizard_moment_family')
        self.family.activated.connect(lambda _index: self._fill())
        line.addWidget(self.family)
        column.addLayout(line)
        self.list = _List()
        self.list.setObjectName('cwMomentList')
        self.list.setMinimumHeight(100)
        self.list.setUniformItemSizes(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(self._go)
        self.list.itemActivated.connect(self._go)
        column.addWidget(self.list, 1)

    def set_moments(self, rows):
        self.rows = list(rows)
        self.family.clear()
        self.family.addItem(tr('全部（{count}）', count=len(self.rows)), '')
        for key, label, _kinds in content.FAMILIES:
            count = sum(key in row.families for row in self.rows)
            if count:
                self.family.addItem(tr('{name}（{count}）', name=tr(label), count=count), key)
        self._fill()

    def _fill(self):
        family = self.family.currentData()
        self.shown = [row for row in self.rows if not family or family in row.families]
        self.list.clear()
        for row in self.shown:
            item = QListWidgetItem(f'{clock(row.ms)}　{" · ".join(map(tr, row.labels))}　{row.text}')
            item.setToolTip(tr('目标：{goal}', goal=row.goal) + '\n' + row.text if row.goal else row.text)
            self.list.addItem(item)

    def set_time(self, ms):
        """The last moment at or before ``ms`` is the current row. The list is not scrolled while it is in use."""
        index = content.moment_at(self.shown, ms)
        if index == self.list.currentRow():
            return
        self.list.setCurrentRow(index)

    def _go(self, item):
        self.seek.emit(self.shown[self.list.row(item)].ms)
