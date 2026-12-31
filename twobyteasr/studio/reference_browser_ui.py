"""The media pool's read-only project browser. No second editor session."""
from __future__ import annotations

from pathlib import Path
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
                               QLabel, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..media.reference_identity import origin
from ..timeline import nested_sequences as nests
from . import project_references as links


def open_browser(page, target=''):
    if page.project is None:
        return None
    if page.project.studio_state.get('nestedEditor'):
        page.save_state.setText('请回到主序列引用其他工程')
        return None
    dialog = ProjectReferenceDialog(page, target)
    dialog.finished.connect(dialog.deleteLater)
    dialog.open()
    if target:
        entry = next((a for a in page.project.media_pool if a.asset_id == target), None)
        if entry is not None and origin(entry):
            dialog.load(origin(entry)['project'])
    else:
        dialog.choose()
    return dialog


class ProjectReferenceDialog(QDialog):
    completed = Signal(object, object)

    def __init__(self, page, target=''):
        super().__init__(page)
        self.page, self.project, self.target = page, page.project, target
        self.generation = getattr(page.session, 'generation', None)
        self.shelf = self.choice = self.stop = None
        self.staging = False
        self.setObjectName('projectReferenceDialog')
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        theme = theme_definition(theme_key())
        self.setStyleSheet(f'QLabel {{ color: {theme.text} }} QPushButton:disabled {{ color: {theme.text_muted} }}')
        self.setWindowTitle('预览引用更新' if target else '从其他工程引用')
        self.resize(930, 550)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.source = QLabel('只读浏览 · 请选择已保存的工程')
        self.source.setTextFormat(Qt.PlainText)
        self.source.setWordWrap(True)
        self.source.setTextInteractionFlags(Qt.TextSelectableByMouse)
        top.addWidget(self.source, 1)
        self.choose_button = self._button(top, '选择工程…', self.choose)
        layout.addLayout(top)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['类型', '名称', '时长 (ms)', '来源位置与 ID'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.setColumnWidth(1, 210)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.currentCellChanged.connect(self.selected)
        self.table.cellDoubleClicked.connect(lambda *_: self.prepare())
        # Update mode only ever has one row. Keep both paths and the usage list in view.
        layout.addWidget(self.table, 1 if target else 3)
        actions = QHBoxLayout()
        self.reference = self._button(actions, '预览引用更新' if target else '引用原素材', self.prepare)
        self.duplicate = self._button(actions, '建立独立副本…', self.duplicate_file)
        self.duplicate.setVisible(not target)
        self.sequence = self._button(actions, '引用序列 · 仅画面', self.prepare)
        self.sequence.setVisible(not target)
        actions.addStretch()
        self.relocate = self._button(actions, '选择新位置…', self.locate)
        layout.addLayout(actions)
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setPlaceholderText('先选素材或序列，再预览影响。确认前不更改当前工程。')
        layout.addWidget(self.summary, 4 if target else 2)
        row = QHBoxLayout()
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        row.addWidget(self.note, 1)
        self.apply = self._button(row, '确认更新' if target else '确认加入媒体池', self.confirm)
        self.apply.setObjectName('primaryButton')
        self.close_button = self._button(row, '关闭', self.reject)
        layout.addLayout(row)
        self.completed.connect(self.finished_work, Qt.QueuedConnection)
        self.refresh()

    def _button(self, layout, text, callback):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _checked=False: callback())
        layout.addWidget(button)
        return button

    def valid(self):
        return self.page.project is self.project and getattr(self.page.session, 'generation', None) == self.generation

    def item(self):
        cell = self.table.item(self.table.currentRow(), 0)
        return cell.data(Qt.UserRole) if cell else ('', '')

    def refresh(self):
        kind, _ = self.item()
        ready = self.stop is None and not self.staging
        self.choose_button.setEnabled(ready)
        self.table.setEnabled(ready)
        self.reference.setEnabled(ready and (kind == 'asset' or bool(self.target and kind)))
        self.duplicate.setEnabled(ready and kind == 'asset')
        self.sequence.setEnabled(ready and kind == 'sequence')
        self.relocate.setEnabled(ready and kind == 'asset')
        self.apply.setEnabled(ready and self.choice is not None)
        self.close_button.setEnabled(not self.staging)
        self.close_button.setText('停止' if self.stop else '关闭')

    def show_current(self):
        self.summary.clear()
        if self.target:
            try:
                self.summary.setPlainText(links.current_impact(self.project, self.target))
            except (KeyError, ValueError, TypeError):
                self.summary.setPlainText('原引用或使用范围已改变，请关闭后重新选择。')

    def selected(self, *_):
        self.choice = None
        self.show_current()
        self.note.setText('先预览，再确认。原工程始终只读。')
        self.refresh()

    def reject(self):
        if self.stop:
            self.stop.set()
            self.note.setText('正在停止。未完成的副本不会加入。')
        elif not self.staging:
            super().reject()

    def closeEvent(self, event):
        if self.stop or self.staging:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)

    def start(self, msg, work, deliver):
        if self.stop or self.staging or not self.valid():
            return
        self.stop = stop = threading.Event()
        self.consume = deliver
        self.note.setText(msg)
        self.refresh()

        def run():
            try:
                result = work(stop.is_set)
            except Exception as exc:
                result = exc
            try:
                self.completed.emit(result, stop)
            except RuntimeError:
                pass

        threading.Thread(target=run, daemon=True, name='studio-project-reference').start()

    def finished_work(self, result, stop):
        if stop is not self.stop:
            return
        self.stop = None
        if not self.valid():
            self.reject()
            return
        try:
            if stop.is_set() or isinstance(result, InterruptedError):
                self.note.setText('已停止，来源未改动。部分副本请勿使用。')
            elif isinstance(result, Exception):
                self.note.setText(f'未完成 · {result}')
            else:
                self.consume(result)
        except Exception as exc:
            self.note.setText(f'未完成 · {exc}')
        self.refresh()

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, '只读浏览其他工程', '', '兔白工程 (*.2byteproj)')
        if path:
            self.load(path)

    def load(self, path):
        self.choice = self.shelf = None
        self.table.setRowCount(0)
        self.show_current()
        self.source.setText('只读 · ' + str(path))
        self.start('正在读取工程快照…', lambda cancel: links.read_shelf(path, cancel), self.populate)

    def populate(self, shelf):
        self.shelf = shelf
        self.source.setText('只读 · ' + shelf.path + '   |   ' + shelf.project_id)
        ref = next((origin(a) for a in self.project.media_pool if a.asset_id == self.target), {})
        if self.target and ref.get('project_id') != shelf.project_id:
            raise ValueError('所选工程的身份不符，请选择原工程')
        rows = [('asset', key, '原素材', a.display_name, a.duration_ms, a.canonical_source)
                for key, a in shelf.assets.items() if not a.video_metadata.get(nests.CLIP_KEY)]
        rows.extend(('sequence', key, '子序列' if key else '主序列', row.get('name', key), row.get('duration_ms', 0),
                     '固定版本 · 仅画面') for key, row in shelf.sequences.items())
        for kind, key, label, name, duration, path in rows:
            if self.target and (kind, key) != (ref.get('kind'), ref.get('source_id')):
                continue
            index = self.table.rowCount()
            self.table.insertRow(index)
            for col, text in enumerate((label, name, duration, f'{path}   |   {key or "主序列"}')):
                cell = QTableWidgetItem(str(text))
                if not col:
                    cell.setData(Qt.UserRole, (kind, key))
                self.table.setItem(index, col, cell)
        if not self.table.rowCount():
            raise ValueError('原条目已移除，不会按同名素材替换')
        self.table.setCurrentCell(0, 0)
        if self.target:
            self.prepare()

    def locate(self):
        from .studio_media_pool_ui import MEDIA_FILTER
        path, _ = QFileDialog.getOpenFileName(self, '选择候选素材 · 不会立即替换', '', MEDIA_FILTER)
        if path:
            self.prepare(replacement=path)

    def duplicate_file(self):
        _, key = self.item()
        filename = Path(self.shelf.assets[key].canonical_source).name
        path, _ = QFileDialog.getSaveFileName(self, '建立独立副本 · 仅复制这一份', filename)
        if path:
            self.prepare(destination=path)

    def prepare(self, *, destination='', replacement=''):
        kind, key = self.item()
        if not kind or self.stop or self.staging:
            return
        self.selected()
        shelf = self.shelf
        self.start('正在核对版本和依赖…', lambda cancel: links.preview(
            shelf, 'copy' if destination else kind, key, replacement=replacement, destination=destination, cancel=cancel),
            self.review)

    def review(self, choice):
        self.expected = links.impact(self.project, self.target)
        self.summary.setPlainText(links.describe(self.project, choice, self.target))
        self.choice = choice
        self.note.setText('请核对来源、版本与影响范围。确认后可在本工程撤销。')

    def confirm(self):
        if not self.choice or self.stop or self.staging or not self.valid():
            return
        choice, self.choice = self.choice, None
        if choice.kind == 'copy':
            self.start('正在复制并校验单个文件…', lambda cancel: links.make_copy(choice, cancel),
                       lambda item: self.commit(choice, item))
        else:
            self.commit(choice)

    def commit(self, choice, copied=None):
        from .nested_sequence_ui import _renderer
        self.staging = True
        self.refresh()
        try:
            stack = self.page.undo_stack
            cursor = stack.index()
            step, uid = links.command(self.project, choice, current_path=self.page.project_path, target=self.target,
                                      expected=self.expected, copied=copied, render=_renderer(self.page, '正在生成引用画面…'))
            if not self.valid() or cursor != stack.index() or links.impact(self.project, self.target) != self.expected:
                raise ValueError('当前工程已更改，请先重新预览')
            if step is not None:
                if self.target:
                    self.page.media_availability.cancel_relink()
                stack.push(step)
            panel = self.page.media_pool_panel
            if self.target:
                self.page.media_availability.refresh()
                monitor = self.page.source_monitor
                if monitor.asset_id == uid:
                    monitor.reset()
            panel.refresh(self.project)
            for row in range(panel.proxy.rowCount()):
                index = panel.proxy.index(row, 0)
                if index.data(Qt.UserRole) == uid:
                    panel.assets.setCurrentIndex(index)
                    panel.assets.scrollTo(index)
                    break
            self.page.save_state.setText('引用已更新 · 可撤销' if self.target else
                                         '素材已在媒体池 · 单击预览选段，双击加入时间线')
            self.accept()
        except Exception as exc:
            self.note.setText(f'操作未完成 · {exc}' if not copied else f'副本已保留 · {exc}')
        finally:
            self.staging = False
            self.refresh()
