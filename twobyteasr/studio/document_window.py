"""Opt-in editor for a single resident Rust document.

Only the current projection and explicit selection live on the GUI thread.
The client owns the worker. It is closed after outstanding writes finish.
"""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import (
    QAbstractTableModel, QItemSelection, QItemSelectionModel, QModelIndex, QRect, Qt, QTimer, Signal,
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QApplication, QFileDialog, QHeaderView, QLabel,
    QLineEdit, QMainWindow, QMenu, QMessageBox, QScrollBar, QSplitter, QTableView,
    QStyledItemDelegate, QToolBar, QVBoxLayout, QWidget,
)

from ..playback.playback_clock import PlaybackClock
from .studio_video_canvas import MpvCanvas


def _prepare_render_cues(snapshot, confirm):
    """Discard opaque metadata only in a detached, explicitly approved projection."""
    if snapshot.get("_render_snapshot_only") is not True:
        raise RuntimeError("渲染快照版本不匹配")
    cues = snapshot.get("cues", [])
    count = sum("custom" in cue for cue in cues)
    if count:
        if not confirm(count):
            raise RuntimeError("已取消导出，工程保留全部自定义数据")
        for cue in cues:
            cue.pop("custom", None)
    snapshot.pop("_render_snapshot_only")


def _key(row):
    return row["kind"] + ":" + row["id"]


def _time(ms):
    minutes, rest = divmod(ms, 60000)
    return f"{minutes:02}:{rest//1000:02}.{rest%1000:03}"


class CueEditor(QStyledItemDelegate):
    active = None

    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        editor.setMaxLength(2**31 - 1)
        editor.setProperty("cueId", index.data(Qt.UserRole))
        self.active = editor
        return editor

    def destroyEditor(self, editor, index):
        if self.active is editor:
            self.active = None
        super().destroyEditor(editor, index)

    def setModelData(self, editor, model, index):
        key = editor.property("cueId")
        if not key or index.data(Qt.UserRole) != key:
            model.owner.report("字幕位置已改变，未提交输入。请复制文字后按 Esc 取消编辑。")
            editor.setProperty("rejected", True)
            return
        text = editor.text()
        accepted = text == index.data(Qt.EditRole) or model.setData(index, text)
        editor.setProperty("rejected", not accepted)
        if not accepted:
            window = model.owner
            window.report(f"{window.statusBar().currentMessage()} · 输入已保留，按回车重试或按 Esc 取消")


class CueTable(QTableView):
    def __init__(self):
        super().__init__()
        self.delegate = CueEditor(self)
        self.setItemDelegate(self.delegate)

    def closeEditor(self, editor, hint):
        # Qt normally closes the editor even if setData rejected the edit.
        if editor.property("rejected") and hint != QAbstractItemDelegate.RevertModelCache:
            editor.setFocus()
            return
        super().closeEditor(editor, hint)

    def finish_edit(self):
        editor = self.delegate.active
        if editor is None:
            return True
        if editor.hasFocus():
            QApplication.inputMethod().commit()
        self.commitData(editor)
        if editor.property("rejected"):
            editor.setFocus()
            return False
        self.closeEditor(editor, QAbstractItemDelegate.NoHint)
        return True


class CueModel(QAbstractTableModel):
    page_size = 64

    def __init__(self, window):
        super().__init__(window)
        self.owner = window
        self.pages = OrderedDict()
        self.failed_pages = set()
        self.count = window.client.info["counts"]["cue"]

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.count

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 3

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return ("开始", "结束", "字幕 · 双击编辑")[section]
        return super().headerData(section, orientation, role)

    def row(self, n):
        if not 0 <= n < self.count:
            return None
        page, at = divmod(n, self.page_size)
        if page in self.failed_pages:
            return None
        if page not in self.pages:
            try:
                rows = self.owner.client.request(
                    "page", kind="cue", offset=page*self.page_size, limit=self.page_size,
                )
            except RuntimeError as exc:
                self.owner.report(str(exc))
                # Suppress duplicate requests for other cells in this paint,
                # but let the next event retry a transient failure.
                if not self.failed_pages:
                    QTimer.singleShot(0, self.failed_pages.clear)
                self.failed_pages.add(page)
                return None
            if len(self.pages) >= 3:
                self.pages.popitem(last=False)
            self.pages[page] = rows
        self.pages.move_to_end(page)
        rows = self.pages[page]
        return rows[at] if at < len(rows) else None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or role not in (Qt.DisplayRole, Qt.EditRole, Qt.UserRole):
            return None
        row = self.row(index.row())
        if not row:
            return None
        if role == Qt.UserRole:
            return _key(row)
        if index.column() == 2:
            return row["text"]
        return _time(row["start" if index.column() == 0 else "end"])

    def flags(self, index):
        flags = super().flags(index)
        if index.column() == 2:
            row = self.row(index.row())
            if row and not self.owner.tracks[("cue", row["track"])]["locked"]:
                flags |= Qt.ItemIsEditable
        return flags

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or index.column() != 2:
            return False
        row = self.row(index.row())
        if not row or value == row["text"]:
            return False
        return self.owner.commit("text", id=_key(row), text=value)

    def refresh(self, key=None):
        if key:
            for page, rows in list(self.pages.items()):
                for pos, row in enumerate(rows):
                    if _key(row) == key:
                        del self.pages[page]
                        index = self.index(page*self.page_size + pos, 2)
                        self.dataChanged.emit(index, index)
                        return
            return
        count = self.owner.client.info["counts"]["cue"]
        old = self.count
        if count > old:
            self.beginInsertRows(QModelIndex(), old, count-1)
        elif count < old:
            self.beginRemoveRows(QModelIndex(), count, old-1)
        self.pages.clear()
        self.count = count
        if count > old:
            self.endInsertRows()
        elif count < old:
            self.endRemoveRows()
        # Row numbers are sorted positions, not project identities.
        table = self.owner.table
        first = max(0, table.rowAt(0))
        last = table.rowAt(table.viewport().height()-1)
        if last < 0:
            last = count-1
        if first <= last:
            self.dataChanged.emit(self.index(first, 0), self.index(last, 2))


