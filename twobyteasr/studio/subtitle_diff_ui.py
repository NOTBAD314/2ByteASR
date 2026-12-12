"""「与外部字幕比较」window (2026-12-09): review and merge an external SRT / ASS into one track.

Rows come from ``subtitle_rules.subtitle_diff.align``; filters show one kind
at a time, each row shows the character-level change and the time delta, and
采用 adopts the external version (text, time, a new line, or deleting a line
the external file does not have). 应用 pushes one ``ReplaceCuesCommand``:
one Ctrl+Z restores the track.
"""
from __future__ import annotations

import uuid
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..i18n import tr
from ..subtitle_rules import subtitle_diff as sd
from ..subtitle_rules import subtitle_sync as ss

HTML_ROLE = Qt.ItemDataRole.UserRole + 1
FILTERS = (("changes", "全部差异"), (sd.TEXT, "仅文本"), (sd.TIME, "仅时间"), (sd.BOTH, "文本和时间"),
           (sd.ADDED, "新增"), (sd.DELETED, "删除"))
COLUMNS = ("采用", "类型", "时间", "时间差", "当前字幕", "外部字幕")


class HtmlDelegate(QStyledItemDelegate):
    """Draws the cell's HTML (the character-level diff) instead of its plain text."""

    def _document(self, option, index) -> QTextDocument | None:
        markup = index.data(HTML_ROLE)
        if not markup:
            return None
        doc = QTextDocument()
        doc.setDefaultFont(option.font)
        color = option.palette.text().color().name()
        doc.setHtml(f'<div style="color:{color}">{markup}</div>')
        doc.setTextWidth(max(10, option.rect.width() - 8))
        return doc

    def paint(self, painter, option, index):
        doc = self._document(option, index)
        if doc is None:
            return super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ''
        style = opt.widget.style() if opt.widget else None
        if style is not None:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        painter.save()
        top = max(2.0, (option.rect.height() - doc.size().height()) / 2)
        painter.translate(option.rect.left() + 4, option.rect.top() + top)
        doc.drawContents(painter, QRectF(0, 0, option.rect.width() - 8, option.rect.height() - 4))
        painter.restore()

    def sizeHint(self, option, index):
        doc = self._document(option, index)
        if doc is None:
            return super().sizeHint(option, index)
        return QSize(int(doc.idealWidth()) + 8, int(doc.size().height()) + 4)


def clock(ms: int) -> str:
    ms = max(0, int(ms))
    return f"{ms // 3_600_000}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}"


def read_external(path: Path) -> list[sd.Line]:
    from ..projects.subtitle_import import read_subtitles
    parsed = read_subtitles(Path(path))
    return [sd.Line(row.start_ms, row.end_ms, row.text) for row in parsed.rows if row.end_ms > row.start_ms]


