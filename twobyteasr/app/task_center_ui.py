"""One task shelf per application. Qt never waits for a database, hash or model."""
import json
import os
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
import time

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ..system.task_center import ACTIVE, PENDING, RETRY, MODES, Center
from .task_workflows import HANDLERS, STEPS, files, workflow

LABELS = dict(Queued="排队", Preparing="准备", Running="进行中", Pausing="正在暂停",
              Paused="已暂停", Cancelling="正在取消", Cancelled="已取消", Recoverable="可恢复",
              Failed="失败", Completed="已完成", PartiallyCompleted="部分完成",
              WaitingForResource="等待资源", Waiting="等待", Interrupted="已中断", Rendering="压制中")
HISTORY = {"Failed", "Completed", "Cancelled"}


class Service:
    def __init__(self, root):
        self.root = root
        self.commands, self.imports, self.rows = Queue(128), Queue(16), Queue(8)
        self.stop = Event()
        self.busy = False
        self.message = ""
        self.summary = ""
        self.mode = ""
        self.pending = 0
        self.importing = False
        self.thread = Thread(target=self.run, name="TaskController")
        self.reader = Thread(target=self.prepare, name="TaskInputs", daemon=True)
        self.thread.start()
        self.reader.start()

    def send(self, *args):
        try:
            self.commands.put_nowait(args)
        except Full:
            self.message = "待处理操作较多，请稍后重试"

    def prepare(self):
        while not self.stop.is_set():
            try:
                paths, steps = self.imports.get(timeout=.2)
            except Empty:
                continue
            self.importing = True
            n = skipped = 0
            issue = ""
            try:
                for path in files(paths):
                    if self.stop.is_set():
                        return
                    self.message = "核对素材  " + path.name
                    try:
                        batch = list(workflow(path, steps, self.stop))
                        while not self.stop.is_set():
                            try:
                                self.commands.put(("submit", batch), timeout=.2)
                                n += 1
                                break
                            except Full:
                                pass
                    except (OSError, ValueError) as exc:
                        skipped += 1
                        issue = str(exc)
                        continue
                self.message = (f"已核对 {n} 个素材，跳过 {skipped} 个。{issue}" if skipped else
                                f"已核对 {n} 个素材，相同步骤自动去重" if n else "没有支持的音视频或 SRT")
            except Exception as exc:
                self.message = str(exc)

            finally:
                self.importing = False

    def run(self):
        center = None
        try:
            center = Center(self.root, HANDLERS)
            self.mode = center.mode
            latest = center.sql("select changed from jobs order by changed desc limit 1 offset 300").fetchone()
            since = latest[0] if latest else 0
            older_until = since
            older_since = 0
            while not self.stop.is_set():
                for _ in range(32):
                    try:
                        name, *args = self.commands.get_nowait()
                    except Empty:
                        break
                    try:
                        if name == "render":
                            from ..exports.studio_render_queue import existing_render_queue
                            queue = existing_render_queue()
                            if queue and args[1] in ("pause", "cancel", "retry"):
                                if not getattr(queue, args[1])(args[0]):
                                    self.message = "压制状态已变化，请查看压制队列"
                        else:
                            {"submit": center.submit, "mode": center.set_mode, "action": center.command,
                             "close": center.close_project}[name](*args)
                    except Exception as exc:
                        self.message = str(exc)
                from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR
                foreground = GLOBAL_RESOURCE_GOVERNOR.snapshot()
                center.busy = self.busy or foreground.playback or foreground.dragging
                center.tick()
                if not self.rows.full() and older_since < older_until:
                    batch = center.sql("""select * from jobs where changed>? and changed<=?
                        and state not in ('Completed','Failed','Cancelled') order by changed limit 100""",
                        (older_since, older_until)).fetchall()
                    if batch:
                        older_since = batch[-1]["changed"]
                        self.rows.put_nowait([dict(r) for r in batch])
                    else:
                        older_since = older_until
                if not self.rows.full() and center.serial > since:
                    rows = center.changes(since, count=64)
                    if rows:
                        since = rows[-1]["changed"]
                        self.rows.put_nowait(rows)
                self.pending = center.sql("select count(*) from jobs where state not in ('Completed','Failed','Cancelled')").fetchone()[0]
                used = center.used
                models = ", ".join(ctx.task.model for ctx,*_ in center.running.values() if ctx.task.model)
                self.summary = (f"{len(center.running)} 项执行中    {self.pending-len(center.running)} 项待处理"
                                f"     ·     已分配  CPU × {used['cpu']}    内存 {used['ram']} MB"
                                f"    显存 {used['vram']} MB  {models[:40]}")
                center.ready.wait(.16 if center.running else .3)
                center.ready.clear()
        except Exception as exc:
            self.message = "任务中心已停止  " + str(exc)
        finally:
            self.stop.set()
            if center:
                center.close()

    def unfinished(self):
        batch = getattr(self, "automation", None)
        return (self.pending or self.importing or not self.imports.empty() or not self.commands.empty()
                or bool(batch and batch.active))

    def shutdown(self):
        self.stop.set()
        self.thread.join(timeout=4)


