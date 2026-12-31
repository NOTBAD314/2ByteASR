"""后台导出与加入队列：队列按钮、队列面板、完成提醒。

2026-12-09 (user): while a video exports, open the next project and keep making subtitles; also
an add-to-queue choice. ``studio_render_queue`` runs the jobs one at a time; this module is what
the user sees of them:

* ``BackgroundExportButton`` sits in the home header and in the 字幕工作台 toolbar. It is hidden
  until this session has a queued, running or finished background job, then shows the running
  job's percent and how many wait. A click opens the panel.
* ``BackgroundExportPanel`` lists the jobs, with cancel, retry, remove, open folder, continue
  and clear finished.
* ``QueueWatch`` (one per application) brings queue changes from the worker threads to the GUI
  thread at most five times a second, and alerts when a background job finishes.

The previous session's work never starts implicitly. Interrupted exports
can only be restarted from the beginning after their inputs are checked.
"""

from __future__ import annotations

import threading
import time
import weakref
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QToolTip, QVBoxLayout, QWidget, QScrollArea, QMessageBox)

from ..design.themed_icons import install_themed_icon
from ..design.ui_widgets import AnimatedButton
from ..i18n import bind_text, tr

from .studio_render_queue import ACTIVE_STATUSES as UNFINISHED, HELD_STATUSES, FINISHED_STATUSES as FINISHED
REFRESH_MS = 200            # queue changes reach the screen at most this often
STARTUP_CHECK_MS = 4000     # after start-up settles, look for jobs the last session left


def _clock(seconds) -> str:
    seconds = max(0, int(seconds or 0))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def _alive(widget) -> bool:
    if widget is None:
        return False
    try:
        from shiboken6 import isValid
        return isValid(widget)
    except ImportError:
        return True


