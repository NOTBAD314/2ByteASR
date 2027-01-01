"""The same local report workflow from Studio, Help and settings.

2026-10-21 layout: a timeline centred on the moment the person pressed the
report button, the person's own steps below it (newest first, the one to look
at first marked), and three views — timeline, detailed log, summary — over one
footer that writes the description and exports the ZIP. Lifecycle (one window
per main window, background jobs, delayed disposal) is unchanged.

2026-11-18 (user: cute and rounded like the rest of the app; open on the detailed log): the
candy windows' round frame (``CandyChrome``) with 兔白 and the title row in its own title bar,
rounded cards, pill tabs and candy buttons; the 详细记录 tab comes first and is the one shown
on opening. What is collected, shown, copied and exported is unchanged.
"""
from __future__ import annotations
import json
from pathlib import Path
import sys
import threading
import uuid
import weakref
import time
from collections.abc import Mapping


def _matches_search(row, indexed, keyword):
    if keyword.startswith("#") and keyword[1:].isdecimal():
        return str(row.get("sequence")) == keyword[1:]
    return keyword in indexed


def settings_summary(window):
    """Whitelist only. Never dump settings, environment or a project file."""
    settings=getattr(getattr(window,"legacy",None),"RUNTIME_SETTINGS",{}) or {}
    missing=[]
    def mapping(value, field):
        if isinstance(value, Mapping):return value
        missing.append(dict(stage='settings_summary',reason='invalid_settings_section',field=field))
        return {}
    settings=mapping(settings,'settings')
    models=mapping(settings.get("models",{}),'models')
    language=mapping(settings.get('subtitle_language') or {},'subtitle_language')
    switches=mapping(settings.get('switches') or {},'switches')
    def scalar(value,field):
        if value is None or isinstance(value,(str,bool,int)):return value
        missing.append(dict(stage='settings_summary',reason='invalid_setting_value',field=field))
        return None
    allowed=("primary_asr_backend","firered_asr_backend","qwen_asr_backend","polish_provider","polish_model","group_provider","group_model")
    result={"models":{k:scalar(models.get(k),k) for k in allowed},
            "language":scalar(language.get("recognition_language"),'recognition_language'),
            "switches":{k:scalar(switches.get(k),k) for k in
                        ("use_ai_grouping","use_ai_polish","subtitle_punctuation")}}
    if missing:result['_missing']=missing
    return result


SCOPES = (("最近 15 分钟", "recent"), ("本次运行", "session"),
          ("上次没有正常结束的运行", "previous"), ("指定时间范围", "range"))
PAGE_ROWS = 100


