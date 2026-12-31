"""Per-film manuscript and timestamps in the existing multi-output workspace."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout)

from . import story_chapters as chapters
from .output_segments import ClockEdit, format_ms
from ..timeline.studio_edit_sequence import sequence_of, projected_cues
from ..design.studio_theme import apply_secondary_surface_theme


def _button(layout,text,action):
    button = QPushButton(text)
    button.setObjectName("studioButton")
    button.clicked.connect(action)
    layout.addWidget(button)
    return button


class FilmChapters(QDialog):
    def __init__(self, panel):
        from ..studio.chapter_manuscript import ManuscriptView
        super().__init__(panel)
        self.panel = panel
        self.book = panel.book
        self.key = self.book.active
        self.owner = getattr(panel.page,"project",None)
        self.job = None
        self.setObjectName("filmStoryChapters")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("章节与封面 · "+self.book.settings(self.key)["name"])
        apply_secondary_surface_theme(self)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("分章稿按这支成片的最终时间排列。编辑只写本片，锁定保留标题和分界。"))
        self.manuscript = ManuscriptView()
        # ManuscriptView paints text with the wizard theme. Match its viewport as well.
        from ..design.typography import CONTENT_FONT_FAMILIES, CONTENT_FONT_STACK
        theme = self.manuscript.theme
        self.manuscript.setStyleSheet(
            f"QAbstractScrollArea#chapterManuscript {{background:{theme.panel};"
            f"border:1px solid {theme.border};border-radius:10px}}")
        self.manuscript.viewport().setStyleSheet(f"background:{theme.panel}")
        for font in (self.manuscript.title_font, self.manuscript.text_font, self.manuscript.small):
            font.setFamilies(list(CONTENT_FONT_FAMILIES))
        self.setStyleSheet(self.styleSheet()+f"""
            QDialog#filmStoryChapters QLabel, QDialog#filmStoryChapters QPlainTextEdit,
            QDialog#filmStoryChapters QComboBox, QDialog#filmStoryChapters QLineEdit,
            QDialog#filmStoryChapters QCheckBox {{font-family:{CONTENT_FONT_STACK};font-size:14px}}
        """)
        self.manuscript.setMinimumHeight(130)
        layout.addWidget(self.manuscript, 2)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.which = QComboBox()
        self.which.setMinimumContentsLength(12)
        self.which.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.which,1)
        self.title = QLineEdit()
        self.title.setMaxLength(40)
        self.title.setPlaceholderText("章节标题")
        row.addWidget(self.title,1)
        self.rename = _button(row,"改名",lambda:self.edit("rename",self.current,self.title.text()))
        self.lock = _button(row,"锁定",lambda:self.edit("lock",self.current))
        self.title.returnPressed.connect(self.rename.click)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.merge = _button(row,"并入上一章",lambda:self.edit("merge",self.current,self.current-1))
        row.addWidget(QLabel("成片分界"))
        self.boundary = ClockEdit()
        row.addWidget(self.boundary)
        self.split = _button(row,"在此分割",lambda:self.edit("split",self.current,self.boundary.value()))
        row = QHBoxLayout()
        layout.addLayout(row)
        self.part = QComboBox()
        self.part.setMinimumContentsLength(18)
        self.part.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.part,1)
        self.pin = _button(row,"钉选",lambda:self.edit("pin",self.part.currentIndex()))
        self.speed = QComboBox()
        for rate in chapters.RATES:
            self.speed.addItem(f"{rate:g}×",rate)
        row.addWidget(self.speed)
        self.bar = QCheckBox("本片采用章节条")
        self.bar.setToolTip("按本片分章稿绘制，保留原工程及外观。未勾选时沿用原设置。")
        self.bar.clicked.connect(lambda on:self.edit("bar",value=on))
        row.addWidget(self.bar)
        self.retime = _button(row,"应用片段速度",
                              lambda:self.edit("speed",self.part.currentIndex(),self.speed.currentData()))
        layout.addWidget(QLabel("B站简介 · 纯文字，可粘贴。未验证平台能否自动识别。"))
        self.text = QPlainTextEdit()
        self.text.setObjectName("filmTimestamps")
        self.text.setReadOnly(True)
        self.text.setMinimumHeight(68)
        layout.addWidget(self.text,1)
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.undo = _button(row,"撤销",lambda:self.edit("undo"))
        self.redo = _button(row,"重做",lambda:self.edit("redo"))
        self.copy = _button(row,"复制时间戳",self._copy)
        self.cover_chapter = QCheckBox("只看本章")
        self.cover_chapter.setToolTip("默认跨事件选帧，勾选后只推荐选中章节里的画面。")
        row.addWidget(self.cover_chapter)
        self.cover = _button(row,"推荐封面",self._recommend)
        self.cover.setEnabled(bool(getattr(panel.page,"cover_controller",None)))
        self.close_button = _button(row,"完成",self.accept)
        self.which.currentIndexChanged.connect(self._choose)
        self.part.currentIndexChanged.connect(self._segment)
        self.manuscript.split.connect(self._split)
        self.manuscript.unsplit.connect(lambda i:self.edit("merge",i,i-1))
        self.manuscript.join.connect(lambda i,j:self.edit("merge",i,j))
        self.manuscript.retitled.connect(lambda i,text:self.edit("rename",i,text))
        self.manuscript.seek.connect(self._position)
        self.finished.connect(self._cancel)
        self.refresh()
        self.resize(788,720)

    @property
    def current(self):
        return self.which.currentIndex()

    def _check(self):
        page = self.panel.page
        if (self.panel.worker or self.key!=self.book.active or self.book.settings(self.key)!=self.snapshot
                or getattr(page,"project",None) is not self.owner or self.panel._dirty() or self.panel.text.text()):
            raise ValueError("成片、工程或未提交的设置已变化，请先处理并重新打开")

    def _copy(self):
        try:
            self._check()
            QApplication.clipboard().setText(self.text.toPlainText())
            self.note.setText("已复制本片简介时间戳，请在发布前核对。")
        except (RuntimeError, ValueError) as exc:
            self.note.setText(str(exc))

    def _split(self,ms):
        from ..studio.chapter_plan_ai import chapter_at
        self.edit("split",chapter_at(self.rows,ms),ms)

    def _position(self,ms):
        from ..studio.chapter_plan_ai import chapter_at
        self.which.setCurrentIndex(chapter_at(self.rows,ms))
        self.boundary.setValue(ms)
        self.manuscript.set_data(self.cues,self.rows,playhead_ms=ms)

    def _choose(self,i):
        if i<0:
            return
        row = self.rows[i]
        self.title.setText(row["title"])
        self.title.setReadOnly(row["locked"])
        self.lock.setText("解锁" if row["locked"] else "锁定")
        self.rename.setEnabled(not row["locked"])
        self.merge.setEnabled(not row["locked"] and i>0 and not self.rows[i-1]["locked"])
        self.split.setEnabled(not row["locked"])
        self.boundary.setValue((row["start_ms"]+row["end_ms"])//2)
        self.manuscript.set_data(self.cues,self.rows,playhead_ms=row["start_ms"])
        self.manuscript.scroll_to_chapter(i)

    def _segment(self,i):
        if i>=0:
            self.pin.setText("解除钉选" if self.parts[i]["pinned"] else "钉选")
            self.speed.setCurrentIndex(self.speed.findData(self.parts[i]["rate"]))

    def refresh(self,selected=None):
        self.snapshot = self.book.settings(self.key)
        info = chapters._metadata(self.snapshot)
        cut = self.book.compose(self.key)
        sequence = sequence_of(cut)
        self.rows = chapters.rows_for(info,sequence)
        self.parts = info["parts"]
        self.bar.setChecked(info.get("bar",False))
        self.cues = sorted(projected_cues(cut),key=lambda cue:cue.start_ms)
        old = max(0,self.current if selected is None else selected)
        segment = max(0,self.part.currentIndex())
        self.which.blockSignals(True)
        self.which.clear()
        for i,row in enumerate(self.rows,1):
            suffix = " · 锁" if row["locked"] else " · 手动" if row["manual"] else ""
            self.which.addItem(f"{i}   {format_ms(row['start_ms'])}   {row['title']}{suffix}")
        self.which.setCurrentIndex(min(old,len(self.rows)-1))
        self.which.blockSignals(False)
        self.boundary.setMaximum(sequence.timeline_duration_ms)
        self._choose(self.current)
        self.part.blockSignals(True)
        self.part.clear()
        for i,(s,p) in enumerate(zip(sequence.segments,self.parts),1):
            self.part.addItem(f"{'【钉】' if p['pinned'] else ''}片段 {i} · 成片 {format_ms(s.timeline_in_ms)} · 原片 {format_ms(s.source_in_ms)} · {p['rate']:g}×")
        self.part.setCurrentIndex(min(segment,len(self.parts)-1))
        self.part.blockSignals(False)
        self._segment(self.part.currentIndex())
        self.text.setPlainText(chapters.plain_text(self.rows))
        stamps = [r["start_ms"]//1000 for r in self.rows]
        self.note.setText("有多章落在同一秒，粘贴前请核对。" if len(stamps)!=len(set(stamps)) else
                          "片单独立保存。封面编辑器另存图片，不改交付截图设置。")

    def edit(self,action,index=0,value=None):
        try:
            self._check()
            self._cancel()
            if action in ("undo","redo"):
                getattr(self.book,action)()
            else:
                chapters.edit(self.book,action,index,value)
            self.panel.checked = None
            self.panel._refresh()
            self.refresh(index+1 if action=="split" else None)
        except (ValueError,RuntimeError,OSError) as exc:
            self.bar.setChecked(self.snapshot.get("story",{}).get("bar",False))
            self.note.setText(str(exc))

    def _cancel(self):
        if self.job:
            self.job.cancel()
            self.job = None
        self.cover.setEnabled(bool(getattr(self.panel.page,"cover_controller",None)))

    def _recommend(self):
        from .story_cover_ui import open_recommendations
        try:
            self._check()
            open_recommendations(self)
        except (ValueError,RuntimeError,OSError) as exc:
            self.note.setText(str(exc))


def show_chapters(panel):
    window = FilmChapters(panel)
    panel.chapter_dialog = window
    window.open()
    return window


def return_to_source(panel):
    """One explicit way back to the original workbench. Leave its timeline and undo stack alone."""
    page = panel.page
    workspace = getattr(page,"export_workspace",None)
    if workspace is None or getattr(workspace,"outputs_panel",None) is not panel:
        raise ValueError("请从当前工作台返回")
    if panel.worker or panel._dirty() or panel.text.text():
        raise ValueError("请先完成交付或处理未应用的设置")
    panel.return_button.click()
    if workspace.outputs_panel is None:
        workspace._back()