class QueueWatch(QObject):
    """The render queue as the GUI thread sees it."""

    changed = Signal()
    announced = Signal(str)
    _poke = Signal()
    entry_ended = Signal(object, str)         # any thread: (what ``prepare_entry`` returned, error)
    _instance: "QueueWatch | None" = None

    @classmethod
    def instance(cls) -> "QueueWatch":
        if cls._instance is None or not _alive(cls._instance):
            cls._instance = cls(QApplication.instance())
        return cls._instance

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self._poke.connect(self._schedule, Qt.ConnectionType.QueuedConnection)
        self.entry_ended.connect(self._entry_ended, Qt.ConnectionType.QueuedConnection)
        self.resuming: dict[object, str] = {}
        self.preparing: dict[object, Callable] = {}   # being laid out by a worker, not in the queue yet
        self.refused = ""                     # why an entry never got there, when its page was left by then
        self.queue = None
        self._old_ids: set[str] = set()       # listed before this session touched the queue
        self._statuses: dict[str, str] = {}
        self.session_ids: set[str] = set()
        self.rows: list[dict] = []
        self.history: list[dict] = []
        self._host_ref = None                 # an alert target, not an owner of the toolbar
        self._startup_checked = False
        self._owner_check = threading.Lock()
        self.startup_error = ""
        if QApplication.instance():
            QApplication.instance().aboutToQuit.connect(self._shutdown)
        from .studio_render_queue import existing_render_queue, on_queue_created, install_render_shutdown
        install_render_shutdown(QApplication.instance())
        on_queue_created(self._attach)
        queue = existing_render_queue()
        if queue is not None:
            self._attach(queue)

    # -- any thread ------------------------------------------------------------------------

    def _attach(self, queue) -> None:
        """Called by ``get_render_queue`` on whichever thread made the queue."""
        if self.queue is queue:
            return
        if self.queue is not None:
            self.queue.remove_listener(self._changed_any_thread)
        self._old_ids = {row["id"] for row in queue.summaries()}
        self.queue = queue
        self.startup_error = ""
        queue.add_listener(self._changed_any_thread)
        self._changed_any_thread()

    def _changed_any_thread(self) -> None:
        try:
            self._poke.emit()
        except RuntimeError:
            pass  # the application is closing

    # -- GUI thread ------------------------------------------------------------------------

    def _shutdown(self):
        if self.queue is not None:
            self.queue.remove_listener(self._changed_any_thread)

    def prepare_entry(self, page_open) -> object:
        """An export is on its way into the queue. ``page_open()``: the page can still say how that went."""
        entry = object()
        self.preparing[entry] = page_open
        self.refused = ""
        self.changed.emit()
        return entry

    def _entry_ended(self, entry, error: str) -> None:
        self.resuming.pop(entry, None)
        page_open = self.preparing.pop(entry, None)
        if error and page_open is not None and not page_open():
            self.refused = tr("有一个导出没能进队列：{reason}", reason=error)
            self.announce(self.refused)
        self.refresh()
        self.changed.emit()

    def _schedule(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def refresh(self) -> None:
        self._timer.stop()
        queue = self.queue
        rows = queue.try_summaries() if queue is not None else []
        if rows is None:
            # The worker is committing a snapshot. Keep showing the last usable rows.
            self._schedule()
            return
        finished_now = []
        for row in rows:
            job_id, status = row["id"], row["status"]
            before = self._statuses.get(job_id)
            if job_id not in self._old_ids or status == "Rendering" or (before is not None and before != status):
                self.session_ids.add(job_id)
            if before in UNFINISHED and status in FINISHED:
                finished_now.append(row)
        self._statuses = {row["id"]: row["status"] for row in rows}
        self.rows = [row for row in rows if row["id"] in self.session_ids or row["status"] not in {"Completed", "Cancelled"}]
        self.history = [row for row in rows if row["id"] not in self.session_ids
                        and row["status"] in {"Completed", "Cancelled"}]
        self.changed.emit()
        for row in finished_now:
            self._alert(row)

    @property
    def host(self):
        widget = self._host_ref() if self._host_ref is not None else None
        return widget if _alive(widget) else None

    def _host_widget(self):
        return self.host or QApplication.activeWindow()

    def _alert(self, row: dict) -> None:
        host = self._host_widget()
        if host is None:
            return
        if row["status"] == "Completed":
            from .export_notification import notify_export_completed
            notify_export_completed(host, Path(row["output_path"]))
        elif row["status"] == "Failed":
            QApplication.alert(host.window(), 0)

    def announce(self, text: str) -> None:
        """A short note next to the visible queue button (after it has had time to appear)."""
        QTimer.singleShot(REFRESH_MS * 2, self, lambda: self.announced.emit(text))

    def counts(self) -> dict[str, int]:
        found = dict.fromkeys(UNFINISHED | HELD_STATUSES | FINISHED, 0)
        for row in self.rows:
            found[row["status"]] = found.get(row["status"], 0) + 1
        return found

    def check_owner(self) -> None:
        queue = self.queue
        if queue is None or not queue.read_only or not self._owner_check.acquire(False):
            return

        def look():
            try:
                queue.refresh_owner()
                self.startup_error = ""
            except Exception as exc:
                self.startup_error = str(exc)
            finally:
                self._owner_check.release()
                self._changed_any_thread()

        threading.Thread(target=look, daemon=True, name="render-queue-owner-check").start()

    def check_last_session(self) -> None:
        """Once, off the GUI thread: list jobs the last session left unfinished."""
        if self._startup_checked:
            return
        self._startup_checked = True

        def look():
            try:
                from ..projects.studio_project import studio_data_root
                from .studio_render_queue import existing_render_queue, get_render_queue
                path = studio_data_root() / "render-queue.json"
                running = path.parent / "render-queue-work" / "running"
                if existing_render_queue() is not None or not (path.is_file()
                        or path.with_suffix(".json.recovery").is_file() or any(running.glob("*.json"))):
                    return
                from ..system.platform_media import ffmpeg_tool
                get_render_queue(ffmpeg_tool(), start=False)
            except Exception as exc:
                self.startup_error = str(exc)
                self._changed_any_thread()
                import logging
                logging.getLogger(__name__).warning("Could not read last session's render queue", exc_info=True)

        threading.Thread(target=look, daemon=True, name="render-queue-startup-check").start()


class BackgroundExportButton(AnimatedButton):
    """Hidden until there is something to show; a click opens the queue panel."""

    def __init__(self, parent: QWidget | None = None, *, studio: bool = False, refit=None) -> None:
        super().__init__("后台导出", parent)
        self._refit = refit   # the 字幕工作台 toolbar moves commands into ⋯ when this appears
        self.setObjectName("studioButton" if studio else "softAction")
        if studio:
            from ..design.presentation import button_role
            button_role(self, "secondary", icon="fa5s.layer-group")
        else:
            install_themed_icon(self, "fa5s.layer-group", "accent")
        bind_text(self, "后台导出与导出队列", property="toolTip")
        self.setVisible(False)
        self.clicked.connect(self.open_panel)
        self._panel = None
        self.watch = QueueWatch.instance()
        if self.watch.host is None:
            self.watch._host_ref = weakref.ref(self)
        self.watch.changed.connect(self.sync)
        self.watch.announced.connect(self._announce)
        if not self.watch._startup_checked:
            QTimer.singleShot(STARTUP_CHECK_MS, self, self.watch.check_last_session)
        self.sync()

    def sync(self) -> None:
        watch = self.watch
        counts = watch.counts()
        running = next((row for row in watch.rows if row["status"] == "Rendering"), None)
        if running is not None:
            percent = int(max(0.0, min(99.0, running["percent"])))
            if counts["Queued"]:
                bind_text(self, "后台导出 {percent}% · 还有 {count} 个", percent=percent, count=counts["Queued"])
            else:
                bind_text(self, "后台导出 {percent}%", percent=percent)
        elif watch.startup_error:
            bind_text(self, "导出队列读取失败")
        elif watch.refused:
            bind_text(self, "有导出没能开始")
        elif watch.preparing:
            bind_text(self, "正在准备导出")
        elif counts["Cancelling"]:
            bind_text(self, "正在取消导出")
        elif counts["Pausing"]:
            bind_text(self, "正在暂停导出")
        elif counts["Queued"]:
            bind_text(self, "导出排队中 · {count} 个", count=counts["Queued"])
        elif counts["Interrupted"]:
            bind_text(self, "{count} 个导出异常中断", count=counts["Interrupted"])
        elif counts["Paused"]:
            bind_text(self, "已暂停 · {count} 个", count=counts["Paused"])
        elif counts["Waiting"]:
            bind_text(self, "导出队列 · {count} 个未开始", count=counts["Paused"] + counts["Waiting"])
        elif counts["Failed"]:
            bind_text(self, "{count} 个导出失败", count=counts["Failed"])
        elif counts["Completed"]:
            bind_text(self, "后台导出完成 · {count} 个", count=counts["Completed"])
        elif watch.history:
            bind_text(self, "导出记录 · {count} 个", count=len(watch.history))
        else:
            bind_text(self, "后台导出")
        self.setProperty("emphasis", "warning" if (counts["Failed"] or watch.refused) and running is None else "")
        visible = bool(watch.rows or watch.history or watch.startup_error or watch.refused or watch.preparing)
        if self.parentWidget() is not None and visible != self.isVisible():
            # Never show a parentless button: that makes it a top-level window for a moment.
            self.setVisible(visible)
            if callable(self._refit):
                self._refit()

    def _announce(self, text: str) -> None:
        if not self.isVisible() or not self.window().isActiveWindow():
            return
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height() + 6)), tr(text), self)

    def open_panel(self) -> None:
        if _alive(self._panel) and self._panel.isVisible():
            self._panel.raise_()
            self._panel.activateWindow()
            return
        from ..diagnostics.editor_diagnostics import record
        record("background_queue.open", rows=len(self.watch.rows), native_tid=threading.get_native_id())
        self._panel = BackgroundExportPanel(self)
        self._panel.show_below(self)
        if self.watch.queue is not None:
            self.watch.check_owner()
        elif self.watch.startup_error:
            self.watch._startup_checked = False
            self.watch.check_last_session()


