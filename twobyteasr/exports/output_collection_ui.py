"""Cut lists embedded in StudioExportWorkspace."""
from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (QWidget, QListWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QLineEdit, QSpinBox, QPushButton, QGridLayout, QCheckBox,
                               QComboBox, QListWidgetItem)

from .export_issues import ExportIssue, clock, issues_from_error
from .output_collection import inspect_output
from .output_segments import ClockEdit, Segments
from .output_delivery import StudioDelivery, length_ms, ranges

_active_workers = set()


class _Delivery(QThread):
    progress = Signal(str)

    def __init__(self, panel, action):
        super().__init__()
        self.book = panel.book
        self.options = panel.options
        self.action = action
        self.rows = {}
        self.error = ""

    def run(self):
        try:
            tool, folder, render = self.options
            book = self.book
            if self.action == "check":
                for key in book.ids:
                    self.progress.emit(book.settings(key)["name"])
                    issues = []
                    try:
                        issues.extend(book.check(key, tool))
                        receipt = book.receipt(key)
                        if receipt["status"] == "done":
                            issues.extend(inspect_output(tool, receipt["output"], book.settings(key)))
                        elif receipt["status"] == "failed":
                            issues.extend(ExportIssue(**i) for i in receipt["issues"])
                    except Exception as exc:
                        issues.extend(issues_from_error(book.project(key), exc))
                    self.rows[key] = issues
            else:
                book.batch(tool, folder, render,
                           retry=book.active if self.action == "retry" else None,
                           progress=lambda k: self.progress.emit(book.settings(k)["name"]))
        except Exception as exc:
            self.error = str(exc)


