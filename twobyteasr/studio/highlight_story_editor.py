"""The story tab inside the existing highlight planner. All drafts are disposable."""
from __future__ import annotations

from bisect import bisect_right
from fractions import Fraction
from itertools import accumulate, islice
from pathlib import Path

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QListWidget,
                               QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

from .highlight_story import arrange, fingerprint
from .highlight_evidence import clock
from ..timeline.studio_edit_sequence import sequence_of


def _stamp(path):
    if not path or "://" in str(path) or str(path).replace("\\","/").startswith("//"):
        raise ValueError("故事预览需要本地素材")
    info = Path(path).stat()
    return info.st_size, info.st_mtime_ns


def _preview_picture(path, lo, hi, target, cancelled):
    """Read the frame at a cut-relative time, bounding a VFR seek by its real PTS."""
    import av
    from ..cover.cover_frame_picker import _picture
    with av.open(str(path)) as container:
        if not container.streams.video:
            raise ValueError("素材没有视频轨，无法预览故事线")
        stream = container.streams.video[0]
        stream.codec_context.thread_count = 1
        tick = Fraction(stream.time_base)
        base = stream.start_time or 0
        container.seek(base+int(Fraction(target,1000)/tick),stream=stream,backward=True,any_frame=False)
        found = None
        for index,frame in enumerate(islice(container.decode(stream), 480)):
            if cancelled():
                return None
            if frame.pts is None:
                continue
            ms = (frame.pts-base)*tick*1000
            if ms>=hi or (ms>target and found is not None):
                break
            if ms>=lo:
                found = frame
                if ms>=target:
                    break
                if index==479:
                    raise ValueError("无法在安全解码范围内定位此帧")
        if found is None:
            raise ValueError("此区间没有可核对的画面，请检查剪点")
        return _picture(found,True),found.pts,int((found.pts-base)*tick*1000)


def _button(text,slot,layout):
    button = QPushButton(text)
    button.setObjectName("studioButton")
    button.clicked.connect(slot)
    layout.addWidget(button)
    return button


