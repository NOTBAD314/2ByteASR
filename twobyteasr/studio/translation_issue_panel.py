"""The captions a translation did not finish: a list, the one being looked at, and what can be done with it.

One panel holds the failed captions, a second one the finished captions whose numbers could not be judged.
A panel knows caption ids, never list positions: the list changes under it when a caption is fixed. It only
shows rows and says which button was pressed; the dialog owns every change to the project.
"""
from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QLabel, QListView, QPushButton,
                               QSizePolicy, QStyle, QStyledItemDelegate, QVBoxLayout)

from ..design.elided_label import ElidedLabel
from ..design.themed_icons import colored_icon
from ..i18n import bind_text, tr, user_text


def clock(milliseconds: int) -> str:
    seconds = max(0, int(milliseconds)) // 1000
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


class IssueRows(QAbstractListModel):
    """``rows``: the core's failure rows, each with ``number`` / ``start_ms`` / ``speaker`` added by the dialog."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows: list[dict] = []
        self.index_of: dict[str, int] = {}

    def set_rows(self, rows) -> None:
        self.beginResetModel()
        self.rows = list(rows)
        self.index_of = {row['id']: index for index, row in enumerate(self.rows)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802 - Qt override
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return row
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return f"#{row['number']} {clock(row['start_ms'])} {tr(row['title'])} {row['source']}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return row['source']
        return None


class IssueDelegate(QStyledItemDelegate):
    HEIGHT = 30

    def __init__(self, theme, tone: str, parent=None) -> None:
        super().__init__(parent)
        self._theme, self._tone = theme, tone

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt override
        return QSize(120, self.HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:
        row, t = index.data(Qt.ItemDataRole.UserRole), self._theme
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(option.rect).adjusted(4, 1, -4, -1)
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        if chosen or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.selected if chosen else t.panel))
            painter.drawRoundedRect(area, 8, 8)
        metrics = QFontMetrics(option.font)
        painter.setFont(option.font)
        x, right = area.left() + 8, area.right() - 8
        texts = ((f"#{row['number']}", t.text, 8), (clock(row['start_ms']), t.text_muted, 10),
                 (str(tr(row['title'])), t.danger if self._tone == 'failed' else t.warning, 12),
                 (row['source'], t.text_secondary, 0))
        for text, colour, gap in texts:
            room = right - x
            if room <= 12:
                break
            shown = metrics.elidedText(' '.join(text.split()), Qt.TextElideMode.ElideRight, int(room))
            painter.setPen(QColor(colour))
            painter.drawText(QRectF(x, area.top(), room, area.height()), Qt.AlignmentFlag.AlignVCenter, shown)
            x += metrics.horizontalAdvance(shown) + gap
        painter.restore()


class IssuePanel(QFrame):
    """``tone`` failed / review. ``opened`` is the id of the caption being looked at, '' when none is."""

    locate = Signal(str)
    retry = Signal(list)
    adopt = Signal(str)
    edit = Signal(str)
    recheck = Signal()
    keep = Signal(list)
    resized = Signal()

    SHOWN_ROWS = 4

    def __init__(self, theme, tone: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName('translationAlert')
        self.setProperty('tone', tone)
        self.tone, self._theme = tone, theme
        self.opened = ''
        self._next = 0          # where 下一条 goes; stays in place when the opened caption leaves the list
        failed = tone == 'failed'
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        # -- how many, and the way to them --
        top = QHBoxLayout()
        top.setSpacing(8)
        icon = QLabel()
        icon.setObjectName('translationAlertIcon')
        icon.setProperty('tone', tone)
        icon.setFixedSize(32, 32)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setPixmap(colored_icon('ph.warning-circle' if failed else 'ph.magnifying-glass', theme.surface).pixmap(18, 18))
        words = QVBoxLayout()
        words.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName('translationAlertTitle')
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.note = QLabel()
        self.note.setObjectName('translationAlertDetail')
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        words.addWidget(self.title)
        words.addWidget(self.note)
        self.locate_button = self._pill('定位', 'ph.crosshair')
        self.locate_button.clicked.connect(self.go_next)
        self.previous_button = self._pill('上一条', 'ph.caret-left')
        self.previous_button.clicked.connect(self.go_previous)
        self.position = QLabel()
        self.position.setObjectName('translationIssuePosition')
        self.position.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.next_button = self._pill('下一条', 'ph.caret-right')
        self.next_button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)      # the arrow after the words
        self.next_button.clicked.connect(self.go_next)
        top.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(words, 1)
        for widget in (self.locate_button, self.previous_button, self.position, self.next_button):
            top.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(top)

        # -- all of them; a long list scrolls inside --
        self.rows = IssueRows(self)
        self.list = QListView()
        self.list.setObjectName('translationIssueList')
        self.list.setModel(self.rows)
        self.list.setItemDelegate(IssueDelegate(theme, tone, self.list))
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        self.list.setFrameShape(QFrame.Shape.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        bind_text(self.list, '没翻成功的字幕' if failed else '待复核的字幕', property='accessibleName')
        self.list.clicked.connect(self._row_chosen)
        self.list.activated.connect(self._row_chosen)
        self.list.hide()
        outer.addWidget(self.list)

        # -- the one being looked at --
        self.detail = QFrame()
        self.detail.setObjectName('translationIssueDetail')
        box = QVBoxLayout(self.detail)
        box.setContentsMargins(14, 10, 14, 12)
        box.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.where = user_text(ElidedLabel(mode=Qt.TextElideMode.ElideRight))
        self.where.setObjectName('translationIssueWhere')
        self.where.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.again_button = QPushButton()
        self.again_button.setObjectName('translationLink')
        self.again_button.setProperty('side', 'right')
        self.again_button.setAutoDefault(False)
        self.again_button.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.again_button, '定位')
        bind_text(self.again_button, '在列表、时间轴和画面里回到这一条', property='toolTip')
        self.again_button.clicked.connect(lambda: self.opened and self.locate.emit(self.opened))
        head.addWidget(self.where, 1)
        head.addWidget(self.again_button)
        box.addLayout(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self.fields: dict[str, tuple[QLabel, QLabel]] = {}
        for index, (key, words_) in enumerate((('source', '原文'), ('candidate', '模型给的译文'),
                                               ('kept', '现在的译文'), ('verdict', '判断'))):
            name, value = QLabel(), QLabel()
            name.setObjectName('translationIssueField')
            bind_text(name, words_)
            value.setObjectName('translationIssueVerdict' if key == 'verdict' else 'translationIssueText')
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setWordWrap(True)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            if key != 'verdict':
                user_text(value)
            grid.addWidget(name, index, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            grid.addWidget(value, index, 1)
            self.fields[key] = (name, value)
        self.fields['verdict'][1].setProperty('tone', tone)
        box.addLayout(grid)
        acts = QHBoxLayout()
        acts.setSpacing(8)
        self.adopt_button = self._pill('采用这个译文' if failed else '确认没问题')
        self.adopt_button.clicked.connect(lambda: self.opened and self.adopt.emit(self.opened))
        self.edit_button = self._pill('手动修改')
        self.edit_button.clicked.connect(lambda: self.opened and self.edit.emit(self.opened))
        self.retry_button = self._pill('重试这一条')
        self.retry_button.clicked.connect(lambda: self.opened and self.retry.emit([self.opened]))
        self.retry_button.setVisible(failed)
        self.keep_button = self._pill('保留现在的译文')
        bind_text(self.keep_button, '不重新翻译，也不再算失败；可以撤销', property='toolTip')
        self.keep_button.clicked.connect(lambda: self.opened and self.keep.emit([self.opened]))
        for button in (self.adopt_button, self.keep_button, self.edit_button, self.retry_button):
            acts.addWidget(button)
        acts.addStretch(1)
        box.addLayout(acts)
        self.detail.hide()
        outer.addWidget(self.detail)

        # -- one line of news, then the commands for the whole list --
        self.message = QLabel()
        self.message.setObjectName('translationAlertDetail')
        self.message.setWordWrap(True)
        self.message.hide()
        outer.addWidget(self.message)
        self.links = QHBoxLayout()
        self.links.setSpacing(8)
        self.list_button = self._link(lambda: self.show_list(self.list.isHidden()))
        self.retry_all_button = self._link(lambda: self.retry.emit([row['id'] for row in self.rows.rows]))
        bind_text(self.retry_all_button, '重试全部失败')
        bind_text(self.retry_all_button, '只发送这些没翻成功的字幕', property='toolTip')
        self.keep_all_button = self._link(lambda: self.keep.emit([row['id'] for row in self.rows.rows if row.get('keepable')]))
        bind_text(self.keep_all_button, '全部保留现在的译文')
        bind_text(self.keep_all_button, '不重新翻译，也不再算失败；可以撤销', property='toolTip')
        self.recheck_button = self._link(self.recheck.emit)
        bind_text(self.recheck_button, '重新检查')
        bind_text(self.recheck_button, '用现在的规则再检查一遍留下的译文；不发请求，不花钱', property='toolTip')
        self.links.addStretch(1)
        outer.addLayout(self.links)
        self.hide()

    def _pill(self, text: str, icon: str = '') -> QPushButton:
        button = QPushButton()
        button.setObjectName('translationPillButton')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        bind_text(button, text)
        if icon:
            button.setIcon(colored_icon(icon, self._theme.text))
        return button

    def _link(self, action) -> QPushButton:
        button = QPushButton()
        button.setObjectName('translationLink')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: action())
        self.links.addWidget(button)
        return button

    # -- content -------------------------------------------------------------
    @property
    def ids(self) -> list[str]:
        return [row['id'] for row in self.rows.rows]

    def row(self, cue_id: str) -> dict | None:
        index = self.rows.index_of.get(str(cue_id))
        return None if index is None else self.rows.rows[index]

    def set_rows(self, rows) -> None:
        old, position = self.ids, self.rows.index_of.get(self.opened)
        self.rows.set_rows(rows)
        known = self.rows.index_of
        if self.opened not in known:
            if position is not None:       # fixed: 下一条 is the first one after it that is still open
                follower = next((cue_id for cue_id in old[position + 1:] if cue_id in known), None)
                self._next = known.get(follower, 0)
            self.opened = ''
        if not rows:
            self._next = 0
        elif not self.opened:
            self._next %= len(rows)
        self._show()

    def say(self, text: str = '', **values) -> None:
        """One line under the list; '' takes it away."""
        self.message.setVisible(bool(text))
        if text:
            bind_text(self.message, text, **values)

    def show_list(self, shown: bool) -> None:
        self.list.setVisible(bool(shown) and len(self.rows.rows) > 1)
        self._show()
        self.resized.emit()

    def open(self, cue_id: str) -> None:
        """Show what went wrong with this caption (it has just been located)."""
        index = self.rows.index_of.get(str(cue_id))
        if index is None:
            return
        self.opened, self._next = str(cue_id), index
        if len(self.rows.rows) > 1:
            self.list.show()
        self._show()
        self.resized.emit()

    def go_next(self) -> None:
        rows = self.rows.rows
        if rows:
            step = 1 if self.opened else 0
            self.locate.emit(rows[(self._next + step) % len(rows)]['id'])

    def go_previous(self) -> None:
        rows = self.rows.rows
        if rows:
            self.locate.emit(rows[(self._next - 1) % len(rows)]['id'])

    def _row_chosen(self, index) -> None:
        if index.isValid():
            self.locate.emit(self.rows.rows[index.row()]['id'])

    def _show(self) -> None:
        rows, total = self.rows.rows, len(self.rows.rows)
        self.setVisible(bool(rows))
        self.note.setVisible(bool(rows) and self.list.isHidden() and not self.opened)
        self.locate_button.setVisible(bool(rows) and (total == 1 or not self.opened))
        for widget in (self.previous_button, self.position, self.next_button):
            widget.setVisible(total > 1 and bool(self.opened))
        self.detail.setVisible(bool(self.opened))
        self.list_button.setVisible(total > 1)
        self.retry_all_button.setVisible(self.tone == 'failed' and total > 1)
        self.keep_all_button.setVisible(self.tone == 'failed' and sum(bool(row.get('keepable')) for row in rows) > 1)
        self.recheck_button.setVisible(self.tone == 'failed' and any(row['candidate'] for row in rows))
        if not rows:
            self.list.hide()
            self.say()
            return
        if total == 1:
            self.list.hide()
            bind_text(self.locate_button, '定位')
        else:
            bind_text(self.locate_button, '定位下一条 {index}/{total}',
                      index=(self._next + (1 if self.opened else 0)) % total + 1, total=total)
        self.position.setText(f'{self._next + 1}/{total}')
        if self.list.isHidden():
            bind_text(self.list_button, '全部列出')
        else:
            bind_text(self.list_button, '收起列表')
            self.list.setFixedHeight(min(self.SHOWN_ROWS, total) * IssueDelegate.HEIGHT + 8)
        chosen = self.rows.index(self._next, 0) if self.opened else QModelIndex()
        self.list.setCurrentIndex(chosen)
        if chosen.isValid():
            self.list.scrollTo(chosen)
            self._show_detail(rows[self._next])

    def _show_detail(self, row: dict) -> None:
        self.where.setText(' · '.join(part for part in (f"#{row['number']}", clock(row['start_ms']), row['speaker']) if part))
        verdict, detail = str(tr(row['title'])), str(row['detail'] or '').strip()
        if detail:
            verdict = str(tr('{title}：{detail}', title=verdict, detail=str(tr(detail))))
        review = self.tone == 'review'
        values = dict(source=row['source'], candidate='' if review else row['candidate'],
                      kept=row['kept'] or (row['candidate'] if review else ''), verdict=verdict)
        for key, (name, value) in self.fields.items():
            text = str(values[key] or '')
            name.setVisible(bool(text))
            value.setVisible(bool(text))
            value.setText(text if len(text) <= 400 else text[:399] + '…')
        self.adopt_button.setVisible(review or bool(row['candidate']))
        self.keep_button.setVisible(not review and bool(row.get('keepable')))