def _encoder_label(row):
    name = row.get("encoder", "")
    if row.get("output_kind") == "audio":
        return tr("连续音频")
    if not name or name == "auto":
        return tr("自动选择编码器")
    if name.endswith(("_nvenc", "_qsv", "_amf", "_mf", "_videotoolbox", "_vaapi")):
        return tr("硬件编码 · {name}", name=name)
    if name in ("copy", "stream_copy"):
        return tr("直接复制")
    return tr("软件编码 · {name}", name=name)


def _delivery_lines(row):
    state = row["status"]
    lines = []
    total = row.get("total_segments", 0)
    if state == "Rendering":
        lines.append(" · ".join(filter(None, (tr(row.get("stage_label") or row.get("stage") or ""), _encoder_label(row)))))
        if row.get("stage") == "encode":
            instant, avg, eta = row.get("instant_speed"), row.get("average_speed"), row.get("eta_seconds")
            speed = tr("实时 {n}×", n=f"{instant:.2f}") if instant is not None else tr("实时 —")
            average = tr("平均 {n}×", n=f"{avg:.2f}") if avg else tr("平均 —")
            left = tr("剩余约 {time}", time=_clock(eta)) if eta is not None else tr("正在估算剩余时间")
            lines.append(" · ".join((speed, average, left)))
    if total and state != "Completed":
        done = tr("已保存 {done}/{total} 段", done=row["completed_segments"], total=total)
        if row.get("resumable"):
            done += tr(" · 可恢复 {p}%（继续时复核）", p=row["checkpoint_percent"])
        if row.get("audio_ready"):
            done += tr(" · 音轨就绪")
        lines.append(done)
    if state == "Completed":
        lines.append(_encoder_label(row))
        if row.get("delta_summary"):
            lines.append(tr(row["delta_summary"]))
    if state in {"Paused", "Rendering", "Failed"} and row.get("recovery_reason"):
        lines.append(tr(row["recovery_reason"]))
    if row.get("advice") and row["advice"] != row["error"]:
        lines.append(row["advice"])
    if row.get("space_warning") and state in {"Rendering", "Failed"}:
        lines.append(tr(row["space_warning"]))
    return lines


