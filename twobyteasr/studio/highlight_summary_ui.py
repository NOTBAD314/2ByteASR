"""「选片汇总表」window: generate, preview, copy TSV, export CSV / Excel (2026-12-09)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..i18n import tr
from . import highlight_summary as hs


from ..app.dialog_workers import DialogWorker


class _SummaryJob(DialogWorker):
    progress = Signal(int, int, str)
    done = Signal(object, object, str)     # rows, problems, error

    def __init__(self, project, provider, chunk_ms, overlap_ms, danmaku_windows=(), parent=None):
        super().__init__(parent)
        self.project, self.provider = project, provider
        self.chunk_ms, self.overlap_ms, self.danmaku_windows = chunk_ms, overlap_ms, danmaku_windows
        self.again = False                      # a whole table was there: pressed again, another one is wanted

    def run(self):
        from ..providers import ai_journal
        try:
            with ai_journal.of_a_window(self.again):
                rows, problems = hs.summarize(self.project, self.provider, chunk_ms=self.chunk_ms,
                                              overlap_ms=self.overlap_ms, danmaku_windows=self.danmaku_windows,
                                              progress=self.progress.emit, cancel_check=self.isInterruptionRequested)
            self.done.emit(rows, problems, '')
        except Exception as exc:  # noqa: BLE001 - shown to the user
            self.done.emit([], [], str(exc))


class HighlightSummaryDialog(QDialog):
    def __init__(self, page=None, *, project=None, provider_factory=None, seek=None, danmaku_windows=()):
        super().__init__(page)
        self.setObjectName('highlightSummaryDialog')
        self._whole = False
        self.setWindowTitle(tr('选片汇总表'))
        self.resize(1180, 700)
        self.project = project
        self.provider_factory = provider_factory
        self.seek = seek
        self.danmaku_windows = danmaku_windows
        self.rows: list[hs.SummaryRow] = []
        self._job = None
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr('每块')))
        self.chunk = QSpinBox()
        self.chunk.setRange(3, 20)
        self.chunk.setValue(hs.CHUNK_MS // 60_000)
        self.chunk.setSuffix(tr(' 分钟'))
        top.addWidget(self.chunk)
        top.addWidget(QLabel(tr('重叠')))
        self.overlap = QSpinBox()
        self.overlap.setRange(0, 3)
        self.overlap.setValue(hs.OVERLAP_MS // 60_000)
        self.overlap.setSuffix(tr(' 分钟'))
        top.addWidget(self.overlap)
        self.run_button = QPushButton(tr('生成汇总表'))
        self.run_button.setObjectName('highlightSummaryRun')
        self.run_button.clicked.connect(self.start)
        top.addWidget(self.run_button)
        top.addStretch(1)
        layout.addLayout(top)
        self.status = QLabel(tr('把整场字幕按块交给文字 AI，分段写出起止时间、分类、话题、摘要和高能切点；块与块重叠的部分会合并。'
                                '双击一行跳到这段开头。'))
        self.status.setWordWrap(True)
        self.status.setObjectName('highlightSummaryStatus')
        layout.addWidget(self.status)
        self.table = QTableWidget(0, len(hs.HEADERS))
        self.table.setObjectName('highlightSummaryTable')
        self.table.setHorizontalHeaderLabels([tr(h) for h in hs.HEADERS])
        self.table.setWordWrap(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        for column in range(len(hs.HEADERS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch if column in (6, 7)
                                        else QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._jump)
        layout.addWidget(self.table, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.copy_button = QPushButton(tr('复制 TSV'))
        self.copy_button.clicked.connect(self.copy_tsv)
        self.csv_button = QPushButton(tr('导出 CSV…'))
        self.csv_button.clicked.connect(self.export_csv)
        self.xlsx_button = QPushButton(tr('导出 Excel…'))
        self.xlsx_button.clicked.connect(self.export_xlsx)
        for button in (self.copy_button, self.csv_button, self.xlsx_button):
            button.setEnabled(False)
            bottom.addWidget(button)
        close = QPushButton(tr('关闭'))
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        layout.addLayout(bottom)

    def start(self):
        if self._job is not None:
            self._job.requestInterruption()
            self.status.setText(tr('正在取消，等当前这一块返回…'))
            return
        try:
            provider = self.provider_factory() if self.provider_factory else None
        except Exception as exc:  # noqa: BLE001
            self.status.setText(tr('文字 AI 不可用：') + str(exc))
            return
        if provider is None or self.project is None:
            self.status.setText(tr('还没有设置文字 AI。请先在设置的 AI 服务里选好服务。'))
            return
        self.run_button.setText(tr('取消'))
        self._job = _SummaryJob(self.project, provider, self.chunk.value() * 60_000, self.overlap.value() * 60_000,
                                self.danmaku_windows, self)
        self._job.again = self._whole
        self._job.connect_ui(self._job.progress, self._progress)
        self._job.connect_ui(self._job.done, self._finished)
        self._job.start()

    def _progress(self, done, total, label):
        if total:
            self.status.setText(tr('正在分析第 {index} / {total} 块 {label}', index=min(done + 1, total), total=total,
                                   label=label) if done < total else tr('正在合并…'))

    def _finished(self, rows, problems, error):
        self._job, self._whole = None, not problems and not error
        self.run_button.setText(tr('重新生成'))
        if error:
            self.status.setText(tr('没有生成：') + error)
            return
        self.set_rows(rows)
        text = tr('共 {count} 段。', count=len(rows))
        if problems:
            text += ' ' + tr('有 {count} 块没有结果：', count=len(problems)) + '；'.join(problems[:3])
        self.status.setText(text)

    def set_rows(self, rows):
        self.rows = list(rows)
        lines = hs.table(self.rows)[1:]
        self.table.setRowCount(len(lines))
        for r, line in enumerate(lines):
            for c, value in enumerate(line):
                cell = QTableWidgetItem(value)
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                cell.setToolTip(value)
                self.table.setItem(r, c, cell)
        self.table.resizeRowsToContents()
        for button in (self.copy_button, self.csv_button, self.xlsx_button):
            button.setEnabled(bool(self.rows))

    def _jump(self, row, _column):
        if self.seek and 0 <= row < len(self.rows):
            self.seek(self.rows[row].start_ms)

    def copy_tsv(self):
        QGuiApplication.clipboard().setText(hs.to_tsv(self.rows))
        self.status.setText(tr('已复制 {count} 行，可直接粘贴到表格软件。', count=len(self.rows)))

    def _target(self, suffix, label):
        name = Path(str(getattr(getattr(self.project, 'media', None), 'path', '') or 'highlights')).stem
        path, _ = QFileDialog.getSaveFileName(self, tr('导出选片汇总表'), f'{name}-选片汇总{suffix}',
                                              f'{label} (*{suffix})')
        return path

    def export_csv(self):
        path = self._target('.csv', 'CSV')
        if path:
            hs.write_csv(self.rows, path)
            self.status.setText(tr('已导出：') + path)

    def export_xlsx(self):
        path = self._target('.xlsx', 'Excel')
        if path:
            hs.write_xlsx(self.rows, path)
            self.status.setText(tr('已导出：') + path)

    def closeEvent(self, event):
        if self._job is not None:
            self._job.retire()
        super().closeEvent(event)


def open_highlight_summary(page) -> HighlightSummaryDialog | None:
    from ..design.studio_theme import studio_message_box
    project = getattr(page, 'project', None)
    if project is None or not getattr(project, 'cues', None):
        studio_message_box(page, QMessageBox.Icon.Information, tr('选片汇总表'), tr('这个工程还没有字幕。'))
        return None

    def provider():
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..providers.ai_providers import provider_for_stage
        from ..providers.llm_config import text_ai_key_missing
        settings = GLOBAL_PROVIDER_REGISTRY.settings()
        if text_ai_key_missing(settings, 'polish'):
            raise RuntimeError(tr('还没有设置文字 AI 的 API Key'))
        return provider_for_stage(settings, 'polish')

    def seek(ms, current=project):
        if getattr(page, 'project', None) is current and hasattr(page, '_seek'):
            page._seek(ms / 1000)
    dialog = HighlightSummaryDialog(page, project=project, provider_factory=provider, seek=seek)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.show()
    return dialog