class DocumentTimeline(QWidget):
    gutter = 112
    line = 36
    ruler = 26

    def __init__(self, window):
        super().__init__(window)
        self.owner = window
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumHeight(175)
        self.rows = []
        self.lanes = {}
        self.scale = .08
        self.offset = 0
        self.first_lane = 0
        self.drag = None
        self.box = QRect()
        self.scroll = QScrollBar(Qt.Horizontal, self)
        self.scroll.valueChanged.connect(self.scroll_to)

    def scroll_to(self, ms):
        self.offset = ms
        self.refresh()

    def resizeEvent(self, event):
        self.scroll.setGeometry(0, self.height()-16, self.width(), 16)
        self.refresh()

    def span(self):
        return max(1, int((self.width()-self.gutter)/self.scale))

    def refresh(self):
        n = max(1, (self.height()-16-self.ruler)//self.line)
        tracks = list(self.owner.tracks)
        self.first_lane = max(0, min(self.first_lane, len(tracks)-n))
        keys = tracks[self.first_lane:self.first_lane+n]
        self.lanes = dict(zip(keys, range(len(keys))))
        self.scroll.blockSignals(True)
        self.scroll.setPageStep(self.span())
        self.scroll.setRange(0, max(0, self.owner.duration-self.span()+200))
        self.scroll.setValue(self.offset)
        self.offset = self.scroll.value()
        self.scroll.blockSignals(False)
        self.rows = []
        try:
            for kind in dict.fromkeys(k for k, _ in keys):
                all_visible = all(t in self.lanes for t in tracks if t[0] == kind)
                filters = [{}] if all_visible else [{"track": t} for k, t in keys if k == kind]
                for fields in filters:
                    self.rows.extend(self.owner.client.request(
                        "range", kind=kind, start=self.offset, end=self.offset+self.span(), **fields,
                    ))
        except RuntimeError as exc:
            self.owner.report(str(exc))
        self.update()

    def x_at(self, ms):
        return self.gutter + round((ms-self.offset)*self.scale)

    def contextMenuEvent(self, event):
        if not self.owner.table.finish_edit():
            return
        row = next((r for r in reversed(self.rows) if self.rect_for(r).contains(event.pos())), None)
        if not row:
            return
        key = _key(row)
        at = min(row['end'] - 1, max(row['start'], self.offset + round((event.pos().x()-self.gutter)/self.scale)))
        if key not in self.owner.selected:
            self.owner.select(row, at)
        self.owner.edit_menu(row, at, event.globalPos())

    def rect_for(self, row):
        lane = self.lanes[(row["kind"], row["track"])]
        x = max(self.gutter, self.x_at(row["start"]))
        end = min(self.width(), self.x_at(row["end"]))
        return QRect(x, self.ruler + lane*self.line + 2, max(1, end-x), self.line-4)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.fillRect(self.rect(), self.palette().base())
            p.setPen(self.palette().text().color())
            for (kind, track), i in self.lanes.items():
                t = self.owner.tracks[kind, track]
                label = {"video":"V", "cue":"T", "audio":"A"}[kind] + (" 锁 " if t["locked"] else " ")
                if not t["enabled"]:
                    label += "隐 "
                p.drawText(QRect(6, self.ruler+i*self.line, self.gutter-8, self.line),
                           Qt.AlignVCenter, label + track)
            step = next(v for v in (50,100,200,500,1000,2000,5000,10000,30000,60000) if v*self.scale >= 94)
            for ms in range(self.offset//step*step, self.offset+self.span()+1, step):
                x = self.x_at(ms)
                if x >= self.gutter:
                    p.drawText(x, 18, _time(ms))
            colors = {"video":"#355fa3","cue":"#7552a1","audio":"#12736a"}
            for row in self.rows:
                r = self.rect_for(row)
                p.fillRect(r, QColor(colors[row["kind"]]))
                p.setPen(Qt.white)
                if r.width() > 15:
                    p.drawText(r.adjusted(5,0,-3,0), Qt.AlignVCenter | Qt.TextSingleLine,
                               row["text"] or row["id"])
                if _key(row) in self.owner.selected:
                    p.setPen(QColor("#ffdb70"))
                    p.drawRect(r.adjusted(0,0,-1,-1))
            x = self.x_at(self.owner.position_ms)
            if x >= self.gutter:
                p.setPen(QColor("#ff6363"))
                p.drawLine(x, 0, x, self.height())
            if self.box.isValid():
                p.setPen(self.palette().highlight().color())
                p.drawRect(self.box)
        finally:
            p.end()

    def wheelEvent(self, event):
        direction = 1 if event.angleDelta().y() > 0 else -1
        if event.modifiers() & Qt.ControlModifier:
            x = max(0, event.position().x()-self.gutter)
            at = self.offset+x/self.scale
            self.scale = min(2., max(.006, self.scale*(1.25**direction)))
            self.offset = round(at-x/self.scale)
        elif event.position().x() < self.gutter:
            self.first_lane -= direction
        else:
            self.offset -= direction * self.span()//6
        self.refresh()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        if not self.owner.table.finish_edit():
            return
        pt = event.position().toPoint()
        if pt.x() < self.gutter:
            lane = (pt.y()-self.ruler)//self.line
            if 0 <= lane < len(self.lanes):
                track = self.owner.tracks[list(self.lanes)[lane]]
                menu = QMenu(self)
                lock = menu.addAction("解锁轨道" if track["locked"] else "锁定轨道")
                visibility = menu.addAction("隐藏轨道" if track["enabled"] else "显示轨道")
                choice = menu.exec(event.globalPosition().toPoint())
                if choice == lock:
                    self.owner.commit("lock", id=_key(track), locked=not track["locked"])
                elif choice == visibility:
                    self.owner.commit("visibility", id=_key(track), enabled=not track["enabled"])
            return
        self.drag = pt
        at = self.offset + round((pt.x()-self.gutter)/self.scale)
        row = next((r for r in reversed(self.rows) if self.rect_for(r).contains(pt)), None)
        if row and event.modifiers() & Qt.ControlModifier:
            self.owner.set_selection(self.owner.selected ^ {_key(row)}, [row])
            self.update()
        else:
            self.owner.select(row, at)

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.box = QRect(self.drag, event.position().toPoint()).normalized()
            self.update()

    def mouseReleaseEvent(self, event):
        if self.drag is not None and self.box.width() > 5:
            rows = [r for r in self.rows if self.rect_for(r).intersects(self.box)]
            self.owner.set_selection({_key(r) for r in rows}, rows)
        self.drag = None
        self.box = QRect()
        self.update()


class _PreviewClock(PlaybackClock):
    def observe(self, observed_media_ms, **fields):
        # The canvas has already converted decoder PTS to project time. The
        # document transport always runs at 1x, even for a retimed source.
        fields["playback_rate"] = 1.
        return super().observe(observed_media_ms, **fields)


class _PreviewCanvas(MpvCanvas):
    source_finished = Signal()

    def __init__(self):
        super().__init__()
        self._playback_clock = _PreviewClock()

    def _decoder_speed(self, transport_rate):
        return super()._decoder_speed(transport_rate * self._project_playback_rate)

    def _offer_project_eof(self):
        # The last frame of a source can precede the next project edge.
        if not self._paused:
            self.source_finished.emit()
        return True

    def request_pause(self, paused):
        pending = self._initial_player_request
        if pending and pending["intent"]["generation"] == self._load_generation:
            pending["intent"]["play"] = not paused
        else:
            self.set_paused(paused, align_position=False)

    def play_requested(self):
        pending = self._initial_player_request
        return (self.playback_intended or self._startup_play_requested or
                bool(pending and pending["intent"]["generation"] == self._load_generation
                     and pending["intent"].get("play")))

    def show_gap(self, at, duration):
        if self._initial_player_request:
            # A late controller must not restore the old file over a gap.
            self._load_generation += 1
        self.set_project_time_mapping(enabled=False)
        if self._clock_only:
            self.seek(at / 1000, project_ms=at)
        else:
            self.enter_timeline_gap(at, duration)


class DocumentWindow(QMainWindow):
    def __init__(self, client):
        super().__init__()
        self.client = client
        self.position_ms = 0
        self.selected = set()
        self.selected_cues = {}
        self.saving = self.closing = self.closed = False
        self.duration = client.info["duration_ms"]
        self.paused = True
        self.source = ""
        self.clip_end = 0
        self.read_tracks()
        self.resize(1200, 780)
        self.table = CueTable()
        self.model = CueModel(self)
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.selectionModel().currentChanged.connect(self.cue_clicked)
        self.table.clicked.connect(self.cue_clicked)
        self.player = _PreviewCanvas()
        self.player.source_finished.connect(lambda: self.tick(self.clip_end / 1000))
        self.player.error.connect(self.report)
        self.player.waiting_told.connect(self.report)
        self.player.position_changed.connect(self.tick)
        self.player.playback_state_changed.connect(self.state_changed)
        self.timeline = DocumentTimeline(self)
        self.clock = QLabel()
        self.caption = QLabel()
        self.caption.setTextFormat(Qt.PlainText)
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setMinimumHeight(30)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(self.player, 1)
        layout.addWidget(self.caption)
        top = QSplitter(Qt.Horizontal)
        top.addWidget(panel)
        top.addWidget(self.table)
        top.setSizes([700, 490])
        split = QSplitter(Qt.Vertical)
        split.addWidget(top)
        split.addWidget(self.timeline)
        split.setSizes([480, 240])
        self.setCentralWidget(split)
        tools = QToolBar(self)
        self.addToolBar(tools)
        tools.setMovable(False)
        self.actions_by_name = {}
        for name, label in (
            ("save", "保存"), ("save_as", "另存为"), ("legacy", "导出旧格式"),
            ("export", "导出影片"),
            ("undo", "撤销"), ("redo", "重做"), ("split", "切割"),
            ("q", "Q 前切"), ("w", "W 后切"), ("delete", "删除"),
            ("ripple", "波纹删除"), ("play", "播放 / 暂停"),
        ):
            act = tools.addAction(label)
            act.triggered.connect(lambda checked=False, op=name: self.perform(op))
            self.actions_by_name[name] = act
        tools.addSeparator()
        tools.addWidget(self.clock)
        history_menu = self.menuBar().addMenu("历史")
        history_menu.addAction("选择重做分支…", self.choose_branch)
        history_menu.addAction("保存并校验独立检查点…", self.checkpoint)
        history_menu.addAction("从导入前的历史恢复副本…", self.checkout_legacy)
        self.statusBar().addPermanentWidget(QLabel("无声素材预览 · 不含合成与混音"))
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.finish_save)
        self._render_poll = QTimer(self)
        self._render_poll.timeout.connect(self.finish_render_snapshot)
        self._export_windows = {}
        self.autosave = QTimer(self)
        self.autosave.setSingleShot(True)
        self.autosave.setInterval(3000)
        self.autosave.timeout.connect(lambda: self.save(automatic=True))
        self.sync()
        QTimer.singleShot(0, self.preview)

    def read_tracks(self):
        order = {"video":0, "cue":1, "audio":2}
        self.tracks = {(t["kind"], t["id"]): t for t in sorted(
            self.client.info["tracks"], key=lambda t: order[t["kind"]])}

    def report(self, text):
        self.statusBar().showMessage(text)

    def sync(self):
        c = self.client
        dirty = c.revision != c.saved_revision
        mode = "自动保存" if c.info["native"] else "原件只读 · 请另存为"
        self.setWindowTitle(f"{'*' if dirty else ''}{c.path.name}  ·  {mode}  ·  兔白字幕 Rust")
        self.actions_by_name["undo"].setEnabled(c.info["can_undo"])
        self.actions_by_name["redo"].setEnabled(c.info["can_redo"])
        for op in ("save", "save_as"):
            self.actions_by_name[op].setEnabled(not self.saving)
        self.clock.setText(_time(self.position_ms))
        if dirty and c.info["native"] and not self.saving and not self.autosave.isActive():
            self.autosave.start()

    def cue_clicked(self, index):
        row = self.model.row(index.row())
        if not row and index.isValid():
            # A blank cell after a page error cannot target the previous cue.
            self.set_selection(set(), [])
            self.timeline.update()
        elif row and self.selected != {_key(row)}:
            self.select(row, row["start"])

    def set_selection(self, keys, rows):
        self.selected = keys
        # Keep only the positions of explicitly selected cues across scrolling.
        self.selected_cues = {k: i for k, i in self.selected_cues.items() if k in keys}
        for row in rows:
            if row["kind"] == "cue" and "index" in row and _key(row) in keys:
                self.selected_cues[_key(row)] = row["index"]
        selection = self.table.selectionModel()
        if len(self.selected_cues) == len(keys) == 1:
            i = next(iter(self.selected_cues.values()))
            if self.table.currentIndex().row() != i or not selection.isRowSelected(i, QModelIndex()):
                self.table.selectRow(i)
        elif self.selected_cues:
            selection.clearCurrentIndex()
            ranges = QItemSelection()
            for i in self.selected_cues.values():
                ranges.select(self.model.index(i, 0), self.model.index(i, 2))
            selection.select(ranges, QItemSelectionModel.ClearAndSelect)
        else:
            selection.clear()

    def select(self, row, at):
        self.set_selection({_key(row)} if row else set(), [row] if row else [])
        self.position_ms = max(0, int(at))
        t = self.timeline
        if not t.offset <= at < t.offset+t.span():
            t.offset = max(0, at-t.span()//3)
            t.refresh()
        t.update()
        self.preview()

    def state_changed(self, paused):
        self.paused = paused

    def tick(self, seconds):
        if self.paused or self.closed:
            return
        self.position_ms = max(0, round(seconds*1000))
        if self.position_ms >= self.clip_end:
            self.position_ms = self.clip_end
            if self.preview():
                self.player.request_pause(False)
        else:
            self.update_caption()
        self.clock.setText(_time(self.position_ms))
        t = self.timeline
        if not t.offset <= self.position_ms < t.offset+t.span():
            t.offset = self.position_ms
            t.refresh()
        t.update()

    def update_caption(self, rows=None):
        if rows is None:
            try:
                rows = self.client.request("playback", at=self.position_ms)["cue"]
            except RuntimeError as exc:
                self.report(str(exc))
                return
        text = "  ".join(r["text"] for r in rows)
        if text != self.caption.text():
            self.caption.setText(text)

    def preview(self):
        if self.closed:
            return False
        self.position_ms = min(self.position_ms, self.duration)
        self.clock.setText(_time(self.position_ms))
        at = self.position_ms
        info = self.client.info
        player = self.player
        if not self.paused or player.play_requested():
            self.paused = True  # Pausing also emits a synchronous position change.
            player.request_pause(True)
        player._duration = player._duration_override = self.duration / 1000
        try:
            plan = self.client.request("playback", at=at)
            self.update_caption(plan["cue"])
            rows = plan["video"]
        except RuntimeError as exc:
            self.source = ""
            self.clip_end = at
            self.update_caption([])
            player.show_gap(at, self.duration)
            self.report(str(exc))
            return False
        self.clip_end = plan["next_seam"] or self.duration
        # With no compositor, prefer the primary picture. Never resurrect
        # media.path behind an empty, hidden or deleted track.
        row = next((r for r in rows if r["track"] == "V1"), rows[0] if rows else None)
        path = ""
        if row:
            pool = info.get("media_pool") or []
            path = next((a["canonical_source"] for a in pool
                         if a["asset_id"] == row["asset"] and not a.get("offline")), "")
            if not pool and row["track"] == "V1":
                path = info["media"].get("path") or ""
            start, source, rate = row["start"], row["source"], row["rate"]
            if not .1 <= rate <= 8:
                self.report("素材变速超出播放器预览范围")
                path = ""
        elif at < self.duration and not any(t["kind"] != "cue" for t in info["tracks"]):
            path = info["media"].get("path") or ""
            start, source, rate = 0, 0, 1.
        if not path:
            self.source = ""
            player.show_gap(at, self.duration)
            return at < self.clip_end
        target = row["source_us"]/1_000_000 if row else at/1000
        previous_rate = player._project_playback_rate
        player.set_project_time_mapping(enabled=True, timeline_in_ms=start,
                                        source_in_ms=source, playback_rate=rate)
        if self.source != path or player.controller is None:
            self.source = path
            warm = (player._clock_only and player._parked_file_matches(path)
                    and player.switch_media_at_async(path, "", source_seconds=target, project_ms=at))
            if not warm:
                player.load(path, start_seconds=target, project_seconds=at/1000)
        else:
            if previous_rate != rate:
                post = getattr(player.controller, "post_set_speed", None)
                if not callable(post) or not post(rate):
                    player.controller.set_speed(rate)
            player.seek(target, project_ms=at)
        return True

    def commit(self, op, **fields):
        if op != "text" and not self.table.finish_edit():
            return False
        try:
            if op in ("undo", "redo"):
                result = getattr(self.client, op)(**fields)
            else:
                result = self.client.edit(op=op, **fields)
        except RuntimeError as exc:
            self.report(str(exc))
            return False
        self.report(f"已提交 · 第 {self.client.revision} 次操作")
        if result.get("track_change"):
            self.read_tracks()
        self.duration = self.client.info["duration_ms"]
        self.position_ms = min(self.position_ms, self.duration)
        if op not in ("text", "style"):
            # A stale current index at the tail can be silently re-selected by
            # Qt during beginRemoveRows. Never convert that into a user seek.
            self.set_selection(set(), [])
        if any(lane.startswith("cue:") for lane in result["tracks"]):
            self.model.refresh(fields["id"] if op in ("text", "style") else None)
        self.timeline.refresh()
        self.sync()
        if op in ("text", "style"):
            self.update_caption()
        else:
            self.preview()
        return True

    def perform(self, op):
        if op == "play":
            if self.closed or not self.duration:
                return False
            pause = self.player.play_requested()
            if not pause and self.position_ms >= self.clip_end:
                if self.position_ms >= self.duration:
                    self.position_ms = 0
                if not self.preview():
                    return False
            self.player.request_pause(pause)
            return True
        if op in ("undo","redo"):
            return self.commit(op)
        if op == "save":
            return self.save()
        if op == "export":
            return self.export_movie()
        if op in ("save_as", "legacy"):
            if not self.table.finish_edit():
                return False
            dest = self.choose(op)
            if not dest:
                return False
            if op == "save_as":
                return self.save(dest)
            try:
                self.client.request("legacy", path=str(dest))
                self.report(f"已导出旧格式副本 {dest}")
                return True
            except RuntimeError as exc:
                self.report(str(exc))
                return False
        if op == "delete" and self.selected:
            return self.commit(op, ids=sorted(self.selected))
        if op in ("q", "w"):
            try:
                at = self.position_ms
                clips = self.client.request("range", kind="video", start=at, end=at+1)
                eligible = [row for row in clips if row['enabled'] and self.tracks['video',row['track']]['enabled']]
                target = next((row for row in eligible if _key(row) in self.selected), None)
                if target is None:
                    target = next((row for row in eligible if row["track"]=="V1"), None)
                if target:
                    return self.commit(op, id=_key(target), at=at)
            except RuntimeError as exc:
                self.report(str(exc))
                return False
            self.report("播放头下没有可剪辑的画面")
            return False
        if len(self.selected) != 1:
            self.report("请先选中一个片段")
            return False
        key = next(iter(self.selected))
        if op == "ripple":
            try:
                row = self.client.request("get", id=key)
            except RuntimeError as exc:
                self.report(str(exc))
                return False
            return self.commit(op, start=row["start"], end=row["end"])
        args = {"new_id":uuid4().hex} if op == "split" else {}
        return self.commit(op, id=key, at=self.position_ms, **args)

    def keyPressEvent(self, event):
        ctrl = Qt.ControlModifier
        shift = Qt.ShiftModifier
        saving = event.key() == Qt.Key_S and event.modifiers() in (ctrl, ctrl|shift)
        if event.isAutoRepeat() or (isinstance(QApplication.focusWidget(), QLineEdit) and not saving):
            return super().keyPressEvent(event)
        op = {
            (ctrl, Qt.Key_S):"save", (ctrl|shift, Qt.Key_S):"save_as",
            (ctrl, Qt.Key_Z):"undo", (ctrl, Qt.Key_Y):"redo",
            (ctrl|shift, Qt.Key_Z):"redo", (ctrl, Qt.Key_K):"split",
            (Qt.NoModifier, Qt.Key_Q):"q", (Qt.NoModifier, Qt.Key_W):"w",
            (Qt.NoModifier, Qt.Key_S):"split", (Qt.NoModifier, Qt.Key_Delete):"delete",
            (shift, Qt.Key_Delete):"ripple", (Qt.NoModifier, Qt.Key_Space):"play",
        }.get((event.modifiers(), event.key()))
        if op:
            self.perform(op)
            event.accept()
        else:
            super().keyPressEvent(event)

    def checkpoint(self):
        if self.saving or not self.table.finish_edit():
            return
        dest = self.choose("checkpoint")
        if dest:
            try:
                self.client.start_checkpoint(dest)
            except RuntimeError as exc:
                self.report(str(exc))
                return
            self.autosave.stop()
            self.saving = True
            self.poll.start(50)
            self.report("正在写入并重新验证检查点…")
            self.sync()

    def choose_branch(self):
        from PySide6.QtWidgets import QInputDialog
        if not self.table.finish_edit():
            return
        branches = self.client.info.get("branches", [])
        if not branches:
            self.report("当前版本没有可重做的分支")
            return
        name, ok = QInputDialog.getItem(self, "重做分支", "选择子版本",
                                      list(map(str, branches)), len(branches)-1, False)
        if ok:
            self.commit("redo", branch=int(name))

    def edit_menu(self, row, at, position):
        """Only send intent and stable identifiers, never mutated row copies."""
        from PySide6.QtWidgets import QInputDialog
        # Menu lifetime is one invocation. Recheck the revision when a
        # modal number editor returns, including nested Qt events.
        rev = self.client.revision
        ids = sorted(self.selected)
        key = _key(row)
        track = self.tracks[row["kind"],row["track"]]
        if track["locked"]:
            self.report("轨道已锁定")
            return
        options = {"move": "移动所选…", "delete": "删除所选"}
        if len(ids) == 1:
            if row["kind"] == "audio":
                options.update(gain="片段增益…")
            if row["kind"] == "video":
                options.update(scale="画面缩放…", opacity="在此处添加不透明度关键帧…")
            if row["kind"] == "cue":
                if self.client.info.get("styles"):
                    options.update(style="字幕样式…")
                options.update(track="移动到字幕轨…")
            if row["start"] < at < row["end"]:
                options.update(trim_start="把起点裁到这里", trim_end="把终点裁到这里")
        elif len(ids) == 2 and all(i.startswith("cue:") for i in ids):
            options.update(merge="合并相邻字幕")
        menu = QMenu()
        choices = {menu.addAction(label):op for op,label in options.items()}
        selected = choices.get(menu.exec(position))
        if selected is None:
            return
        def submit(op, **fields):
            if self.client.revision != rev:
                self.report("工程已修改，请重新选择")
                return
            self.commit(op, **fields)
        if selected == "delete":
            submit("delete", ids=ids)
        elif selected == "move":
            amount, ok = QInputDialog.getInt(self, "移动所选", "偏移毫秒（负数向前）", 0, -86400000, 86400000)
            if ok and amount:
                submit("move", ids=ids, by=amount)
        elif selected == "merge":
            pair = sorted(ids, key=lambda i:self.client.request("get", id=i)["start"])
            submit("merge", id=pair[0], other=pair[1])
        elif selected.startswith("trim_"):
            submit(selected, id=key, at=at)
        elif selected == "gain":
            gain, ok = QInputDialog.getDouble(self, "音频增益", "dB", row["gain"], -60, 24, 2)
            if ok:
                submit("gain", id=key, gain=gain)
        elif selected == "scale":
            factor, ok = QInputDialog.getDouble(self, "画面缩放", "水平与垂直倍率", 1, .01, 20, 3)
            if ok:
                submit("transform", id=key, transform=dict(scale_x=factor,scale_y=factor))
        elif selected == "opacity":
            value, ok = QInputDialog.getDouble(self, "不透明度关键帧", "不透明度（%）", 100, 0, 100, 2)
            if ok:
                source = row["source"] + round((at-row["start"])*row["rate"])
                submit("keyframe", id=key, source_ms=source, field="opacity", value=value/100)
        elif selected == "style":
            styles = self.client.info["styles"]
            labels = [f"{s['name'] or '样式'} · {s['id']}" for s in styles]
            choice, ok = QInputDialog.getItem(self, "选择字幕样式", "样式", labels, 0, False)
            if ok:
                submit("style", id=key, style_id=styles[labels.index(choice)]["id"])
        elif selected == "track":
            lanes = [k for (kind,k),v in self.tracks.items() if kind=="cue" and not v["locked"] and k!=row["track"]]
            if not lanes:
                self.report("没有其他可编辑的字幕轨")
                return
            dst, ok = QInputDialog.getItem(self, "移动字幕", "目标轨道", lanes, 0, False)
            if ok:
                submit("move", ids=ids, by=0, target_track=dst)

    def checkout_legacy(self):
        from PySide6.QtWidgets import QInputDialog
        if not self.table.finish_edit() or self.saving:
            return
        try:
            graph = self.client.request("imported_history")
            if not graph["nodes"]:
                self.report("没有导入前的历史")
                return
            rows = sorted(graph["nodes"], key=lambda row:row["time"], reverse=True)
            labels = [f"{i+1}  {r['time']}  {r['label']}" for i,r in enumerate(rows)]
            labels.append("最初版本")
            selected, ok = QInputDialog.getItem(self, "恢复独立副本", "不改变当前编辑版本",
                                                  labels, 0, False)
            if not ok:
                return
            dest = self.choose("legacy")
            if dest:
                i = labels.index(selected)
                self.client.request("checkout_copy", id="root" if i==len(rows) else rows[i]["id"], path=dest)
                self.report(f"已恢复历史副本 {dest}")
        except RuntimeError as exc:
            self.report(str(exc))

    def export_movie(self):
        if self._render_poll.isActive() or self.saving or not self.table.finish_edit():
            return False
        from tempfile import TemporaryDirectory
        work = TemporaryDirectory(prefix='document-render-')
        try:
            path = Path(work.name)/'render.json'
            rev = self.client.request('start_render', path=str(path))
        except Exception as exc:
            work.cleanup()
            self.report(str(exc))
            return False
        self._render_request = work, path, rev, self.client.path
        self.actions_by_name["export"].setEnabled(False)
        self._render_poll.start(40)
        self.report(f"正在准备第 {rev} 次操作的导出快照…")
        return True

    def finish_render_snapshot(self):
        # Only the render payload enters the legacy compiler. The editor
        # stays usable and may already be several commits ahead.
        work, path, rev, project_path = self._render_request
        try:
            receipt = self.client.request("poll_render")
            if receipt is None:
                return
            if receipt["revision"] != rev:
                raise RuntimeError("导出快照版本不符")
            self._render_poll.stop()
            from ..exports.studio_export_ui import StudioExportWorkspace
            from ..projects.studio_project import SubtitleProject
            from ..projects.recognition_evidence_store import bind, KEY
            import orjson as json
            data = json.loads(path.read_bytes())
            _prepare_render_cues(data, lambda n: QMessageBox.question(
                self, "自定义字幕字段",
                f"{n} 条字幕含有渲染器无法解读的 custom 数据。仅在这次导出忽略这些字段？工程将完整保留。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes)
            manifest = data.get(KEY)
            project = SubtitleProject.from_dict(data, owned=True)
            if manifest:
                bind(project, manifest, path)
            ui = StudioExportWorkspace(project, '', project_path=project_path)
        except Exception as exc:
            self._render_poll.stop()
            self.actions_by_name["export"].setEnabled(True)
            work.cleanup()
            self.report(str(exc))
            self._render_request = None
            return
        self._render_request = None
        self.actions_by_name["export"].setEnabled(True)
        ui.setWindowTitle(f"导出影片 · 已冻结第 {rev} 次操作")
        ui.setAttribute(Qt.WA_DeleteOnClose)
        ui.back_requested.connect(ui.close)
        identity = id(ui)
        windows = self._export_windows
        windows[identity] = ui
        def release(*_):
            windows.pop(identity, None)
            work.cleanup()
        ui.destroyed.connect(release)
        self._export_window = ui
        ui.resize(1120, 740)
        ui.show()
        return True

    def choose(self, op):
        suffix = {"legacy":"-兼容", "checkpoint":"-检查点"}.get(op, "-Rust")
        base = self.client.path
        path, _ = QFileDialog.getSaveFileName(
            self, "选择新文件名，已有文件不会被覆盖",
            str(base.with_stem(base.stem+suffix)), "Studio (*.2byteproj)")
        if path:
            dest = Path(path)
            return dest if dest.suffix else dest.with_suffix(".2byteproj")

    def save(self, path=None, *, automatic=False):
        if self.saving or (not automatic and not self.table.finish_edit()):
            return False
        if path is None and not self.client.info["native"]:
            path = self.choose("save_as")
            if not path:
                return False
        try:
            if path is not None and self.client.info['native'] and Path(path).absolute() != self.client.path:
                self.client.start_branch_copy(path)
            else:
                self.client.start_save(path)
        except RuntimeError as exc:
            self.report(str(exc))
            return False
        self.autosave.stop()
        self.saving = True
        self.poll.start(50)
        self.report("正在保存…")
        self.sync()
        return True

    def finish_save(self):
        try:
            result = self.client.poll_save()
            if result is None:
                return
            prefix = "已另存并校验检查点" if result.get("checkpoint") else "已保存"
            self.report(f"{prefix} · 第 {result['saved_revision']} 次操作")
        except RuntimeError as exc:
            self.report(f"保存失败 · {exc}")
            self.closing = False
            result = None
        self.poll.stop()
        self.saving = False
        self.sync()
        if result is None:
            self.autosave.stop()
        if self.closing:
            self.closing = False
            self.close()

    def closeEvent(self, event):
        if self._render_poll.isActive():
            self.report("正在准备导出快照，请在快照完成后关闭")
            event.ignore()
            return
        if not self.table.finish_edit():
            self.closing = False
            event.ignore()
            return
        if self.saving:
            event.ignore()
            self.closing = True
            return
        if self.client.revision != self.client.saved_revision:
            self.autosave.stop()
            choice = QMessageBox.question(self, "未保存", "保存尚未写入的修改？",
                                          QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if choice != QMessageBox.Discard:
                event.ignore()
                self.closing = choice == QMessageBox.Save and self.save()
                if not self.closing:
                    self.sync()
                return
        self.closed = True
        self.player.close_player()
        self.client.close()
        event.accept()