def _label(text=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class StoryEditor(QWidget):
    def __init__(self, dialog, page, state):
        super().__init__(dialog)
        self.dialog, self.page, self.state = dialog, page, state
        self.project = page.project
        from .highlight_drafts import selected
        from .highlight_links import event_trace
        self.suggestions = []
        self.issue = ""
        self.variants = {}
        self.cover_frames = []
        self.cover_job = None
        self.cover_serial = 0
        self.selection = 0
        panel = getattr(page,"highlight_panel",None)
        if not any(c.status=="accepted" for c in sequence_of(self.project).clip_candidates):
            self.suggestions = [c for _,c in getattr(panel,"_taste_view",{}).values()
                                if c.status=="suggested" and event_trace(c)]
        self.taste = getattr(panel,"_taste_choices",())
        try:
            chosen,_ = selected(self.project,self.suggestions)
        except ValueError as error:
            self.issue = str(error)
            chosen = []
        self.traced = any(event_trace(c) for c in chosen)
        self.order = [c.id for c in chosen]
        self.labels = {c.id:c.title for c in chosen}
        self.pins, self.removed, self.restored = set(), set(), set()
        self.plan = self.job = self.reviewed = None
        self.serial = 0
        self.setObjectName("highlightStoryEditor")
        from ..design.typography import CONTENT_FONT_STACK
        self.setStyleSheet(f"""
            QWidget#highlightStoryEditor QLabel, QWidget#highlightStoryEditor QListWidget,
            QWidget#highlightStoryEditor QComboBox {{font-family:{CONTENT_FONT_STACK};font-size:14px}}
            QListWidget#storyBeats::item {{padding:6px 8px}}
        """)
        layout = QVBoxLayout(self)
        self.intro = _label("自动草稿 · 没有加入清单或学习偏好。预览后可采用或单独另存。"
                            if self.suggestions else "仅整理待生成清单。按原片字幕推测作用，未改写对白。钉选和手调片段保留位置。")
        layout.addWidget(self.intro)
        self.film = QComboBox()
        self.film.setObjectName("highlightFilmSuggestions")
        self.film.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.film.addItem("整集 · 按完整事件安排", tuple(self.order))
        self.film.hide()
        layout.addWidget(self.film)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.mode = QComboBox()
        for label,key in (("清单顺序","bin"),("原片时间","time"),("按事件分组","event"),("目标片长","target")):
            self.mode.addItem(label,key)
        if self.suggestions:
            self.mode.setItemText(0,"推荐顺序")
        row.addWidget(self.mode,1)
        self.limit = QSpinBox()
        self.limit.setRange(1,86400)
        self.limit.setValue(60)
        self.limit.setSuffix(" 秒以内")
        row.addWidget(self.limit)
        self.total = _label()
        row.addWidget(self.total)
        self.list = QListWidget()
        self.list.setObjectName("storyBeats")
        self.list.setMinimumHeight(108)
        layout.addWidget(self.list, 2)
        self.why = _label()
        self.why.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.why)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.up = _button("上移",lambda:self._move(-1),row)
        self.down = _button("下移",lambda:self._move(1),row)
        self.pin = _button("钉选",self._pin,row)
        self.remove = _button("移出本次",self._remove,row)
        self.audition = _button("查看原片",self._audition,row)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.omitted = QComboBox()
        self.omitted.setMinimumContentsLength(12)
        self.omitted.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.omitted,1)
        self.recover = _button("恢复片段",self._recover,row)
        preview = QHBoxLayout()
        layout.addLayout(preview)
        self.picture = QLabel("预览前不写入")
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setFixedSize(208,117)
        preview.addWidget(self.picture)
        right = QVBoxLayout()
        preview.addLayout(right,1)
        self.position = _label("选中片段可看原片。预览后拖动滑块，检查成片各处的实际来源画面。")
        right.addWidget(self.position)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setEnabled(False)
        right.addWidget(self.slider)
        self.covers = QWidget()
        cover_row = QHBoxLayout(self.covers)
        cover_row.setContentsMargins(0,0,0,0)
        self.cover_info = _label("推荐封面")
        cover_row.addWidget(self.cover_info)
        self.thumbs = []
        for i in range(3):
            pick = _button("",lambda checked=False,index=i:self._locate_cover(index),cover_row)
            pick.setIconSize(QSize(72,40))
            pick.setMinimumHeight(46)
            self.thumbs.append(pick)
        self.covers.hide()
        layout.addWidget(self.covers)
        self.note = _label()
        layout.addWidget(self.note)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.preview = _button("预览片单",self._preview,actions)
        self.output = _button("另存为新成片",self._output,actions)
        self.apply = _button("采用到时间轴",self._apply,actions)
        self.apply.setObjectName("studioPrimary")
        self.mode.currentIndexChanged.connect(self.refresh)
        self.limit.valueChanged.connect(self.refresh)
        self.list.currentRowChanged.connect(self._selected)
        self.slider.sliderReleased.connect(lambda:self._seek(self.slider.value()))
        self.dialog.finished.connect(self.cancel)
        self.dialog.finished.connect(self._clear_covers)
        self.refresh()
        if self.traced and self.plan:
            from .highlight_drafts import split_proposals
            for name,keys in split_proposals(self.plan):
                self.film.addItem(name,keys)
            self.film.setVisible(self.film.count()>1)
            self.film.currentIndexChanged.connect(self._change_film)

    def _change_film(self, index):
        # Edits to one suggestion are not allowed to leak into another film.
        self.variants[self.selection] = (self.order,self.pins,self.removed,self.restored,
                                         self.mode.currentIndex(),self.limit.value())
        self.selection = index
        chosen = list(self.film.itemData(index))
        omitted = [k for k in self.labels if k not in chosen]
        default = (chosen+omitted,set(),set(omitted),set(),0,60)
        self.order,self.pins,self.removed,self.restored,mode,seconds = self.variants.get(index,default)
        for box,value in ((self.mode,mode),(self.limit,seconds)):
            box.blockSignals(True)
            if box is self.mode:
                box.setCurrentIndex(value)
            else:
                box.setValue(value)
            box.blockSignals(False)
        self.refresh()

    def _clear_covers(self):
        self.cover_serial += 1
        if self.cover_job:
            self.cover_job.cancel()
            self.cover_job = None
        self.cover_frames = []
        self.covers.hide()

    def _locate_cover(self, i):
        if i<len(self.cover_frames) and self._valid():
            self._seek(self.cover_frames[i].timeline_ms)

    def _suggest_covers(self):
        from .background_job import BackgroundJob
        from .highlight_drafts import frame_windows
        from ..cover.cover_blend_styles import qt_image
        from ..cover.cover_frame_picker import event_frames, media_stamp
        if not self.traced or self.cover_job or self.cover_frames or self.plan.problems:
            return
        serial,plan = self.cover_serial,self.plan
        windows = frame_windows(plan)
        self.cover_info.setText("正在事件附近找清晰的原片画面…")
        for button in self.thumbs:
            button.hide()
        self.covers.show()
        def sample(cancelled, report):
            return event_frames(plan.source,windows,count=3,cancelled=cancelled)
        def ready(kind,rows):
            if self.cover_serial!=serial or self.plan is not plan or not self._valid():
                return
            self.cover_job = None
            if kind!="done" or not rows:
                self.cover_info.setText("未找到清晰、稳定且有差异的封面帧。")
                return
            try:
                if media_stamp(plan.source)!=rows[0].stamp:
                    raise ValueError()
            except (ValueError,OSError):
                self.cancel()
                self.cover_info.setText("原片已更换，已丢弃封面候选。")
                return
            self.cover_frames = rows
            self.cover_info.setText("封面候选")
            for button,frame in zip(self.thumbs,rows):
                button.setIcon(QIcon(QPixmap.fromImage(qt_image(frame.image))))
                button.setText(clock(frame.timeline_ms))
                button.setToolTip(f"原片 {clock(frame.source_ms)} · {frame.title} · {frame.safe_side}适合放标题")
                button.show()
        self.cover_job = BackgroundJob(self,sample,ready,name="highlight-cover-preview")

    def cancel(self):
        self.serial += 1
        if self.job:
            self.job.cancel()
        self.job = self.reviewed = None
        self.apply.setEnabled(False)
        self.output.setEnabled(False)

    def _valid(self):
        panel = getattr(self.page,"highlight_panel",None)
        stale = self.suggestions and (not hasattr(panel,"_read_taste") or panel._read_taste()!=self.taste)
        if stale or self.page.project is not self.project or fingerprint(self.project)!=self.state:
            self.cancel()
            self.note.setText("素材、字幕、偏好、时间轴或清单已变化，请重新打开")
            return False
        return True

    def refresh(self, *_, selected=None):
        self.cancel()
        self._clear_covers()
        self.plan = None
        self.slider.setEnabled(False)
        self.picture.setText("预览前不写入")
        self.position.setText("按成片时间查看原片。预览不更改工程，采用后可用 Ctrl+Z 整批撤销。")
        self.list.clear()
        self.omitted.clear()
        self.preview.setEnabled(False)
        self.recover.setEnabled(False)
        self.limit.setVisible(self.mode.currentData()=="target")
        self.total.clear()
        self._selected(-1)
        if not self._valid():
            return
        if self.issue:
            self.note.setText(self.issue)
            return
        try:
            self.plan = arrange(self.project,mode=self.mode.currentData(),target_ms=self.limit.value()*1000,
                                pins=self.pins,excluded=self.removed,order=self.order,restored=self.restored,
                                suggestions=self.suggestions)
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        self.starts = list(accumulate((b.candidate.source_out_ms-b.candidate.source_in_ms
                                       for b in self.plan.beats),initial=0))
        chapters = sum(i==0 or b.event!=self.plan.beats[i-1].event for i,b in enumerate(self.plan.beats))
        self.total.setText(f"{len(self.plan.beats)} 段 · {chapters} 章 · {clock(self.plan.duration_ms)}")
        current = 0
        events = {}
        for i,b in enumerate(self.plan.beats):
            n = events.setdefault(b.event,len(events)+1)
            if b.candidate.id==selected:
                current = i
            roles = "、".join(b.roles) or "待核"
            line = (f"{i+1:02}   {clock(self.starts[i])}   事件 {n} · {roles}   "
                    f"{'【钉】' if b.pinned else ''}{b.candidate.title}")
            self.list.addItem(line)
            self.list.item(i).setToolTip(line)
        self.list.setCurrentRow(current)
        for key,reason in self.plan.omitted.items():
            if (self.selection and key not in self.film.currentData() and key in self.removed):
                reason = "在其他短片建议中"
            self.omitted.addItem(f"{self.labels[key]}  ·  {reason}",key)
        if not self.plan.omitted:
            self.omitted.addItem("本次没有移出的片段")
        self.omitted.setEnabled(bool(self.plan.omitted))
        self.recover.setEnabled(bool(self.plan.omitted))
        self.preview.setEnabled(bool(self.plan.beats))
        self.note.setText(self.plan.problems[0] if self.plan.problems else "检查前后关系，预览后再决定是否采用。")
        self.note.setToolTip("\n".join(self.plan.problems))

    def _selected(self, i):
        beat = self.plan.beats[i] if self.plan and 0<=i<len(self.plan.beats) else None
        for widget in (self.up,self.down,self.remove,self.pin,self.audition):
            widget.setEnabled(bool(beat))
        if not beat:
            self.why.clear()
            return
        item = beat.candidate
        from .studio_highlight_ui import _clock_range
        self.why.setText(f"原片 {_clock_range(*item.clip_range)}  ·  {beat.reason}\n{beat.context}")
        self.pin.setText("解除钉选" if beat.pinned else "钉选")
        self.pin.setEnabled(not (item.origin=="manual" or item.user_adjusted or item.user_confirmed))
        self.remove.setEnabled(not beat.pinned)
        self.up.setEnabled(not beat.pinned and i>0 and not self.plan.beats[i-1].pinned)
        self.down.setEnabled(not beat.pinned and i+1<len(self.plan.beats) and not self.plan.beats[i+1].pinned)
        if self.slider.isEnabled():
            self._seek(self.starts[i])

    def _chosen(self):
        return self.plan.beats[self.list.currentRow()].candidate

    def _pin(self):
        key = self._chosen().id
        # Pin the position the author is looking at, not an old score position.
        self.order = [b.candidate.id for b in self.plan.beats]+list(self.plan.omitted)
        self.pins.symmetric_difference_update({key})
        self.refresh(selected=key)

    def _remove(self):
        self.removed.add(self._chosen().id)
        self.refresh()

    def _recover(self):
        key = self.omitted.currentData()
        self.removed.discard(key)
        self.restored.add(key)
        if self.mode.currentData()=="target":
            self.pins.add(key)
        self.refresh(selected=key)

    def _move(self,delta):
        i = self.list.currentRow()
        j = i+delta
        visible = [b.candidate.id for b in self.plan.beats]
        if not 0<=j<len(visible) or self.plan.beats[i].pinned or self.plan.beats[j].pinned:
            return
        key = visible[i]
        visible[i],visible[j] = visible[j],visible[i]
        self.order = visible+list(self.plan.omitted)
        if self.mode.currentData()=="target":
            self.removed.update(k for k,v in self.plan.omitted.items() if "目标时长" in v)
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(self.mode.findData("bin"))
        self.mode.blockSignals(False)
        self.refresh(selected=key)

    def _audition(self):
        if not self._valid():
            return
        from .highlight_workflow import open_source_preview
        item = self._chosen()
        self.page.video.set_paused(True)
        self.page._sync_play_button(True)
        open_source_preview(self.page,item,*item.clip_range,play=False,temporary=True)

    def _preview(self):
        if self.plan and self._valid():
            self.slider.setRange(0,min(2147483647,self.plan.duration_ms-1))
            self.slider.setEnabled(True)
            self._seek(self.starts[max(0,self.list.currentRow())])
            self._suggest_covers()

    def _seek(self, ms):
        from .background_job import BackgroundJob
        from ..cover.cover_blend_styles import qt_image
        if not self.plan or not self._valid():
            return
        self.cancel()
        self.preview.setEnabled(False)
        self.slider.setValue(ms)
        i = bisect_right(self.starts,ms)-1
        self.list.blockSignals(True)
        self.list.setCurrentRow(i)
        self.list.blockSignals(False)
        self.slider.setEnabled(False)
        self._selected(i)
        self.slider.setEnabled(True)
        candidate = self.plan.beats[i].candidate
        path = self.plan.source
        lo,hi = candidate.clip_range
        serial = self.serial
        try:
            stamp = _stamp(path)
        except (ValueError,OSError):
            self.note.setText("无法读取本地录播，未采用。请先重连原素材。")
            self.preview.setEnabled(True)
            return
        target = lo+ms-self.starts[i]
        self.picture.setText("正在读取原帧…")
        def read(cancelled, report):
            return _preview_picture(path,lo,hi,target,cancelled)

        def ready(kind, result):
            if serial!=self.serial:
                return
            self.job = None
            self.preview.setEnabled(True)
            if not self._valid():
                return
            try:
                if kind!="done" or not result or _stamp(path)!=stamp:
                    raise ValueError("无法核对来源画面，请检查文件和剪点")
                image,pts,source_ms = result
            except (ValueError,OSError) as exc:
                self.picture.setText("没有可用画面")
                self.note.setText(str(exc))
                return
            pixmap = QPixmap.fromImage(qt_image(image))
            self.picture.setPixmap(pixmap.scaled(self.picture.size(),Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))
            self.position.setText(f"第 {i+1} 段 · 成片 {ms/1000:.3f} 秒\n原片 {source_ms/1000:.3f} 秒 · PTS {pts}")
            if self.plan.problems:
                self.note.setText(self.plan.problems[0])
                return
            self.reviewed = self.plan,stamp
            self.apply.setEnabled(True)
            self.output.setEnabled(True)
            self.note.setText("仅预览。另存成片保留原工程，采用到时间轴可用 Ctrl+Z 整批撤销。")
        self.job = BackgroundJob(self,read,ready,name="story-frame")

    def _commit(self, action):
        if not self._valid() or not self.reviewed or self.reviewed[0] is not self.plan:
            return
        try:
            if _stamp(self.plan.source)!=self.reviewed[1]:
                self.cancel()
                raise ValueError("素材已更换，请重新预览")
            if action():
                self.dialog.accept()
            else:
                self.note.setText("未写入，请检查工作台提示或轨道锁定状态")
        except (ValueError,RuntimeError,OSError) as exc:
            self.note.setText(str(exc))

    def _apply(self):
        from .highlight_drafts import confirm
        self._commit(lambda:self.page._apply_highlight_plan(confirm(self.plan).candidates()))

    def _output(self):
        from ..exports.output_segments import send_story
        from .highlight_drafts import confirm
        self._commit(lambda:send_story(self.page,confirm(self.plan)))