class OutputPanel(QWidget):
    selected = Signal(str)
    review_requested = Signal()

    def __init__(self, book, ffmpeg, folder, render, page=None, parent=None):
        super().__init__(parent)
        self.book, self.page = book, page
        self.options = ffmpeg, folder, render
        self.worker = None
        self.initial_range = None
        self.checked = None
        self.setWindowTitle("成片与交付")
        layout = QVBoxLayout(self)
        self.films = QListWidget()
        self.films.setFixedHeight(136)
        layout.addWidget(self.films)
        self.films.currentRowChanged.connect(self._switch)
        self.buttons = {}

        def bar(actions):
            row = QHBoxLayout()
            layout.addLayout(row)
            for title, action in actions:
                button = self.buttons[title] = QPushButton("复制成片" if title == "复制" else title)
                button.clicked.connect(lambda checked=False, fn=action, name=title: self._act(fn, name))
                row.addWidget(button)

        bar([("新增", lambda: self._add(False)), ("复制", lambda: self._add(True)),
             ("撤销", book.undo), ("重做", book.redo)])
        self.form = QWidget()
        grid = QGridLayout(self.form)
        for column in (1, 3, 5):
            grid.setColumnStretch(column, 1)
        layout.addWidget(self.form)
        self.fields = {}
        for n, (field, label) in enumerate([
                ("name","名称"), ("size","字幕字号"), ("start","首段起点"), ("end","首段终点"),
                ("width","宽 px"), ("height","高 px"), ("cover","封面"), ("gain","增益 dB"),
                ("bitrate","视频 kbps"), ("audio","含音频"), ("translated","双语")]):
            r, c = divmod(n, 3)
            if field == "name":
                widget = QLineEdit()
            elif field in ("start","end","cover"):
                widget = ClockEdit()
            elif field in ("audio","translated"):
                widget = QCheckBox()
            else:
                widget = QSpinBox()
                widget.setRange(-60 if field == "gain" else 0, 2147483647)
            grid.addWidget(QLabel(label), r, c*2)
            grid.addWidget(widget, r, c*2+1)
            self.fields[field] = widget
        self.more = Segments(self)
        self.ratio = QComboBox()
        self.ratio.addItems(["自定义","16:9","9:16","1:1","4:5"])
        self.ratio.activated.connect(self._resize_output)
        self.mode = QComboBox()
        for title,key in (("沿用工程","inherit"),("完整画面","fit"),("跟随主体","follow"),("游戏＋主播","dual")):
            self.mode.addItem(title,key)
        grid.addWidget(self.ratio,3,4,1,2)
        grid.addWidget(QLabel("构图"),4,0)
        grid.addWidget(self.mode,4,1)
        if isinstance(render, StudioDelivery):
            grid.addWidget(QLabel(f"{render.settings.encoder} · {render.settings.quality_mode} · {render.settings.container}"),4,2,1,4)
        grid.addWidget(self.more,5,0,1,6)
        from .story_chapters_ui import show_chapters, return_to_source
        bar([("应用设置", self._save), ("放弃修改", lambda: None),
             ("章节与封面", lambda: show_chapters(self))])
        if page is not None:
            bar([("返回原工程", lambda: return_to_source(self))])
        self.cues, self.text = QComboBox(), QLineEdit()
        self.cues.setMinimumContentsLength(18)
        self.cues.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.text.setPlaceholderText("输入人工勘误")
        self.sync = QCheckBox("也应用到其他所有成片，取代该句")
        layout.addWidget(self.cues)
        layout.addWidget(self.text)
        layout.addWidget(self.sync)
        bar([("采用勘误", self._correct)])
        bar([("只看这次改动", self.review_requested.emit)])
        bar([("一键检查", lambda: self._start("check")), ("批次交付", lambda: self._start("batch")),
             ("重试此片", lambda: self._start("retry"))])
        self.cancel = QPushButton("取消本批交付")
        self.cancel.clicked.connect(self._cancel)
        self.cancel.hide()
        layout.addWidget(self.cancel)
        self.cancel_one = QPushButton("只取消当前输出")
        self.cancel_one.clicked.connect(self._cancel_current)
        self.cancel_one.hide()
        layout.addWidget(self.cancel_one)
        self.note, self.issues = QLabel(), QListWidget()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.note)
        layout.addWidget(self.issues)
        self.issues.itemActivated.connect(self._locate)
        self._refresh()

    def _resize_output(self, index):
        from ..caption_style.portrait_layout import SIZES
        if index:
            w,h = SIZES[self.ratio.itemText(index)]
            self.fields["width"].setValue(w)
            self.fields["height"].setValue(h)

    def _values(self):
        return {key: w.text() if isinstance(w,QLineEdit) else
                w.isChecked() if isinstance(w,QCheckBox) else w.value()
                for key,w in self.fields.items()}

    def _dirty(self):
        if not self.book.active:
            return False
        current = self.book.settings(self.book.active)
        moved = ("story" in current and not self.more.by_range
                 and self.more.order!=list(range(len(self.more.rows))))
        return (moved or self.mode.currentData()!=current["layout"] or any(current[k] != v for k,v in self._values().items()) or
                self.more.text() != ", ".join(f"{a}-{b}" for a,b in current["more"]))

    def _save(self):
        try:
            more = []
            for raw in self.more.text().strip().split(",") if self.more.text().strip() else []:
                a, b = raw.split("-")
                more.append([int(a), int(b)])
        except ValueError:
            raise ValueError("请输入以逗号分隔的起点-终点，单位为毫秒") from None
        current = self.book.settings(self.book.active)
        host = current["host"]
        if self.mode.currentData()=="dual" and not host:
            host = self.book.host_box()
        self.book.edit(_part_order=None if self.more.by_range else self.more.order, more=more, layout=self.mode.currentData(),
                       host=host, **self._values())

    def _correct(self):
        self.book.correct(self.cues.currentData(), self.text.text(),
                          self.book.ids if self.sync.isChecked() else ())

    def _add(self, duplicate):
        self.book.add(f"成片 {len(self.book.ids)+1}", duplicate,
                      initial=None if duplicate else self.initial_range)

    def _act(self, fn, name=""):
        try:
            if name != "放弃修改" and ((name != "应用设置" and self._dirty())
                                   or (name != "采用勘误" and self.text.text())):
                raise ValueError("请先应用修改。若同时编辑设置和勘误，请先清空勘误输入")
            fn()
            if not self.worker:
                if name and name != "放弃修改":
                    self.checked = None
                self._refresh(self.checked)
        except Exception as exc:
            self.note.setText(str(exc))

    def _switch(self, row):
        if row < 0:
            return
        key = self.book.ids[row]
        if self._dirty() or self.text.text():
            self.note.setText("请先应用、采用勘误或放弃修改")
        else:
            self._act(lambda: self.book.switch(key))
        self.films.blockSignals(True)
        self.films.setCurrentRow(self.book.ids.index(self.book.active))
        self.films.blockSignals(False)

    def _refresh(self, rows=None):
        book = self.book
        self.films.blockSignals(True)
        self.films.clear()
        self.issues.clear()
        self.sync.setChecked(False)
        self.text.clear()
        self.cues.clear()
        counts = [0, 0]
        names = dict(draft="草稿", queued="排队", running="处理中", done="完成",
                     failed="失败", blocked="阻断", cancelled="已取消")
        for key in book.ids:
            s, receipt = book.settings(key), book.receipt(key)
            title = s["name"]
            self.films.addItem(f"{title}   {s['width']} × {s['height']}   "
                               f"{len(ranges(s))} 段   {clock(length_ms(s))}   {names[receipt['status']]}")
            self.films.item(self.films.count()-1).setToolTip(receipt["output"])
            issues = rows[key] if rows is not None else [ExportIssue(**i) for i in receipt["issues"]]
            for issue in issues:
                counts[int(not issue.blocking)] += 1
                kind = "阻断" if issue.blocking else "提醒"
                item = QListWidgetItem(f"{kind} · {title} · {clock(issue.start_ms)} · {issue.label}")
                item.setToolTip(issue.reason)
                item.setData(Qt.ItemDataRole.UserRole, (key, issue))
                self.issues.addItem(item)
        self.form.setEnabled(bool(book.active))
        self.text.setEnabled(bool(book.active))
        self.sync.setEnabled(len(book.ids) > 1)
        for title, button in self.buttons.items():
            button.setEnabled(title == "新增" or bool(book.active))
        if book.active:
            self.films.setCurrentRow(book.ids.index(book.active))
            current = book.settings(book.active)
            from ..caption_style.portrait_layout import SIZES
            self.mode.setCurrentIndex(self.mode.findData(current["layout"]))
            ratio = next((k for k,(w,h) in SIZES.items() if w*current["height"]==h*current["width"]), "自定义")
            self.ratio.setCurrentText(ratio)
            self.more.load(ranges(current))
            for field,w in self.fields.items():
                value = current[field]
                if isinstance(w,QLineEdit):
                    w.setText(value)
                elif isinstance(w,QCheckBox):
                    w.setChecked(value)
                else:
                    w.setValue(value)
            for cue in book.project(book.active).cues:
                if not any(cue.start_ms < end and cue.end_ms > start for start, end in ranges(current)):
                    continue
                self.cues.addItem(f"{clock(cue.start_ms)}  {cue.text}",cue.id)
            self.buttons["采用勘误"].setEnabled(self.cues.count() > 0)
            self.buttons["重试此片"].setEnabled(book.receipt(book.active)["status"] in ("failed", "cancelled"))
            self.selected.emit(book.active)
        self.films.blockSignals(False)
        self.note.setText(("检查结果" if rows is not None else "交付记录") +
                          f"　阻断 {counts[0]}　提醒 {counts[1]}　双击问题定位")

    def _locate(self, item):
        key, issue = item.data(Qt.ItemDataRole.UserRole)
        if self.page is None or self._dirty() or self.text.text():
            self.note.setText(issue.reason)
            return
        def jump():
            if not self.book.locate(key, issue, self.page):
                raise ValueError("无法定位，请重新检查来源")
        self._act(jump)

    def _start(self, action):
        if self._dirty() or self.text.text():
            raise ValueError("请先应用设置或采用勘误")
        self.worker = _Delivery(self, action)
        self.worker.progress.connect(self.note.setText)
        self.worker.finished.connect(self._finished)
        for widget in self.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if widget not in (self.cancel, self.cancel_one, self.note):
                widget.setEnabled(False)
        if isinstance(self.options[2], StudioDelivery):
            self.options[2].stop.clear()
            self.cancel.setVisible(action != "check")
            self.cancel_one.setVisible(action != "check")
        worker = self.worker
        _active_workers.add(worker)
        worker.finished.connect(lambda: _active_workers.discard(worker))
        worker.start()

    def _cancel_current(self):
        delivery = self.options[2]
        key = delivery.current_job
        try:
            if key and delivery.queue.cancel(key):
                self.note.setText("正在取消此片，其余继续交付")
            else:
                self.note.setText("当前尚无可取消的队列工作")
        except Exception as exc:
            self.note.setText(str(exc))

    def _cancel(self):
        self.options[2].stop.set()
        self.note.setText("正在取消，已完成成片将保留")

    def _finished(self):
        worker, self.worker = self.worker, None
        self.cancel.hide()
        self.cancel_one.hide()
        for widget in self.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            widget.setEnabled(True)
        self.checked = None if worker.error else worker.rows or None
        self._refresh(self.checked)
        if worker.error:
            self.note.setText(worker.error)
        worker.deleteLater()

    def closeEvent(self, event):
        if self.worker or self._dirty() or self.text.text():
            self.note.setText("请等待交付完成，并先处理未应用修改")
            event.ignore()
        else:
            super().closeEvent(event)