def presync(current: list[sd.Line], external: list[sd.Line]):
    """Line the external file up with the track first (caption on/off cross-correlation)."""
    if len(current) < 3 or len(external) < 3:
        return None
    last = max(line.end_ms for line in current + external)
    length = int(last * 1.3 / ss.FRAME_MS) + 1
    reference = ss.cue_activity([(l.start_ms, l.end_ms) for l in current], length)
    estimate = ss.estimate(reference, [(l.start_ms, l.end_ms) for l in external])
    if not estimate.reliable or estimate.mapping.identity:
        return None
    mapping = estimate.mapping
    # The correlation is good to a frame; the median start difference of the lines that
    # pair up with (nearly) the same text makes the offset exact.
    mapped = [sd.Line(mapping(l.start_ms), mapping(l.end_ms), l.text) for l in external]
    deltas = sorted(item.current.start_ms - item.external.start_ms for item in sd.align(current, mapped)
                    if item.current and item.external and item.similarity >= 0.9)
    if deltas and abs(deltas[len(deltas) // 2]) < 500:
        mapping = mapping.then(ss.LinearMap(1.0, deltas[len(deltas) // 2]))
    if abs(mapping.scale - 1.0) < 1e-9 and abs(mapping.offset_ms) <= sd.TIME_TOLERANCE_MS:
        return None
    return mapping


class SubtitleDiffDialog(QDialog):
    def __init__(self, parent=None, *, project, track_id: str, external: list[sd.Line] | None = None,
                 path: str = "", apply=None, seek=None, locked=False, presync_external: bool = True):
        super().__init__(parent)
        self.setObjectName('subtitleDiffDialog')
        self.setWindowTitle(tr('与外部字幕比较'))
        self.resize(1180, 720)
        self.project = project
        self.track_id = track_id
        self.apply_cues = apply
        self.seek = seek
        self.locked = locked
        self.raw_external = list(external or [])
        self.path = path
        self.items: list[sd.DiffItem] = []
        self.accepted: set[int] = set()
        self.mapping = None
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.file_label = QLabel()
        self.file_label.setWordWrap(True)
        top.addWidget(self.file_label, 1)
        choose = QPushButton(tr('选择字幕文件…'))
        choose.clicked.connect(self._choose)
        top.addWidget(choose)
        self.presync = QCheckBox(tr('先自动对齐整体时间'))
        self.presync.setToolTip(tr('外部字幕整体早了、晚了或帧率不同时，先按字幕起止整体对齐再逐条比较'))
        self.presync.setChecked(presync_external)
        self.presync.toggled.connect(self._rebuild)
        top.addWidget(self.presync)
        layout.addLayout(top)
        bar = QHBoxLayout()
        bar.addWidget(QLabel(tr('显示')))
        self.filter = QComboBox()
        self.filter.setObjectName('subtitleDiffFilter')
        bar.addWidget(self.filter)
        bar.addStretch(1)
        self.accept_visible = QPushButton(tr('这一类全部采用'))
        self.keep_visible = QPushButton(tr('这一类全部保留'))
        self.accept_visible.clicked.connect(lambda: self._set_visible(True))
        self.keep_visible.clicked.connect(lambda: self._set_visible(False))
        bar.addWidget(self.accept_visible)
        bar.addWidget(self.keep_visible)
        layout.addLayout(bar)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName('subtitleDiffTable')
        self.table.setHorizontalHeaderLabels([tr(name) for name in COLUMNS])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        for column in range(4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        delegate = HtmlDelegate(self.table)
        self.table.setItemDelegateForColumn(4, delegate)
        self.table.setItemDelegateForColumn(5, delegate)
        self.table.itemChanged.connect(self._item_changed)
        self.table.cellDoubleClicked.connect(self._jump)
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        self.summary = QLabel()
        buttons.addWidget(self.summary, 1)
        self.apply_button = QPushButton()
        self.apply_button.setObjectName('primaryButton')
        self.apply_button.clicked.connect(self._apply)
        close = QPushButton(tr('关闭'))
        close.clicked.connect(self.reject)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.filter.currentIndexChanged.connect(self._fill)
        self._rebuild()

    # -- data ---------------------------------------------------------------
    def current_lines(self) -> list[sd.Line]:
        return [sd.Line(cue.start_ms, cue.end_ms, cue.text, cue.id)
                for cue in self.project.cues if cue.speaker_id == self.track_id]

    def _choose(self):
        directory = str(Path(self.path).parent) if self.path else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, tr('选择要比较的字幕'), directory,
                                              tr('字幕') + ' (*.srt *.ass *.ssa *.json *.lrc)')
        if not path:
            return
        try:
            self.raw_external = read_external(Path(path))
        except (OSError, ValueError, UnicodeError) as exc:
            self.note.setText(tr('读取失败：') + str(exc))
            return
        self.path = path
        self._rebuild()

    def _rebuild(self, *_args):
        current = self.current_lines()
        external = self.raw_external
        self.mapping = presync(current, external) if self.presync.isChecked() and external else None
        if self.mapping is not None:
            external = [sd.Line(self.mapping(l.start_ms), self.mapping(l.end_ms), l.text) for l in external]
        self.items = [item for item in sd.align(current, external) if item.kind != sd.SAME]
        self.same = len(current) - sum(1 for item in self.items if item.current is not None)
        self.accepted = set()
        name = Path(self.path).name if self.path else tr('（未选择）')
        self.file_label.setText(tr('外部字幕：{name}，{count} 条；当前轨道 {current} 条',
                                   name=name, count=len(self.raw_external), current=len(current)))
        if self.mapping is not None:
            self.note.setText(tr('已先把外部字幕整体{direction} {seconds} 秒、速率 ×{scale} 再比较；采用时间时用对齐后的时间。',
                                 direction=tr('往后挪') if self.mapping.offset_ms >= 0 else tr('往前挪'),
                                 seconds=f'{abs(self.mapping.offset_ms) / 1000:.3f}',
                                 scale=f'{self.mapping.scale:.5f}'))
        else:
            self.note.setText(tr('先选一个外部字幕文件。') if not external else '')
        counts = sd.counts(self.items)
        self.filter.blockSignals(True)
        selected = self.filter.currentData() or 'changes'
        self.filter.clear()
        for key, label in FILTERS:
            count = len(self.items) if key == 'changes' else counts.get(key, 0)
            self.filter.addItem(tr('{label}（{count}）', label=tr(label), count=count), key)
        self.filter.setCurrentIndex(max(0, self.filter.findData(selected)))
        self.filter.blockSignals(False)
        self._fill()

    def visible_indexes(self) -> list[int]:
        key = self.filter.currentData() or 'changes'
        return [index for index, item in enumerate(self.items) if key == 'changes' or item.kind == key]

    def _fill(self, *_args):
        self.table.blockSignals(True)
        rows = self.visible_indexes()
        self.table.setRowCount(len(rows))
        for row, index in enumerate(rows):
            item = self.items[index]
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            check.setCheckState(Qt.CheckState.Checked if index in self.accepted else Qt.CheckState.Unchecked)
            check.setData(Qt.ItemDataRole.UserRole, index)
            self.table.setItem(row, 0, check)
            self.table.setItem(row, 1, QTableWidgetItem(tr(sd.KIND_LABELS[item.kind])))
            line = item.current or item.external
            self.table.setItem(row, 2, QTableWidgetItem(f'{clock(line.start_ms)} → {clock(line.end_ms)}'))
            delta = ''
            if item.current is not None and item.external is not None and item.kind in (sd.TIME, sd.BOTH):
                delta = tr('起 {start} / 止 {end}', start=sd.seconds_delta(item.start_delta),
                           end=sd.seconds_delta(item.end_delta))
            self.table.setItem(row, 3, QTableWidgetItem(delta))
            old = item.current.text if item.current else ''
            new = item.external.text if item.external else ''
            if item.kind in (sd.TEXT, sd.BOTH):
                old_html, new_html = sd.char_diff_html(old, new)
            elif item.kind == sd.DELETED:
                old_html, new_html = sd.char_diff_html(old, '')[0], ''
            elif item.kind == sd.ADDED:
                old_html, new_html = '', sd.char_diff_html('', new)[1]
            else:
                old_html = new_html = ''
            for column, text, markup in ((4, old, old_html), (5, new, new_html)):
                cell = QTableWidgetItem(text)
                if markup:
                    cell.setData(HTML_ROLE, markup)
                cell.setToolTip(text)
                self.table.setItem(row, column, cell)
        self.table.blockSignals(False)
        self.table.resizeRowsToContents()
        self._summarize()

    def _item_changed(self, cell):
        if cell.column() != 0:
            return
        index = cell.data(Qt.ItemDataRole.UserRole)
        if cell.checkState() == Qt.CheckState.Checked:
            self.accepted.add(index)
        else:
            self.accepted.discard(index)
        self._summarize()

    def _set_visible(self, accept: bool):
        for index in self.visible_indexes():
            (self.accepted.add if accept else self.accepted.discard)(index)
        self._fill()

    def _summarize(self):
        counts = sd.counts(self.items[index] for index in self.accepted)
        parts = [tr('{label} {count}', label=tr(sd.KIND_LABELS[key]), count=value)
                 for key, value in counts.items() if value]
        self.summary.setText(tr('相同 {same} 条不显示。', same=self.same) + ('  ' + tr('已选采用：') + '、'.join(parts)
                                                                             if parts else ''))
        self.apply_button.setText(tr('应用 {count} 处（可撤销）', count=len(self.accepted)))
        self.apply_button.setEnabled(bool(self.accepted) and not self.locked and self.apply_cues is not None)
        if self.locked:
            self.apply_button.setToolTip(tr('这条轨道已锁定，先解锁'))

    def _jump(self, row, _column):
        cell = self.table.item(row, 0)
        if cell is None or self.seek is None:
            return
        self.seek(self.items[cell.data(Qt.ItemDataRole.UserRole)].at_ms)

    def _apply(self):
        chosen = [self.items[index] for index in sorted(self.accepted)]
        if not chosen or self.apply_cues is None:
            return
        cues = sd.accepted_cues(self.project.cues, chosen, track_id=self.track_id,
                                new_id=lambda: 'subtitle-cue-' + uuid.uuid4().hex)
        self.apply_cues(cues, tr('合并外部字幕（{count} 处）', count=len(chosen)))
        self.applied = len(chosen)
        self.accept()


def open_subtitle_diff(page, track_id: str = "", path: str = "") -> SubtitleDiffDialog | None:
    from ..design.studio_theme import studio_message_box
    project = getattr(page, 'project', None)
    if project is None:
        return None
    if not track_id:
        from ..projects.studio_runtime_state import state_for
        selected = state_for(project).selected_cue_id or ''
        cue = next((c for c in project.cues if c.id == selected), None)
        track_id = cue.speaker_id if cue else (project.speakers[0].id if project.speakers else '')
    if not path:
        directory = str(Path(str(getattr(page, 'project_path', '') or Path.home())).parent)
        path, _ = QFileDialog.getOpenFileName(page, tr('选择要比较的字幕'), directory,
                                              tr('字幕') + ' (*.srt *.ass *.ssa *.json *.lrc)')
        if not path:
            return None
    try:
        external = read_external(Path(path))
    except (OSError, ValueError, UnicodeError) as exc:
        studio_message_box(page, QMessageBox.Icon.Critical, tr('与外部字幕比较'), tr('读取失败：') + str(exc))
        return None

    def apply(cues, title, current=project):
        if getattr(page, 'project', None) is not current:
            return
        from ..timeline.studio_commands import ReplaceCuesCommand
        page.undo_stack.push(ReplaceCuesCommand(current, cues, title, getattr(page, '_changed', None)))
        hint = getattr(page, '_show_studio_hint', None)
        if callable(hint):
            hint(title + tr('；可以撤销'))

    def seek(ms, current=project):
        if getattr(page, 'project', None) is current and hasattr(page, '_seek'):
            page._seek(ms / 1000)
    timeline = getattr(page, 'timeline', None)
    dialog = SubtitleDiffDialog(page, project=project, track_id=track_id, external=external, path=path,
                                apply=apply, seek=seek, locked=track_id in getattr(timeline, 'locked_speakers', ()))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.show()
    return dialog
