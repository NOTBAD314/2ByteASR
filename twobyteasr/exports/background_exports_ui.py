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

Jobs the last session left unfinished are listed as waiting to continue; they only resume when
the user asks (or adds a new job, which starts the queue as before).
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QToolTip, QVBoxLayout, QWidget)

from ..design.themed_icons import install_themed_icon
from ..design.ui_widgets import AnimatedButton
from ..i18n import bind_text, tr

UNFINISHED = frozenset({"Queued", "Rendering"})
FINISHED = frozenset({"Completed", "Failed", "Cancelled"})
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
        self.queue = None
        self._old_ids: set[str] = set()       # listed before this session touched the queue
        self._statuses: dict[str, str] = {}
        self.session_ids: set[str] = set()
        self.rows: list[dict] = []
        self.host = None                      # its window gets the completion alert
        self._startup_checked = False
        from .studio_render_queue import existing_render_queue, on_queue_created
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
        queue.add_listener(self._changed_any_thread)
        self._changed_any_thread()

    def _changed_any_thread(self) -> None:
        try:
            self._poke.emit()
        except RuntimeError:
            pass  # the application is closing

    # -- GUI thread ------------------------------------------------------------------------

    def _schedule(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def refresh(self) -> None:
        self._timer.stop()
        queue = self.queue
        rows = queue.summaries() if queue is not None else []
        finished_now = []
        for row in rows:
            job_id, status = row["id"], row["status"]
            before = self._statuses.get(job_id)
            if job_id not in self._old_ids or status == "Rendering" or (before is not None and before != status):
                self.session_ids.add(job_id)
            if before in UNFINISHED and status in FINISHED:
                finished_now.append(row)
        self._statuses = {row["id"]: row["status"] for row in rows}
        self.rows = [row for row in rows if row["id"] in self.session_ids or row["status"] in UNFINISHED]
        self.changed.emit()
        for row in finished_now:
            self._alert(row)

    def _host_widget(self):
        host = self.host if _alive(self.host) else None
        return host or QApplication.activeWindow()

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
        found = {"Queued": 0, "Rendering": 0, "Completed": 0, "Failed": 0, "Cancelled": 0}
        for row in self.rows:
            found[row["status"]] = found.get(row["status"], 0) + 1
        return found

    def waiting_to_continue(self) -> bool:
        """Queued jobs that nothing will start (the last session's, before the user resumes)."""
        queue = self.queue
        counts = self.counts()
        return bool(queue is not None and counts["Queued"] and not counts["Rendering"] and not queue.running)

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
                if existing_render_queue() is not None or not path.is_file():
                    return
                payload = json.loads(path.read_text(encoding="utf-8-sig"))
                if not any(str(item.get("status")) in UNFINISHED for item in payload.get("jobs", [])):
                    return
                from ..system.platform_media import ffmpeg_tool
                get_render_queue(ffmpeg_tool(), start=False)
            except Exception:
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
        if not _alive(self.watch.host):
            self.watch.host = self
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
        elif counts["Queued"]:
            if watch.waiting_to_continue():
                bind_text(self, "导出队列待继续 · {count} 个", count=counts["Queued"])
            else:
                bind_text(self, "导出排队中 · {count} 个", count=counts["Queued"])
        elif counts["Failed"]:
            bind_text(self, "{count} 个导出失败", count=counts["Failed"])
        elif counts["Completed"]:
            bind_text(self, "后台导出完成 · {count} 个", count=counts["Completed"])
        else:
            bind_text(self, "后台导出")
        self.setProperty("emphasis", "warning" if counts["Failed"] and running is None else "")
        visible = bool(watch.rows)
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
            self._panel.close()
            return
        self._panel = BackgroundExportPanel(self)
        self._panel.show_below(self)


class BackgroundExportPanel(QFrame):
    """The popup list of background jobs."""

    def __init__(self, anchor: QWidget) -> None:
        super().__init__(anchor.window(), Qt.WindowType.Popup)
        self.setObjectName("backgroundExportPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setFixedWidth(440)
        self.watch = QueueWatch.instance()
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
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setSpacing(6)
        layout.addLayout(self.rows_layout)
        foot = QHBoxLayout()
        self.clear_button = QPushButton(tr("清除已完成"))
        self.clear_button.clicked.connect(lambda: self._act("clear_finished"))
        foot.addWidget(self.clear_button)
        foot.addStretch(1)
        self.resume_button = QPushButton(tr("继续导出"))
        install_themed_icon(self.resume_button, "fa5s.play", "accent")
        self.resume_button.clicked.connect(lambda: self._act("start"))
        foot.addWidget(self.resume_button)
        layout.addLayout(foot)
        self._key = None
        self._row_widgets: dict[str, dict] = {}
        self._apply_theme()
        self.watch.changed.connect(self.update_rows)
        self.update_rows()

    def _apply_theme(self) -> None:
        from ..design.control_qss import build_control_qss
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        t = theme_definition(theme_key())
        self.setStyleSheet(build_control_qss(t) + f"""
QFrame#backgroundExportPanel {{ background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 12px; }}
QFrame#backgroundExportRow {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: 10px; }}
QLabel {{ color: {t.text}; background: transparent; }}
QLabel#backgroundExportTitle {{ font-size: 15px; font-weight: 700; }}
QLabel#backgroundExportNote, QLabel#backgroundExportStatus {{ color: {t.text_secondary}; font-size: 12px; }}
QLabel#backgroundExportStatus[tone="danger"] {{ color: {t.danger}; }}
QLabel#backgroundExportName {{ font-weight: 600; }}
QProgressBar {{ background: {t.border}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
QPushButton {{ min-height: 26px; padding: 0 10px; font-size: 12px; }}
""")

    def show_below(self, anchor: QWidget) -> None:
        self.adjustSize()
        corner = anchor.mapToGlobal(QPoint(anchor.width(), anchor.height() + 6))
        x, y = corner.x() - self.width(), corner.y()
        screen = anchor.screen().availableGeometry() if anchor.screen() is not None else None
        if screen is not None:
            x = max(screen.left() + 8, min(x, screen.right() - self.width() - 8))
            if y + self.height() > screen.bottom() - 8:
                y = max(screen.top() + 8, anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 6)
        self.move(x, y)
        self.show()

    # -- rows ------------------------------------------------------------------------------

    def update_rows(self) -> None:
        rows = list(reversed(self.watch.rows))   # newest first
        key = tuple((row["id"], row["status"]) for row in rows)
        if key != self._key:
            self._key = key
            self._rebuild(rows)
        for row in rows:
            self._fill(row)
        counts = self.watch.counts()
        self.empty.setVisible(not rows)
        self.clear_button.setVisible(any(row["status"] in FINISHED for row in rows))
        self.resume_button.setVisible(self.watch.waiting_to_continue())
        waiting = counts["Queued"] + counts["Rendering"]
        self.note.setText(tr("还有 {count} 个未完成", count=waiting) if waiting else "")
        if self.isVisible():
            self.adjustSize()

    def _rebuild(self, rows: list[dict]) -> None:
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self._row_widgets.clear()
        for row in rows:
            frame = QFrame()
            frame.setObjectName("backgroundExportRow")
            box = QVBoxLayout(frame)
            box.setContentsMargins(10, 8, 10, 8)
            box.setSpacing(5)
            name = QLabel(Path(row["output_path"]).name)
            name.setObjectName("backgroundExportName")
            name.setToolTip(row["output_path"])
            box.addWidget(name)
            status = QLabel()
            status.setObjectName("backgroundExportStatus")
            status.setWordWrap(True)
            box.addWidget(status)
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setTextVisible(False)
            bar.setVisible(row["status"] in UNFINISHED)
            box.addWidget(bar)
            actions = QHBoxLayout()
            actions.addStretch(1)
            job_id, state = row["id"], row["status"]
            buttons = []
            if state in UNFINISHED:
                buttons.append(("取消", lambda _=False, j=job_id: self._act("cancel", j)))
            if state == "Completed":
                buttons.append(("打开文件夹", lambda _=False, p=row["output_path"]: self._reveal(p)))
            if state in {"Failed", "Cancelled"}:
                buttons.append(("重试", lambda _=False, j=job_id: self._act("retry", j)))
            if state in FINISHED:
                buttons.append(("移除", lambda _=False, j=job_id: self._act("remove", j)))
            for label, callback in buttons:
                button = QPushButton(tr(label))
                button.clicked.connect(callback)
                actions.addWidget(button)
            box.addLayout(actions)
            self.rows_layout.addWidget(frame)
            self._row_widgets[job_id] = {"status": status, "bar": bar}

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
            queue = self.watch.queue
            position = queue.position(row["id"]) if queue is not None else 0
            text = (tr("等待继续") if self.watch.waiting_to_continue()
                    else tr("排队第 {position} 个", position=max(1, position)))
            bar.setValue(0)
        elif state == "Completed":
            from .picture_notices import warning_lines
            text = "\n".join([tr("已完成"), *map(tr, row.get("fallbacks", ())),
                              *warning_lines(row.get("picture_fallback_frames", 0), row.get("hdr_8bit"),
                                             row.get("puppet_fallback_frames", 0))])
        elif state == "Failed":
            first = (row["error"] or "").strip().splitlines()[0] if (row["error"] or "").strip() else ""
            text = tr("失败：{reason}", reason=first[:160])
            if row.get("retry_cpu"):
                text += "\n" + tr("点「重试」会改用 CPU 编码重做，时间会长一些，画质和文件大小可能略有不同。")
            status.setToolTip(row["error"] or "")
            tone = "danger"
        else:
            text = tr("已取消，没有生成文件")
        status.setText(text)
        if status.property("tone") != tone:
            status.setProperty("tone", tone)
            status.style().unpolish(status)
            status.style().polish(status)

    # -- actions ---------------------------------------------------------------------------

    def _act(self, name: str, job_id: str | None = None) -> None:
        queue = self.watch.queue
        if queue is None:
            return
        method = getattr(queue, name)
        method(job_id) if job_id is not None else method()
        self.watch.refresh()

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
    """Closing the app stops background exports; ask first. They can continue next time."""
    from .studio_render_queue import existing_render_queue
    queue = existing_render_queue()
    if queue is None:
        return True
    rows = queue.summaries()
    active = [row for row in rows if row["status"] == "Rendering"]
    if not active and not (queue.running and any(row["status"] == "Queued" for row in rows)):
        return True
    from PySide6.QtWidgets import QMessageBox
    count = sum(row["status"] in UNFINISHED for row in rows)
    answer = QMessageBox.question(
        parent, tr("后台导出还没完成"),
        tr("还有 {count} 个导出没完成。现在关闭会中断它们，下次打开时可以在「后台导出」里继续。要关闭吗？",
           count=count),
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
    return answer == QMessageBox.StandardButton.Yes
