"""「先别剪」 in the cut list after checking context: marked captions that belong to something the cut keeps (``rough_cut_guard``).

A row says where, which words and why. A click goes there; 「保留」 takes the marks off its captions, one undo step.
Nothing is changed unless the user clicks. The film is read once on a thread, and again after the captions change;
marking and unmarking only looks the marks up in what was read.

That reading is by rules, on this computer. 「让 AI 看一遍…」 (``use_ai``) has the text AI read the film: it works out
what that would take (``ai_reading.quote``), asks (``AiReadingConsent``) and sends nothing before somebody agreed. An
AI reading stays in use while the captions are cut and corrected, and says how many it has not seen.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..design.elided_label import ElidedLabel
from ..i18n import tr
from . import ai_reading, rough_cut_guard as guard
from .ai_reading_consent import AiReadingConsent
from .background_job import BackgroundJob
from .chapter_plan_ai import clock

SHOWN = 4                    # more than this waits behind 「再看 N 处」
AGAIN_AFTER_MS = 600         # captions are often changed one after the other


def _reason(problem) -> str:
    """Why something failed, in a line."""
    text = ' '.join(tr(str(problem)).split())
    return text[:160] or type(problem).__name__


def _used(spent) -> str:
    """What a reading took, as far as the service said."""
    if not spent.tokens:
        return tr('用了 {n} 次请求', n=spent.requests)
    if spent.cost is None:
        return tr('用了 {n} 次请求、约 {tokens} token', n=spent.requests, tokens=f'{spent.tokens:,}')
    return tr('用了 {n} 次请求、约 {tokens} token，约 {cost}', n=spent.requests, tokens=f'{spent.tokens:,}', cost=ai_reading.money(spent.cost, spent.currency))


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
        self._settings = None                # returns the settings the text AI is chosen in; None: no AI here
        self._reading = None                 # the AI's reading of ``_reading_of``
        self._reading_of = None              # a project id; None: not looked for yet
        self._captions = None                # as they were at the last ``refresh``
        self._unseen = 0                     # how many of them the AI has not read; -1: too many, or it read none
        self._ai = None                      # the quote or the reading being made
        self._ai_of = None                   # for this project id
        self._sending = False                # it is the reading: 「停止」 stops it
        self._resting = False
        self.consent = None                  # the open question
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
        self.ask = QPushButton()
        self.ask.setObjectName('roughCutKeepBtn')
        self.ask.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ask.clicked.connect(self._ask_or_stop)
        self.ask.hide()
        column.addWidget(self.ask, 0, Qt.AlignmentFlag.AlignLeft)
        self.status = QLabel()               # what the AI is doing, or how it went
        self.status.setObjectName('roughCutNote')
        self.status.setWordWrap(True)
        self.status.hide()
        column.addWidget(self.status)
        self.hide()

    def use_ai(self, settings):
        """``settings()``: the settings of the program as they are when it is called."""
        self._settings = settings

    def rest(self, resting: bool):
        """No clicks on the marks while something else is changing them. A reading can still be stopped."""
        self._resting = resting
        for widget in (self.head, *self.row_widgets):
            widget.setEnabled(not resting)
        self._show_ask()

    # ------------------------------------------------------------------ when to look
    def refresh(self, project):
        """``project``: what is marked in it is about to be cut. None: nothing is, or nobody is looking."""
        if project is None:
            self._project = self._captions = None
            self._again.stop()
            self._fill([], '')
            return
        if project is not self._project:
            self._all = False
        if self._key is not None and self._key[0] != project.project_id:
            self._key = self._result = None
        if self._reading_of not in (None, project.project_id):
            self._reading = self._reading_of = None
            self._say('')
        if self._ai is not None and self._ai_of != project.project_id:
            self._ai.cancel()                # what it has is kept with its own project
        self._project = project
        captions = self._captions = guard.Captions(project)
        if not captions.cues:
            self._fill([], '')
            return
        self._unseen = self._reading.changed(captions) if self._reading is not None and self._reading.usable(captions) else -1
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
        from .rough_cut_lifetime import collect_retired
        collect_retired()
        project, captions = self._project, guard.Captions(self._project)
        key = project.project_id, captions.key
        try:
            source = captions.source(project)
        except Exception:  # noqa: BLE001 - a reminder is no reason to stop the rough cut
            self._finished(key, 'failed', None)
            return
        kept = self._reading_of != project.project_id       # look for what the AI read before, once
        self._job = BackgroundJob(self, lambda _cancelled, _report: (guard.read(source), ai_reading.load(key[0]) if kept else None),
                                  lambda kind, value: self._finished(key, kind, value, kept), name='rough-cut-reminders')

    def _finished(self, key, kind, value, kept=False):
        self._job = None
        self._key, self._result = key, value[0] if kind == 'done' else None
        if kept and kind == 'done' and self._reading_of != key[0] and self._project is not None and self._project.project_id == key[0]:
            self._reading, self._reading_of = value[1], key[0]
        self.refresh(self._project)          # reads again when the project or its captions are others by now

    # ------------------------------------------------------------------ 「让 AI 看一遍…」
    def _ask_or_stop(self):
        if self._sending:
            self._ai.cancel()
            self._say(tr('正在停止…'))
            self._show_ask()
            return
        project, captions = self._project, guard.Captions(self._project)
        try:                                 # the captions as they are at the click
            service, source = ai_reading.service_of(self._settings()), captions.source(project)
        except ai_reading.NoService as exc:
            self._say(tr(str(exc)), warn=True)
            return
        self._say(tr('正在算要发送多少…'))
        self._start(project, lambda _cancelled, _report: ai_reading.quote(source, captions.key, service), self._quoted)

    def _start(self, project, work, finished, *, sending=False):
        def over(kind, value):
            self._ai, self._sending = None, False
            finished(kind, value, project.project_id)
            self.refresh(self._project)
        self._ai_of, self._sending = project.project_id, sending
        self._ai = BackgroundJob(self, work, over, on_progress=self._progress, name='ai-reading')
        self._show_ask()

    def _here(self, project_id) -> bool:
        return self._project is not None and self._project.project_id == project_id

    def _quoted(self, kind, quote, project_id):
        if not self._here(project_id):
            self._say('')
        elif kind != 'done':
            self._say(tr('没能算出要发送多少，没有发送：{reason}', reason=_reason(quote)), warn=True)
        elif quote.ready is not None:
            self._reading, self._reading_of = quote.ready, project_id
            self._say(tr('这些字幕 AI 以前看过，直接用上次的结果，没有再花钱。'))
        else:
            self._say(tr('等你确认，还没有发送。'))
            self.consent = AiReadingConsent(quote, self.window(), untested=not guard.readable(self._result))
            self.consent.accepted.connect(lambda: self._send(quote, project_id))
            self.consent.rejected.connect(lambda: self._answered(tr('没有发送，也没有花钱。')))
            self.consent.open()

    def _answered(self, text, *, warn=False):
        self.consent = None
        self._say(text, warn=warn)
        self._show_ask()

    def _send(self, quote, project_id):
        """Somebody agreed to exactly this quote: with other captions by now, it has to be asked again."""
        if not self._here(project_id) or guard.Captions(self._project).key != quote.key:
            self._answered(tr('字幕刚刚变了，没有发送。请再点一次。'), warn=True)
            return
        self._answered(tr('正在发送…'))
        first = quote.captions and len(quote.requests)
        self._progress_of = first
        self._start(self._project, lambda cancelled, report: ai_reading.read(quote, cancelled, report), self._read_by_ai, sending=True)

    def _progress(self, number):
        if not self._ai.cancelled:
            self._say(tr('AI 正在看第 {n} 段，共 {all} 段…', n=number, all=self._progress_of) if number <= self._progress_of
                      else tr('AI 正在把各段的目标接起来…'))

    def _read_by_ai(self, kind, reading, project_id):
        if self._project is not None and not self._here(project_id):
            self._say('')                    # another project by now; the reading is kept with its own
            return
        if isinstance(reading, Exception):
            self._say(tr('AI 没有看成，仍按规则看：{reason}', reason=_reason(reading)), warn=True)
            return
        used = _used(reading.spent)
        if kind == 'cancelled':
            self._say(tr('已停止。{used}。看过的部分已经记住，再看时不用重付。', used=used))
        elif reading.unread == reading.parts:
            self._say(tr('AI 没有看成，仍按规则看：{reason}（{used}）', reason=_reason(reading.stopped), used=used), warn=True)
        else:
            self._reading, self._reading_of = reading, project_id
            self._say(tr('{used}。提前停下：{reason}', used=used, reason=_reason(reading.stopped)) if reading.stopped else tr('{used}。', used=used),
                      warn=bool(reading.stopped))

    def _say(self, text, *, warn=False):
        self.status.setText(text)
        self.status.setProperty('warn', 'true' if warn else 'false')
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setVisible(bool(text))

    def _show_ask(self):
        """The button, when there is something left the AI could read."""
        captions, read = self._captions, self._unseen >= 0
        left = self._settings is not None and captions is not None and bool(captions.cues) and self._result is not None and not (
            read and self._reading.whole and not self._unseen)
        self.ask.setText(tr('停止') if self._sending else tr('让 AI 再看一遍…') if read else tr('让 AI 看一遍…'))
        self.ask.setEnabled(not self._ai.cancelled if self._sending else self._ai is None and self.consent is None and not self._resting)
        self.ask.setVisible(self._sending or left)
        self.setVisible(bool(self.rows or self.note.text() or self._sending))

    # ------------------------------------------------------------------ what is shown
    def _look(self, captions):
        marked = captions.marked(self._project)
        rows = guard.reminders(self._result, marked)
        if self._unseen >= 0:
            self._fill(*self._by_ai(captions, marked, rows))
            return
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

    def _by_ai(self, captions, marked, by_rules):
        """What the AI's reading says, with the rules' for the parts it did not get to."""
        reading = self._reading
        rows = reading.reminders(captions, marked)
        if reading.unread:
            named = {cue_id for row in rows for cue_id in row.cue_ids}
            rows = sorted([*rows, *(row for row in by_rules if not named & set(row.cue_ids))], key=lambda row: row.ms)
        notes = [tr('AI 看过字幕，也可能漏掉或看错。只提醒，不会自动改。') if rows else tr('AI 看过字幕，没有发现剪断的目标。也可能漏掉。')]
        if reading.unread:
            notes.append(tr('有 {n} 段 AI 没看成，那里按规则看。', n=reading.unread))
        elif not reading.joined:
            notes.append(tr('各段的目标没有接起来，隔得远的可能漏掉。'))
        if self._unseen:
            notes.append(tr('有 {n} 句是 AI 看过之后改的。', n=self._unseen))
        return rows, ' '.join(notes)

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
            widget.setEnabled(not self._resting)
            self.list.addWidget(widget)
            widget.show()                    # or it has no place before the next turn of the event loop
            self.row_widgets.append(widget)
        self.head.setVisible(bool(rows))
        self.title.setText(tr('这 {n} 处先别剪', n=len(rows)))
        self.keep_all.setVisible(len(rows) > 1)
        self.more.setVisible(len(shown) < len(rows))
        self.more.setText(tr('再看 {n} 处', n=len(rows) - len(shown)))
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self._show_ask()
        self.layout().activate()             # not one frame with the new rows on top of the note
        if focus is not None and self.row_widgets:        # 「保留」 on one row goes on with the next
            self.row_widgets[min(focus, len(self.row_widgets) - 1)].setFocus()
        self.changed.emit(len(rows))
