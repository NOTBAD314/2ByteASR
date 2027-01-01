"""The recovery center's local storage view. All disk work runs off the UI thread."""
from __future__ import annotations

from threading import Event

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..design.soft_message import soft_question
from ..i18n import tr
from ..storage.storage_service import StorageService
from .version_vault import Vault


def _bytes(n):
    for unit in ('B', 'KiB', 'MiB', 'GiB'):
        if n < 1024 or unit == 'GiB':
            return f'{n:.1f} {unit}' if unit != 'B' else f'{n} B'
        n /= 1024


class DiskSpaceDialog(QDialog):
    def __init__(self, center):
        super().__init__(center)
        self.setObjectName('versionDiskSpace')
        self.setWindowTitle(tr('本机磁盘空间'))
        self.resize(835, 450)
        self.page = center.page
        self.vault = Vault()
        self.report = None
        self.task = None
        self.busy = Event()
        self._watch = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        self.summary = QLabel(tr('正在清点文件…'))
        self.summary.setStyleSheet('font-size:18px;font-weight:600')
        layout.addWidget(self.summary)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setHeaderLabels([tr('类别'), tr('文件占用'), tr('保留与清理')])
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setStyleSheet('QTreeWidget::item {min-height:30px;padding:2px 8px;}')
        layout.addWidget(self.table)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        row = QHBoxLayout()
        layout.addLayout(row)

        def button(label, fn):
            control = QPushButton(tr(label))
            control.setAutoDefault(False)
            control.clicked.connect(fn)
            row.addWidget(control)
            return control

        self.refresh = button('重新清点', self.scan)
        self.retry = button('重试外部备份', self.retry_pending)
        self.clean = button('清理未用缓存…', self.clean_caches)
        self.trim = button('回收版本并压缩…', self.reclaim)
        row.addStretch()
        self.close_button = button('关闭', self.reject)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self._check)
        self.finished.connect(self._stop_watch)
        self.scan()

    def _occupied(self):
        from ..storage.storage_ui import app_busy
        return app_busy(self.page.window(), manual=True)

    def _run(self, work, message, *, changing=False):
        from .version_browser import _reader
        if self.task is not None:
            return
        if changing and self._occupied():
            self._stop_watch()
            self.note.setText(tr('其他任务仍在运行，请完成后再清理。'))
            return
        self.busy.clear()
        for button in (self.refresh, self.retry, self.clean, self.trim):
            button.setEnabled(False)
        self.note.setText(message)
        try:
            self.task = _reader.submit(work)
        except RuntimeError as error:
            self._stop_watch()
            self.refresh.setEnabled(True)
            self.note.setText(str(error))
            return
        self.poll.start(80)

    def _stop_watch(self, *_):
        self.busy.set()
        if self._watch is not None:
            runtime, callback = self._watch
            self._watch = None
            runtime.unsubscribe(callback)

    def _check(self):
        if self._occupied():
            self.busy.set()
        if not self.task.done():
            return
        self.poll.stop()
        self._stop_watch()
        task, self.task = self.task, None
        self.refresh.setEnabled(True)
        try:
            result = task.result()
            if result is None:
                self.parent().guard(self.parent().refresh)
                self.scan()
            else:
                self._show(result)
        except Exception as error:
            self.note.setText(tr('操作未完成') + ' · ' + str(error)[:280])

    def _service(self):
        # Take the open graph on the Qt thread. No worker may consult a widget.
        from ..storage.storage_ui import loaded_media_graph
        from .save_ownership import access
        project = getattr(self.page, 'project', None)
        owner = self.page.window()
        if project is None:
            graph = loaded_media_graph(owner)
        else:
            with access(project):
                graph = loaded_media_graph(owner)
                if graph is None:
                    from .studio_project import borrowed_media_records
                    from copy import deepcopy
                    graph = (deepcopy(dict(borrowed_media_records(project), schema_version=project.schema_version,
                                          media=dict(path=project.media.path), edit_sequence=project.edit_sequence)),
                             str(getattr(self.page, 'project_path', '') or 'unsaved.2byteproj'))
        from .unified_document import attached
        writer = attached(project)
        head = getattr(writer, 'head', None)
        session = getattr(self.page, 'session', None)
        generation = getattr(session, 'generation', None)
        runtime = getattr(project, '_studio_state_runtime', None)
        revision = getattr(runtime, 'revision', None)
        if runtime is not None:
            def changed(*_):
                self.busy.set()
            runtime.subscribe(changed)
            self._watch = runtime, changed
        def invalidated():
            # No Qt access here. The queue, editor and references can change
            # between the initial snapshot and the last unlink.
            return (self.busy.is_set() or getattr(project, '_studio_state_runtime', None) is not runtime
                    or getattr(runtime, 'revision', None) != revision
                    or attached(project) is not writer or getattr(writer, 'head', None) != head
                    or getattr(session, 'project', project) is not project
                    or getattr(session, 'generation', None) != generation)
        return StorageService(manual_busy=invalidated, media_references=lambda: graph)

    def scan(self):
        service, vault = self._service(), self.vault
        self._run(lambda: service.version_space(vault), tr('正在核对备份库、缓存和导出暂存…'))

    def _show(self, report):
        previous, self.report = self.report, report
        self.summary.setText(tr('本机占用') + '  ' + _bytes(report.total_bytes))
        self.table.clear()
        def row(label, size, detail):
            item = QTreeWidgetItem([tr(label), _bytes(size), detail])
            item.setToolTip(1, f'{size:,} B')
            item.setToolTip(2, detail)
            self.table.addTopLevelItem(item)
        for name, catalog in [('版本主库', report.primary), ('保护副本', report.standby)]:
            detail = tr('索引和其他开销 {overhead}，可复用空闲页 {free}',
                        overhead=_bytes(catalog.overhead_bytes), free=_bytes(catalog.free_bytes))
            if catalog.sidecar_bytes:
                detail += tr('，辅助文件 {size}', size=_bytes(catalog.sidecar_bytes))
            if catalog.index_bytes is not None:
                detail += tr('，其中索引 {size}', size=_bytes(catalog.index_bytes))
            row(name, catalog.total_bytes, detail)
        row('代理缓存', report.proxy, tr('只清理已登记且原素材可用的代理。预览代理由播放器管理。'))
        row('预渲染缓存', report.render, tr('保留在用片段、播放清单和无法确认归属的文件。'))
        row('导出暂存', report.export, tr('保留运行中的导出和续算断点（{size}）。', size=_bytes(report.checkpoints)))
        detail = tr('两份版本库共 {size}，容量目标 {limit}。待完成的外部备份有 {count} 份。',
                    size=_bytes(report.vault_bytes), limit=_bytes(report.budget_bytes), count=report.pending)
        if report.errors:
            detail += ' ' + tr('清点不完整，暂不清理。') + str(report.errors[0])[:150]
        elif previous and not previous.errors and previous.total_bytes > report.total_bytes:
            detail += ' ' + tr('比上次清点减少 {amount}。', amount=_bytes(previous.total_bytes - report.total_bytes))
        else:
            detail += ' ' + tr('空闲页已计入文件占用，压缩后才会释放给系统。')
        self.note.setText(detail)
        self.clean.setEnabled(not report.errors and bool(report.candidates or report.scratch))
        self.trim.setEnabled(not report.errors and bool(report.vault_bytes))
        self.retry.setEnabled(bool(report.pending))

    def retry_pending(self):
        from .version_service import retry_mirrors
        vault = self.vault
        self._run(lambda: retry_mirrors(vault), tr('正在重试原位置的外部备份…'))

    def clean_caches(self):
        if not soft_question(self, tr('清理未使用的缓存？'),
                tr('只删除已确认归属的缓存和中断的导出暂存。工程、成片、续算断点与版本历史都会保留。'),
                accept_text=tr('清理'), destructive=True):
            return
        service, report = self._service(), self.report
        def work():
            result = service.clean_version_space(report)
            if result.failed:
                raise OSError(tr('有文件清理失败，请重新清点。'))
        self._run(work, tr('正在核对文件身份和占用…'), changing=True)

    def reclaim(self):
        if not soft_question(self, tr('按当前保留规则回收版本？'),
                tr('将永久删除符合回收条件的旧版本，再压缩两份本机库。重要版本、每类最新版本、保留期内的每日代表版本和待复制版本不会删除。外部库不变。'),
                accept_text=tr('回收并压缩'), destructive=True):
            return
        vault = self.vault
        def work():
            vault.prune(vault.options())
            vault.compact_unused()
        self._run(work, tr('正在校验并压缩本机版本库…'), changing=True)
