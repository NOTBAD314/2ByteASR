"""「没放进字幕的句子」: what the recognizer said and the program could not place on the timeline.

Every sentence shows why, where it came from (service, request, the times exactly
as sent) and the range in which it can still be found. The window stays open beside
the timeline, so the person can listen, take the playhead as beginning and end and
put the sentence in, hear only that range again, or say it is not needed. Nothing
is placed, timed or changed without that; every step can be undone.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget)

from ..i18n import tr
from ..projects.project_range import clock_text, parse_clock
from ..recognition import held_sentences as held
from ..timeline.held_sentence_commands import (DecideHeldSentencesCommand, PlaceHeldSentenceCommand, likely_track,
                                               placement_problem)

STATUS = {held.OPEN: '待处理', held.PLACED: '已放进字幕', held.DISMISSED: '不需要', held.CAPTIONED: '字幕里已有这句话',
          held.CUT: '这一段已被剪掉'}
RANGE = {held.MEASURED: '服务给这几个字的时间就在这里', held.BETWEEN: '按前后句的顺序，它在这一段里；具体位置要听了才知道',
         held.AROUND: '前后两句之间放不下，要连前后两句一起听'}


def _clock(milliseconds):
    return '—' if milliseconds is None else clock_text(milliseconds)


def _seconds(value):
    if value is None:
        return tr('没有给')
    return tr('{value} 秒', value=value) if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)


def facts(row) -> list[tuple[str, str]]:
    """(name, text) of everything kept about one sentence, in the order a person asks for it."""
    result = [('原因', tr(held.REASONS.get(row.get('reason'), str(row.get('reason') or ''))))]
    if row.get('start_ms') is not None:
        result.append(('可以恢复的范围', f"{_clock(row['start_ms'])} – {_clock(row['end_ms'])}\n"
                                    + tr(RANGE.get(row.get('exact'), RANGE[held.AROUND]))))
    else:
        result.append(('可以恢复的范围', tr('这一段已被剪掉，时间轴上没有对应的位置')))
    sent = row.get('sent') or []
    result.append(('服务返回的时间', '\n'.join(tr('{start} 到 {end}', start=_seconds(pair[0]), end=_seconds(pair[1]))
                                         for pair in sent if isinstance(pair, (list, tuple)) and len(pair) == 2
                                         and any(value is not None for value in pair)) or tr('没有给')))
    if row.get('request'):
        result.append(('这次送出的音频', tr('整段录音的 {start} 到 {end}', start=_seconds(row['request'][0]),
                                      end=_seconds(row['request'][1]))
                       + '\n' + tr('服务返回的时间从这段音频的开头算起')))
    source = ' · '.join(str(row[key]) for key in ('provider', 'model') if row.get(key))
    if row.get('position') and row.get('count'):
        if row.get('reason') in (held.ONLY_IN_FULL_TEXT, held.DIFFERENT) or row['position'] > row['count']:
            place = tr('逐句结果共 {count} 句，它不在里面', count=row['count'])
        else:
            place = tr('第 {position} 句，共 {count} 句', position=row['position'], count=row['count'])
        source = f'{source} · {place}' if source else place
    if source:
        result.append(('来源', source))
    if row.get('instead_of'):
        result.append(('逐句结果里写的是', ' / '.join(str(text) for text in row['instead_of'])))
    for key, name in (('before', '前一句'), ('after', '后一句'), ('speaker', '服务标的说话人')):
        if row.get(key):
            result.append((name, str(row[key])))
    return result


def evidence_text(row) -> str:
    """One sentence with its evidence as plain text, for the clipboard."""
    return '\n'.join([str(row.get('text') or ''), *(f'{tr(name)}：{text}'.replace('\n', '；') for name, text in facts(row))])


class HeldSentencesDialog(QDialog):
    def __init__(self, page, sentence_id=''):
        super().__init__(page)
        self.page, self.project = page, page.project
        self.rows, self.row = [], None
        self.setObjectName('heldSentencesDialog')
        self.setWindowTitle(tr('没放进字幕的句子'))
        self.setModal(False)                   # the timeline is used while it is open
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(980, 640)
        layout = QVBoxLayout(self)
        self.summary = QLabel(self)
        self.summary.setObjectName('heldSentencesSummary')
        layout.addWidget(self.summary)
        note = QLabel(tr('识别服务返回了这些话，但没有把握放对位置，所以没有放进字幕，也没有替它们编时间。听过之后由你决定；现有字幕不会改动。'), self)
        note.setWordWrap(True)
        layout.addWidget(note)
        self.show_all = QCheckBox(tr('也列出已处理的'), self)
        self.show_all.setObjectName('heldSentencesShowAll')
        self.show_all.toggled.connect(self.refresh)
        layout.addWidget(self.show_all)
        split = QSplitter(Qt.Orientation.Horizontal, self)
        layout.addWidget(split, 1)
        self.listing = QListWidget(split)
        self.listing.setObjectName('heldSentencesList')
        self.listing.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.listing.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.listing.currentItemChanged.connect(self._chosen)
        self.listing.itemSelectionChanged.connect(self._buttons)
        split.addWidget(self.listing)
        split.addWidget(self._details())
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        split.setSizes([380, 600])
        self._wanted = sentence_id
        stack = page.undo_stack
        getattr(stack, 'documentIndexChanged', stack.indexChanged).connect(self.refresh)
        from ..design.studio_theme import apply_secondary_surface_theme
        apply_secondary_surface_theme(self)
        self.refresh()

    # --- layout -------------------------------------------------------------
    def _button(self, name, text, action):
        button = QPushButton(tr(text), self)
        button.setObjectName(name)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False: action())
        return button

    def _details(self):
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget(scroll)
        content.setObjectName('heldSentenceDetails')
        for surface in (scroll, scroll.viewport(), content):
            surface.setAutoFillBackground(False)      # the dialog's own surface shows through in every theme
        column = QVBoxLayout(content)
        self.text = QLabel(content)
        self.text.setObjectName('heldSentenceText')
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        font = self.text.font()
        font.setPointSizeF(font.pointSizeF() * 1.25)
        self.text.setFont(font)
        column.addWidget(self.text)
        self.facts = QGridLayout()
        self.facts.setHorizontalSpacing(16)
        self.facts.setVerticalSpacing(8)
        self.facts.setColumnStretch(1, 1)
        column.addLayout(self.facts)
        listen = QHBoxLayout()
        self.jump = self._button('heldSentenceJump', '跳到这里', self._jump)
        self.again = self._button('heldSentenceRetry', '只重新识别这一段…', self._recognize)
        self.copy = self._button('heldSentenceCopy', '复制原文和依据', self._copy)
        for button in (self.jump, self.again, self.copy):
            listen.addWidget(button)
        listen.addStretch(1)
        column.addLayout(listen)
        times = QHBoxLayout()
        self.edges = []
        for index, (name, label, mark) in enumerate((('Start', '开头', '开头 = 播放头'), ('End', '结尾', '结尾 = 播放头'))):
            field = QLineEdit(content)
            field.setObjectName(f'heldSentence{name}')
            field.setAccessibleName(tr(label))
            field.setPlaceholderText(tr('{label}：还没定', label=tr(label)))
            field.textChanged.connect(self._buttons)
            self.edges.append(field)
            times.addWidget(field, 1)
            times.addWidget(self._button(f'heldSentence{name}Mark', mark, lambda index=index: self._mark(index)))
        column.addLayout(times)
        place = QHBoxLayout()
        from ..design.studio_theme import StudioComboBox
        self.track = StudioComboBox(content)
        self.track.setObjectName('heldSentenceTrack')
        self.track.currentIndexChanged.connect(self._buttons)
        place.addWidget(self.track, 1)
        self.place = self._button('heldSentencePlace', '按这个时间放进字幕', self._place)
        place.addWidget(self.place)
        column.addLayout(place)
        self.hint = QLabel(content)
        self.hint.setObjectName('heldSentenceHint')
        self.hint.setWordWrap(True)
        column.addWidget(self.hint)
        decide = QHBoxLayout()
        self.dismiss = self._button('heldSentenceDismiss', '不需要这句', self._dismiss)
        self.reopen = self._button('heldSentenceReopen', '重新列出', self._reopen)
        self.undo = self._button('heldSentenceUndo', '撤销上一步', lambda: self.page.undo_stack.undo())
        for button in (self.dismiss, self.reopen, self.undo):
            decide.addWidget(button)
        decide.addStretch(1)
        column.addLayout(decide)
        column.addStretch(1)
        scroll.setWidget(content)
        content.setAutoFillBackground(False)           # setWidget turns it on
        return scroll

    # --- what is shown ------------------------------------------------------
    def refresh(self, *_):
        """Again from the project: another step, an undo or a deleted caption changes what is open."""
        if self.page.project is not self.project:
            self.close()
            return
        self.rows = held.view(self.project)
        shown = [row for row in self.rows if row['status'] == held.OPEN or self.show_all.isChecked()]
        open_rows = sum(row['status'] == held.OPEN for row in self.rows)
        self.summary.setText(tr('待处理 {open} 句 · 已处理 {done} 句', open=open_rows, done=len(self.rows) - open_rows))
        wanted = self._wanted or (self.row or {}).get('id')
        position = max(0, self.listing.currentRow())
        self.listing.blockSignals(True)
        self.listing.clear()
        for row in shown:
            item = QListWidgetItem(f"{_clock(row['start_ms'])}  {row['text']}\n"
                                   f"{tr(STATUS[row['status']])} · {tr(held.REASONS.get(row['reason'], row['reason']))}")
            item.setData(Qt.ItemDataRole.UserRole, row['id'])
            item.setToolTip(row['text'])
            # Two lines in every script: a font that is taken for one of them may be taller than the list's own.
            item.setSizeHint(QSize(0, 2 * self.listing.fontMetrics().lineSpacing() + 18))
            self.listing.addItem(item)
        numbers = {row['id']: index for index, row in enumerate(shown)}
        if shown:
            self.listing.setCurrentRow(numbers.get(wanted, min(position, len(shown) - 1)))
        self.listing.blockSignals(False)
        self._wanted = ''
        self._chosen()

    def _chosen(self, *_):
        item = self.listing.currentItem()
        chosen = item.data(Qt.ItemDataRole.UserRole) if item is not None else ''
        previous = (self.row or {}).get('id')
        self.row = next((row for row in self.rows if row['id'] == chosen), None)
        row = self.row
        self.text.setText(row['text'] if row else tr('没有待处理的句子'))
        while self.facts.count():
            widget = self.facts.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for index, (name, text) in enumerate(facts(row) if row else ()):
            for column, value in enumerate((tr(name), text)):
                label = QLabel(value, self)
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(bool(column))
                label.setAlignment(Qt.AlignmentFlag.AlignTop)
                if column:
                    label.setObjectName('heldSentenceFact')
                    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                self.facts.addWidget(label, index, column)
                label.show()                           # else the layout shows it one pass of the event loop later
        if chosen != previous:
            # Only a time the service measured for these very words is filled in; every other one is the person's.
            measured = held.measured_range(row) if row else None
            for field, value in zip(self.edges, measured or (None, None)):
                field.setText('' if value is None else clock_text(value))
        self._tracks()
        self._buttons()

    def _tracks(self):
        from ..projects.speaker_names import transcript_speaker_names
        locked, chosen = self._locked(), self.track.currentData()
        self.track.blockSignals(True)
        self.track.clear()
        for speaker, name in transcript_speaker_names(self.project).items():
            self.track.addItem(name + (tr('（已锁定）') if speaker in locked else ''), speaker)
        wanted = chosen if chosen and self.row and self.row['id'] == getattr(self, '_track_of', '') else (
            likely_track(self.project, self.row, locked) if self.row else '')
        self._track_of = self.row['id'] if self.row else ''
        self.track.setCurrentIndex(max(0, self.track.findData(wanted)))
        self.track.blockSignals(False)

    def _locked(self):
        from ..timeline.studio_caption_timeline import locked_caption_speakers
        return locked_caption_speakers(self.project, self.page)

    def _times(self):
        """(start, end) in milliseconds, None where nothing (or no time) is written."""
        result = []
        for field in self.edges:
            try:
                result.append(parse_clock(field.text()) if field.text().strip() else None)
            except ValueError:
                result.append(None)
        return result

    def _chosen_rows(self, status=None):
        ids = {item.data(Qt.ItemDataRole.UserRole) for item in self.listing.selectedItems()}
        return [row for row in self.rows if row['id'] in ids and (status is None or row['status'] == status)]

    def _buttons(self, *_):
        row, busy = self.row, bool(getattr(self.page, '_recognition_running', False))
        waiting = bool(row) and row['status'] == held.OPEN
        for widget in (*self.edges, self.track, *(self.findChild(QPushButton, f'heldSentence{name}Mark') for name in ('Start', 'End'))):
            widget.setEnabled(waiting)
        self.jump.setEnabled(bool(row) and row['start_ms'] is not None)
        self.copy.setEnabled(bool(row))
        problem = ''
        if waiting:
            problem = placement_problem(self.project, *self._times(), self.track.currentData(), self._locked())
            if busy:
                problem = '正在识别，等这次识别完成'
        self.place.setEnabled(waiting and not problem)
        self.hint.setText(tr(problem) if problem else '')
        stretch, why = self._stretch() if waiting else (None, '')
        self.again.setEnabled(stretch is not None and not busy)
        self.again.setToolTip(tr(why) if why else tr('只对这一段重新识别，用新结果替换这一段的字幕；其他字幕不动，可一步撤销'))
        self.dismiss.setEnabled(bool(self._chosen_rows(held.OPEN)))
        self.reopen.setEnabled(bool(self._chosen_rows(held.DISMISSED)))
        self.undo.setEnabled(self.page.undo_stack.canUndo())

    def _stretch(self):
        """((start, end), '') that can be recognized again for this sentence, else (None, why not)."""
        from ..recognition.range_recognition import MIN_RANGE_MS, range_problem, recognition_window
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        from .studio_range_recognition import _has_protected_captions
        start, end = self.row['start_ms'], self.row['end_ms']
        if start is None:
            return None, '这一段已被剪掉，时间轴上没有对应的位置'
        total = int(timeline_duration_ms(self.project) or 0) or end
        if end - start < MIN_RANGE_MS:
            start = max(0, min(start, total) - (MIN_RANGE_MS - (end - start) + 1) // 2)
            end = min(total, start + MIN_RANGE_MS)
            start = max(0, end - MIN_RANGE_MS)
        problem = range_problem(self.project, locked=self._locked(), points=(start, end))
        if not problem and _has_protected_captions(self.page, self.project, recognition_window(self.project, start, end)[2]):
            problem = '这一段有已确认或受保护的字幕'
        return (None, problem) if problem else ((start, end), '')

    # --- what the person does -----------------------------------------------
    def _jump(self):
        self.page._seek(self.row['start_ms'] / 1000)

    def _mark(self, index):
        self.edges[index].setText(clock_text(max(0, int(self.page.timeline.playhead_ms))))

    def _copy(self):
        QGuiApplication.clipboard().setText(evidence_text(self.row))

    def _place(self):
        from .nested_sequence_ui import captions_belong_to_parent
        if self.page.project is not self.project or captions_belong_to_parent(self.page):
            return
        row, (start, end) = self.row, self._times()
        try:
            command = PlaceHeldSentenceCommand(self.project, row, start, end, self.track.currentData(), self._locked(),
                                               self.page._changed)
        except ValueError as exc:
            self.hint.setText(tr(str(exc)))
            return
        cue_id = command.cue_id
        self.page.undo_stack.push(command)
        self.page.select_cue(cue_id)

    def _dismiss(self):
        self._decide([row['id'] for row in self._chosen_rows(held.OPEN)], True)

    def _reopen(self):
        self._decide([row['id'] for row in self._chosen_rows(held.DISMISSED)], False)

    def _decide(self, ids, dismiss):
        if ids and self.page.project is self.project:
            self.page.undo_stack.push(DecideHeldSentencesCommand(self.project, ids, dismiss, self.page._changed))

    def _recognize(self):
        stretch, _why = self._stretch()
        if stretch is not None and self.page.project is self.project and not getattr(self.page, '_recognition_running', False):
            page = self.page
            self.close()
            page._open_recognition_sheet(range_ms=stretch)


def open_held_sentences(page, sentence_id=''):
    """The window for the open project; one at a time."""
    from shiboken6 import isValid
    dialog = getattr(page, '_held_sentences_dialog', None)
    if dialog is not None and isValid(dialog):
        dialog.close()
    if getattr(page, 'project', None) is None:
        return None
    page._held_sentences_dialog = dialog = HeldSentencesDialog(page, sentence_id)
    dialog.show()
    dialog.raise_()
    return dialog


def add_actions(page, menu):
    """The entry in the timeline's menu, with how many sentences wait. Settled ones stay readable there."""
    rows = held.view(page.project) if getattr(page, 'project', None) is not None else []
    if not rows:
        return
    waiting = sum(row['status'] == held.OPEN for row in rows)
    text = tr('没放进字幕的句子（{count}）…', count=waiting) if waiting else tr('没放进字幕的句子…')
    action = menu.addAction(text, lambda: open_held_sentences(page))
    action.setObjectName('heldSentencesAction')
