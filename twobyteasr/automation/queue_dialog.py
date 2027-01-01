"""Native batch queue. Heavy work is owned by the same --batch process as an external harness."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import queue
import threading

from PySide6.QtCore import QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QStackedWidget,
                               QStyledItemDelegate, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..media.media_intake import SUPPORTED_MEDIA_SUFFIXES
from ..projects.series_store import SeriesStore
from .desktop import DesktopSession
from .intake import discover
from .profile import AutomationProfile, series_profile
from .queue_store import QueueStore, TERMINAL
from .report import item_report

STATES = dict(pending="待处理", recognizing="识别中", postprocessing="后处理中", exporting="导出中",
              done="已完成", failed="失败", skipped="已跳过")
TARGETS = dict(project="工作台工程", srt="SRT", ass="ASS", jianying="剪映草稿", video="压制成片")


def _button(text, action, *, primary=False):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.setProperty("primary", primary)
    if action:
        b.clicked.connect(action)
    return b


def _theme_css(t):
    return f"""
    QDialog#automationQueue, QDialog#automationProfile {{background:{t.app_background};color:{t.text}}}
    #automationQueue QLabel, #automationProfile QLabel, #automationQueue QCheckBox, #automationProfile QCheckBox
        {{color:{t.text};background:transparent}}
    #automationQueue QLabel[muted="true"] {{color:{t.text_secondary}}}
    #automationQueue QPushButton, #automationQueue QComboBox, #automationQueue QLineEdit,
    #automationProfile QPushButton, #automationProfile QComboBox, #automationProfile QLineEdit,
    #automationProfile QSpinBox, #automationProfile QDoubleSpinBox {{
        border:1px solid {t.border};background:{t.surface};color:{t.text};border-radius:7px;
        padding:6px 11px;min-height:20px}}
    #automationQueue QComboBox, #automationProfile QComboBox {{padding-right:22px}}
    #automationQueue QPushButton:hover, #automationProfile QPushButton:hover,
    #automationQueue QComboBox:hover, #automationQueue QLineEdit:focus {{border-color:{t.accent}}}
    #automationQueue QPushButton[primary="true"], #automationProfile QPushButton[primary="true"] {{
        background:{t.accent};border:1px solid {t.accent};color:{t.text_on_accent};font-weight:600;padding:7px 18px}}
    #automationQueue QPushButton[primary="true"]:hover {{background:{t.accent_hover}}}
    #automationQueue QPushButton:disabled, #automationProfile QPushButton:disabled,
    #automationQueue QLineEdit:disabled, #automationQueue QComboBox:disabled {{
        background:{t.surface_muted}; color:{t.text_muted};border:1px solid {t.border}}}
    #automationQueue QFrame#dropArea {{background:{t.surface};border:1px dashed {t.border_strong};border-radius:10px}}
    #automationQueue QTreeWidget, #automationProfile QListWidget {{
        color:{t.text};background:{t.surface};border:1px solid {t.border};border-radius:9px;
        selection-background-color:{t.selected};selection-color:{t.text};outline:none}}
    #automationQueue QTreeWidget::item {{padding:10px 3px;border-bottom:1px solid {t.border}}}
    #automationProfile QListWidget::item {{padding:5px}}
    #automationQueue QHeaderView::section {{background:{t.panel};border:0;color:{t.text_secondary};
        padding:10px 4px;font-weight:500}}
    #automationQueue QTreeWidget::item:selected {{background:{t.selected};color:{t.text}}}
    """


class _Progress(QStyledItemDelegate):
    def __init__(self, parent, theme):
        super().__init__(parent)
        self.theme = theme

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        value, state = index.data(Qt.UserRole) or (0, "pending")
        rect = option.rect.adjusted(7, 0, -55, 0)
        rect.setTop(rect.center().y() - 3)
        rect.setHeight(6)
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.theme.border))
        painter.drawRoundedRect(rect, 3, 3)
        if value:
            color = {"done": self.theme.success, "skipped": self.theme.text_muted,
                     "failed": self.theme.danger}.get(state, self.theme.accent)
            painter.setBrush(QColor(color))
            rect.setWidth(max(3, round(rect.width() * value / 100)))
            painter.drawRoundedRect(rect, 3, 3)
        painter.setPen(QColor(self.theme.text_secondary))
        painter.drawText(option.rect.adjusted(0, 0, -8, 0), Qt.AlignRight | Qt.AlignVCenter, f"{value}%")
        painter.restore()


class QueueDialog(QDialog):
    scanned = Signal(object, str)

    def __init__(self, owner):
        super().__init__(owner)
        from ..app.main_ui_helpers import _active_theme_definition
        self.owner = owner
        self.setObjectName("automationQueue")
        self.setWindowTitle("批量自动化队列")
        self.setAcceptDrops(True)
        self.resize(1050, 655)
        self.setMinimumSize(860, 510)
        self.theme = _active_theme_definition()
        self.setStyleSheet(_theme_css(self.theme))
        self.session = DesktopSession()
        self.store = None
        self.profile = AutomationProfile()
        self.rows = {}
        self.items_by_index = {}
        self.busy = False
        self.scanning = False
        self.scanned.connect(self._add_inputs)
        QApplication.instance().aboutToQuit.connect(self.session.shutdown)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 20)
        outer.setSpacing(14)

        def bar():
            line = QHBoxLayout()
            line.setSpacing(8)
            outer.addLayout(line)
            return line

        head = bar()
        self.summary = QLabel()
        self.summary.setStyleSheet("font-size:15px;font-weight:600")
        head.addWidget(self.summary)
        head.addStretch()
        self.history = _button("最近队列", self._history)
        self.new = _button("新建队列", self._new)
        self.watch_button = _button("监听文件夹", self._watch)
        head.addWidget(self.watch_button)
        head.addWidget(self.history)
        head.addWidget(self.new)

        options = bar()
        options.addWidget(QLabel("系列配方"))
        self.recipes = QComboBox()
        self.recipes.setMinimumWidth(164)
        self.recipes.setAccessibleName("系列配方")
        self.recipes.activated.connect(self._recipe)
        options.addWidget(self.recipes, 1)
        self.edit = _button("编辑配方", self._edit)
        options.addWidget(self.edit)
        self.files = _button("导入 / 导出", None)
        menu = QMenu(self.files)
        menu.addAction("导入配方 JSON…", self._import)
        menu.addAction("导出配方 JSON…", self._export)
        self.files.setMenu(menu)
        options.addWidget(self.files)
        self.local = QCheckBox("仅本机")
        self.local.setChecked(True)
        self.local.setToolTip("费用上限为 0 美元。所有不能保证零费用的识别请求将在发送前停止。")
        options.addWidget(self.local)
        options.addSpacing(8)
        self.pick_files = _button("添加素材", self._pick_files)
        self.pick_dir = _button("添加文件夹", self._pick_dir)
        options.addWidget(self.pick_files)
        options.addWidget(self.pick_dir)

        destination = bar()
        destination.addWidget(QLabel("输出目录"))
        self.output = QLineEdit()
        self.output.setAccessibleName("输出目录")
        self.output.setPlaceholderText("默认在第一条素材旁新建 2ByteASR-batch 文件夹")
        destination.addWidget(self.output, 1)
        self.browse = _button("选择目录", self._output)
        destination.addWidget(self.browse)
        self.formats = QLabel()
        self.formats.setProperty("muted", True)
        destination.addWidget(self.formats)

        self.stack = QStackedWidget()
        self.empty = empty = QFrame()
        empty.setObjectName("dropArea")
        box = QVBoxLayout(empty)
        box.addStretch()
        for text, size in (("将文件夹或多个音视频拖到这里", 18),
                           ("按配方逐条识别和导出，失败的条目可以单独重试。", 13)):
            hint = QLabel(text, alignment=Qt.AlignCenter)
            hint.setStyleSheet(f"font-size:{size}px;color:{self.theme.text if size == 18 else self.theme.text_secondary}")
            box.addWidget(hint)
        box.addStretch()
        self.stack.addWidget(empty)
        table = self.table = QTreeWidget()
        table.setAccessibleName("队列素材")
        table.setRootIsDecorated(False)
        table.setUniformRowHeights(True)
        table.setSelectionBehavior(QTreeWidget.SelectRows)
        table.setHeaderLabels(["素材", "状态", "当前步骤", "进度", "字幕 / 待听校", "用时"])
        table.header().setStretchLastSection(False)
        table.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for i, width in enumerate((94, 177, 140, 115, 78), 1):
            table.setColumnWidth(i, width)
        table.setItemDelegateForColumn(3, _Progress(table, self.theme))
        table.itemSelectionChanged.connect(self._selection)
        self.stack.addWidget(table)
        outer.addWidget(self.stack, 1)
        self.note = QLabel()
        self.note.setTextFormat(Qt.PlainText)
        self.note.setProperty("muted", True)
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(34)
        outer.addWidget(self.note)

        bottom = bar()
        self.remove = _button("移除选中", self._remove)
        self.retry = _button("重试此条", self._retry)
        self.review = _button("工作台复核", self._review)
        self.report = _button("打开日报", self._report)
        for button in (self.remove, self.retry, self.review, self.report):
            bottom.addWidget(button)
        bottom.addStretch()
        self.pause = _button("暂停", self._pause)
        self.cancel = _button("取消队列", self._cancel)
        self.run_button = _button("开始处理", self._start, primary=True)
        for button in (self.pause, self.cancel, self.run_button):
            bottom.addWidget(button)
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self._drain)
        self._new()

    def _set_profile(self, profile):
        self.profile = profile
        self.output.setText(profile.output_dir)
        self.formats.setText("  ·  ".join(TARGETS[k] for k in profile.exports))
        self.recipes.clear()
        self.recipes.addItem(profile.name, None)
        self.recipes.addItem("本机字幕 · 默认", "")
        for record in SeriesStore().list():
            self.recipes.addItem("系列 · " + record.name, record.id)
        self.recipes.setCurrentIndex(0)

    def _recipe(self, index):
        sid = self.recipes.itemData(index)
        if sid is not None:
            try:
                self._set_profile(series_profile(sid) if sid else AutomationProfile())
                self.note.setText("已选择系列配方" if sid else "已恢复默认配方")
            except (OSError, ValueError) as exc:
                self.recipes.setCurrentIndex(0)
                self.note.setText(str(exc))

    def _current_profile(self):
        return replace(self.profile, output_dir=self.output.text().strip())

    def _edit(self):
        from .profile_dialog import ProfileDialog
        editor = ProfileDialog(self._current_profile(), self)
        if editor.exec() == QDialog.Accepted:
            self._set_profile(editor.profile)
            self.note.setText("配方已绑定到系列文件夹。" if editor.bound else "配方已应用到本次队列。")
        editor.deleteLater()

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入自动化配方", "", "配方 (*.json)")
        if path:
            try:
                self._set_profile(AutomationProfile.load(path))
                self.note.setText("已导入配方，请核对本机资源和输出目录。")
            except (OSError, ValueError) as exc:
                self.note.setText(f"导入失败 · {exc}")

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出自动化配方", "automation.json", "配方 (*.json)")
        if path:
            try:
                self._current_profile().save(path)
                self.note.setText(f"已保存配方 · {path}")
            except (OSError, ValueError) as exc:
                self.note.setText(f"无法保存配方 · {exc}")

    def _pick_files(self):
        pattern = " ".join("*" + s for s in sorted(SUPPORTED_MEDIA_SUFFIXES))
        paths, _ = QFileDialog.getOpenFileNames(self, "选择音视频", "", f"音视频 ({pattern})")
        self.add_paths(paths)

    def _pick_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "选择素材文件夹")
        if folder:
            self.add_paths([folder])

    def _output(self):
        folder = QFileDialog.getExistingDirectory(self, "选择输出目录", self.output.text())
        if folder:
            self.output.setText(folder)

    def _watch(self):
        if self.watch_dir:
            self.watch_dir = ""
            self.note.setText("已移除监听目录，手动添加的素材仍会处理。")
        else:
            folder = QFileDialog.getExistingDirectory(self, "监听文件夹中的新素材")
            if not folder:
                return
            self.watch_dir = folder
            self.note.setText(f"开始后持续监听 {folder}，文件稳定 3 秒再加入。")
        self._controls()

    def dragEnterEvent(self, event):
        if self.pick_files.isEnabled() and any(url.isLocalFile() for url in event.mimeData().urls()):
            self.empty.setStyleSheet(f"QFrame#dropArea {{border:2px dashed {self.theme.accent};"
                                     f"background:{self.theme.accent_soft};border-radius:10px}}")
            self.note.setText("松开即可加入素材。文件夹内的音视频会一起加入。")
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.empty.setStyleSheet("")
        self.note.setText("可拖入文件夹或多个音视频。")
        event.accept()

    def dropEvent(self, event):
        self.empty.setStyleSheet("")
        if self.pick_files.isEnabled():
            self.add_paths([url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()

    def add_paths(self, paths):
        if not paths or self.busy or self.scanning or self.store:
            return
        self.scanning = True
        self._controls()
        self.note.setText("正在读取素材列表…")

        def scan():
            try:
                found, error = discover(paths), ""
            except (ValueError, OSError) as exc:
                found, error = [], str(exc)
            self.scanned.emit(found, error)
        threading.Thread(target=scan, name="batch-intake", daemon=True).start()

    def _add_inputs(self, paths, error):
        self.scanning = False
        seen = {Path(row["source"]) for row in self.rows.values()}
        previous = len(self.rows)
        self.table.setUpdatesEnabled(False)
        try:
            for path in paths:
                if path not in seen:
                    self._item(dict(index=len(self.rows) + 1, source=str(path), state="pending", outputs={}))
        finally:
            self.table.setUpdatesEnabled(True)
        added = len(self.rows) - previous
        self.note.setText(error or (f"已添加 {added} 条素材。可继续拖入，或开始处理。" if added else "没有新的可用音视频。"))
        self._controls()

    def _clear(self):
        self.table.clear()
        self.rows.clear()
        self.items_by_index.clear()
        self.store = None

    def _new(self):
        self.watch_dir = ""
        self._clear()
        self._set_profile(AutomationProfile())
        self.local.setChecked(True)
        self.note.setText("也可以从「最近队列」继续未完成的任务。")
        self._controls()

    def _remove(self):
        picked = self._selected()
        if not picked or self.store:
            return
        rows = [r for r in self.rows.values() if r is not picked]
        self._clear()
        for index, row in enumerate(rows, 1):
            self._item(dict(row, index=index))
        self._controls()

    def _history(self):
        menu = QMenu(self)
        for store in QueueStore.recent():
            title = f"{store.created_at[:16].replace('T', ' ')} UTC   {store.profile.name}   ·   {store.id[:6]}"
            menu.addAction(title, lambda checked=False, s=store: self._restore(s))
            if len(menu.actions()) == 20:
                break
        if not menu.actions():
            menu.addAction("还没有保存的队列").setEnabled(False)
        menu.addSeparator()
        menu.addAction("从队列目录打开…", self._open_directory)
        menu.exec(self.history.mapToGlobal(self.history.rect().bottomLeft()))
        menu.deleteLater()

    def _open_directory(self):
        folder = QFileDialog.getExistingDirectory(self, "选择含 queue.json 的队列目录")
        if folder:
            try:
                self._restore(QueueStore.open(folder))
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self.note.setText(f"无法打开队列 · {exc}")

    def _restore(self, store):
        try:
            rows = store.items()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.note.setText(f"读取队列失败 · {exc}")
            return
        self._clear()
        self.store = store
        self.watch_dir = store.watch
        self._set_profile(store.profile)
        self.local.setChecked(True)
        for row in rows:
            self._item(item_report(row))
        self.note.setText(f"已载入队列 {store.id[:8]}，完成的步骤会保留。")
        self._controls()

    def _item(self, row):
        index = row["index"]
        self.rows[index] = row
        if index not in self.items_by_index:
            self.items_by_index[index] = QTreeWidgetItem(self.table)
        entry = self.items_by_index[index]
        state = row["state"]
        entry.setData(0, Qt.UserRole, index)
        entry.setText(0, f"{index:02d}   {Path(row['source']).name}")
        entry.setToolTip(0, row["source"])
        entry.setText(1, STATES[state])
        entry.setForeground(1, QBrush(QColor({"failed": self.theme.danger, "done": self.theme.success,
                                               "pending": self.theme.text_muted, "skipped": self.theme.text_muted}
                                              .get(state, self.theme.accent))))
        failure = {"recognizing": "识别失败", "postprocessing": "后处理失败", "exporting": "导出失败"}
        step = {"done": "输出已核对", "failed": failure.get(row.get("failed_stage"), "待重试"),
                "skipped": "复用已有输出", "pending": "等待处理", "recognizing": "语音识别",
                "postprocessing": "整理字幕和工程"}.get(state, TARGETS.get(row.get("target"), "导出"))
        if row.get("superseded"):
            step = "等待文件稳定"
        if row.get("paid_pending"):
            step = "请核对付费回执"
        entry.setText(2, step)
        entry.setToolTip(2, row.get("error") or row.get("skip_reason") or step)
        entry.setText(4, f"{row['cue_count']} / {row['needs_review']}" if row.get("cue_count") else "—")
        elapsed = row.get("elapsed_seconds", 0)
        entry.setText(5, f"{elapsed:.1f} 秒" if elapsed else "—")
        self._progress(row)

    def _progress(self, row, fraction=0.):
        state = row["state"]
        # Equal completed steps, with only a bounded fraction of the current one.
        steps = len(self.profile.exports) + 2
        completed = len(row["outputs"]) + int(bool(row["outputs"]) or state == "postprocessing")
        percent = 100 if state in TERMINAL else min(99, int((completed + fraction) * 100 / steps))
        self.items_by_index[row["index"]].setData(3, Qt.UserRole, (percent, state))

    def _selected(self):
        entry = self.table.currentItem()
        return self.rows.get(entry.data(0, Qt.UserRole)) if entry else None

    def _selection(self):
        row = self._selected()
        if row:
            details = [row.get("error") or row.get("skip_reason") or row["source"]]
            if row.get("cue_count"):
                details += [f"低置信度 {row['low_confidence']} 句", f"待听校 {row['needs_review']} 句"]
            self.note.setText("  ·  ".join(details))
        self._controls()

    def _controls(self):
        row = self._selected() or {}
        editable = not (self.busy or self.scanning or self.store)
        for widget in (self.pick_files, self.pick_dir, self.edit, self.files, self.recipes, self.output, self.browse):
            widget.setEnabled(editable)
        self.local.setEnabled(not self.busy and not (self.store and self.store.max_cost_usd is not None))
        self.watch_button.setVisible(self.store is None)
        self.watch_button.setEnabled(editable)
        self.watch_button.setText("移除监听" if self.watch_dir else "监听文件夹")
        self.watch_button.setToolTip(self.watch_dir or "新素材复制完成后自动加入")
        self.history.setEnabled(not self.busy and not self.scanning)
        self.new.setEnabled(not self.busy and not self.scanning)
        self.remove.setVisible(self.store is None)
        self.remove.setEnabled(editable and bool(row))
        self.retry.setVisible(self.store is not None)
        self.retry.setEnabled(not self.busy and row.get("state") == "failed" and not row.get("paid_pending"))
        self.review.setEnabled(bool(row.get("outputs", {}).get("project")) and row.get("state") in
                               ("done", "failed", "skipped", "pending"))
        self.report.setEnabled(bool(self.store and (self.store.directory / "batch-report.md").is_file()))
        self.stack.setCurrentIndex(int(bool(self.rows)))
        self.pause.setVisible(self.busy)
        self.cancel.setVisible(self.busy)
        self.pause.setEnabled(not self.session.stopping)
        self.cancel.setEnabled(not self.session.stopping)
        self.pause.setText("继续" if self.session.control.paused.is_set() else "暂停")
        self.run_button.setVisible(not self.busy)
        states = [row["state"] for row in self.rows.values()]
        done, skipped, failed = map(states.count, ("done", "skipped", "failed"))
        left = len(states) - done - skipped
        watching = bool(self.watch_dir)
        watch_text = "继续监听" if self.store else "开始监听"
        self.run_button.setText(watch_text if watching else "继续未完成队列" if self.store and left else
                                "核对并补齐输出" if self.store else "开始处理")
        self.run_button.setEnabled(not self.busy and not self.scanning and bool(states or watching))
        empty = ("正在监听" if self.busy else "等待开始监听") if watching else "等待添加素材"
        self.summary.setText(f"共 {len(states)} 条    完成 {done}    失败 {failed}    跳过 {skipped}    "
                             f"待处理 {states.count('pending')}" if states else empty)

    def _start(self, checked=False, *, only=None):
        if self.busy or self.scanning or not (self.rows or self.watch_dir):
            return
        if not self.local.isChecked():
            from .native_asr import recognition_settings
            try:
                _, paid, _ = recognition_settings(self.profile)
            except (OSError, ValueError) as exc:
                self.note.setText(str(exc))
                return
            if (paid or self.profile.translation == "text-ai") and QMessageBox.question(self, "使用已配置的服务",
                    "此配方会将音频或字幕发给已配置的服务，可能产生费用。允许本次队列使用吗？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        try:
            self.session.start(profile=self._current_profile(), inputs=[row["source"] for row in self.rows.values()],
                               store=self.store, only=only, local_only=self.local.isChecked(), watch=self.watch_dir)
        except (OSError, ValueError, RuntimeError) as exc:
            self.note.setText(str(exc))
            return
        self.busy = True
        self.note.setText("正在准备队列。关闭此窗口后仍会在后台处理。")
        self._controls()
        self.timer.start()

    def _pause(self):
        if self.session.control.paused.is_set():
            self.session.command("resume")
            self.note.setText("队列已继续。")
        else:
            self.session.command("pause")
            self.note.setText("已请求暂停。当前步骤结束后暂停，可以随时继续或取消。")
        self._controls()

    def _cancel(self):
        self.session.command("cancel")
        self.note.setText("正在取消，等待当前进程退出并保留断点…")
        self._controls()

    def _retry(self):
        selected = self._selected()
        if selected and selected["state"] == "failed" and not selected["paid_pending"]:
            self._start(only=selected["index"])

    def _review(self):
        row = self._selected() or {}
        path = row.get("outputs", {}).get("project")
        if not path or not Path(path).is_file():
            self.note.setText("没有找到工作台工程，请检查输出目录。")
            return

        def ready(studio):
            cue = next((c for c in studio.project.cues if c.id == row.get("review_cue_id")), None)
            if cue:
                studio.select_cue(cue.id)
                studio._seek(cue.start_ms / 1000)
        self.hide()
        self.owner.open_studio_project(path, mode="edit", source="automation", on_ready=ready)

    def _report(self):
        if not self.store:
            return
        path = self.store.directory / "batch-report.md"
        try:
            content = path.read_text(encoding="utf8")
        except OSError as exc:
            self.note.setText(f"读取日报失败 · {exc}")
            return
        view = QDialog(self)
        view.setObjectName("automationReport")
        view.setAttribute(Qt.WA_DeleteOnClose)
        view.setWindowTitle("批量自动化日报")
        view.resize(810, 600)
        layout = QVBoxLayout(view)
        layout.setContentsMargins(18, 16, 18, 16)
        body = QTextBrowser()
        body.setOpenLinks(False)
        body.setOpenExternalLinks(False)
        body.document().setMarkdown(content, QTextDocument.MarkdownFeature.MarkdownNoHTML)
        body.moveCursor(QTextCursor.Start)
        layout.addWidget(body)
        bar = QHBoxLayout()
        bar.addWidget(_button("打开日报目录", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))))
        bar.addStretch()
        bar.addWidget(_button("关闭", view.accept))
        layout.addLayout(bar)
        view.show()
        self.report_view = view

    def _drain(self):
        changed = False
        for _ in range(120):
            try:
                event = self.session.events.get_nowait()
            except queue.Empty:
                break
            kind = event["event"]
            if kind == "queue":
                try:
                    self.store = QueueStore.open(event["directory"])
                except (ValueError, KeyError, OSError, TypeError) as exc:
                    self._cancel()
                    self.note.setText(f"读取队列出错 · {exc}")
                    continue
                self.output.setText(str(self.store.output))
                self.note.setText(f"正在监听 {self.store.watch}，关闭窗口后会继续处理。" if self.store.watch else
                                  "处理过程中可关闭窗口，稍后从任务中心查看进度。")
                changed = True
            elif kind == "item":
                self._item(event)
                if event.get("error") and not self.session.stopping:
                    self.note.setText(f"第 {event['index']} 条 · {event['error']}")
                changed = True
            elif kind == "progress" and event["index"] in self.rows:
                idx = event["index"]
                self.items_by_index[idx].setText(2, event["label"])
                total = event.get("total") or 0
                if total:
                    self._progress(self.rows[idx], min(1., max(0., float(event["completed"]) / float(total))))
            elif kind == "retry":
                self.note.setText(f"第 {event['index']} 条正在重试 · {event['error']}")
            elif kind == "exit":
                self.timer.stop()
                self.busy = False
                left = sum(r["state"] not in TERMINAL for r in self.rows.values())
                success = f"单条处理完成，还有 {left} 条未完成。" if left else "处理完成，选中素材可在工作台复核。"
                status = {0: success, 3: "有素材处理失败，选中后可单独重试。",
                          4: "费用上限已拦截可能收费的请求。请使用本机配方或新建队列。",
                          130: "已取消。完成的步骤已保留，可以继续未完成队列。"}
                self.note.setText(event["error"] or status.get(event["code"], "进程已停止，请查看日报。"))
                changed = True
        if changed:
            self._controls()


def show_queue(owner):
    dialog = getattr(owner, "automation_queue", None)
    if dialog is None:
        dialog = owner.automation_queue = QueueDialog(owner)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