def open_support_dialog(owner, page=None, *, settings_parent=None):
    from ..system.qt_threads import native_action as _native_action
    from ..design.typography import weighted_font
    from PySide6.QtCore import QObject, Signal, Qt, QDateTime, QUrl, QTimer, QEvent, QStandardPaths
    from PySide6.QtGui import QDesktopServices, QFontMetrics
    from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDateTimeEdit, QDialog,
        QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
        QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
        QInputDialog, QAbstractItemView)
    from ..design.presentation import button_role, prepare_controls
    from ..design.studio_theme import StudioComboBox, build_secondary_surface_qss, create_studio_menu
    from ..i18n import tr
    from ..i18n_widgets import add_combo_item, bind_text
    from . import editor_diagnostics
    from . import support_views as views
    from .event_log import emit, now, recorder
    from .studio_events import page_context
    from .support_bundle import collect, export_report, maintain_sessions, summary
    from .support_triage import (KIND_LABELS, LEVEL_LABELS, ago_text, analyze, event_title, legend, local_clock)
    from shiboken6 import isValid

    entry_owner=owner
    while owner.parentWidget() is not None:
        owner=owner.parentWidget()
    if page is None:
        page=entry_owner if hasattr(entry_owner,"cue_controller") else (owner.built_page("studio") if hasattr(owner,"built_page") else None)
    existing=getattr(owner,"_support_dialog",None)
    if existing is not None and isValid(existing) and not existing._closed:
        existing._link_owner(entry_owner)
        if settings_parent is not None:
            from ..app.settings_lifecycle import show_settings_child
            return show_settings_child(settings_parent, existing)
        existing.show();existing.raise_();existing.activateWindow();return existing
    instance=editor_diagnostics.install_early()
    report_id="report-"+uuid.uuid4().hex[:16]
    marked={"report_id":report_id,"marked_at":now(),**(page_context(page) if page else {})}
    emit("problem.marked",result="observed",source="report_button",**marked)

    class Signals(QObject):
        loaded=Signal(object)
        exported=Signal(object)
        compared=Signal(str)
        cleaned=Signal(object)

    class SupportDialog(QDialog):
        def __init__(self):
            super().__init__(settings_parent if settings_parent is not None else owner)
            self.setObjectName("diagnosticsDialog")
            self.setWindowTitle("回报问题")
            self.resize(960,880)
            self.setMinimumWidth(760)
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose,False)
            self._closed=False;self._jobs=0;self._loading=False;self._reload_requested=False
            self._collect_cancel=threading.Event()
            self._preparing=False
            self._exporting=False;self._cleaning=False;self._owners=[]
            self.finished.connect(self._retire)
            self._signals=Signals(self)
            self._signals.loaded.connect(self._loaded)
            self._signals.exported.connect(self._exported)
            self._signals.compared.connect(self._compared)
            self._signals.cleaned.connect(self._cleaned)
            self._rows=[];self._filtered=[];self._offset=0;self._result=None;self._load_generation=0
            self._search_rows=[];self._analysis=None;self._selected_step=None;self._step_filter=None
            self._only_problems=True;self._filter_chosen=False;self._theme_key=None;self._filtered_index=[]
            self._filter_timer=QTimer(self);self._filter_timer.setSingleShot(True);self._filter_timer.setInterval(180)
            self._filter_timer.timeout.connect(self._filter)
            self._selected=[]
            if page and page.project:
                ids=page.selected_cue_ids()[:50]
                from ..projects.document_read import read_value
                view=read_value(page.project, 'generation_metadata', 'translations') or {}
                for cue_id in ids:
                    cue=page._cue_lookup.get(cue_id)
                    if cue:self._selected.append(dict(subtitle_id=cue.id,text=cue.text,translation=view.get(cue.id,""),start_ms=cue.start_ms,end_ms=cue.end_ms))
            # 2026-11-18 (user: match the app's own cute, rounded style): the candy windows'
            # round frame with its own title bar instead of the Windows one.
            from ..app.candy_chrome import CandyChrome
            from ..app.rounded_window import SHADOW
            self.chrome=CandyChrome(self,"回报问题","fa5s.bug", bounded_title_drag=True)
            self.chrome.layout.setContentsMargins(0,0,0,0);self.chrome.layout.setSpacing(0)
            self.body=views.PlainPage();self.body.setObjectName("supportBody");self.chrome.layout.addWidget(self.body)
            root=QVBoxLayout(self.body);root.setContentsMargins(0,0,0,0);root.setSpacing(0)
            root.addWidget(self._build_header())
            self.views=QStackedWidget();self.views.setObjectName("supportViews")
            self.views.addWidget(self._build_timeline_view())
            self.views.addWidget(self._build_log_view())
            self.views.addWidget(self._build_summary_view())
            # 2026-11-18 (user): the window opens on the detailed log, not the timeline.
            self.views.setCurrentIndex(1)
            root.addWidget(self.views,1)
            footer=QWidget();footer_box=QVBoxLayout(footer);footer_box.setContentsMargins(16,0,16,12)
            footer_box.addWidget(self._build_footer());root.addWidget(footer)
            # The shared dialog sheet (combo popups, menus, scroll bars) plus the round frame's
            # rules; one sheet, set once (see _dress_frame).
            prepare_controls(self);self._secondary_theme_surface=True
            self._dress_frame()
            self._apply_theme()
            screen=owner.screen() or QApplication.primaryScreen()
            if screen is not None:
                available=screen.availableGeometry();shadow=2*SHADOW
                self.setMinimumWidth(min(760+shadow,max(320,available.width()-16)))
                self.resize(min(980+shadow,available.width()-16),min(900+shadow,available.height()-32))
                self.move(available.center()-self.rect().center())
            self._timer=QTimer(self);self._timer.setInterval(1000);self._timer.timeout.connect(self._tick);self._timer.start()
            # The complete form paints and accepts text before any diagnostic
            # worker starts competing for the GIL with the first layout.
            QTimer.singleShot(0, self, lambda: QTimer.singleShot(40, self, self._initial_load))

        # ---- layout ----------------------------------------------------
        def _build_header(self):
            header=QWidget();layout=QVBoxLayout(header);layout.setContentsMargins(22,2,22,10);layout.setSpacing(8)
            title_row=QHBoxLayout();title_row.setSpacing(10)
            self.bunny=self._make_bunny()
            if self.bunny is not None:title_row.addWidget(self.bunny,0,Qt.AlignmentFlag.AlignVCenter)
            titles=QVBoxLayout();titles.setSpacing(0)
            self.title=QLabel();self.title.setObjectName("supportTitle")
            bind_text(self.title,tr("你在 {time} 按下回报",time=local_clock(_stamp(marked["marked_at"]))))
            titles.addWidget(self.title)
            self.identity=QLabel(report_id);self.identity.setObjectName("supportIdentity")
            self.identity.setFont(views.mono_font(11))
            self.identity.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.identity.setToolTip(tr("报告编号；发给开发者时可以一起附上。标记时间（UTC）：{time}",time=marked["marked_at"]))
            titles.addWidget(self.identity)
            title_row.addLayout(titles,1)
            row=QHBoxLayout();row.setSpacing(10)
            segment=QFrame();segment.setObjectName("supportSegment")
            seg=QHBoxLayout(segment);seg.setContentsMargins(3,3,3,3);seg.setSpacing(2)
            self._view_group=QButtonGroup(self);self._view_buttons={}
            # The detailed log comes first: it is the view the window opens on (2026-11-18).
            for key,label in (("log","详细记录"),("timeline","时间轴"),("summary","摘要")):
                button=QPushButton(label);button.setObjectName("supportViewButton");button.setCheckable(True)
                button.setProperty("buttonRole","segment")
                button.clicked.connect(lambda _=False,k=key:self.show_view(k))
                self._view_group.addButton(button);seg.addWidget(button);self._view_buttons[key]=button
            self._view_buttons["log"].setChecked(True)
            row.addWidget(segment,0,Qt.AlignmentFlag.AlignVCenter)
            row.addStretch(1)
            self.scope=StudioComboBox();self.scope.setObjectName("diagnosticScope")
            for label,key in SCOPES:add_combo_item(self.scope,label,key)
            self.scope.setToolTip(tr("“最近 15 分钟”也包含同一工程、同一任务更早的相关操作"))
            row.addWidget(self.scope,0,Qt.AlignmentFlag.AlignVCenter)
            dates=QHBoxLayout()
            dates.addStretch(1)
            self.start=QDateTimeEdit(QDateTime.currentDateTime().addSecs(-900));self.end=QDateTimeEdit(QDateTime.currentDateTime())
            for widget in (self.start,self.end):
                widget.setDisplayFormat("yyyy-MM-dd HH:mm:ss");widget.setCalendarPopup(True);widget.setVisible(False)
                dates.addWidget(widget,0,Qt.AlignmentFlag.AlignVCenter)
            self.refresh=QToolButton();self.refresh.setObjectName("diagnosticRefresh")
            self.refresh.setToolTip(tr("重新读取记录"));self.refresh.setAccessibleName(tr("重新读取记录"))
            button_role(self.refresh,"icon",icon="fa5s.sync-alt",size="compact")
            self.refresh.clicked.connect(self._load);row.addWidget(self.refresh,0,Qt.AlignmentFlag.AlignVCenter)
            self.scope.currentIndexChanged.connect(self._scope_changed)
            # Keep the timestamp clear of the log tabs and date controls on narrow windows.
            bar=self.chrome.title_bar.layout()
            self.chrome.mark.hide();self.chrome.title.hide()
            bar.setContentsMargins(20,12,12,6)
            bar.insertLayout(bar.indexOf(self.chrome.buttons),title_row,1)
            bar.insertSpacing(bar.indexOf(self.chrome.buttons),6)
            bar.setAlignment(self.chrome.buttons,Qt.AlignmentFlag.AlignTop)
            layout.addLayout(row)
            layout.addLayout(dates)
            legend_row=QHBoxLayout();legend_row.setSpacing(8)
            self._legend=[]
            for _ in range(5):
                chip=QLabel();chip.setObjectName("supportLegend");chip.setTextFormat(Qt.TextFormat.RichText)
                legend_row.addWidget(chip);self._legend.append(chip)
            legend_row.addStretch(1)
            layout.addLayout(legend_row)
            return header

        def _build_timeline_view(self):
            view=views.PlainPage();layout=QVBoxLayout(view);layout.setContentsMargins(22,0,22,12);layout.setSpacing(12)
            card=QFrame();card.setObjectName("supportCard")
            inner=QVBoxLayout(card);inner.setContentsMargins(14,10,14,8)
            self.timeline=views.TimelineStrip();self.timeline.stepSelected.connect(self.select_step)
            inner.addWidget(self.timeline);layout.addWidget(card)
            self.banner=QFrame();self.banner.setObjectName("supportBanner");self.banner.hide()
            banner=QHBoxLayout(self.banner);banner.setContentsMargins(14,10,10,10);banner.setSpacing(10)
            text=QLabel("这段时间没有记录到错误、资料异常或明显卡顿。找不到线索时：打开“详细记录 10 分钟”，重做一次出问题的操作，再按刷新。")
            text.setObjectName("supportBannerText");text.setWordWrap(True);banner.addWidget(text,1)
            self.banner_detail=QPushButton("开始详细记录");button_role(self.banner_detail,"secondary",size="compact")
            self.banner_detail.clicked.connect(lambda:self.details_mode.setChecked(True))
            banner.addWidget(self.banner_detail,0,Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(self.banner)
            lower=QHBoxLayout();lower.setSpacing(12)
            trail=QFrame();trail.setObjectName("supportCard");trail.setMinimumWidth(290);trail.setMaximumWidth(360);trail.setMinimumHeight(150)
            trail_layout=QVBoxLayout(trail);trail_layout.setContentsMargins(0,10,0,0);trail_layout.setSpacing(4)
            head=QHBoxLayout();head.setContentsMargins(14,0,14,0);head.setSpacing(8)
            title=QLabel("操作轨迹");title.setObjectName("supportCardTitle");head.addWidget(title)
            hint=QLabel("从你按下回报往前");hint.setObjectName("supportMuted");head.addWidget(hint);head.addStretch(1)
            trail_layout.addLayout(head)
            self.steps=views.StepTrail();self.steps.stepSelected.connect(self.select_step);self.steps.setMinimumHeight(60)
            trail_layout.addWidget(self.steps,1)
            self.running=QLabel();self.running.setObjectName("supportMuted");self.running.setWordWrap(True)
            self.running.setContentsMargins(14,6,14,8)
            trail_layout.addWidget(self.running)
            lower.addWidget(trail,0)
            self.detail=views.StepDetail();self.detail.setMinimumHeight(150)
            self.detail.showStepLog.connect(self.show_step_log)
            self.detail.copyStep.connect(self._copy_step)
            lower.addWidget(self.detail,1)
            layout.addLayout(lower,1)
            return view

        def _build_log_view(self):
            view=views.PlainPage();layout=QVBoxLayout(view);layout.setContentsMargins(22,0,22,12);layout.setSpacing(10)
            bar=QHBoxLayout();bar.setContentsMargins(0,0,0,0);bar.setSpacing(8)
            segment=QFrame();segment.setObjectName("supportSegment")
            seg=QHBoxLayout(segment);seg.setContentsMargins(3,3,3,3);seg.setSpacing(2)
            self._filter_group=QButtonGroup(self)
            self.only_problems=QPushButton();self.only_problems.setObjectName("supportFilterButton");self.only_problems.setCheckable(True)
            self.all_rows=QPushButton();self.all_rows.setObjectName("supportFilterButton");self.all_rows.setCheckable(True)
            for button,value in ((self.only_problems,True),(self.all_rows,False)):
                button.setProperty("buttonRole","segment")
                self._filter_group.addButton(button);seg.addWidget(button)
                button.clicked.connect(lambda _=False,v=value:self._choose_problem_filter(v))
            self.only_problems.setChecked(True)
            bar.addWidget(segment)
            self.step_filter=QPushButton();self.step_filter.setObjectName("supportStepFilter");self.step_filter.hide()
            self.step_filter.setToolTip(tr("取消只看这一步"));self.step_filter.clicked.connect(lambda:self._set_step_filter(None))
            bar.addWidget(self.step_filter)
            self.level=StudioComboBox();self.level.setObjectName("diagnosticLevel")
            for label,key in (("所有等级",""),("错误","ERROR"),("警告","WARN"),("信息","INFO"),("调试","DEBUG")):add_combo_item(self.level,label,key)
            self.level.currentIndexChanged.connect(self._filter);bar.addWidget(self.level)
            self.keyword=QLineEdit();self.keyword.setObjectName("diagnosticKeyword")
            self.keyword.setPlaceholderText("搜索事件、模块、操作 ID 或 #序号")
            self.keyword.textChanged.connect(lambda:self._filter_timer.start());bar.addWidget(self.keyword,1)
            layout.addLayout(bar)
            table_card=QFrame();table_card.setObjectName("supportCard")
            table_box=QVBoxLayout(table_card);table_box.setContentsMargins(8,4,8,6);table_box.setSpacing(0)
            self.table=QTableWidget(0,6);self.table.setObjectName("diagnosticEvents")
            self.table.setHorizontalHeaderLabels(["时间","距标记","等级","所属步骤","事件","#"])
            self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            self.table.verticalHeader().hide();self.table.setShowGrid(False);self.table.setWordWrap(False)
            self.table.verticalHeader().setDefaultSectionSize(32)
            header=self.table.horizontalHeader();header.setHighlightSections(False)
            header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
            for column,width in ((0,104),(1,74),(2,70),(3,124),(5,64)):
                header.setSectionResizeMode(column,QHeaderView.ResizeMode.Fixed);self.table.setColumnWidth(column,width)
            header.setSectionResizeMode(4,QHeaderView.ResizeMode.Stretch)
            self.table.itemSelectionChanged.connect(self._expand)
            self.table.setFrameShape(QFrame.Shape.NoFrame)
            table_box.addWidget(self.table,1)
            pagination=QHBoxLayout();pagination.setContentsMargins(8,4,8,2)
            self.previous_page=QPushButton("上一页");self.next_page=QPushButton("下一页");self.page_label=QLabel()
            self.page_label.setObjectName("supportMuted")
            for button in (self.previous_page,self.next_page):button_role(button,"ghost",size="compact")
            self.previous_page.clicked.connect(lambda:self._page(-1));self.next_page.clicked.connect(lambda:self._page(1))
            pagination.addWidget(self.previous_page);pagination.addWidget(self.page_label);pagination.addWidget(self.next_page);pagination.addStretch(1)
            self._pagination=QWidget();self._pagination.setLayout(pagination);table_box.addWidget(self._pagination)
            layout.addWidget(table_card,1)
            detail=QFrame();detail.setObjectName("supportCard")
            box=QVBoxLayout(detail);box.setContentsMargins(16,12,16,12);box.setSpacing(6)
            head=QHBoxLayout();head.setSpacing(8)
            self.event_pill=QLabel();self.event_pill.setObjectName("supportPill");head.addWidget(self.event_pill)
            self.event_title=QLabel("选一笔记录查看详情");self.event_title.setObjectName("supportCardTitle");head.addWidget(self.event_title,1)
            self.back_to_step=QPushButton("回到时间轴上这一步");button_role(self.back_to_step,"secondary",size="compact")
            self.back_to_step.clicked.connect(self._back_to_step);head.addWidget(self.back_to_step)
            self.copy_event=QPushButton("复制这笔（JSON）");button_role(self.copy_event,"secondary",size="compact")
            self.copy_event.clicked.connect(self._copy_event);head.addWidget(self.copy_event)
            box.addLayout(head)
            self.event_details=QLabel();self.event_details.setObjectName("supportKeyValues");self.event_details.setWordWrap(True)
            self.event_details.setTextFormat(Qt.TextFormat.RichText)
            self.event_details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.event_details.setMinimumHeight(96);self.event_details.setAlignment(Qt.AlignmentFlag.AlignTop)
            box.addWidget(self.event_details)
            layout.addWidget(detail)
            self.back_to_step.setEnabled(False);self.copy_event.setEnabled(False)
            return view

        def _build_summary_view(self):
            view=views.PlainPage();layout=QVBoxLayout(view);layout.setContentsMargins(22,0,22,12);layout.setSpacing(8)
            note=QLabel("这段文字会放进诊断包的 README.txt；按下方“复制摘要”可以直接贴到聊天里。")
            note.setObjectName("supportMuted");note.setWordWrap(True);layout.addWidget(note)
            self.summary=QPlainTextEdit();self.summary.setObjectName("diagnosticsText");self.summary.setReadOnly(True)
            self.summary.setFont(views.mono_font(12));self.summary.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            self.srt_comparison=QPlainTextEdit()
            self.srt_comparison.setReadOnly(True)
            self.srt_comparison.setObjectName("diagnosticSrtComparison")
            self.srt_comparison.hide()
            layout.addWidget(self.srt_comparison,1)
            layout.addWidget(self.summary,1)
            tools=QHBoxLayout()
            self.guide_choice=StudioComboBox()
            self.guide_choice.setAccessibleName(tr("兔白卡顿分析"))
            self.guide_choice.currentIndexChanged.connect(self._preview_advice)
            self.guide_text=QLabel()
            self.guide_text.setTextFormat(Qt.TextFormat.PlainText)
            self.guide_text.setWordWrap(True)
            self.guide_filter=QPushButton(tr("筛选这条记录"))
            self.guide_filter.clicked.connect(self._apply_filter)
            self.guide_note=QPushButton(tr("把建议加入问题描述"))
            self.guide_note.clicked.connect(self._adopt_note)
            tools.addWidget(QLabel(tr("兔白 · 卡顿线索")))
            tools.addWidget(self.guide_choice,1)
            tools.addWidget(self.guide_filter)
            tools.addWidget(self.guide_note)
            layout.addLayout(tools)
            layout.addWidget(self.guide_text)
            self._set_advice([])
            return view

        def _set_advice(self, items):
            self._advice=items
            self.guide_choice.clear()
            for item in items:
                self.guide_choice.addItem(tr(item.title))
            self._preview_advice()

        def _preview_advice(self, *_):
            index=self.guide_choice.currentIndex()
            item=self._advice[index] if 0 <= index < len(self._advice) else None
            self.guide_filter.setEnabled(bool(item and item.sequence))
            self.guide_note.setEnabled(bool(item))
            if item is None:
                self.guide_text.setText(tr("这个范围没有足够的读盘、代理、重绘、模型或导出记录。可调整时间范围再检查。"))
                return
            source=f"#{item.sequence}" if item.sequence else tr("本次工作台跟踪")
            self.guide_text.setText(f"{source}　{item.evidence}\n{tr('建议')}　{item.next_step}")

        def _apply_filter(self):
            index=self.guide_choice.currentIndex()
            if index < 0 or not self._advice[index].sequence:return
            self._set_step_filter(None,refilter=False)
            self._filter_chosen=True
            self._set_problem_filter(False,refilter=False)
            self.level.setCurrentIndex(0)
            self.keyword.setText(f"#{self._advice[index].sequence}")
            self.show_view("log")
            self._filter()

        def _adopt_note(self):
            index=self.guide_choice.currentIndex()
            if index < 0:return
            item=self._advice[index]
            note=f"【{item.title}】{item.next_step}"
            prior=self.description.text()
            if note in prior:return
            extra=(" " if prior else "")+note
            if len((prior+extra).encode("utf-16-le"))//2 > self.description.maxLength():
                self.guide_text.setText(tr("问题描述空间不足，原文已保留。"))
                return
            self.description.setCursorPosition(len(prior.encode("utf-16-le"))//2)
            self.description.insert(extra)
            self._refresh_summary()

        def _choose_srts(self):
            paths=[]
            for title in ("选择原始 SRT", "选择待比较的 SRT"):
                path,_=QFileDialog.getOpenFileName(self,tr(title),"","SRT (*.srt)")
                if not path or self._closed:
                    return
                paths.append(path)
            self.compare_action.setEnabled(False)
            self.show_view("summary")
            self.srt_comparison.setPlainText(tr("正在本地比较两份 SRT…"))
            self.srt_comparison.show()
            self._jobs+=1

            def work():
                try:
                    from ..projects.srt_diagnostics import compare_srt, comparison_summary
                    message=comparison_summary(compare_srt(*paths))
                except Exception:
                    message="无法读取字幕，请检查 SRT 格式与编码。"
                try:self._signals.compared.emit(message)
                except RuntimeError:pass
            try:threading.Thread(target=work,name="diagnostic-srt",daemon=True).start()
            except RuntimeError:self._compared("无法启动比较，请稍后再试。")

        def _compared(self, message):
            if self._job_finished():return
            self.compare_action.setEnabled(True)
            self.srt_comparison.setPlainText(message)

        def _build_footer(self):
            footer=QFrame();footer.setObjectName("supportFooter")
            layout=QVBoxLayout(footer);layout.setContentsMargins(16,12,14,10);layout.setSpacing(6)
            self.content_preview=QPlainTextEdit();self.content_preview.setReadOnly(True);self.content_preview.setMaximumHeight(110)
            self.content_preview.setObjectName("diagnosticContentPreview");self.content_preview.hide()
            layout.addWidget(self.content_preview)
            row=QHBoxLayout();row.setSpacing(8)
            label=QLabel("一句话说明");label.setObjectName("supportCardTitle");row.addWidget(label)
            self.description=QLineEdit();self.description.setObjectName("diagnosticDescription")
            self.description.setPlaceholderText("例如：合并这两句后，画面上的译文不见了")
            self.description.setMaxLength(1000);row.addWidget(self.description,1)
            label.setBuddy(self.description)
            self.content=QCheckBox();self.content.setObjectName("diagnosticIncludeContent")
            if self._selected:
                bind_text(self.content,tr("附上选取的 {count} 条字幕（原文＋译文）",count=len(self._selected)))
                self.content.setToolTip(tr("最多 50 条；勾选后会先显示要附上的内容"))
            else:
                self.content.setText("附上选取的字幕（原文＋译文）")
                self.content.setToolTip(tr("先在字幕列表里选取要附上的字幕"))
            self.content.setEnabled(bool(self._selected))
            self.content.toggled.connect(self._content_changed)
            self.more=QToolButton();self.more.setObjectName("diagnosticMore")
            self.more.setText(tr("更多"));self.more.setToolTip(tr("详细记录 10 分钟、编辑草稿、清理旧记录"))
            button_role(self.more,"secondary",icon="fa5s.ellipsis-h")
            self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu=create_studio_menu(self,theme_on_show=True);self.more.setMenu(menu)
            holder=QWidget();holder_layout=QHBoxLayout(holder);holder_layout.setContentsMargins(10,4,10,4)
            self.details_mode=QCheckBox("详细记录 10 分钟（不收集全文，到时自动关闭）")
            self.details_mode.setObjectName("diagnosticDetailedMode");self.details_mode.setChecked(bool(instance and instance.detailed))
            self.details_mode.toggled.connect(self._details_changed)
            holder_layout.addWidget(self.details_mode)
            detail_action=QWidgetAction(menu);detail_action.setDefaultWidget(holder);menu.addAction(detail_action)
            menu.addSeparator()
            self.compare_action=menu.addAction("比较两份 SRT 时间…")
            self.compare_action.triggered.connect(lambda: _native_action(self, self._choose_srts))
            self.drafts_action=menu.addAction("查看编辑草稿…");self.drafts_action.triggered.connect(self._drafts)
            self.clear_action=menu.addAction("清理旧记录");self.clear_action.triggered.connect(self._clean)
            self.clear_action.setToolTip("只清理已经结束的诊断记录，保留正在运行的记录与工程数据")
            self.folder_action=menu.addAction("打开诊断包所在文件夹");self.folder_action.setEnabled(False)
            self.folder_action.triggered.connect(self._folder)
            row.addWidget(self.more)
            self.copy=QPushButton("复制摘要");self.copy.setObjectName("diagnosticCopySummary")
            button_role(self.copy,"secondary");self.copy.clicked.connect(self._copy);row.addWidget(self.copy)
            self.export=QPushButton("导出诊断包…");self.export.setObjectName("diagnosticExportButton")
            button_role(self.export,"primary");self.export.setDefault(True)
            self.export.clicked.connect(lambda: _native_action(self, self._choose_export));row.addWidget(self.export)
            # Export is independent of the optional timeline/viewer load.
            self.export.setEnabled(not getattr(owner,'_diagnostic_export_active',None));self.copy.setEnabled(False)
            layout.addLayout(row)
            status=QHBoxLayout();status.setSpacing(12)
            status.addWidget(self.content,0,Qt.AlignmentFlag.AlignTop)
            self.note=QLabel("正在后台读取记录…");self.note.setObjectName("supportMuted");self.note.setWordWrap(True)
            self.note.setToolTip(tr("包含：版本与环境、操作与错误记录、工程结构统计、能取得的故障堆栈。\n不含：字幕和译文全文、媒体、提示词、AI 回复、截图、内存转储。"))
            self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            status.addWidget(self.note,1)
            self.folder=QPushButton("打开所在文件夹");self.folder.setObjectName("diagnosticOpenFolder")
            button_role(self.folder,"ghost",size="compact");self.folder.hide();self.folder.setEnabled(False)
            self.folder.clicked.connect(self._folder)
            # 2026-12-03 / 12-10 (user): somewhere to send the ZIP; after exporting it says 加群发给我.
            self.community=QPushButton();self.community.setObjectName("diagnosticCommunity")
            bind_text(self.community,"加入群聊");button_role(self.community,"secondary",icon="fa5s.comments",size="compact")
            bind_text(self.community,"把诊断包发到 QQ 群或 Discord，我会尽快看",property="toolTip")
            self.community.clicked.connect(self._community)
            # One column under each other: side by side they squeezed the exported path to a
            # narrow strip in longer languages.
            side=QVBoxLayout();side.setSpacing(6)
            side.addWidget(self.folder,0,Qt.AlignmentFlag.AlignRight);side.addWidget(self.community,0,Qt.AlignmentFlag.AlignRight)
            side.addStretch(1);status.addLayout(side)
            layout.addLayout(status)
            self.clear=self.clear_action
            return footer

        def _make_bunny(self):
            """兔白 on her round disc beside the title (the save prompt's look), or None without her pictures."""
            try:
                from ..app.ui_zoom import px
                from ..design.bunny_mascot import BunnyMascot
                from ..projects.save_changes_dialog import _BunnyDisc
                mascot=BunnyMascot(self,height=px(40),motion='swing')
                if not mascot.available:
                    mascot.deleteLater();return None
                mascot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,True)
                disc = _BunnyDisc(mascot, max(px(50), mascot.width()))
                # Cold mascot PNG decoding holds the GIL across each image.
                # Let the chrome and controls finish their initial paint first.
                mascot.hide()
                QTimer.singleShot(0, self, lambda: QTimer.singleShot(60, mascot, mascot.show))
                return disc
            except Exception:  # noqa: BLE001 - no pictures, no bunny; the report works the same
                return None

        def _dress_frame(self):
            if getattr(self, "_dressing_frame", False):
                return
            self._dressing_frame = True
            try:
                self._write_frame()
            finally:
                self._dressing_frame = False

        def _write_frame(self):
            """The shared dialog sheet plus the round frame's rules, as the dialog's one sheet.

            The shared sheet alone paints a square QDialog background under the frame's
            see-through shadow margin; a theme change re-sets it, so changeEvent calls this
            again and the frame's rules come back (comparing the text is cheap, parsing is not).
            """
            from ..design.candy_chrome_qss import build_candy_chrome_qss
            theme=views.active_theme()
            sheet=build_secondary_surface_qss(theme)+build_candy_chrome_qss("QDialog#diagnosticsDialog",theme)
            self._secondary_theme_key=theme.key
            # Compared and written at the interface zoom (2026-12-10): the zoom's scaled copy never
            # equalled this text, so every opening at 125 % re-set it twice (0.57 s in a report).
            from ..app import ui_zoom
            if ui_zoom.logical_sheet(self)!=sheet:ui_zoom.set_sheet(self,sheet,emphasis=False)

        def _apply_theme(self):
            from ..design.theme_manager import theme_key
            key=theme_key()
            if key==self._theme_key:return
            self._theme_key=key
            sheet=views.support_qss(views.active_theme())
            from ..app import ui_zoom          # at the zoom already: its Show pass leaves them alone
            ui_zoom.set_sheet(self.body,sheet,emphasis=False);ui_zoom.set_sheet(self.chrome.title_bar,sheet,emphasis=False)
            self._render_legend()
            for widget in (self.timeline,self.steps.viewport()):widget.update()
            if self._analysis is not None:self.select_step(self._selected_step,force=True)
            if self._analysis is not None and not getattr(self,'_log_pending',True):
                # The log is the first view: its level colours and the open record's details
                # are painted in theme colours too, so they follow a theme change at once.
                row=self.table.currentRow();self._page(0)
                if 0<=row<self.table.rowCount():self.table.selectRow(row)

        def changeEvent(self,event):
            if (event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange)
                    and not getattr(self, "_dressing_frame", False)
                    and not getattr(self, "_closed", True) and hasattr(self, "body")):
                self._dress_frame()
                self._apply_theme()
            super().changeEvent(event)

        # ---- lifecycle (unchanged contract) -----------------------------
        def _link_owner(self,widget):
            if not any(ref() is widget for ref in self._owners):
                self._owners.append(weakref.ref(widget))
            widget._support_dialog=self

        def _retire(self,*_args):
            if self._closed:return
            self._closed=True
            self._collect_cancel.set()
            from .support_bundle import forget_scans
            forget_scans()
            self._timer.stop();self._filter_timer.stop()
            self._reload_requested=False
            for ref in self._owners:
                widget=ref()
                if widget is not None and getattr(widget,"_support_dialog",None) is self:
                    widget._support_dialog=None
            self._owners.clear()
            self._rows=[];self._filtered=[];self._search_rows=[];self._selected=[]
            self._data=None;self._result=None;self._analysis=None
            emit("report.dialog",result="completed",phase="closed",report_id=report_id)
            if not self._jobs:self.deleteLater()

        def _job_finished(self):
            self._jobs-=1
            if self._closed and not self._jobs:self.deleteLater()
            return self._closed

        def _tick(self):
            if self._closed:return
            busy=bool(getattr(owner,'_diagnostic_export_active',None))
            if not self._exporting:
                self.export.setEnabled(not busy)
                waiting=getattr(self,'_waiting_for_export',False)
                if busy and not waiting:
                    bind_text(self.note,tr('正在导出另一份诊断包；完成后可再次导出。'))
                elif waiting and not busy:
                    bind_text(self.note,tr('上一份诊断包已结束，可以再次导出。'))
                self._waiting_for_export=busy
            if instance:
                self.details_mode.blockSignals(True);self.details_mode.setChecked(instance.detailed);self.details_mode.blockSignals(False)
                if instance.write_error and not getattr(self,"_warned_write",False):
                    self._warned_write=True
                    bind_text(self.note,tr("诊断记录写入失败；工程操作仍可使用。请检查磁盘空间，或换一个可写入的位置导出。错误：{error}",error=instance.write_error))

        def _details_changed(self,checked):
            if instance:instance.set_detailed(600 if checked else 0)
            if checked:
                bind_text(self.note,tr("已开始详细记录 10 分钟：重做一次出问题的操作，再按刷新。"))

        def _scope_changed(self):
            custom=self.scope.currentData()=="range"
            self.start.setVisible(custom);self.end.setVisible(custom);self._load()

        def _options(self):
            scope=self.scope.currentData()
            return dict(scope=scope,start=self.start.dateTime().toUTC().toString(Qt.DateFormat.ISODateWithMs) if scope=='range' else None,
                        end=self.end.dateTime().toUTC().toString(Qt.DateFormat.ISODateWithMs) if scope=='range' else None,report=marked)

        def _initial_load(self):
            if not self._load_generation:
                self._load()

        def _load(self):
            if self._closed:return
            self._set_advice([])
            self._load_generation+=1
            if self._loading:
                self._reload_requested=True
                return
            generation=self._load_generation;options=self._options()
            description=self.description.text()
            self._loading=True;self._jobs+=1
            self.refresh.setEnabled(False)
            if self._analysis is None:self.timeline.set_message(tr("正在读取记录…"))
            def work():
                began=time.perf_counter();timings={}
                try:
                    search_rows = []
                    answer=collect(editor_diagnostics.root_dir() if instance is None else instance.root,instance=instance,
                        cancelled=self._collect_cancel.is_set,deadline=time.monotonic()+30,
                        context_records=False,recent_only=True,search=search_rows,**options)
                    timings['collect_ms']=(time.perf_counter()-began)*1000
                    if self._collect_cancel.is_set():raise InterruptedError('closed')
                    phase=time.perf_counter()
                    answer['analysis']=analyze(answer,marked)
                    from .support_guide import explain, scoped_traces
                    from .runtime_trace import GLOBAL_STUDIO_TRACE
                    traces=scoped_traces(options, marked, GLOBAL_STUDIO_TRACE.recent)
                    answer['guide']=explain(answer['events'],traces)
                    timings['analyze_ms']=(time.perf_counter()-phase)*1000
                    if self._collect_cancel.is_set():raise InterruptedError('closed')
                    phase=time.perf_counter()
                    answer['summary']=summary(answer,report_id,description,marked)
                    answer['search_rows'] = search_rows
                    answer['event_bytes'] = sum(len(value.encode('utf8')) for value in search_rows)
                    timings['summary_index_ms']=(time.perf_counter()-phase)*1000
                    timings['total_ms']=(time.perf_counter()-began)*1000
                    answer['collection_timings']=timings
                    emit('report.collection', result='completed', report_id=report_id,
                         timings=timings, event_count=len(search_rows))
                except Exception as exc:answer={"error":type(exc).__name__}
                try:self._signals.loaded.emit((generation,answer))
                except RuntimeError:pass
            try:threading.Thread(target=work,name="diagnostic-view",daemon=True).start()
            except Exception as exc:self._loaded((generation,{"error":type(exc).__name__}))

        def _loaded(self,value):
            generation,data=value
            self._loading=False
            if self._job_finished():return
            if self._reload_requested:
                self._reload_requested=False
                self._load()
                return
            if generation!=self._load_generation:return
            self.refresh.setEnabled(True)
            if data.get("error"):
                bind_text(self.note,tr("读取诊断记录失败（{error}）；请稍后按刷新重试。",error=data["error"]))
                self.timeline.set_message(tr("读取诊断记录失败"))
                return
            self._data=data;self._rows=data["events"];self._search_rows=data['search_rows']
            self.export.setEnabled(not self._exporting and not getattr(owner,'_diagnostic_export_active',None));self.copy.setEnabled(True)
            self._analysis=data["analysis"]
            self._set_advice(data.get("guide",[]))
            if self._result is None:self.summary.setPlainText(data['summary'])
            self._render()
            self._prepare_export()
            # Populate the 600-cell log table only when its page is requested.
            self._log_pending=True
            if self.views.currentIndex()==1:self._filter()
            size=data['event_bytes']
            if not self._exporting and self._result is None and not getattr(owner,'_diagnostic_export_active',None):
                bind_text(self.note,tr("{count} 笔记录（约 {size} KiB）。诊断包只在本机生成，不含字幕全文、媒体、提示词与 AI 回复，由你自己发送。",
                                       count=f"{len(self._rows):,}",size=f"{size/1024:.0f}"))

        def _prepare_export(self):
            """2026-11-19 (user: the window took over ten seconds to load and the export as long
            again): the window itself now reads only the sessions written in its range. The old
            sessions (their records of this project and task go into the package) are read once
            here, in the background after the window is drawn, and kept for the export
            (``support_bundle.forget_scans`` when the window closes)."""
            if self._closed or self._preparing:return
            self._preparing=True
            options=self._options()
            def work():
                try:
                    time.sleep(0.6)             # the window's first frames come first
                    if not self._collect_cancel.is_set():
                        collect(editor_diagnostics.root_dir() if instance is None else instance.root,instance=instance,
                            cancelled=self._collect_cancel.is_set,deadline=time.monotonic()+30,
                            context_records=False,reuse_scans=True,warm_ended_only=True,**options)
                except Exception:pass          # the export reads whatever is missing itself
                finally:
                    self._preparing=False
                    if self._collect_cancel.is_set():
                        from .support_bundle import forget_scans
                        forget_scans()
            try:threading.Thread(target=work,name="diagnostic-prepare",daemon=True).start()
            except Exception:self._preparing=False

        # ---- presentation -----------------------------------------------
        def _render_legend(self):
            theme=views.active_theme();palette=views.tones(theme)
            analysis=self._analysis
            entries=legend(analysis) if analysis else [("danger",tr("需要处理"),0),("warn",tr("请核对"),0),("warn",tr("卡顿"),0),("info",tr("已自动处理"),0),("muted",tr("可忽略"),0)]
            for chip,(tone,label,number) in zip(self._legend,entries):
                dot=palette[tone][0] if tone!="muted" else theme.text_muted
                value="—" if analysis is None else str(number)
                chip.setText(f"<span style='color:{dot}'>●</span>&nbsp;{label}&nbsp;<b style='color:{theme.text}'>{value}</b>")
                chip.setProperty("i18nUserText",True)

        def _render(self):
            analysis=self._analysis
            self._render_legend()
            if analysis.anchor_is_mark:
                bind_text(self.title,tr("你在 {time} 按下回报",time=local_clock(analysis.anchor)))
            else:
                bind_text(self.title,tr("记录到 {time} 为止",time=local_clock(analysis.anchor)))
            quiet=not any(analysis.counts.get(k) for k in ("act","check","stall"))
            self.banner.setVisible(quiet)
            if self.bunny is not None:self.bunny.mascot.set_mood("happy" if quiet else "")
            self.steps.set_analysis(analysis)
            if analysis.running:
                bind_text(self.running,tr("仍在执行：{items}（通常正常）",items=" · ".join(str(n) for n in analysis.running)))
            else:self.running.clear()
            self.running.setVisible(bool(analysis.running))
            choice=analysis.start_step or (analysis.steps[-1] if analysis.steps else None)
            keep=self._selected_step if analysis.step(self._selected_step) else None
            self.select_step(keep or (choice.id if choice else None),force=True)

        def select_step(self,step_id,force=False):
            if self._analysis is None:return
            if step_id==self._selected_step and not force:return
            self._selected_step=step_id
            step=self._analysis.step(step_id) if step_id else None
            self.timeline.set_analysis(self._analysis,step_id)
            if step_id:self.steps.select(step_id)
            count=sum(1 for s in self._analysis.event_steps if s==step_id) if step_id else 0
            self.detail.show_step(self._analysis,step,count)

        def _refresh_summary(self):
            if getattr(self,"_data",None) and not (self._result and not self._result.get("error")):
                self.summary.setPlainText(summary(self._data,report_id,self.description.text(),marked))

        def show_view(self,name):
            index={"timeline":0,"log":1,"summary":2}[name]
            if name=="summary":self._refresh_summary()
            if name=="log" and getattr(self,'_log_pending',False):self._filter()
            self.views.setCurrentIndex(index)
            button=self._view_buttons[name]
            if not button.isChecked():button.setChecked(True)

        def show_step_log(self,step_id):
            self._filter_chosen=True
            self._set_step_filter(step_id,refilter=False)
            self._set_problem_filter(False,refilter=False)
            self._filter()
            self.show_view("log")

        def _choose_problem_filter(self,value):
            self._filter_chosen=True
            self._set_problem_filter(value)

        def _set_problem_filter(self,value,refilter=True):
            self._only_problems=value
            (self.only_problems if value else self.all_rows).setChecked(True)
            if refilter:self._filter()

        def _set_step_filter(self,step_id,refilter=True):
            self._step_filter=step_id
            step=self._analysis.step(step_id) if (self._analysis and step_id) else None
            if step is not None:
                bind_text(self.step_filter,tr("只看这一步：{name}（{ago}）  ×",name=step.name,ago=ago_text(self._analysis,step.start)))
            self.step_filter.setVisible(step is not None)
            if refilter:self._filter()

        def _filter(self):
            if self._closed:return
            self._log_pending=False
            analysis=self._analysis
            if analysis is None:return
            problems=sum(analysis.event_problem)
            if not self._filter_chosen:
                # The log is the first view now: with nothing to flag it shows every record
                # instead of an empty 「只看问题 0」 table, until the person picks a filter.
                self._only_problems=problems>0
                (self.only_problems if self._only_problems else self.all_rows).setChecked(True)
            bind_text(self.only_problems,tr("只看问题 {count}",count=problems))
            bind_text(self.all_rows,tr("全部 {count}",count=f"{len(self._rows):,}"))
            for button in (self.only_problems,self.all_rows):
                font=button.font();weighted_font(font, 700)
                button.setMinimumWidth(QFontMetrics(font).horizontalAdvance(button.text())+34)
            segment = self.only_problems.parentWidget()
            segment.setMinimumWidth(self.only_problems.minimumWidth() + self.all_rows.minimumWidth() + 8)
            level=self.level.currentData() or "";keyword=self.keyword.text().strip().casefold()
            token = self._search_token = object()
            matches = []
            def scan(start):
                if self._closed or token is not self._search_token or self._analysis is not analysis:
                    return
                # Restrict expensive substring tests to one bounded slice.
                # A new filter/refresh can supersede this search at each yield.
                end = min(len(self._rows), start + 512) if keyword else len(self._rows)
                for index in range(start, end):
                    if self._only_problems and not analysis.event_problem[index]:
                        continue
                    if self._step_filter and analysis.event_steps[index] != self._step_filter:
                        continue
                    if level and self._rows[index].get("level") != level:
                        continue
                    if keyword and not _matches_search(self._rows[index], self._search_rows[index], keyword):
                        continue
                    matches.append(index)
                if end < len(self._rows):
                    QTimer.singleShot(0, self, lambda: scan(end))
                    return
                matches.reverse()
                self._filtered_index = matches
                self._filtered = [self._rows[i] for i in matches]
                self._offset = 0
                self._page(0)
            scan(0)

        def _page(self,direction):
            total=len(self._filtered)
            self._offset=max(0,min(max(0,(total-1)//PAGE_ROWS)*PAGE_ROWS,self._offset+direction*PAGE_ROWS))
            indexes=self._filtered_index[self._offset:self._offset+PAGE_ROWS]
            theme=views.active_theme();palette=views.tones(theme)
            analysis=self._analysis
            self.table.setRowCount(len(indexes))
            from PySide6.QtGui import QColor
            for line,index in enumerate(indexes):
                row=self._rows[index];stamp=_stamp(row.get("time"))
                kind=analysis.event_kind[index]
                if kind:level_text=tr(KIND_LABELS[kind]);tone={"act":"danger","check":"warn","stall":"warn","slow":"warn","auto":"info"}.get(kind,"muted")
                else:
                    level_text=tr(LEVEL_LABELS.get(row.get("level"),str(row.get("level") or "")))
                    tone={"ERROR":"danger","WARN":"warn"}.get(row.get("level"),"muted")
                title,sub=event_title(row)
                step=analysis.step(analysis.event_steps[index])
                cells=(local_clock(stamp,millis=True),str(ago_text(analysis,stamp)),str(level_text),
                       str(step.name) if step else "—",f"{title}  {sub}" if sub else str(title),f"#{row.get('sequence','')}")
                for column,value in enumerate(cells):
                    item=QTableWidgetItem(value);item.setData(Qt.ItemDataRole.UserRole,index)
                    if column==2:item.setForeground(QColor(views.tone_text(theme,tone)))
                    if column in (1,5):item.setForeground(QColor(theme.text_muted))
                    if column in (0,5):item.setFont(views.mono_font(12))
                    if column==4:item.setToolTip(value)
                    self.table.setItem(line,column,item)
            pages=max(1,(total+PAGE_ROWS-1)//PAGE_ROWS)
            bind_text(self.page_label,tr("第 {page}／{pages} 页 · 共 {count} 笔",page=self._offset//PAGE_ROWS+1,pages=pages,count=total))
            self._pagination.setVisible(total>PAGE_ROWS)
            if indexes:
                self.table.selectRow(0);self._expand()
            else:
                self.event_title.setText(tr("没有符合条件的记录"));self.event_details.clear();self.event_pill.hide()
                self.back_to_step.setEnabled(False);self.copy_event.setEnabled(False)

        def _current_row_index(self):
            items=self.table.selectedItems()
            return items[0].data(Qt.ItemDataRole.UserRole) if items else None

        def _expand(self):
            index=self._current_row_index()
            if index is None or self._analysis is None:return
            row=self._rows[index];analysis=self._analysis;theme=views.active_theme()
            title,sub=event_title(row);stamp=_stamp(row.get("time"))
            kind=analysis.event_kind[index]
            tone={"act":"danger","check":"warn","stall":"warn","slow":"warn","auto":"info"}.get(kind) or {"ERROR":"danger","WARN":"warn"}.get(row.get("level"),"muted")
            self.event_pill.setText(str(tr(KIND_LABELS[kind]) if kind else tr(LEVEL_LABELS.get(row.get("level"),str(row.get("level"))))))
            self.event_pill.setStyleSheet(views.pill_style(theme,tone));self.event_pill.show()
            self.event_title.setText(str(title))
            step=analysis.step(analysis.event_steps[index])
            issue=next((i for i in analysis.issues if index in i.members),None)
            from .support_triage import _chain_text
            types,where=_chain_text(row.get("exception"))
            pairs=[(tr("事件"),f"{row.get('event_name')} · #{row.get('sequence')}"),
                   (tr("时间"),f"{local_clock(stamp,millis=True)}（{ago_text(analysis,stamp)}）· {row.get('time')}"),
                   (tr("所属步骤"),(f"{step.name}" + (f"（{issue.relation}）" if issue and issue.relation else "")) if step else "—"),
                   (tr("含义"),str(issue.title) if issue else sub),
                   (tr("结果"),row.get("result")),(tr("模块"),row.get("module")),
                   (tr("操作 ID"),row.get("operation_id")),(tr("任务 ID"),row.get("task_id")),
                   (tr("原因链"),types),(tr("代码位置"),where),
                   (tr("规则")," · ".join(str(x) for x in (row.get("error_code"),row.get("rule_detail")) if x))]
            self.event_details.setText(views.key_values_html(theme,pairs))
            self.back_to_step.setEnabled(step is not None);self.copy_event.setEnabled(True)

        def _back_to_step(self):
            index=self._current_row_index()
            if index is None:return
            step_id=self._analysis.event_steps[index]
            if step_id:
                self.select_step(step_id);self.show_view("timeline")

        def _copy_event(self):
            index=self._current_row_index()
            if index is None:return
            self._queue_copy(views.row_json(self._rows[index]), tr("已复制这一笔记录（JSON）。"))

        def _queue_copy(self, value, confirmation):
            # OLE may call back into another process. Leave the synchronous
            # Windows input message before touching the system clipboard.
            def copy():
                if self._closed:
                    return
                QApplication.clipboard().setText(value)
                bind_text(self.note, confirmation)
            _native_action(self, copy)

        def _copy_step(self,step_id):
            step=self._analysis.step(step_id) if self._analysis else None
            if step is None:return
            self._queue_copy(views.step_text(self._analysis,step), tr("已复制这一步的说明。"))

        def _content_changed(self,checked):
            self.content_preview.setVisible(checked)
            if checked:
                from .event_log import Sanitizer
                sanitizer=instance.sanitizer if instance else Sanitizer()
                from .support_privacy import selected_row
                rows = (selected_row(row, sanitizer) for row in self._selected)
                self.content_preview.setPlainText("\n\n".join(f"{r['subtitle_id']}\n{r['text']}\n{r['translation']}" for r in rows))

        # ---- export / copy / clean --------------------------------------
        def _choose_export(self):
            if self._closed or self._exporting:return
            emit("report.save_dialog", result="started", report_id=report_id)
            try:
                # Start in an existing user directory, not the install cwd.
                folders=(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation),
                         str(Path.home()),QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation))
                directory=next((Path(p) for p in folders if p and Path(p).is_dir()),None)
                if directory is None:raise FileNotFoundError('No existing user save directory')
                initial=str(directory.absolute()/f"2ByteASR-{report_id}.zip")
                # On Windows the native picker loads Explorer/COM shell
                # components in the GUI process. Their native faults are not
                # catchable by this Python handler. Use the Qt picker instead.
                options = (QFileDialog.Option.DontUseNativeDialog if sys.platform == "win32"
                           else QFileDialog.Option(0))
                target,_=QFileDialog.getSaveFileName(self,tr("导出诊断包"),initial,"ZIP (*.zip)",options=options)
            except Exception as exc:
                self._export_failed(exc,'save_dialog')
                return
            emit("report.save_dialog", result="completed" if target else "cancelled", report_id=report_id)
            if self._closed:return
            if target:self._export_to(target)
            else:bind_text(self.note,tr('已取消保存诊断包；可以重新选择位置。'))

        def _export_failed(self,exc,stage):
            from .support_bundle import export_failure_details
            exc.diagnostic_stage=stage
            result=export_failure_details(exc)
            self._result=result
            self.export.setEnabled(True);self.copy.setEnabled(True)
            self.folder.setEnabled(False);self.folder.hide();self.folder_action.setEnabled(False)
            bind_text(self.note,tr("导出失败（{error}，阶段 {stage}），旧文件没有被替换。可复制摘要中的技术详情。",error=result['error'],stage=stage))
            self.summary.setPlainText(result['details'])
            emit('export.end',level='ERROR',result='failed',report_id=report_id,phase=stage,error_code=result['error'])

        def _export_to(self,target):
            if self._closed or self._exporting:return
            if getattr(owner,'_diagnostic_export_active',None):
                self._waiting_for_export=True;self.export.setEnabled(False)
                bind_text(self.note,tr('正在导出另一份诊断包；完成后可再次导出。'))
                return
            try:
                options=self._options()
                options.update(description=self.description.text(),content=list(self._selected) if self.content.isChecked() else None)
            except Exception as exc:
                self._export_failed(exc,'parameter_preparation')
                return
            try:options['settings']=settings_summary(owner)
            except Exception as exc:
                # Settings are optional. Keep the report usable, with an
                # explicit missing entry rather than an unhandled GUI slot.
                options['settings']={'_missing':[dict(stage='settings_summary',reason=type(exc).__name__)]}
            if page is not None and options['scope'] in ('recent', 'session'):
                from .support_snapshot import capture_studio
                options['studio'] = capture_studio(page)
            self._export_ticket=object();owner._diagnostic_export_active=self._export_ticket
            self._exporting=True;self._jobs+=1
            self.export.setEnabled(False);self.folder.setEnabled(False);self.folder.hide();self.folder_action.setEnabled(False)
            bind_text(self.note,tr("正在后台导出并检查诊断包…"))
            emit("export.start",result="started",report_id=report_id,target_path=target)
            def work():
                try:
                    result=export_report(target,root=instance.root if instance else editor_diagnostics.root_dir(),instance=instance,
                                         reuse_scans=True,**options)
                    if self._collect_cancel.is_set():
                        from .support_bundle import forget_scans
                        forget_scans()
                    emit("export.end",result=result["status"],report_id=report_id,bytes=result["bytes"])
                except Exception as exc:
                    from .support_bundle import export_failure_details
                    result=export_failure_details(exc)
                    from .event_log import exception_info
                    emit("export.end",level="ERROR",result="failed",report_id=report_id,exception=exception_info(exc))
                try:self._signals.exported.emit(result)
                except RuntimeError:pass
            try:threading.Thread(target=work,name="diagnostic-export",daemon=True).start()
            except Exception as exc:
                from .support_bundle import export_failure_details
                exc.diagnostic_stage='worker_start'
                emit("export.end",level="ERROR",result="failed",report_id=report_id,error_code=type(exc).__name__)
                self._exported(export_failure_details(exc))

        def _exported(self,result):
            if getattr(owner,'_diagnostic_export_active',None) is getattr(self,'_export_ticket',None):
                owner._diagnostic_export_active=None
            self._exporting=False
            if self._job_finished():return
            self.export.setEnabled(True);self.copy.setEnabled(True);self._result=result
            if result.get("error"):
                bind_text(self.note,tr("导出失败（{error}，阶段 {stage}），旧文件没有被替换。可复制摘要中的技术详情。",error=result["error"],stage=result.get('stage','export')))
                self.summary.setPlainText(self.summary.toPlainText()+'\n\n'+result.get('details',result['error']))
                return
            self.summary.setPlainText(result["summary"])
            self.folder.setEnabled(True);self.folder.show();self.folder_action.setEnabled(True)
            self._invite_to_send()
            message=tr("已导出并检查：{name}（{size} KiB），部分记录缺失，原因写在 manifest.json。请自己发送给开发者。") if result["status"]=="partial" \
                else tr("已导出并检查：{name}（{size} KiB）。请自己发送给开发者。")
            bind_text(self.note,tr(message.source,name=result["target"],size=f"{result['bytes']/1024:.1f}"))

        def _copy(self):
            from .event_log import Sanitizer
            sanitizer=instance.sanitizer if instance else Sanitizer()
            self._refresh_summary()
            # Per-line sanitization avoids the free-text size limit cutting a full summary.
            value=self._result.get("summary") if self._result and not self._result.get("error") else self.summary.toPlainText()
            if self._result and self._result.get('error'):
                value+='\n\n'+self._result.get('details',self._result['error'])
            self._queue_copy("\n".join(sanitizer.string(line) for line in value.splitlines()),
                             tr("已复制诊断摘要；没有自动上传。"))

        def _folder(self):
            if self._result and self._result.get("target"):QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self._result["target"]).parent)))

        def _community(self):
            from ..app.community_links import open_community_dialog
            return open_community_dialog(self)

        def _invite_to_send(self):
            """The ZIP is ready: the group button becomes the next step (加群发给我)."""
            bind_text(self.community,"加群发给我");button_role(self.community,"primary",icon="fa5s.comments",size="compact")
            self.community.style().unpolish(self.community);self.community.style().polish(self.community)

        def _clean(self):
            if self._closed or self._cleaning:return
            self._cleaning=True;self._jobs+=1;self.clear_action.setEnabled(False)
            def work():
                try:
                    result=maintain_sessions(instance.root if instance else editor_diagnostics.root_dir(),current=instance.directory if instance else None,clear=True)
                    message=tr("已清理 {count} 份已结束的记录；正在运行的记录保留。",count=result['removed_sessions'])
                except Exception as exc:message=tr("清理失败：{error}",error=type(exc).__name__)
                try:self._signals.cleaned.emit(message)
                except RuntimeError:pass
            try:threading.Thread(target=work,name="diagnostic-cleanup",daemon=True).start()
            except Exception as exc:self._cleaned(tr("清理失败：{error}",error=type(exc).__name__))

        def _cleaned(self,message):
            self._cleaning=False
            if self._job_finished():return
            self.clear_action.setEnabled(True);bind_text(self.note,message)

        def _drafts(self):
            from ..projects.editor_recovery import candidates,show_draft
            rows=candidates()
            if not rows or page is None:
                bind_text(self.note,tr("没有可以恢复的编辑草稿。"));return
            from datetime import datetime
            labels=[f"{i+1} · {datetime.fromtimestamp(r['saved_at']):%m-%d %H:%M:%S}" for i,r in enumerate(rows)]
            choice,ok=QInputDialog.getItem(self,tr('选择编辑草稿'),tr('草稿保存时间'),labels,0,False)
            if not ok:return
            row=rows[labels.index(choice)];path=Path(row.get('project_path') or '');original=path.is_file()
            if not original:path=Path(row.get('autosave') or '')
            if not path.is_file():bind_text(self.note,tr('工程恢复副本不存在；草稿仍保留在本机。'));return
            def opened():
                if not original:page.project_path=None
                show_draft(page,row)
            page.open_project(path,on_ready=opened);self.close()

        def closeEvent(self,event):
            self._retire()
            super().closeEvent(event)

    dialog=SupportDialog();dialog._link_owner(owner);dialog._link_owner(entry_owner)
    emit("report.dialog",result="completed",phase="shown",report_id=report_id)
    if settings_parent is not None:
        from ..app.settings_lifecycle import show_settings_child
        return show_settings_child(settings_parent, dialog)
    dialog.show();dialog.raise_();return dialog


def _stamp(value):
    from datetime import datetime
    try:return datetime.fromisoformat(str(value)).timestamp()
    except (TypeError,ValueError):return None
