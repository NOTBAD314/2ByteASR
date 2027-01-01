"""Creator-owned Studio review desk for non-destructive Story Cut Plan batches."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import fields
from html import escape
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QSizePolicy, QSplitter, QTabBar, QTextBrowser, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from ..local_mcp.director_harness_tools import Director, DraftError, _display_cut, _hash, encode
from ..media.recording_identity import file_identity
from ..projects.project_snapshot import pin_edit
from ..timeline.story_solver import make_story_command
from .background_job import BackgroundJob
from .director_guard import editor_idle, generation


def open_dialog(page):
    if page.project is None:
        return None
    video = getattr(page, "video", None)
    if video is not None:
        video.set_paused(True)
        page._sync_play_button(True)
    dialog = getattr(page, "_story_drafts_dialog", None)
    if dialog and not dialog.current():
        dialog.close()
        dialog = None
    if dialog is None:
        dialog = StoryDraftsDialog(page)
        page._story_drafts_dialog = dialog
        dialog.finished.connect(lambda: setattr(page, "_story_drafts_dialog", None))
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog


def _clock(ms):
    total, tail = divmod(ms, 1000)
    minutes, seconds = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    return (f"{hours}:" if hours else "") + f"{minutes:02}:{seconds:02}.{tail:03}"


def _label(text="", role=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(role)
    return label


def _button(text, callback, *, primary=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setProperty("primary", primary)
    button.clicked.connect(callback)
    return button


def _skin(t):
    return f"""
    #storyDrafts {{ background:{t.app_background}; color:{t.text}; }}
    #storyDrafts QLabel {{ background:transparent; color:{t.text}; }}
    #storyDrafts QLabel#title {{ font-size:18px; font-weight:650; }}
    #storyDrafts QLabel#secondary {{ color:{t.text_muted}; }}
    #storyDrafts QLabel#stats {{ font-size:14px; font-weight:600; color:{t.text}; }}
    #storyDrafts QLabel#stage {{ color:#dde2eb; background:#131619; border-radius:8px; }}
    #storyDrafts QPushButton {{ color:{t.text}; background:{t.surface}; padding:6px 12px;
                                border:1px solid {t.border}; border-radius:6px; }}
    #storyDrafts QPushButton:hover {{ border-color:{t.accent}; }}
    #storyDrafts QPushButton[primary="true"] {{ background:{t.accent}; border-color:{t.accent};
                                                color:{"white" if t.on_accent_is_light else "black"}; }}
    #storyDrafts QPushButton:disabled {{ background:{t.surface_muted}; color:{t.text_muted}; border-color:{t.border}; }}
    #storyDrafts QTabBar::tab {{ background:transparent; color:{t.text_muted}; padding:9px 15px;
                               border-bottom:2px solid {t.border}; }}
    #storyDrafts QTabBar::tab:selected {{ color:{t.text}; border-bottom:2px solid {t.accent}; font-weight:600; }}
    #storyDrafts QFrame#review {{ border:1px solid {t.border}; border-radius:8px; background:{t.surface}; }}
    #storyDrafts QTreeWidget, #storyDrafts QTextBrowser {{ border:1px solid {t.border}; border-radius:8px;
        background:{t.surface}; color:{t.text}; outline:0; selection-background-color:{t.selected};
        selection-color:{t.text}; }}
    #storyDrafts QTextBrowser {{ padding:7px 10px; }}
    #storyDrafts QTreeWidget::item {{ padding:7px 3px; }}
    #storyDrafts QHeaderView::section {{ padding:7px 4px; border:0; background:{t.panel}; color:{t.text_muted}; }}
    """


class _CutStrip(QWidget):
    """Each block has its true proportion in program time, including locked slots."""
    picked = Signal(int)

    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.show_cuts([], ())

    def show_cuts(self, cuts, locks):
        self.cuts, self.locks = cuts, set(locks)
        self.starts = [c["timeline_in_ms"] for c in cuts]
        self.duration = cuts[-1]["timeline_out_ms"] if cuts else 1
        self.select(0)

    def select(self, ms):
        self.at = max(0, min(ms, self.duration - 1))
        self.update()

    def index_at(self, ms):
        return max(0, bisect_right(self.starts, ms) - 1)

    def mousePressEvent(self, event):
        if self.cuts and event.button() == Qt.MouseButton.LeftButton:
            ms = int(event.position().x() * self.duration / max(1, self.width()))
            self.picked.emit(min(self.duration - 1, ms))

    def paintEvent(self, _):
        if not self.cuts:
            return
        theme = self.theme
        painter = QPainter(self)
        w = self.width() / self.duration
        current = self.index_at(self.at)
        for i, cut in enumerate(self.cuts):
            x, stop = cut["timeline_in_ms"] * w, cut["timeline_out_ms"] * w
            color = QColor(theme.accent)
            color.setAlpha(215 if i == current else 70 if i % 2 else 50)
            box = QRectF(x, 6, max(1, stop - x - 2), 28)
            painter.fillRect(box, color)
            if cut["event_id"] in self.locks:
                painter.fillRect(QRectF(x, 3, box.width(), 4), QColor(theme.accent))
            if box.width() > 28:
                painter.setPen(QColor(("white" if theme.on_accent_is_light else "black")
                                      if i == current else theme.text))
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, str(i + 1))
        painter.fillRect(QRectF(min(self.width() - 2, self.at * w), 0, 2, 40), QColor(theme.text))
        painter.end()


def _sample_audio(file, cancelled):
    """Only the small composed review window. All mixing and fades are already baked in."""
    import av
    pcm = bytearray()
    with av.open(str(file)) as source:
        if source.streams.audio:
            converter = av.AudioResampler(format="s16", layout="stereo", rate=48000)
            for frame in source.decode(audio=0):
                if cancelled():
                    return b""
                for block in converter.resample(frame):
                    pcm.extend(block.to_ndarray().tobytes())
            for block in converter.resample(None):
                pcm.extend(block.to_ndarray().tobytes())
    return bytes(pcm)


class _ReviewPlayer:
    """A 360p temporary proof, synchronised to its own audio clock.

    This never borrows the main editor's decoder or seeks the live timeline.
    Only one decoded frame is held ahead of the visible picture.
    """
    def __init__(self, owner, path, pcm, start, end, done):
        import av
        from PySide6.QtCore import QBuffer, QElapsedTimer, QIODevice
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink
        self.owner, self.done = owner, done
        self.start, self.length = start, end - start
        self.paused = False
        self.clock, self.offset, self.last_ms = QElapsedTimer(), 0, 0
        self.movie = av.open(str(path))
        self.movie.streams.video[0].codec_context.thread_count = 1
        self.frames = self.movie.decode(video=0)
        self.next_frame = next(self.frames, None)
        self.origin = (self.next_frame.time or 0) if self.next_frame is not None else 0
        self.timer = QTimer(owner)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.audio = None
        if pcm:
            fmt = QAudioFormat()
            fmt.setChannelCount(2)
            fmt.setSampleRate(48000)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            self.audio = QAudioSink(fmt, self.timer)
            self.audio.setVolume(.35)
            self.buffer = QBuffer(self.timer)
            self.buffer.setData(pcm[:self.length * 192])
            self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            self.audio.start(self.buffer)
        self.clock.start()
        self.timer.start(12)

    def now(self):
        ms = self.offset + self.clock.elapsed()
        if self.audio:
            audio = self.audio.processedUSecs() // 1000
            # Silent projects and unavailable endpoints still have a picture clock.
            if 0 < audio < self.length and abs(audio - ms) < 300:
                ms = audio
        self.last_ms = max(self.last_ms, ms)
        return self.last_ms

    def pause(self):
        if self.paused:
            if self.audio:
                self.audio.resume()
            self.clock.restart()
            self.timer.start()
        else:
            self.offset = self.now()
            self.timer.stop()
            if self.audio:
                self.audio.suspend()
        self.paused = not self.paused

    def tick(self):
        from PySide6.QtGui import QImage
        if self.paused or self.owner.player is not self:
            return
        if not self.owner.current():
            self.owner._invalid()
            return
        try:
            ms = self.now()
            frame = self.next_frame
            while frame is not None and ((frame.time or 0) - self.origin) * 1000 <= ms:
                pixels = frame.to_ndarray(format="rgb24")
                image = QImage(pixels.data, frame.width, frame.height, pixels.strides[0],
                               QImage.Format.Format_RGB888)
                self.owner._paint(image)
                self.owner.rendered_frames += 1
                self.next_frame = frame = next(self.frames, None)
            at = self.start + min(ms, self.length - 1)
            self.owner.position.setText(tr("成片 {time}", time=_clock(at)))
            self.owner._follow(at)
            if ms >= self.length:
                self.done()
        except (ValueError, RuntimeError, OSError) as exc:
            self.owner._stop()
            self.owner._report_error(exc)

    def close(self):
        self.timer.stop()
        if self.audio:
            self.audio.stop()
            self.buffer.close()
        self.movie.close()
        self.next_frame = None
        self.timer.deleteLater()


class StoryDraftsDialog(QDialog):
    def __init__(self, page):
        from ..app.main_ui_helpers import _active_theme_definition
        super().__init__(page.window())
        self.page, self.owner, self.generation = page, page.project, generation(page)
        self.path = getattr(page.session, "project_path", None)
        self.director = self.batch = self.draft = self.job = self.still = None
        self.player = self.trial = self.temp = self.prefetch = self.pending = None
        self.epoch = self.serial = self.rendered_frames = 0
        self.retired = False
        self.theme = _active_theme_definition()
        self.setObjectName("storyDrafts")
        self.setWindowTitle(tr("导演草案审阅台"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setStyleSheet(_skin(self.theme))
        self.resize(1100, 750)
        screen = self.screen().availableGeometry()
        self.resize(min(self.width(), screen.width() - 40), min(self.height(), screen.height() - 80))
        self._build()
        self.finished.connect(self._retire)
        QTimer.singleShot(0, self.reload)

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        heading = QHBoxLayout()
        heading.addWidget(_label(self.windowTitle(), "title"))
        heading.addSpacing(9)
        self.stats = _label("", "stats")
        heading.addWidget(self.stats)
        heading.addStretch()
        self.refresh = _button(tr("刷新草案"), self.reload)
        heading.addWidget(self.refresh)
        layout.addLayout(heading)
        self.tabs = QTabBar()
        self.tabs.setExpanding(True)
        self.tabs.setDrawBase(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.currentChanged.connect(self.switch)
        layout.addWidget(self.tabs)
        self.empty = _label(tr("还没有草案。请用外部导演提交一至三版计划，再点刷新草案。"), "secondary")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty, 1)
        self.workspace = QSplitter(Qt.Orientation.Horizontal)
        self.workspace.setChildrenCollapsible(False)
        self.workspace.setHandleWidth(12)
        layout.addWidget(self.workspace, 1)
        left = QWidget()
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        self.list = QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setHeaderLabels([tr("锁定"), tr("成片入点"), tr("叙事位置"), tr("代表台词")])
        for i in (0, 1, 2):
            self.list.header().setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        self.list.header().setStretchLastSection(True)
        self.list.setMinimumWidth(320)
        self.list.currentItemChanged.connect(self._select)
        self.list.itemChanged.connect(self._lock)
        column.addWidget(self.list, 1)
        order = QHBoxLayout()
        self.count = _label("", "secondary")
        order.addWidget(self.count, 1)
        self.up = _button(tr("上移片段"), lambda: self._move(-1))
        self.down = _button(tr("下移片段"), lambda: self._move(1))
        for button in (self.up, self.down):
            button.setToolTip(tr("重排后另存一版，可整批撤销"))
            order.addWidget(button)
        column.addLayout(order)
        self.workspace.addWidget(left)
        right = QWidget()
        column = QVBoxLayout(right)
        column.setContentsMargins(0, 0, 0, 0)
        self.picture = _label("", "stage")
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setMinimumSize(300, 155)
        self.picture.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        column.addWidget(self.picture, 3)
        player = QHBoxLayout()
        self.position = _label("", "secondary")
        player.addWidget(self.position, 1)
        self.preview = _button(tr("播放剪口"), self._play_cut)
        self.stop = _button(tr("停止"), self._stop)
        self.play_all = _button(tr("播放草案"), self._play_draft)
        player.addWidget(self.play_all)
        player.addWidget(self.preview)
        player.addWidget(self.stop)
        column.addLayout(player)
        self.audit = QTextBrowser()
        self.audit.setOpenExternalLinks(False)
        self.audit.setMinimumHeight(135)
        column.addWidget(self.audit, 2)
        self.workspace.addWidget(right)
        self.workspace.setSizes([475, 565])
        self.strip = _CutStrip(self.theme)
        self.strip.picked.connect(self.seek)
        layout.addWidget(self.strip)
        actions = QHBoxLayout()
        self.status = _label("", "secondary")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        actions.addWidget(self.status, 1)
        self.copy = _button(tr("复制续剪指令"), self._copy)
        self.undo = _button(tr("整批撤销"), self._undo)
        self.adopt = _button(tr("采纳为主时间轴"), self._adopt, primary=True)
        for button in (self.copy, self.undo, self.adopt):
            actions.addWidget(button)
        layout.addLayout(actions)
        self._display(False)

    def current(self):
        return (not self.retired and self.page.project is self.owner
                and generation(self.page) == self.generation and editor_idle(self.page)
                and self.path == getattr(self.page.session, "project_path", None))

    def _display(self, ready):
        self.workspace.setVisible(ready)
        self.empty.setVisible(not ready)
        self.tabs.setVisible(ready)
        self.strip.setVisible(ready)
        for button in (self.adopt, self.copy, self.undo, self.preview, self.play_all):
            button.setEnabled(ready)
        self.stop.setEnabled(False)

    def _report_error(self, exc):
        target = self.status if self.draft else self.empty
        if not self.draft:
            self.status.clear()
        target.setText(tr("未执行。{reason}", reason=tr(str(exc))[:240]))

    def _run(self, text, work, receive):
        if self.job:
            self.job.cancel()
        self.epoch += 1
        ticket = self.epoch
        self.status.setText(text)
        self.adopt.setEnabled(False)
        self.preview.setEnabled(False)
        self.play_all.setEnabled(False)
        self.up.setEnabled(False)
        self.down.setEnabled(False)
        self.copy.setEnabled(False)
        self.undo.setEnabled(False)

        def finish(kind, value):
            if ticket != self.epoch or self.retired:
                return
            self.job = None
            if not self.current():
                self._invalid()
                return
            if self.draft:
                self._controls()
            if kind == "failed":
                self._report_error(value)
            elif kind == "done":
                try:
                    receive(value)
                except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
                    self._report_error(exc)

        def report(percent):
            if ticket == self.epoch and not self.retired:
                self.status.setText(tr("正在合成剪口预览 · {percent}%", percent=int(percent)))
        self.job = BackgroundJob(self, work, finish, on_progress=report, name="director-review")

    def _invalid(self):
        self._stop()
        self._display(False)
        self.empty.setText(tr("工程已变化，请完成当前编辑后重新打开审阅台。"))

    def reload(self):
        if not self.current():
            self._invalid()
            return
        self._stop()
        self._display(False)
        self.batch = self.draft = self.director = None
        self.stats.clear()
        if not self.path:
            self.empty.setText(tr("请先保存工程，以便在工程旁找到导演草案。"))
            return
        self.empty.setText(tr("正在核对原片和草案…"))
        project = pin_edit(self.owner)
        path = self.path

        def load(cancelled, _):
            director = Director(project(), path)
            batch = director.store.latest()
            if batch:
                for draft in batch["drafts"]:
                    if cancelled():
                        return
                    director.checked(draft["draft_id"], _hash(draft))
            return director, batch

        def ready(value):
            self.director, self.batch = value
            if not self.batch:
                self.empty.setText(tr("还没有草案。请用外部导演提交一至三版计划，再点刷新草案。"))
                self.status.clear()
                return
            self._display(True)
            self.tabs.blockSignals(True)
            while self.tabs.count():
                self.tabs.removeTab(0)
            for draft in self.batch["drafts"]:
                name = draft["solution"]["title"]
                self.tabs.addTab(name.replace("&", "&&"))
            self.tabs.blockSignals(False)
            self.switch(0)
        self._run(tr("正在核对原片和草案…"), load, ready)

    def switch(self, index):
        if not self.batch or index < 0:
            return
        self._stop()
        self.trial = None
        self.draft = self.batch["drafts"][index]
        s = self.draft["solution"]
        self.cuts = s["cuts"]
        self.stats.setText(tr("{count} 段  ·  {duration}  ·  时长误差 {error}%",
                              count=len(self.cuts), duration=_clock(s["duration_ms"]),
                              error=f'{s["error_percent"]:.3f}'))
        self.list.blockSignals(True)
        self.list.clear()
        for i, cut in enumerate(self.cuts):
            row = QTreeWidgetItem(["", _clock(cut["timeline_in_ms"]), cut["role"],
                                   cut["evidence"].get("quote") or cut["why"]])
            row.setData(0, Qt.ItemDataRole.UserRole, i)
            row.setCheckState(0, Qt.CheckState.Checked if cut["event_id"] in self.draft["locks"]
                              else Qt.CheckState.Unchecked)
            self.list.addTopLevelItem(row)
        self.list.blockSignals(False)
        self.strip.show_cuts(self.cuts, self.draft["locks"])
        self.list.setCurrentItem(self.list.topLevelItem(0))
        self.status.setText(tr("原片取帧。点击播放剪口可核对实际声画和字幕。") if not s["warnings"] else
                            tr("有 {count} 条提示，请检查过渡和重复事件。", count=len(s["warnings"])))
        self._controls()

    def _controls(self):
        if not self.draft or self.job:
            return
        self.count.setText(tr("已锁定 {count} 段", count=len(self.draft["locks"])))
        for button in (self.adopt, self.copy, self.undo, self.preview, self.play_all):
            button.setEnabled(True)
        selected = self.list.indexOfTopLevelItem(self.list.currentItem())
        for delta, button in ((-1, self.up), (1, self.down)):
            # Replacing the hook or crossing a fixed slot is a new directorial decision.
            other = selected + delta
            button.setEnabled(0 < selected < len(self.cuts) and 0 < other < len(self.cuts)
                              and not any(self.cuts[j]["event_id"] in self.draft["locks"] for j in (selected, other)))

    def _select(self, row, _previous):
        if row is not None:
            self._show(row.data(0, Qt.ItemDataRole.UserRole))

    def seek(self, ms):
        if self.draft:
            self._show(self.strip.index_at(ms), ms)

    def _show(self, i, ms=None):
        self._stop()
        self.row = i
        cut = self.cuts[i]
        self.list.blockSignals(True)
        self.list.setCurrentItem(self.list.topLevelItem(i))
        self.list.blockSignals(False)
        at = cut["timeline_in_ms"] if ms is None else ms
        self.strip.select(at)
        self._describe(cut)
        self._controls()
        self._still(cut, at)

    def _follow(self, at):
        """Playback changes the lock target and audit together, without a seek."""
        self.strip.select(at)
        i = self.strip.index_at(at)
        if self.row != i:
            self.row = i
            item = self.list.topLevelItem(i)
            self.list.blockSignals(True)
            self.list.setCurrentItem(item)
            self.list.scrollToItem(item)
            self.list.blockSignals(False)
            self._describe(self.cuts[i])
            self._controls()

    def _describe(self, cut):
        impact = _display_cut(self.draft, cut)["removal_impact"]
        locked = cut["event_id"] in self.draft["locks"]
        asset = self._asset(cut)
        self.audit.setOpenLinks(False)
        details = [
            (tr("为什么留这一刀"), cut["why"]), (tr("前因"), cut["cause"]), (tr("后果"), cut["consequence"]),
            (tr("原片"), f'{asset.display_name}   {_clock(cut["source_in_ms"])} – {_clock(cut["source_out_ms"])}'),
            (tr("成片"), f'{_clock(cut["timeline_in_ms"])} – {_clock(cut["timeline_out_ms"])}'),
            (tr("声音"), f'{_clock(cut["audio_in_ms"])} – {_clock(cut["audio_out_ms"])}'
                       f'   ·   {cut["transition"]}   ·   {cut["audio_fade_ms"]} ms'),
            (tr("移除影响"), tr("已锁定") if locked else tr("必留") if impact["prohibited"] else
             tr("缩短 {duration}", duration=_clock(impact["lost_ms"]))),
            (tr("依赖本段"), "、".join(impact["breaks"])),
            (tr("运镜提示"), cut["camera"]), (tr("配乐提示"), cut["bgm"]),
            (tr("事件"), cut["event_id"]),
        ]
        self.audit.setHtml("".join(
            f'<p style="margin:3px 0"><span style="color:{self.theme.text_muted}">{escape(label)}</span>'
            f' &nbsp; <b>{escape(text)}</b></p>' for label, text in details if text))

    def _asset(self, cut):
        return next(a for a in self.director.project.media_pool if a.asset_id == cut["asset_id"])

    def _still(self, cut, at):
        from .highlight_story_editor import _preview_picture
        from ..cover.cover_blend_styles import qt_image
        source = self._asset(cut).canonical_source
        expected, meta = self.director._checked[cut["asset_id"]]
        shift = round(meta.video_start_ms - meta.container_start_ms)
        low, high = cut["source_in_ms"], cut["source_out_ms"]
        position = min(high - 1, low + at - cut["timeline_in_ms"])
        self.picture.setText(tr("正在读取原帧…"))
        self.position.setText(tr("原片 {time}", time=_clock(position)))
        stamp = file_identity(source)
        self.serial += 1
        ticket = self.serial

        def work(cancelled, _):
            if not stamp or expected != stamp:
                raise ValueError("原片或工程发生变化，请刷新草案。")
            return _preview_picture(source, low - shift, high - shift, position - shift, cancelled)

        def done(kind, result):
            if ticket != self.serial or self.retired:
                return
            self.still = None
            if kind != "done" or not result or not stamp or stamp != file_identity(source):
                self.picture.setText(tr("没有可用画面"))
                return
            image, _, actual = result
            self._paint(qt_image(image))
            self.position.setText(tr("原片 {time}", time=_clock(actual + shift)))
        self.still = BackgroundJob(self, work, done, name="director-frame", at_once=True)

    def _paint(self, image):
        self.picture.setPixmap(QPixmap.fromImage(image).scaled(
            self.picture.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _lock(self, item, column):
        if column != 0 or not self.draft:
            return
        if not self.current():
            self._invalid()
            return
        if self.job or self.player or self.prefetch:
            self._stop()
        ids = [cut["event_id"] for i, cut in enumerate(self.cuts)
               if self.list.topLevelItem(i).checkState(0) == Qt.CheckState.Checked]
        try:
            updated = self.director.store.set_locks(self.draft["draft_id"], _hash(self.draft), ids)
        except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
            self._report_error(exc)
            self.reload()
            return
        self.batch["drafts"][self.tabs.currentIndex()] = self.draft = updated
        self.strip.locks = set(ids)
        self.strip.update()
        self._controls()
        self._describe(self.cuts[self.row])
        self.status.setText(tr("锁定已保存，续剪将保留这些片段的成片位置。"))

    def _copy(self):
        if not self.current():
            self._invalid()
            return
        try:
            data = self.director.context(self.draft["draft_id"])
            if data["redraft"]["revision"] != _hash(self.draft):
                raise DraftError("stale_draft", tr("草案已变化，请刷新。"))
            QApplication.clipboard().setText(encode(data))
            self.status.setText(tr("已复制 {count} 个锁定片段及续剪空槽。", count=len(data["locked"])))
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._report_error(exc)

    def _move(self, delta):
        from .harness_dossier import project_revision
        if not self.current():
            self._invalid()
            return
        self._stop()
        director, draft = self.director, self.draft
        a, b = [self.cuts[i]["event_id"] for i in (self.row, self.row + delta)]

        def save(cancelled, _):
            ctx = director.context(draft["draft_id"])
            if ctx["redraft"]["revision"] != _hash(draft):
                raise ValueError("草案已变化，请刷新。")
            plan = ctx["plan"]
            order = plan["beats"]
            i, j = [next(k for k, row in enumerate(order) if row["event_id"] == key) for key in (a, b)]
            order[i], order[j] = order[j], order[i]
            if not cancelled():
                answer = director.prepare_batch([plan])
                if not answer["ok"]:
                    raise ValueError(answer["errors"][0]["hint"])
                return answer["drafts"]

        def publish(drafts):
            if director.dossier.source_revision != project_revision(self.owner):
                raise ValueError(tr("原片或工程发生变化，请刷新草案。"))
            director.store.publish(drafts, expected_batch=_hash(self.batch))
            self.reload()
        self._run(tr("正在校验重排…"), save, publish)

    def _undo(self):
        if not self.current():
            self._invalid()
            return
        self._stop()
        try:
            self.director.store.undo(self.batch["batch_id"], _hash(self.batch))
        except (ValueError, OSError, sqlite3.Error) as exc:
            self._report_error(exc)
            return
        self.reload()

    def _play_cut(self):
        self._stop()
        start = max(0, self.cuts[self.row]["timeline_in_ms"] - 2500)
        self._compose(start, continuous=False)

    def _play_draft(self):
        if self.player:
            self.player.pause()
            self.play_all.setText(tr("继续播放") if self.player.paused else tr("暂停预览"))
            return
        start = self.strip.at
        self._stop()
        self._compose(start, continuous=True)

    def _compose(self, start, *, continuous, ahead=False):
        """Render bounded windows on the detached timeline. Prefetch at most one window."""
        if not self.current():
            self._invalid()
            return
        director, draft, trial = self.director, self.draft, self.trial
        end = min(draft["solution"]["duration_ms"], start + (30000 if continuous else 12000))

        def compose(cancelled, report):
            from ..exports.timeline_stills import checked_film
            from ..projects.project_snapshot import document_snapshot
            solution = director.checked(draft["draft_id"], _hash(draft))
            if cancelled():
                return
            view = trial
            if view is None:
                view = document_snapshot(director.project)
                command = make_story_command(view, solution)
                command.redo()
            if cancelled():
                return
            temp = TemporaryDirectory(prefix="director-preview-", ignore_cleanup_errors=True)
            try:
                path = Path(temp.name) / "review.mp4"
                checked_film(view, start, end, path, height=360, cancelled=cancelled,
                             progress=lambda p, _: report(p))
                pcm = _sample_audio(path, cancelled)
                if cancelled():
                    temp.cleanup()
                    return
                return view, temp, path, pcm, start, end, continuous
            except BaseException:
                temp.cleanup()
                raise

        if ahead:
            ticket = self.epoch

            def ready(kind, value):
                if ticket != self.epoch or self.retired:
                    return
                self.prefetch = None
                if not self.current():
                    self._invalid()
                    return
                if kind != "done":
                    self._stop()
                    self._report_error(value)
                elif self.player is None:
                    self._begin(value)
                else:
                    self.pending = value
            self.prefetch = BackgroundJob(self, compose, ready, name="director-next-window")
        else:
            self._run(tr("正在合成剪口预览…"), compose, self._begin)
        self.stop.setEnabled(True)

    def _begin(self, value):
        if not self.current() or _hash(self.director.store.latest()) != _hash(self.batch):
            value[1].cleanup()
            self._invalid()
            return
        self.trial, self.temp, path, pcm, start, end, continuous = value
        more = continuous and end < self.draft["solution"]["duration_ms"]

        def done():
            self._release_player()
            if not more:
                self._stop()
                self.status.setText(tr("草案已播完。") if continuous else tr("剪口预览已播完。"))
            elif self.pending:
                pending, self.pending = self.pending, None
                self._begin(pending)
            else:
                self.play_all.setEnabled(False)
                self.status.setText(tr("正在准备下一段…"))

        self.player = _ReviewPlayer(self, path, pcm, start, end, done)
        self.stop.setEnabled(True)
        self.play_all.setEnabled(True)
        self.play_all.setText(tr("暂停预览"))
        self.status.setText(tr("正在播放合成剪口，未改动主线。"))
        if more:
            self._compose(end, continuous=True, ahead=True)

    def _release_player(self):
        if self.player:
            self.player.close()
            self.player = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None

    def _stop(self):
        self.epoch += 1
        self.serial += 1
        for job in (self.job, self.still, self.prefetch):
            if job:
                job.cancel()
        self.job = self.still = self.prefetch = None
        self._release_player()
        if self.pending:
            self.pending[1].cleanup()
            self.pending = None
        self.play_all.setText(tr("播放草案"))
        self.stop.setEnabled(False)
        self._controls()

    def _adopt(self):
        self._stop()
        if not self.current():
            self._invalid()
            return
        from ..timeline.story_solver import prepare_story_edit
        from ..timeline.studio_caption_timeline import locked_caption_speakers
        from .harness_dossier import project_revision
        page, path, draft = self.page, self.path, self.draft
        index = page.undo_stack.index()
        frozen = pin_edit(self.owner)
        locks = locked_caption_speakers(self.owner, page)

        def prepare(cancelled, _):
            director = Director(frozen(), path)
            solution = director.checked(draft["draft_id"], _hash(draft))
            if cancelled():
                return
            prepared = prepare_story_edit(director.project, solution, locked_speakers=locks)
            return director, solution, prepared

        def apply(value):
            director, solution, prepared = value
            # The evidence key omits settings, styles and some caption fields.
            # A clip command owns their deltas too. Compare the whole pinned
            # document, so a concurrent non-history change is never overwritten.
            live = pin_edit(self.owner)()
            if (not self.current() or page.undo_stack.index() != index
                    or any(getattr(live, f.name) != getattr(director.project, f.name)
                           for f in fields(live) if f.name != "updated_at")
                    or project_revision(live) != director.dossier.source_revision
                    or _hash(self.director.store.latest()) != _hash(self.batch)):
                raise ValueError(tr("草案已变化，请刷新。"))
            command = make_story_command(self.owner, solution, page=page, _prepared=prepared)
            command.setText(tr("采纳导演草案"))
            stack = page.undo_stack
            before = stack.index()
            first = stack.command(0) if stack.undoLimit() and stack.count() == stack.undoLimit() else None
            stack.push(command)
            if stack.index() <= before and not (first and stack.count() and first is not stack.command(0)):
                raise ValueError(tr("工作台未接受本次修改"))
            self.accept()
            page._reload_edit_playback()
            page._present_whole_timeline(0)
            page.save_state.setText(tr("已采纳导演草案，按 Ctrl+Z 可恢复主线。"))

        self._run(tr("正在复核锁定片段、字幕和译文…"), prepare, apply)

    def _retire(self, _):
        self.retired = True
        self._stop()
        self.trial = self.director = None