class BackgroundExportPanel(QFrame):
    """The popup list of background jobs."""

    def __init__(self, anchor: QWidget) -> None:
        # A native Popup can disappear on the same mouse release that opened
        # it, or when the editor changes pages. Keep the manager modeless.
        super().__init__(anchor.window(), Qt.WindowType.Tool)
        self._opened_at = time.perf_counter()
        self._opened_cpu = time.thread_time()
        self.setWindowTitle(tr("导出队列"))
        self.setObjectName("backgroundExportPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMinimumSize(390, 235)
        self.watch = QueueWatch.instance()
        count = len(self.watch.rows or self.watch.history)
        self.resize(594, 304 if count <= 1 else 420 if count == 2 else 510)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel(tr("后台导出"))
        title.setObjectName("backgroundExportTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.note = QLabel()
        self.note.setObjectName("backgroundExportNote")
        head.addWidget(self.note)
        layout.addLayout(head)
        self.empty = QLabel(tr("没有后台导出。在导出页点「后台导出」或「加入队列」，就能边导出边编辑下一个工程。"))
        self.empty.setObjectName("backgroundExportNote")
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("queueRows")
        scroll.setObjectName("queueScroll")
        scroll.setWidget(content)
        self.rows_layout = QVBoxLayout(content)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.rows_layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        self.rows_layout.setSpacing(6)
        layout.addWidget(scroll)
        foot = QHBoxLayout()
        self.clear_button = QPushButton(tr("清除已结束记录"))
        self.clear_button.clicked.connect(lambda: self._act("clear_finished"))
        foot.addWidget(self.clear_button)
        self.history_button = QPushButton(tr("以往记录"))
        self.history_button.setCheckable(True)
        self.history_button.setChecked(bool(self.watch.history and not self.watch.rows))
        self.history_button.clicked.connect(self.update_rows)
        foot.addWidget(self.history_button)
        foot.addStretch(1)
        self.resume_waiting = QPushButton(tr("继续排队"))
        self.resume_waiting.setToolTip(tr("只继续上次还没开始的项目。暂停、中断和失败的任务需逐项确认。"))
        self.resume_waiting.clicked.connect(lambda: self._act("resume_waiting"))
        foot.addWidget(self.resume_waiting)
        close_button = QPushButton(tr("关闭"))
        close_button.clicked.connect(self.close)
        foot.addWidget(close_button)
        layout.addLayout(foot)
        self._key = None
        self._row_widgets: dict[str, dict] = {}
        self._more = QTimer(self)
        self._more.setSingleShot(True)
        self._more.timeout.connect(self._append_rows)
        self._apply_theme()
        self.watch.changed.connect(self.update_rows)
        self.update_rows()

    def _apply_theme(self) -> None:
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        t = theme_definition(theme_key())
        # The application already styles controls. Reapplying its full font and
        # control sheet here blocks the first Windows layout on font matching.
        self.setStyleSheet(f"""
QFrame#backgroundExportPanel {{ background: {t.control_background}; border: 1px solid {t.border}; border-radius: 12px; }}
QScrollArea#queueScroll, QWidget#queueRows {{ background: {t.control_background}; }}
QFrame#backgroundExportRow {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: 10px; }}
QLabel {{ color: {t.text}; background: transparent; }}
QLabel#backgroundExportTitle {{ font-size: 15px; font-weight: 700; }}
QLabel#backgroundExportNote, QLabel#backgroundExportStatus {{ color: {t.text_secondary}; font-size: 12px; }}
QLabel#backgroundExportStatus[tone="danger"] {{ color: {t.danger}; }}
QLabel#backgroundExportName {{ font-weight: 600; }}
QProgressBar {{ background: {t.border}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
QPushButton {{ min-height: 26px; padding: 0 10px; font-size: 12px; color: {t.text};
    background: {t.control_background}; border: 1px solid {t.border_strong}; border-radius: 8px; }}
QPushButton:hover {{ background: {t.selected}; border-color: {t.control_border_hover}; }}
QPushButton#queuePrimary {{ background: {t.accent_soft}; border-color: {t.accent}; font-weight: 600; }}
QPushButton:disabled {{ color: {t.text_secondary}; background: {t.panel}; border-color: {t.border}; }}
QPushButton:pressed {{ background: {t.accent_soft}; }}
QPushButton:focus {{ border-color: {t.focus}; }}
""")

    def show_below(self, anchor: QWidget) -> None:
        corner = anchor.mapToGlobal(QPoint(anchor.width(), anchor.height() + 6))
        x, y = corner.x() - self.width(), corner.y()
        screen = anchor.screen().availableGeometry() if anchor.screen() is not None else None
        if screen is not None:
            x = max(screen.left() + 8, min(x, screen.right() - self.width() - 8))
            if y + self.height() > screen.bottom() - 8:
                y = max(screen.top() + 8, anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 6)
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.watch.refused and self.empty.text() == self.watch.refused:
            self.watch.refused = ""           # it has been read
            self.watch.changed.emit()
        super().closeEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._opened_at is not None:
            from ..diagnostics.editor_diagnostics import record
            record("background_queue.paint", rows=len(self._row_widgets),
                   duration_ms=round((time.perf_counter() - self._opened_at) * 1000, 2),
                   cpu_ms=round((time.thread_time() - self._opened_cpu) * 1000, 2),
                   native_tid=threading.get_native_id())
            self._opened_at = None

    # -- rows ------------------------------------------------------------------------------

    def update_rows(self) -> None:
        # Waiting rows follow the worker's exact order. Older receipts are
        # separate and only appear on request.
        rows = list(self.watch.rows)
        self.history_button.setVisible(bool(self.watch.history))
        if self.history_button.isChecked():
            rows.extend(self.watch.history)
        moving = {"Queued"} | HELD_STATUSES
        self._moving = [r["id"] for r in rows if r["status"] in moving]
        rows = ([r for r in rows if r["status"] in UNFINISHED - {"Queued"}]
                + [r for r in rows if r["status"] == "Interrupted"]
                + [r for r in rows if r["status"] in moving]
                + [r for r in reversed(rows) if r["status"] in FINISHED - {"Interrupted"}])
        queue = self.watch.queue
        read_only = bool(queue and queue.read_only)
        self._rows = rows
        self._read_only = read_only
        self._positions = {r["id"]: n for n, r in enumerate(
            (r for r in rows if r["status"] in UNFINISHED), 1)}
        key = (read_only, tuple((row["id"], row["status"], row["restart_error"], row["output_path"], row.get("resumable"), row.get("retry_cpu")) for row in rows))
        if key != self._key:
            self._key = key
            self._rebuild()
        else:
            for row in rows[:len(self._row_widgets)]:
                self._fill(row)
        counts = self.watch.counts()
        warning = self.watch.startup_error or self.watch.refused or (tr("此队列由另一进程管理。请在原窗口操作，或退出原进程后重开面板。") if read_only else "")
        if not warning and queue is not None:
            warning = tr(getattr(queue.store, "recovery_notice", "") or "")
        self.empty.setVisible(bool(warning) or not rows)
        self.empty.setText(warning or tr("没有后台导出。"))
        self.clear_button.setVisible(not read_only and any(
            r.get("clearable", False) for r in rows))
        self.resume_waiting.setVisible(not read_only and counts["Waiting"] > 1)
        waiting = sum(counts[k] for k in UNFINISHED | HELD_STATUSES | {"Interrupted"})
        self.note.setText(tr("正在核对任务和素材…") if self.watch.resuming else
                          tr("还有 {count} 个未完成", count=waiting) if waiting else "")

    def _rebuild(self) -> None:
        self._more.stop()
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        self._row_widgets.clear()
        self._append_rows()

    def _append_rows(self) -> None:
        # First show a screenful with real actions. Keep all further widget
        # creation on the GUI thread, in small batches between paints.
        first = len(self._row_widgets)
        for row in self._rows[first:first + 6]:
            frame = QFrame()
            frame.setObjectName("backgroundExportRow")
            box = QVBoxLayout(frame)
            box.setContentsMargins(10, 8, 10, 8)
            box.setSpacing(5)
            name = QLabel(Path(row["output_path"]).name)
            name.setObjectName("backgroundExportName")
            name.setTextFormat(Qt.TextFormat.PlainText)
            name.setWordWrap(True)
            name.setToolTip(row["output_path"])
            header = QHBoxLayout()
            header.addWidget(name, 1)
            job_id, state = row["id"], row["status"]
            if not self._read_only and job_id in self._moving and len(self._moving) > 1:
                for caption, action, edge in (("上移", "move_up", 0), ("下移", "move_down", -1)):
                    move = QPushButton(tr(caption))
                    move.setEnabled(self._moving[edge] != job_id)
                    move.clicked.connect(lambda _=False, j=job_id, a=action: self._act(a, j))
                    header.addWidget(move)
            box.addLayout(header)
            status = QLabel()
            status.setObjectName("backgroundExportStatus")
            status.setWordWrap(True)
            status.setTextFormat(Qt.TextFormat.PlainText)
            box.addWidget(status)
            # A parentless bar shown before addWidget becomes a transient
            # native window and gets the application's full root theme.
            bar = QProgressBar(frame)
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setVisible(row["status"] in UNFINISHED or row.get("resumable", False))
            box.addWidget(bar)
            actions = QHBoxLayout()
            actions.addStretch(1)
            buttons = [("详情", lambda _=False, j=job_id: self._detail(j))]
            if state == "Completed":
                buttons.append(("打开文件夹", lambda _=False, p=row["output_path"]: self._reveal(p)))
            if not self._read_only:
                if state in {"Queued", "Rendering"}:
                    label = "暂停并重算" if state == "Rendering" and row.get("recovery_reason") else "暂停"
                    buttons.append((label, lambda _=False, j=job_id: self._act("pause", j)))
                if state in (UNFINISHED | HELD_STATUSES) - {"Cancelling"}:
                    buttons.append(("取消", lambda _=False, j=job_id: self._act("cancel", j)))
                if row.get("resumable"):
                    buttons.append(("继续导出", lambda _=False, j=job_id: self._act("resume", j)))
                    if row.get("retry_cpu"):
                        buttons.append(("用 CPU 重试", lambda _=False, j=job_id: self._act("retry", j)))
                elif state in HELD_STATUSES:
                    buttons.append(("开始导出", lambda _=False, j=job_id: self._act("retry", j)))
                elif state in {"Failed", "Cancelled", "Interrupted"} and not row["restart_error"]:
                    buttons.append(("重新导出", lambda _=False, j=job_id: self._act("retry", j)))
                if state in FINISHED | HELD_STATUSES:
                    buttons.append(("移除", lambda _=False, j=job_id: self._act("remove", j)))
            for label, callback in buttons:
                button = QPushButton(tr(label))
                if label in {"继续导出", "开始导出", "重新导出"}:
                    button.setObjectName("queuePrimary")
                if label == "移除" and row.get("resumable"):
                    button.setToolTip(tr("同时移除这次未交付的断点，保留已交付的文件。"))
                button.clicked.connect(callback)
                actions.addWidget(button)
            box.addLayout(actions)
            self.rows_layout.addWidget(frame)
            self._row_widgets[job_id] = {"status": status, "bar": bar}
            self._fill(row)
        if len(self._row_widgets) < len(self._rows):
            self._more.start(8)

    def _fill(self, row: dict) -> None:
        widgets = self._row_widgets.get(row["id"])
        if widgets is None:
            return
        status, bar = widgets["status"], widgets["bar"]
        state = row["status"]
        tone = ""
        if state == "Rendering":
            text = tr("正在导出 {percent}% · 已用 {elapsed}", percent=int(min(99.0, row["percent"])),
                      elapsed=_clock(row["elapsed_seconds"]))
            bar.setValue(round(min(99.0, row["percent"]) * 10))
        elif state == "Queued":
            position = self._positions.get(row["id"], 0)
            text = tr("排队第 {position} 个", position=max(1, position))
            bar.setValue(0)
        elif state == "Cancelling":
            text = tr("正在取消导出")
        elif state == "Pausing":
            text = tr("正在停止编码，保留已验证的段…")
        elif state in HELD_STATUSES:
            text = tr("已暂停") if state == "Paused" else tr("上次排队的任务，尚未开始")
        elif state == "Interrupted":
            text = tr(row["error"])
            tone = "danger"
        elif state == "Completed":
            from .picture_notices import warning_lines
            text = "\n".join([tr("已完成"), *map(tr, row.get("fallbacks", ())),
                              *warning_lines(row.get("picture_fallback_frames", 0), row.get("hdr_8bit"),
                                             row.get("puppet_fallback_frames", 0))])
        elif state == "Failed":
            first = (row["error"] or "").strip().splitlines()[0] if (row["error"] or "").strip() else ""
            text = tr("失败：{reason}", reason=first[:160])
            if row.get("retry_cpu") and not row.get("resumable"):
                text += "\n" + tr("点「重新导出」会改用 CPU 编码重做，时间会长一些，画质和文件大小可能略有不同。")
            status.setToolTip(row["error"] or "")
            tone = "danger"
        else:
            text = tr("已取消")
        if row.get("resumable"):
            bar.setValue(round(row["checkpoint_percent"]*10))
        extra = _delivery_lines(row)
        status.setText("\n".join([text, *extra]))
        if status.property("tone") != tone:
            status.setProperty("tone", tone)
            status.style().unpolish(status)
            status.style().polish(status)

    # -- actions ---------------------------------------------------------------------------

    def _detail(self, job_id):
        row = next((r for r in self._rows if r["id"] == job_id), None)
        if row is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle(tr("导出详情"))
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("\n".join(filter(None, [
            self._row_widgets[job_id]["status"].text(),
            tr("输出：{path}", path=row["output_path"]),
            tr("素材：{path}", path=row["media_path"]),
            tr("工程：{path}", path=row["project_path"]) if row["project_path"] else "",
            tr("任务：{id}", id=job_id), row["updated_at"], row["error"], row["restart_error"],
            row.get("space"), row.get("message"), row.get("recovery_reason"), row.get("delta_summary"),
        ])))
        box.exec()

    def _act(self, name: str, job_id: str | None = None) -> None:
        queue = self.watch.queue
        if queue is None:
            return
        if name == "remove" and any(r["id"] == job_id and r.get("completed_segments") for r in self._rows
                                    if r["status"] != "Completed"):
            answer = QMessageBox.question(self, tr("移除导出任务"),
                tr("移除后将一并删除这次任务的断点，下一次可能需要重新编码。已交付的文件会保留。要移除吗？"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        if name in {"retry", "resume", "resume_waiting"}:
            watch = self.watch
            if (job_id or "waiting") in watch.resuming.values():
                return
            entry = watch.prepare_entry(lambda: False)
            watch.resuming[entry] = job_id or "waiting"
            self.note.setText(tr("正在核对任务和素材…"))

            def check():
                error = ""
                try:
                    if name == "resume_waiting":
                        queue.resume_waiting()
                    else:
                        getattr(queue, name)(job_id)
                except Exception as exc:
                    error = str(exc)
                try:
                    watch.entry_ended.emit(entry, error)
                except RuntimeError:
                    pass  # application is closing

            threading.Thread(target=check, daemon=True, name="render-queue-recheck").start()
            return
        try:
            method = getattr(queue, name)
            result = method(job_id) if job_id is not None else method()
            self.watch.refresh()
            if result is False:
                self.note.setText(tr("任务状态已变化，请查看详情"))
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, tr("导出队列"), str(exc))

    def _reveal(self, path: str) -> None:
        from ..system.file_manager import reveal_file
        reveal_file(path)


def follow_enabled(source: QWidget, target: QWidget) -> None:
    """``target`` is enabled exactly when ``source`` is (the export page enables 加入队列 in many places)."""

    class _Follow(QObject):
        def eventFilter(self, watched, event):
            if event.type() == QEvent.Type.EnabledChange:
                target.setEnabled(watched.isEnabled())
            return False

    follower = _Follow(source)
    source.installEventFilter(follower)
    target.setEnabled(source.isEnabled())


def confirm_close_with_background_exports(parent) -> bool:
    """Closing the app interrupts running exports; ask first."""
    from .studio_render_queue import existing_render_queue
    queue = existing_render_queue()
    preparing = len(QueueWatch._instance.preparing) if _alive(QueueWatch._instance) else 0
    rows = queue.summaries() if queue is not None and not queue.read_only else []
    active = [row for row in rows if row["status"] == "Rendering"]
    if not preparing and not active and not (rows and queue.running and any(row["status"] == "Queued" for row in rows)):
        return True
    from PySide6.QtWidgets import QMessageBox
    count = preparing + sum(row["status"] in UNFINISHED for row in rows)
    answer = QMessageBox.question(
        parent, tr("后台导出还没完成"),
        tr("还有 {count} 个导出没完成。关闭后可在导出队列中继续，已保存的独立段会重新校验。没有可用断点的任务需要从头导出。要关闭吗？",
           count=count),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
    return answer == QMessageBox.StandardButton.Yes
