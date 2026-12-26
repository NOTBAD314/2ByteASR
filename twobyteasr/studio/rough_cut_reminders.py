"""「先别剪」 in step ② of the 文稿粗剪: marked captions that belong to something the cut keeps (``rough_cut_guard``).

A row says where, which words and why. A click goes there; 「保留」 takes the marks off its captions, one undo step.
Nothing is changed unless the user clicks. The film is read once on a thread, and again after the captions change;
marking and unmarking only looks the marks up in what was read.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..design.elided_label import ElidedLabel
from ..i18n import tr
from . import rough_cut_guard as guard
from .background_job import BackgroundJob
from .chapter_plan_ai import clock

SHOWN = 4                    # more than this waits behind 「再看 N 处」
AGAIN_AFTER_MS = 600         # captions are often changed one after the other


class _Row(QFrame):
    clicked = Signal()

    def __init__(self, row, keep):
        super().__init__()
        self.setObjectName('roughCutRemindRow')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        line = QHBoxLayout(self)
        line.setContentsMargins(9, 6, 7, 6)
        line.setSpacing(8)
        words = QVBoxLayout()
        words.setSpacing(1)
        self.text = ElidedLabel(f'{clock(row.ms)}　{" / ".join(row.lines)}', mode=Qt.TextElideMode.ElideRight)
        self.text.setObjectName('roughCutRemindText')
        words.addWidget(self.text)
        self.why = QLabel(tr(guard.WHY[row.kind], time=clock(row.because_ms)))
        self.why.setObjectName('roughCutRemindWhy')
        self.why.setWordWrap(True)
        words.addWidget(self.why)
        line.addLayout(words, 1)
        self.keep = QPushButton(tr('保留'))
        self.keep.setObjectName('roughCutKeepBtn')
        self.keep.setCursor(Qt.CursorShape.PointingHandCursor)
        self.keep.setToolTip(tr('这 {n} 句不剪了（Ctrl+Z 撤销）', n=len(row.cue_ids)))
        self.keep.clicked.connect(keep)
        line.addWidget(self.keep, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setAccessibleName(f'{self.text.text()}，{self.why.text()}')

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)


class CutReminders(QWidget):
    jump_requested = Signal(str)             # the first caption of a row
    keep_requested = Signal(list)            # captions whose marks should go
    changed = Signal(int)                    # how many places are listed now

    def __init__(self, parent=None):
        super().__init__(parent)
        self._project = None                 # None: there is nothing to look at
        self._key = None                     # the project and the captions ``_result`` was read from
        self._result = None
        self._job = None
        self._all = False
        self.rows: list[guard.Reminder] = []
        self.row_widgets: list[_Row] = []
        self._again = QTimer(self, singleShot=True)
        self._again.timeout.connect(self._read)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(5)
        self.head = QWidget()
        head = QHBoxLayout(self.head)
        head.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel()
        self.title.setObjectName('roughCutRemindTitle')
        self.title.setWordWrap(True)
        head.addWidget(self.title, 1)
        self.keep_all = QPushButton(tr('都保留'))
        self.keep_all.setObjectName('roughCutKeepBtn')
        self.keep_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.keep_all.clicked.connect(lambda: self.keep_requested.emit([cue_id for row in self.rows for cue_id in row.cue_ids]))
        head.addWidget(self.keep_all)
        column.addWidget(self.head)
        self.note = QLabel()                 # before the rows: how far they can be trusted
        self.note.setObjectName('roughCutSeamText')
        self.note.setWordWrap(True)
        column.addWidget(self.note)
        self.list = QVBoxLayout()
        self.list.setSpacing(4)
        column.addLayout(self.list)
        self.more = QPushButton()
        self.more.setObjectName('roughCutMoreBtn')
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.clicked.connect(self._show_all)
        column.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        self.hide()

    # ------------------------------------------------------------------ when to look
    def refresh(self, project):
        """``project``: what is marked in it is about to be cut. None: nothing is, or nobody is looking."""
        if project is None:
            self._project = None
            self._again.stop()
            self._fill([], '')
            return
        if project is not self._project:
            self._all = False
        if self._key is not None and self._key[0] != project.project_id:
            self._key = self._result = None
        self._project = project
        captions = guard.Captions(project)
        if not captions.cues:
            self._fill([], '')
            return
        if self._result is not None:
            self._look(captions)
        if self._key is None or self._key[1] != captions.key:
            if self._result is None:
                self._fill([], tr('正在看前后文，找有没有剪断的目标和笑点…'))
            self._again.start(AGAIN_AFTER_MS if self._result is not None else 0)
        elif self._result is None:
            self._fill([], '')               # it could not be read: say nothing rather than 「没有发现」

    def _read(self):
        if self._job is not None or self._project is None:
            return                           # the running job looks again when it ends
        project, captions = self._project, guard.Captions(self._project)
        key = project.project_id, captions.key
        try:
            source = captions.source(project)
        except Exception:  # noqa: BLE001 - a reminder is no reason to stop the rough cut
            self._finished(key, 'failed', None)
            return
        self._job = BackgroundJob(self, lambda _cancelled, _report: guard.read(source),
                                  lambda kind, value: self._finished(key, kind, value), name='rough-cut-reminders')

    def _finished(self, key, kind, value):
        self._job = None
        self._key, self._result = key, value if kind == 'done' else None
        self.refresh(self._project)          # reads again when the project or its captions are others by now

    # ------------------------------------------------------------------ what is shown
    def _look(self, captions):
        rows = guard.reminders(self._result, captions.marked(self._project))
        if not guard.readable(self._result):
            note = (tr('字幕多数不是中文，只看了中文的部分。剪之前请自己看一遍。') if rows
                    else tr('字幕多数不是中文，没有检查有没有剪断目标和笑点。'))
        elif guard.poorly_read(self._result):
            note = (tr('规则看不太懂这些字幕：下面的可能是错的，也会漏掉很多。剪之前请自己看一遍。') if rows
                    else tr('规则看不太懂这些字幕，没法提醒，剪之前请自己看一遍。'))
        elif rows:
            note = tr('按规则看出来的，可能漏掉或看错。只提醒，不会自动改。')
        else:
            note = tr('没有发现剪断的目标或笑点。只按规则看，可能漏掉。')
        self._fill(rows, note)

    def _show_all(self):
        self._all = True
        self._fill(self.rows, self.note.text())

    def _fill(self, rows, note):
        focused = QApplication.focusWidget()
        focus = next((at for at, widget in enumerate(self.row_widgets) if focused is widget or focused is widget.keep), None)
        for widget in self.row_widgets:
            self.list.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self.rows, self.row_widgets = rows, []
        shown = rows if self._all or len(rows) <= SHOWN + 1 else rows[:SHOWN]
        for row in shown:
            widget = _Row(row, lambda _checked=False, ids=row.cue_ids: self.keep_requested.emit(list(ids)))
            widget.clicked.connect(lambda cue_id=row.cue_ids[0]: self.jump_requested.emit(cue_id))
            self.list.addWidget(widget)
            self.row_widgets.append(widget)
        self.head.setVisible(bool(rows))
        self.title.setText(tr('这 {n} 处先别剪', n=len(rows)))
        self.keep_all.setVisible(len(rows) > 1)
        self.more.setVisible(len(shown) < len(rows))
        self.more.setText(tr('再看 {n} 处', n=len(rows) - len(shown)))
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self.setVisible(bool(rows or note))
        if focus is not None and self.row_widgets:        # 「保留」 on one row goes on with the next
            self.row_widgets[min(focus, len(self.row_widgets) - 1)].setFocus()
        self.changed.emit(len(rows))