def button(layout, text, callback):
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(callback)
    layout.addWidget(b)
    return b


class Panel(QDialog):
    def __init__(self, root, owner=None):
        super().__init__(owner)
        self.owner = owner
        self.setWindowTitle("兔白字幕  ·  任务中心")
        self.resize(1020, 570)
        self.setAcceptDrops(True)
        self.last_edit = 0
        self.steps = ["audio"]
        self.items = {}
        self.records = {}
        self.external = set()
        self.setObjectName("taskCenter")
        from .main_ui_helpers import _active_theme_definition
        t = _active_theme_definition()
        self.setStyleSheet(f"""
        QDialog#taskCenter {{ background:{t.app_background}; color:{t.text} }}
        #taskCenter QLabel {{ color:{t.text}; background:transparent }}
        #taskCenter QPushButton, #taskCenter QComboBox {{ background:{t.surface}; color:{t.text};
            border:1px solid {t.border}; border-radius:7px; padding:7px 12px }}
        #taskCenter QPushButton:hover {{ border-color:{t.accent} }}
        #taskCenter QPushButton:disabled {{ color:{t.text_muted}; background:{t.surface_muted} }}
        #taskCenter QPushButton[primary="true"] {{ background:{t.accent}; color:{"white" if t.on_accent_is_light else "black"}; border-color:{t.accent} }}
        #taskCenter QTreeWidget {{ border:1px solid {t.border}; border-radius:9px; background:{t.surface};
            color:{t.text}; outline:0; selection-background-color:{t.selected}; selection-color:{t.text} }}
        #taskCenter QTreeWidget::item {{ padding:7px 2px }}
        #taskCenter QHeaderView::section {{ background:{t.panel}; color:{t.text_muted}; padding:8px; border:0 }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)
        def bar():
            row = QHBoxLayout()
            layout.addLayout(row)
            return row
        top = bar()
        title = QLabel("任务中心")
        title.setStyleSheet("font-size:23px;font-weight:600")
        top.addWidget(title)
        top.addStretch()
        if owner:
            self.automation_button = button(top, "批量自动化队列", self.open_automation)
        self.mode = QComboBox()
        self.mode.addItems(MODES)
        self.mode.setCurrentIndex(1)
        top.addWidget(self.mode)
        if owner:
            button(top, "转入后台", self.hide)
        self.summary = QLabel("正在读取任务…")
        layout.addWidget(self.summary)
        row = bar()
        button(row, "添加素材", self.pick).setProperty("primary", True)
        button(row, "添加文件夹", self.folder)
        self.plan = button(row, "流程  ·  提取音频", self.configure)
        if owner:
            ai = button(row, "AI 识别", lambda: None)
            menu = QMenu(ai)
            menu.addAction("添加影片并配置识别流程…", self.recognize)
            menu.addAction("查看识别记录与恢复选项", self.history)
            if os.environ.get("TWOBYTEASR_ASR_NEXTGEN") == "1":
                from .live_ingest_ui import add_action
                add_action(menu, self)
            ai.setMenu(menu)
        row.addStretch()
        self.filter = QComboBox()
        self.filter.addItems(["全部工作", "正在执行", "排队与暂停", "需要处理", "历史记录 · 最近 300 条"])
        self.filter.currentIndexChanged.connect(self.refilter)
        row.addWidget(self.filter)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setSelectionBehavior(QTreeWidget.SelectRows)
        self.table.setUniformRowHeights(True)
        self.recent = {}
        self.table.setHeaderLabels(["素材 / 任务", "状态", "当前阶段", "进度", "用时 / 剩余", "优先级"])
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(0, QHeaderView.Stretch)
        for i, w in enumerate([108, 205, 76, 130, 72], 1):
            self.table.setColumnWidth(i, w)
        self.table.itemSelectionChanged.connect(self.controls)
        layout.addWidget(self.table, 1)
        self.notice = QLabel("可拖入多个素材。结果另存到原文件旁，关闭工程后独立文件任务继续。")
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.PlainText)
        layout.addWidget(self.notice)
        row = bar()
        self.actions = {}
        for name, label in (("pause","暂停"),("resume","继续"),("cancel","取消"),("retry","重试"),
                            ("up","提高优先级"),("down","降低优先级"),("details","诊断"),("open","打开结果")):
            self.actions[name] = button(row, label, lambda checked=False, n=name: self.act(n))
        self.controls()
        self.service = Service(root)
        self.mode.activated.connect(lambda _: self.service.send("mode", self.mode.currentText()))
        app = QApplication.instance()
        app.installEventFilter(self)
        app.aboutToQuit.connect(self.service.shutdown)
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.next_external = 0

    def closeEvent(self, event):
        if not self.owner and self.service.unfinished():
            if QMessageBox.question(self, "退出任务中心", "退出会中断当前工作，保留已完成步骤。确定退出吗？",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                event.ignore()
                return
        super().closeEvent(event)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.Wheel):
            self.last_edit = time.monotonic()
        return False

    def open_automation(self):
        from ..automation.queue_dialog import show_queue
        self.service.automation = show_queue(self.owner).session
        self.hide()

    def configure(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("自定义流程")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("勾选步骤，拖动调整启动顺序。独立步骤可并行。\n波形需先提取音频。检查与文稿导出仅支持 SRT。"))
        view = QListWidget()
        view.setDragDropMode(QListWidget.InternalMove)
        for kind in dict.fromkeys([*self.steps, *STEPS]):
            item = QListWidgetItem(STEPS[kind][0], view)
            item.setData(Qt.UserRole, kind)
            item.setCheckState(Qt.Checked if kind in self.steps else Qt.Unchecked)
        layout.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            steps = [view.item(i).data(Qt.UserRole) for i in range(view.count())
                     if view.item(i).checkState() == Qt.Checked]
            if steps:
                self.steps = steps
                self.plan.setText("流程  ·  " + STEPS[steps[0]][0] + (f" 等 {len(steps)} 步" if len(steps)>1 else ""))
                self.plan.setToolTip(" → ".join(STEPS[k][0] for k in steps))
        dialog.deleteLater()

    def enqueue(self, paths):
        if paths:
            try:
                self.service.imports.put_nowait((paths, list(self.steps)))
                self.notice.setText("正在读取素材…")
            except Full:
                self.notice.setText("导入队列已满，请稍后重试")

    def recognize(self):
        paths = QFileDialog.getOpenFileNames(self, "添加到字幕识别，确认模型与费用后再开始")[0]
        if paths:
            self.owner.import_media(paths)
            self.hide()

    def history(self):
        self.owner._open_recognition_history()
        self.hide()

    def pick(self):
        self.enqueue(QFileDialog.getOpenFileNames(self, "选择音视频或 SRT")[0])

    def folder(self):
        path = QFileDialog.getExistingDirectory(self, "添加文件夹中的素材")
        if path:
            self.enqueue([path])

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.enqueue([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])
        event.acceptProposedAction()


    def current(self):
        item = self.table.currentItem()
        return self.records.get(item.data(0, Qt.UserRole)) if item and not item.isHidden() else None

    def controls(self):
        row = self.current()
        enabled = set()
        if row:
            state = row["state"]
            enabled.add("details")
            if state == "Completed" and row["data"]["output"]:
                enabled.add("open")
            if state in PENDING or (state in ("Running","Preparing") and row["data"]["recovery"]=="checkpoint"):
                enabled.add("pause")
            if state == "Paused":
                enabled.add("resume")
            if state in RETRY and (not row.get("attempt") or row["data"]["recovery"]!="none"):
                enabled.add("retry")
            if state in PENDING:
                enabled.update(("up","down"))
            if state in PENDING + ("Running","Preparing","Pausing","Paused","Recoverable","PartiallyCompleted","Rendering"):
                enabled.add("cancel")
            if row.get("external"):
                enabled.difference_update(("up","down"))
                if row["external"] == "render":
                    if state in ("Interrupted","Waiting"):
                        enabled.add("retry")
                    if state=="Recoverable":
                        enabled.difference_update(("retry","cancel"))
                if row["external"] == "observe":
                    enabled.intersection_update(("details",))
                if row["external"] == "asr":
                    enabled.intersection_update(("details","cancel"))
        for action, b in self.actions.items():
            b.setEnabled(action in enabled)

    def act(self, action):
        row = self.current()
        if not row:
            return
        data = row["data"]
        if action == "details":
            box = QMessageBox(self)
            box.setWindowTitle("任务诊断")
            box.setTextFormat(Qt.PlainText)
            box.setText(row["error"] or row["stage"] or LABELS.get(row["state"],row["state"]))
            box.setInformativeText(f"输入  {data['input']}\n结果  {data['output']}\n模型  {data.get('model') or '无'}"
                                   f"\n尝试  {row.get('attempt', '由原队列管理')}    恢复  {data['recovery']}")
            box.setDetailedText(json.dumps(data, indent=2, ensure_ascii=False))
            box.exec()
        elif action == "open":
            path = Path(data["output"])
            if path.suffix.lower() in {".mp4",".mkv",".mov",".wav",".mp3",".txt",".json",".jpg",".png",".srt"}:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        elif row.get("external") == "asr":
            if self.owner._active_recognition_job()==data["id"]:
                self.hide()
                self.owner._confirm_active_recognition_cancel(data["id"])
        elif row.get("external") == "render":
            self.service.send("render",data["id"],"retry" if action=="resume" else action)
        else:
            self.service.send("action",row["id"],action)

    def visible(self, state):
        return (True, state in ACTIVE + ("Rendering",), state in PENDING + ("Paused",),
                state in ("Failed","Recoverable","PartiallyCompleted","Interrupted"), state in HISTORY)[self.filter.currentIndex()]

    def refilter(self):
        for k, item in self.items.items():
            item.setHidden(not self.visible(self.records[k]["state"]))
        self.controls()

    def update_row(self, row):
        key, state = row["id"], row["state"]
        data = row.get("data") or json.loads(row["spec"])
        row["data"] = data
        if not row.get("external"):
            self.recent.pop(key, None)
            if state in HISTORY:
                self.recent[key] = True
            if len(self.recent) > 300:
                old = next(iter(self.recent))
                self.recent.pop(old)
                self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(self.items.pop(old)))
                self.records.pop(old)
        self.records[key] = row
        if key not in self.items:
            self.items[key] = QTreeWidgetItem(self.table)
            self.items[key].setData(0, Qt.UserRole, key)
        item = self.items[key]
        p, seconds = row["progress"], row["elapsed"]
        eta = f"约 {int(seconds*(1-p)/p)}s" if seconds and .01<p<1 and state in ("Running","Rendering") else "—"
        title = STEPS.get(data["kind"], (data["kind"],))[0] + "   " + Path(data["input"]).name
        values = [title, LABELS.get(state,state), row["error"] or row["stage"],
                  f"{int(100*p)}%" if p else "—", f"{round(seconds,1)}s / {eta}" if seconds else "—", str(row.get("rank","—"))]
        for i, value in enumerate(values):
            if value != item.text(i):
                item.setText(i, value)
                item.setToolTip(i, value)
        item.setHidden(not self.visible(state))

    def sync_external(self):
        from ..exports.studio_render_queue import existing_render_queue
        queue = existing_render_queue()
        rows = queue.try_summaries() if queue else []
        if rows is None:
            return
        now = set()
        def add(source, key, kind, path, output, state, stage, p, elapsed, error):
            uid = source + ":" + key
            now.add(uid)
            self.update_row(dict(id=uid, external=source, state=state, stage=stage, error=error,
                                 progress=p, elapsed=elapsed, data=dict(id=key,kind=kind,input=str(path),
                                 output=str(output),recovery="原队列")))
        for r in rows:
            add("render",r["id"],"影片压制",r["media_path"],r["output_path"],r["status"],
                r["stage"],(r["percent"] or 0)/100,r["elapsed_seconds"] or 0,r["error"])
        o = self.owner
        job = o._active_recognition_job()
        if job:
            progress = o.progress_bar
            add("asr",job,"语音识别",o._background_current,"","Running",
                o.progress_stage.text()+" "+o._background_fraction,
                max(0,progress.value())/max(1,progress.maximum()),0,"")
        studio = getattr(o,"_studio_page_instance",None)
        save = getattr(getattr(studio, "_persistence_queue", None), "active", None)
        if save:
            add("observe","save","工程保存",save.path,"","Running",save.kind,0,0,"")
        worker = getattr(studio, "_ai_worker", None)
        if worker and worker.is_alive():
            add("observe","studio-ai","工作台 AI",getattr(studio,"project_path",""),"","Running","等待答复",0,0,"")
        for widget in QApplication.topLevelWidgets():
            name = type(widget).__name__
            if name == "ModelDownloadDialog" and getattr(widget,"process",None) and widget.process.state().value:
                add("observe",str(id(widget)),"模型下载",widget.windowTitle(),"","Running",
                    widget.progress_status.text(),max(0,widget.progress.value())/max(1,widget.progress.maximum()),0,"")
            if name == "SubtitleTranslationDialog" and getattr(widget,"_thread",None) is not None:
                add("observe",str(id(widget)),"字幕翻译",widget.windowTitle(),"","Running",
                    widget.status.text(),max(0,widget.progress.value())/100,0,"")
        for key in self.external-now:
            self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(self.items.pop(key)))
            self.records.pop(key)
        self.external = now

    def refresh(self):
        studio = getattr(self.owner,"_studio_page_instance",None)
        playing = not getattr(getattr(studio,"video",None),"_paused",True)
        self.service.busy = playing or time.monotonic()-self.last_edit < 3
        if not self.isVisible():
            return
        if self.service.mode:
            self.mode.setCurrentText(self.service.mode)
            self.service.mode = ""
        if self.service.message:
            self.notice.setText(self.service.message)
            self.service.message = ""
        self.summary.setText("本地队列    " + self.service.summary)
        try:
            changed = self.service.rows.get_nowait()
        except Empty:
            changed = ()
        if changed:
            self.table.setUpdatesEnabled(False)
            try:
                for row in changed:
                    self.update_row(row)
            finally:
                self.table.setUpdatesEnabled(True)
        if self.owner and time.monotonic() >= self.next_external:
            self.next_external = time.monotonic()+1
            self.sync_external()
        self.controls()


def show_center(owner):
    from ..runtime_paths import user_data_root
    if not getattr(owner, "user_tasks", None):
        owner.user_tasks = Panel(user_data_root() / "user-tasks", owner)
    owner.user_tasks.show()
    owner.user_tasks.raise_()
    owner.user_tasks.activateWindow()


if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    view = Panel(Path.home()/".2byte-task-preview")
    view.show()
    sys.exit(app.exec())
