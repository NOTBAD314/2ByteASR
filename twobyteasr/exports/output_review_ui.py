"""Review a film inside the existing export workspace, using its borrowed canvas."""
from __future__ import annotations

from dataclasses import replace
from threading import Event
from time import monotonic

from PySide6.QtCore import QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QListWidget, QPushButton,
                               QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from .export_issues import clock
from .output_review import require_current
from .output_review_map import pieces

_readers = set()


def revision(page):
    from ..projects.unified_document import attached
    project = getattr(page, "project", None)
    if project is None:
        return None
    session = attached(project)
    runtime = getattr(project, "_studio_state_runtime", None)
    return (id(project), project.project_id, getattr(runtime, "revision", 0),
            id(session), getattr(session, "head", None), getattr(getattr(session, "client", None), "revision", 0))


class _Read(QThread):
    """A late reply is never installed after leaving, changing film or changing mode."""
    def __init__(self, book, key, mode):
        super().__init__()
        self.book, self.key, self.mode = book, key, mode
        self.stop = Event()
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = self.book.review_plan(self.key, self.mode, self.stop.is_set)
        except InterruptedError:
            pass
        except Exception as exc:
            self.error = str(exc)


class OutputReview(QWidget):
    returned = Signal()

    def __init__(self, workspace, panel):
        super().__init__()
        self.workspace, self.book = workspace, panel.book
        self.page, self.key = panel.page, panel.book.active
        self.identity = panel.review_revision
        self.preview = workspace._preview_widget
        self.origin = int(getattr(getattr(self.page, "timeline", None), "playhead_ms", 0))
        self.player = self.reader = self.plan = None
        self.running = self.closed = self.moved = False
        self.queue = []
        self.end_ms = 0
        self.timer = QTimer(self, interval=20)
        self.timer.timeout.connect(self._tick)
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.back = QPushButton("返回成片清单")
        self.back.clicked.connect(self.returned)
        header.addWidget(self.back)
        title = QLabel("只看这次改动 · " + self.book.settings(self.key)["name"])
        title.setTextFormat(Qt.PlainText)
        title.setWordWrap(True)
        header.addWidget(title, 1)
        self.mode = QComboBox()
        self.mode.addItem("工程预览", "project")
        self.mode.addItem("成片回读 · 上次交付", "film")
        self.mode.currentIndexChanged.connect(self.refresh)
        header.addWidget(self.mode)
        self.reload = QPushButton("重新核对")
        self.reload.clicked.connect(self.refresh)
        header.addWidget(self.reload)
        self.note = QLabel()
        self.summary = QLabel()
        self.detail = QLabel()
        for label in (self.note, self.summary, self.detail):
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
        layout.addWidget(self.note)
        state = QHBoxLayout()
        state.addWidget(self.summary, 1)
        self.position = QLabel("成片 " + clock(0))
        self.position.setMinimumWidth(self.position.fontMetrics().horizontalAdvance("定位至 00:00:00.000"))
        self.position.setAccessibleName("当前成片时间")
        state.addWidget(self.position)
        layout.addLayout(state)
        split = QSplitter(Qt.Horizontal)
        self.items = QListWidget()
        self.items.setAccessibleName("按成片时间排列的复查项目")
        self.items.currentRowChanged.connect(self._chosen)
        self.items.itemActivated.connect(lambda *_: self.play(False))
        split.addWidget(self.items)
        self.stage = QStackedWidget()
        self.blank = QLabel("选择一项播放，或连播待检区段")
        self.blank.setAlignment(Qt.AlignCenter)
        self.stage.addWidget(self.blank)
        split.addWidget(self.stage)
        split.setStretchFactor(1, 1)
        split.setSizes([310, 560])
        layout.addWidget(split, 1)
        layout.addWidget(self.detail)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.one, self.all, self.cancel, self.confirm = [
            QPushButton(label) for label in ("播放这项", "连播待检", "停止并回原位", "确认这项")]
        for button in (self.one, self.all, self.cancel, self.confirm):
            controls.addWidget(button)
        self.one.clicked.connect(lambda: self.play(False))
        self.all.clicked.connect(lambda: self.play(True))
        self.cancel.clicked.connect(self._cancel)
        self.confirm.clicked.connect(self._mark)
        self.refresh()

    def _same(self):
        return (not self.closed and self.book.active == self.key and self.identity is not None
                and self.identity == revision(self.page)
                and self.identity[1] == self.book._source.project_id)

    def _abort_read(self):
        if self.reader is not None:
            self.reader.stop.set()
            self.reader = None

    def refresh(self, *_):
        self.stop()
        self._abort_read()
        self._release_film()
        self.stage.setCurrentWidget(self.blank)
        self.position.setText("成片 " + clock(0))
        self.items.clear()
        self.plan = None
        self._controls()
        if not self._same():
            self.note.setText("工程或成片已切换，请返回工作台重新打开。全量待检。")
            return
        self.summary.clear()
        self.reload.setEnabled(False)
        self.note.setText("正在核对输出快照与成片内容…")
        self.reader = job = _Read(self.book, self.key, self.mode.currentData())
        _readers.add(job)
        job.finished.connect(self._ready)
        job.finished.connect(lambda: _readers.discard(job))
        job.finished.connect(job.deleteLater)
        job.start()

    def _ready(self):
        job = self.sender()
        if self.reader is not job or self.closed:
            return
        self.reader = None
        self.reload.setEnabled(True)
        if not self._same() or job.result is None:
            self.note.setText("全量待检 · " + (job.error or "工程已切换，请重新打开"))
            return
        self.plan = job.result
        self.note.setText(self.plan.notice)
        self._display(0)

    def _display(self, selected):
        plan = self.plan
        self.items.clear()
        for w in plan.windows:
            kinds = "、".join(dict.fromkeys(x.kind for x in w.reasons))
            mark = "已确认" if w.token in plan.confirmed else "待检"
            self.items.addItem(f"{mark} · {kinds}\n{clock(w.start)} – {clock(w.end)}")
        if plan.windows:
            self.items.setCurrentRow(selected)
        else:
            self.detail.setText("比对完成，这一版没有新增的画面或声音改动。")
        total = len(plan.windows)
        watched = sum(w.end-w.start for w in plan.windows)
        self.summary.setText(f"已确认 {len(plan.confirmed)} / {total} 项　"
                             f"待看 {plan.watch_ms / 1000:.2f} 秒　"
                             f"合并后省下 {(plan.duration - watched) / 1000:.2f} 秒")
        self._controls()

    def _chosen(self, row):
        if self.plan is None or row < 0:
            self.detail.clear()
            return
        w = self.plan.windows[row]
        descriptions = [f"{x.kind} · {x.detail} {clock(x.start)} – {clock(x.end)}"
                        if x.detail else f"{x.kind} {clock(x.start)} – {clock(x.end)}"
                        for x in w.reasons]
        pre = (w.reasons[0].start - w.start) / 1000
        post = (w.end - max(x.end for x in w.reasons)) / 1000
        self.detail.setToolTip("\n".join(descriptions))
        self.detail.setText("　".join(descriptions[:4]) +
                            (f"　另有 {len(descriptions)-4} 处" if len(descriptions) > 4 else "") +
                            f"\n含剪前 {pre:.2f} 秒、剪后 {post:.2f} 秒。时间均为成片位置。")
        self.confirm.setText("撤销确认" if w.token in self.plan.confirmed else "确认这项")
        self._controls()

    def _controls(self):
        chosen = self.plan is not None and self.items.currentRow() >= 0
        playable = chosen and (self.preview is not None if self.plan.mode == "project" else bool(self.plan.path))
        self.one.setEnabled(bool(playable))
        self.all.setEnabled(bool(playable and self.plan.pending))
        self.confirm.setEnabled(bool(chosen and self.plan.trusted and not self.running))

    def _mark(self):
        if self.running or self.plan is None:
            return
        if not self._same():
            self.refresh()
            return
        row = self.items.currentRow()
        token = self.plan.windows[row].token
        checking = token not in self.plan.confirmed
        try:
            marks = self.book.review_mark(self.plan, token, checking)
        except (ValueError, RuntimeError, OSError) as exc:
            self._fail(str(exc))
            return
        self.plan = replace(self.plan, confirmed=marks)
        if checking:
            row = next((i for i, w in enumerate(self.plan.windows) if w.token not in marks), row)
        self._display(row)

    def _release_film(self):
        if self.player is not None:
            player, self.player = self.player, None
            player.stop()
            player.setSource(QUrl())
            player.deleteLater()
            self.stage.removeWidget(self.picture)
            self.picture.deleteLater()

    def _film(self):
        if self.player is None:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PySide6.QtMultimediaWidgets import QVideoWidget
            self.picture = QVideoWidget()
            self.stage.addWidget(self.picture)
            self.player = player = QMediaPlayer(self)
            player.setVideoOutput(self.picture)
            self.sound = QAudioOutput(player)
            player.setAudioOutput(self.sound)
            player.errorOccurred.connect(self._film_error)
            player.mediaStatusChanged.connect(self._film_status)
            self.stage.setCurrentWidget(self.picture)
            player.setSource(QUrl.fromLocalFile(self.plan.path))
        else:
            self.stage.setCurrentWidget(self.picture)
            self._film_status(self.player.mediaStatus())

    def _film_error(self, *args):
        if self.player is self.sender() and self.player is not None:
            self._fail("成片读取失败，请重新核对文件")

    def _film_status(self, status):
        if not self.running or self.player is None or not self.loading:
            return
        from PySide6.QtMultimedia import QMediaPlayer
        if status in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia,
                      QMediaPlayer.BufferingMedia, QMediaPlayer.EndOfMedia):
            self.loading = False
            self.player.setPosition(self.start_ms)
            self.player.play()

    def play(self, all_pending=False):
        if self.plan is None or not self._same():
            self.refresh()
            return
        self.stop()
        plan = self.plan
        selected = self.items.currentRow()
        for i, w in enumerate(plan.windows):
            if (all_pending and w.token in plan.confirmed) or (not all_pending and i != selected):
                continue
            bounds = (pieces(plan.cuts, w.start, w.end) if plan.mode == "project"
                      else [(w.start, w.end)])
            film_ms = w.start
            for a, b in bounds:
                self.queue.append((i, a, b, film_ms))
                film_ms += b-a
        if not self.queue:
            return
        self.running = True
        self._review_active(True)
        self.note.setText(plan.notice)
        self._controls()
        self.timer.start()
        self._next()

    def _next(self):
        if not self.queue:
            self.stop()
            return
        row, self.start_ms, self.end_ms, self.film_ms = self.queue.pop(0)
        self.position.setText("定位至 " + clock(self.film_ms))
        self._display_at = 0.
        self.items.setCurrentRow(row)
        self.loading = True
        self.last_ms = None
        self.progress_at = monotonic()
        try:
            if self.plan.trusted:
                require_current(self.book, self.plan)
            if self.plan.mode == "film":
                self._film()
                return
            video = self.preview
            if video is None or video is not self.page.video:
                raise ValueError("工程播放器未就绪")
            if self.stage.indexOf(video) < 0:
                self.stage.addWidget(video)
            self.stage.setCurrentWidget(video)
            video.show()
            self.moved = True
            video.set_paused(True)
            # The normal Studio seek and Play bind StudioCutPreview for this
            # project time. Never send the output offset to the source decoder.
            self.page._seek(self.start_ms / 1000)
            self.loading = False
            self.page._toggle_playback()
        except Exception as exc:
            self._fail(str(exc))

    def _tick(self):
        if not self.running:
            return
        if not self._same():
            self._fail("工程已切换，已停止复查")
            return
        if monotonic() - self.progress_at > 6:
            self._fail("没有取得新的播放位置，已停止复查")
            return
        if self.loading:
            return
        player = self.player if self.plan.mode == "film" else None
        pos = self.page.timeline.playhead_ms if player is None else player.position()
        # A position from before this seek must not consume a later item.
        if self.last_ms is None and not self.start_ms-100 <= pos <= self.start_ms+450:
            return
        if self.last_ms is None or pos > self.last_ms:
            self.progress_at, self.last_ms = monotonic(), pos
        if pos > self.start_ms and monotonic() >= self._display_at:
            self._display_at = monotonic() + .08
            self.position.setText("成片 " + clock(self.film_ms + min(pos, self.end_ms) - self.start_ms))
        ended = player is not None and player.mediaStatus() == player.MediaStatus.EndOfMedia
        if pos >= self.end_ms or ended:
            if player is not None:
                player.pause()
            else:
                self.preview.set_paused(True)
            self._next()

    def _fail(self, message):
        self.stop()
        self.plan = None
        self.items.clear()
        self.summary.clear()
        self.note.setText("全量待检 · " + message)
        self._controls()

    def _review_active(self, active):
        # Older A builds drive cut playback through the ordinary playback signal.
        # A review-aware governor also covers gaps between takes and file playback.
        governor = getattr(self.page, "_resource_governor", None)
        notify = getattr(governor, "set_review", None)
        if callable(notify):
            notify(active)
        self.page._finish_review_running = active

    def _cancel(self):
        if self.reader is not None:
            self._abort_read()
            self.reload.setEnabled(True)
            self.note.setText("已取消核对，仍需全量待检。")
        self.stop()

    def stop(self):
        self.timer.stop()
        self.queue.clear()
        if self.running:
            self._review_active(False)
        self.running = self.loading = False
        if self.player is not None:
            self.player.pause()
        if self.moved and self._same():
            self.position.setText("成片 " + clock(0))
            self.preview.set_paused(True)
            self.page._seek(self.origin / 1000)
        self.moved = False
        self._controls()

    def release(self):
        if self.closed:
            return
        self.stop()
        self._abort_read()
        self.closed = True
        self._release_film()
        if self.preview is not None and self.stage.indexOf(self.preview) >= 0:
            self.stage.removeWidget(self.preview)
            self.workspace.preview_host_layout.addWidget(self.preview)
            self.preview.show()
