"""Clip assistant panel, highlight bin, and analysis worker."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .studio_edit_sequence import HighlightCandidate, sequence_of
from .studio_highlight_analyzer import HighlightSkillAdapter, analyze_highlights
from .studio_project import SubtitleProject, analysis_transcript_cues
from .theme_manager import theme_key
from .ui_theme import theme_definition


class HighlightAnalyzeWorker(QThread):
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, project: SubtitleProject, options: dict, parent=None) -> None:
        super().__init__(parent)
        self._project = project
        self._options = dict(options)

    def run(self) -> None:
        try:
            from .processes import process_action_scope

            with process_action_scope("studio.clip-assistant.analyze"):
                result = analyze_highlights(
                    self._project,
                    cancel_check=self.isInterruptionRequested,
                    **self._options,
                )
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.finished_ok.emit(result)


class HighlightCandidateCard(QFrame):
    preview_requested = Signal(str)
    accept_requested = Signal(str)
    ignore_requested = Signal(str)

    def __init__(self, candidate: HighlightCandidate, parent=None) -> None:
        super().__init__(parent)
        self._owner_list = parent if isinstance(parent, QListWidget) else None
        self.candidate_id = candidate.id
        self.setObjectName("highlightCandidateCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 9, 10, 9)
        layout.setSpacing(5)
        heading = QHBoxLayout()
        badge = QLabel(f"{candidate.grade or '推荐'}  {round(candidate.score * 100)}")
        badge.setObjectName("highlightGrade")
        heading.addWidget(badge)
        heading.addStretch(1)
        clock = QLabel(_clock_range(candidate.source_in_ms, candidate.source_out_ms))
        clock.setObjectName("contextEmpty")
        clock.setToolTip("建议剪辑范围（包含铺垫、爆点与收尾）")
        heading.addWidget(clock)
        layout.addLayout(heading)
        event_label = QLabel("发生了什么")
        event_label.setObjectName("contextEmpty")
        layout.addWidget(event_label)
        event_summary = candidate.hook or candidate.title or "等待补充事件摘要"
        event_text = QLabel(event_summary)
        event_text.setObjectName("highlightTitle")
        event_text.setWordWrap(True)
        layout.addWidget(event_text)
        why_label = QLabel("为什么值得剪")
        why_label.setObjectName("contextEmpty")
        layout.addWidget(why_label)
        reason = QLabel(candidate.reason or "等待补充判断理由")
        reason.setObjectName("highlightReason")
        reason.setWordWrap(True)
        layout.addWidget(reason)
        signal_in = candidate.signal_in_ms if candidate.signal_in_ms is not None else candidate.source_in_ms
        signal_out = candidate.signal_out_ms if candidate.signal_out_ms is not None else candidate.source_out_ms
        signal = QLabel(f"高能核心  {_clock_range(signal_in, signal_out)}")
        signal.setObjectName("contextEmpty")
        layout.addWidget(signal)
        recommended = QLabel(
            f"建议保留  {_clock_range(candidate.source_in_ms, candidate.source_out_ms)}"
        )
        recommended.setObjectName("contextEmpty")
        layout.addWidget(recommended)
        evidence_lines = list(candidate.danmaku_evidence[:3])
        evidence_lines.extend(f"“{quote}”" for quote in candidate.quotes[:3])
        evidence = QLabel("\n".join(evidence_lines))
        evidence.setObjectName("highlightEvidence")
        evidence.setWordWrap(True)
        evidence.setVisible(bool(evidence_lines))
        details = QLabel("\n".join(filter(None, (
            f"建议范围：{_clock_range(candidate.source_in_ms, candidate.source_out_ms)}",
            f"上下文范围：{_clock_range(candidate.context_in_ms, candidate.context_out_ms)}"
            if candidate.context_in_ms is not None and candidate.context_out_ms is not None else "",
            f"信号窗口：{_clock_range(signal_in, signal_out)}",
            f"开头：{candidate.hook}" if candidate.hook else "",
            f"剪辑：{candidate.edit_direction}" if candidate.edit_direction else "",
            f"字幕重点：{'、'.join(candidate.subtitle_emphasis)}" if candidate.subtitle_emphasis else "",
            f"风险：{'、'.join(candidate.risk_notes)}" if candidate.risk_notes else "",
        ))))
        details.setObjectName("highlightDetails")
        details.setWordWrap(True)
        details.hide()
        actions = QHBoxLayout()
        actions.setSpacing(5)
        preview = QPushButton("预览")
        accept = QPushButton("加入剪辑")
        ignore = QPushButton("忽略")
        detail = QPushButton("详情")
        for button in (preview, accept, ignore, detail):
            button.setObjectName("studioPrimary" if button is accept else "studioButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setMinimumWidth(0)
            actions.addWidget(button, 1)
        preview.clicked.connect(lambda: self.preview_requested.emit(self.candidate_id))
        accept.clicked.connect(lambda: self.accept_requested.emit(self.candidate_id))
        ignore.clicked.connect(lambda: self.ignore_requested.emit(self.candidate_id))
        detail.clicked.connect(lambda: self._toggle_details(evidence, details))
        layout.addLayout(actions)
        evidence.hide()
        layout.addWidget(evidence)
        layout.addWidget(details)

    def _toggle_details(self, evidence: QLabel, details: QLabel) -> None:
        visible = not (evidence.isVisible() or details.isVisible())
        evidence.setVisible(visible and bool(evidence.text()))
        details.setVisible(visible and bool(details.text()))
        self.updateGeometry()
        owner = self._owner_list
        if not isinstance(owner, QListWidget):
            return
        for index in range(owner.count()):
            item = owner.item(index)
            if owner.itemWidget(item) is self:
                item.setSizeHint(QSize(0, self.sizeHint().height()))
                break

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        owner = self._owner_list
        if isinstance(owner, QListWidget):
            available = owner.viewport().width()
            if available > 0:
                hint.setWidth(min(hint.width(), available))
        return hint


class HighlightBinCard(QFrame):
    """Selected-candidate row with explicit remove and ordering controls."""

    remove_requested = Signal(str)
    move_requested = Signal(str, int)

    def __init__(self, candidate: HighlightCandidate, index: int, count: int, parent=None) -> None:
        super().__init__(parent)
        self.candidate_id = candidate.id
        self.setObjectName("highlightBinCard")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 7, 7)
        layout.setSpacing(6)
        copy_block = QVBoxLayout()
        copy_block.setSpacing(1)
        title = QLabel(f"✓ {candidate.title}")
        title.setObjectName("highlightTitle")
        title.setWordWrap(True)
        clock = QLabel(_clock_range(candidate.source_in_ms, candidate.source_out_ms))
        clock.setObjectName("contextEmpty")
        copy_block.addWidget(title)
        copy_block.addWidget(clock)
        layout.addLayout(copy_block, 1)
        up = QPushButton("↑")
        down = QPushButton("↓")
        remove = QPushButton("×")
        for button, tooltip in (
            (up, "上移候选"),
            (down, "下移候选"),
            (remove, "从剪辑候选箱移除"),
        ):
            button.setObjectName("studioButton")
            button.setToolTip(tooltip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(34, 34)
            layout.addWidget(button)
        up.setEnabled(index > 0)
        down.setEnabled(index < count - 1)
        up.clicked.connect(lambda: self.move_requested.emit(self.candidate_id, -1))
        down.clicked.connect(lambda: self.move_requested.emit(self.candidate_id, 1))
        remove.clicked.connect(lambda: self.remove_requested.emit(self.candidate_id))


class HighlightAssistantPanel(QWidget):
    preview_requested = Signal(int)
    candidates_ready = Signal(object)
    add_to_bin_requested = Signal(str)
    ignore_requested = Signal(str)
    generate_requested = Signal()
    restore_requested = Signal()
    analyze_requested = Signal(dict)
    xml_selected = Signal(str)
    xml_unbind_requested = Signal()
    add_mark_in_out_requested = Signal()
    cancel_requested = Signal()
    remove_from_bin_requested = Signal(str)
    candidate_move_requested = Signal(str, int)
    clear_bin_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("highlightAssistant")
        self.setMinimumWidth(280)
        self._worker: HighlightAnalyzeWorker | None = None
        self._project: SubtitleProject | None = None
        self._danmaku_path = ""
        self._auto_mode = "none"
        self._candidate_signature = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(7)
        title = QLabel("剪辑助手")
        title.setObjectName("sectionTitle")
        title.hide()
        self.status = QLabel("尚未打开工程")
        self.status.setObjectName("contextEmpty")
        self.status.setWordWrap(True)

        self.empty_setup = QFrame()
        self.empty_setup.setObjectName("highlightEmptyState")
        empty_layout = QVBoxLayout(self.empty_setup)
        empty_layout.setContentsMargins(14, 12, 14, 12)
        empty_layout.setSpacing(6)
        empty_title = QLabel("剪辑助手")
        empty_title.setObjectName("sectionTitle")
        empty_layout.addWidget(empty_title)
        empty_hint = QLabel("分析字幕、弹幕或直播数据，寻找值得剪辑的片段。")
        empty_hint.setObjectName("contextEmpty")
        empty_hint.setWordWrap(True)
        empty_layout.addWidget(empty_hint)
        empty_actions = QHBoxLayout()
        self.empty_import_xml = QPushButton("导入弹幕 XML")
        self.empty_import_xml.setObjectName("studioButton")
        self.empty_import_xml.clicked.connect(self._pick_xml)
        self.empty_analyze_subtitles = QPushButton("分析当前字幕")
        self.empty_analyze_subtitles.setObjectName("studioPrimary")
        self.empty_analyze_subtitles.clicked.connect(self._analyze_current_subtitles)
        empty_actions.addWidget(self.empty_analyze_subtitles)
        empty_actions.addWidget(self.empty_import_xml)
        empty_layout.addLayout(empty_actions)
        self.empty_summary = QLabel("候选数 20\n建议长度 30–180秒")
        self.empty_summary.setObjectName("cardMeta")
        self.empty_summary.setWordWrap(True)
        empty_layout.addWidget(self.empty_summary)
        self.empty_setup.hide()
        layout.addWidget(self.empty_setup)

        stage_tabs = QHBoxLayout()
        stage_tabs.setSpacing(6)
        self.settings_tab = QPushButton("设置")
        self.candidates_tab = QPushButton("剪辑候选")
        for button in (self.settings_tab, self.candidates_tab):
            button.setObjectName("studioButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            stage_tabs.addWidget(button)
        self.settings_tab.clicked.connect(lambda: self._show_stage("settings"))
        self.candidates_tab.clicked.connect(lambda: self._show_stage("candidates"))
        stage_tabs.addStretch(1)
        layout.addLayout(stage_tabs)

        config_header = QHBoxLayout()
        self.config_summary = QLabel("数据与分析设置")
        self.config_summary.setObjectName("contextEmpty")
        config_header.addWidget(self.config_summary, 1)
        self.analyze_button = QPushButton("分析录播")
        self.analyze_button.setObjectName("studioPrimary")
        self.analyze_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.analyze_button.clicked.connect(self._analyze)
        config_header.addWidget(self.analyze_button)
        self.config_toggle = QToolButton()
        self.config_toggle.setObjectName("styleSectionHeader")
        self.config_toggle.setText("设置")
        self.config_toggle.setCheckable(True)
        self.config_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.config_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.config_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.config_toggle.setChecked(True)
        self.config_toggle.setText("收起")
        self.config_toggle.setArrowType(Qt.ArrowType.DownArrow)
        config_header.addWidget(self.config_toggle)
        layout.addLayout(config_header)

        self.config_body = QWidget()
        config_body_layout = QVBoxLayout(self.config_body)
        config_body_layout.setContentsMargins(0, 0, 0, 0)
        config_body_layout.setSpacing(8)
        config_body_layout.addWidget(self.status)

        data = QGroupBox("数据")
        data_layout = QVBoxLayout(data)
        self.xml_button = QPushButton("导入弹幕 XML")
        self.xml_button.setObjectName("studioButton")
        self.xml_button.clicked.connect(self._pick_xml)
        data_layout.addWidget(self.xml_button)
        self.xml_status = QLabel("弹幕 XML：未匹配")
        self.xml_status.setObjectName("contextEmpty")
        self.xml_status.setWordWrap(True)
        data_layout.addWidget(self.xml_status)
        self.xml_unbind_button = QPushButton("解除匹配")
        self.xml_unbind_button.setObjectName("studioButton")
        self.xml_unbind_button.clicked.connect(self.xml_unbind_requested.emit)
        self.xml_unbind_button.hide()
        data_layout.addWidget(self.xml_unbind_button)
        config_body_layout.addWidget(data)

        setup = QGroupBox("分析")
        form = QFormLayout(setup)
        self.mode = QComboBox()
        self.mode.setObjectName("studioCombo")
        self.mode.addItem("自动", "auto")
        self.mode.addItem("字幕 + 弹幕", "subtitles_xml")
        self.mode.addItem("仅字幕", "subtitles")
        self.mode.addItem("仅弹幕 XML", "xml")
        form.addRow("分析方式", self.mode)
        self.detected_data = QLabel("已检测：字幕 0 条 · 弹幕 XML 未匹配")
        self.detected_data.setObjectName("contextEmpty")
        self.detected_data.setWordWrap(True)
        form.addRow("", self.detected_data)
        self.count_box = QSpinBox()
        self.count_box.setRange(3, 50)
        self.count_box.setValue(20)
        form.addRow("候选数量", self.count_box)
        length = QHBoxLayout()
        self.min_box = QSpinBox()
        self.min_box.setRange(8, 300)
        self.min_box.setValue(30)
        self.max_box = QSpinBox()
        self.max_box.setRange(10, 600)
        self.max_box.setValue(180)
        length.addWidget(self.min_box)
        length.addWidget(QLabel("–"))
        length.addWidget(self.max_box)
        length.addWidget(QLabel("秒"))
        form.addRow("建议长度", length)
        config_body_layout.addWidget(setup)
        layout.addWidget(self.config_body)
        self.config_toggle.toggled.connect(self._toggle_config)

        self.skill_label = QLabel("Skill：正在查找直播切片规则")
        self.skill_label.setObjectName("contextEmpty")
        self.skill_label.setWordWrap(True)
        config_body_layout.addWidget(self.skill_label)

        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("studioButton")
        self.cancel_button.hide()
        self.cancel_button.clicked.connect(self.cancel_requested.emit)
        config_header.addWidget(self.cancel_button)
        self.io_button = QPushButton("将 I / O 加入剪辑候选")
        self.io_button.setObjectName("studioButton")
        self.io_button.clicked.connect(self.add_mark_in_out_requested.emit)
        config_body_layout.addWidget(self.io_button)

        self.candidates_body = QWidget()
        candidates_layout = QVBoxLayout(self.candidates_body)
        candidates_layout.setContentsMargins(0, 0, 0, 0)
        candidates_layout.setSpacing(7)
        self.candidates_heading = self._heading("剪辑候选")
        candidates_layout.addWidget(self.candidates_heading)
        theme = theme_definition(theme_key())
        list_qss = (
            f"QListWidget {{ color: {theme.text}; background: {theme.surface}; "
            f"border: 1px solid {theme.border}; border-radius: 8px; }}"
        )
        self.results = QListWidget()
        self.results.setMinimumHeight(190)
        self.results.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.results.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setStyleSheet(list_qss)
        self.results.itemClicked.connect(self._item_clicked)
        candidates_layout.addWidget(self.results, 1)
        self.bin_header = QWidget()
        bin_header_layout = QHBoxLayout(self.bin_header)
        bin_header_layout.setContentsMargins(0, 0, 0, 0)
        bin_header_layout.setSpacing(6)
        self.bin_label = self._heading("剪辑候选箱")
        bin_header_layout.addWidget(self.bin_label, 1)
        self.clear_bin_button = QPushButton("清空候选")
        self.clear_bin_button.setObjectName("studioButton")
        self.clear_bin_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_bin_button.clicked.connect(self.clear_bin_requested.emit)
        bin_header_layout.addWidget(self.clear_bin_button)
        self.bin_header.hide()
        candidates_layout.addWidget(self.bin_header)
        self.bin = QListWidget()
        self.bin.setMinimumHeight(72)
        self.bin.setMaximumHeight(190)
        self.bin.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.bin.setStyleSheet(list_qss)
        self.bin.hide()
        candidates_layout.addWidget(self.bin)
        self.generate_row_host = QWidget()
        generate_row = QHBoxLayout(self.generate_row_host)
        generate_row.setContentsMargins(0, 0, 0, 0)
        self.generate_button = QPushButton("生成剪辑")
        self.restore_button = QPushButton("返回完整录播")
        self.generate_button.setObjectName("studioPrimary")
        self.restore_button.setObjectName("studioButton")
        self.generate_button.clicked.connect(self.generate_requested.emit)
        self.restore_button.clicked.connect(self.restore_requested.emit)
        generate_row.addWidget(self.generate_button)
        generate_row.addWidget(self.restore_button)
        self.generate_row_host.hide()
        candidates_layout.addWidget(self.generate_row_host)
        self.candidates_body.hide()
        layout.addWidget(self.candidates_body, 1)
        self.settings_tab.setChecked(True)
        self.candidates_tab.setEnabled(False)
        for button in (
            self.xml_button,
            self.xml_unbind_button,
            self.io_button,
            self.generate_button,
            self.restore_button,
        ):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_skill()

    def _toggle_config(self, expanded: bool) -> None:
        self.config_body.setVisible(bool(expanded))
        self.config_toggle.setText("收起" if expanded else "设置")
        self.config_toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )

    def _show_stage(self, stage: str) -> None:
        has_candidates = self.results.count() > 0
        show_candidates = stage == "candidates" and has_candidates
        self.config_body.setVisible(not show_candidates and self.config_toggle.isChecked())
        self.config_summary.setVisible(not show_candidates)
        self.config_toggle.setVisible(not show_candidates)
        self.candidates_body.setVisible(show_candidates)
        self.settings_tab.setChecked(not show_candidates)
        self.candidates_tab.setChecked(show_candidates)

    def active_stage(self) -> str:
        return "candidates" if self.candidates_tab.isChecked() else "settings"

    @staticmethod
    def _heading(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("contextEmpty")
        return label

    def _refresh_skill(self) -> None:
        skill = HighlightSkillAdapter.discover()
        if skill.found:
            names = " + ".join(Path(item).parent.name for item in skill.path.split(" | "))
            self.skill_label.setText(f"Skill：已接入 {names}")
        else:
            self.skill_label.setText("Skill：未找到外部直播切片 Skill，使用内置分析器")

    def set_project_status(self, project: SubtitleProject | None, danmaku_path: str = "") -> None:
        self._project = project
        self._danmaku_path = str(danmaku_path or "")
        if project is None:
            self.status.setText("尚未打开工程")
            self._refresh_data_mode()
            return
        xml_name = Path(danmaku_path).name if danmaku_path else "未导入"
        transcript_count = len(analysis_transcript_cues(project)) or len(project.cues)
        if not str(project.media.path or "").strip():
            self.status.setText("空白工程。先导入视频或音频，再导入弹幕 XML 或字幕。")
        else:
            self.status.setText(
                f"字幕 {transcript_count} 条\n弹幕 XML：{xml_name}"
            )
        self._refresh_skill()
        self._refresh_data_mode()
        candidates = sequence_of(project).clip_candidates
        signature = json.dumps(
            [candidate.to_dict() for candidate in candidates],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        if signature != self._candidate_signature:
            self.reload_candidates(candidates)
            self._candidate_signature = signature

    def _refresh_data_mode(self) -> None:
        cue_count = (
            len(analysis_transcript_cues(self._project)) or len(self._project.cues)
            if self._project is not None
            else 0
        )
        has_xml = bool(self._danmaku_path)
        if cue_count and has_xml:
            self._auto_mode = "subtitles_xml"
            automatic = "字幕 + 弹幕"
        elif has_xml:
            self._auto_mode = "xml"
            automatic = "弹幕"
        elif cue_count:
            self._auto_mode = "subtitles"
            automatic = "字幕"
        else:
            self._auto_mode = "none"
            automatic = "无法分析"
        xml_text = "✓ 弹幕 XML" if has_xml else "弹幕 XML 未匹配"
        self.detected_data.setText(f"已检测：字幕 {cue_count} 条 · {xml_text}\n自动：{automatic}")
        self.config_summary.setText(
            f"{automatic} · {self.count_box.value()} 个 · "
            f"{self.min_box.value()}–{self.max_box.value()} 秒"
        )
        available = self._auto_mode != "none"
        self.analyze_button.setEnabled(available)
        self.analyze_button.setToolTip("" if available else "请先识别字幕或导入弹幕 XML")
        compact_empty = self._project is not None and not available and not self._danmaku_path
        self.empty_setup.setVisible(compact_empty)
        if hasattr(self, "empty_summary"):
            self.empty_summary.setText(
                f"候选数 {self.count_box.value()}\n"
                f"建议长度 {self.min_box.value()}–{self.max_box.value()}秒"
            )
        self.config_body.setVisible(not compact_empty and self.config_toggle.isChecked())
        self.config_toggle.setVisible(not compact_empty)
        self.analyze_button.setVisible(not compact_empty)
        self.config_summary.setVisible(not compact_empty)
        self.settings_tab.setVisible(not compact_empty)
        self.candidates_tab.setVisible(not compact_empty)

    def set_xml_discovery(
        self,
        candidates: tuple[str, ...] | list[str],
        bound_path: str = "",
        *,
        automatic: bool = False,
    ) -> None:
        candidates = tuple(str(item) for item in candidates if str(item))
        self._danmaku_path = str(bound_path or "")
        if bound_path:
            prefix = "✓ 已自动匹配" if automatic else "✓ 已匹配"
            self.xml_status.setText(f"弹幕 XML\n{prefix}\n{Path(bound_path).name}")
            self.xml_button.setText("更换")
            self.xml_unbind_button.show()
        elif len(candidates) > 1:
            self.xml_status.setText(f"发现 {len(candidates)} 个可能的弹幕 XML")
            self.xml_button.setText("选择…")
            self.xml_unbind_button.hide()
        else:
            self.xml_status.setText("弹幕 XML：未匹配")
            self.xml_button.setText("导入弹幕 XML")
            self.xml_unbind_button.hide()
        self._refresh_data_mode()

    def reload_candidates(self, candidates: list[HighlightCandidate]) -> None:
        self.results.clear()
        self.bin.clear()
        accepted = [candidate for candidate in candidates if candidate.status == "accepted"]
        for candidate in candidates:
            candidate.validate()
            if candidate.status == "ignored":
                continue
            clock = _clock_range(candidate.source_in_ms, candidate.source_out_ms)
            spike = ""
            signal = candidate.danmaku_signal or {}
            if signal.get("peak") and signal.get("baseline"):
                try:
                    spike = f" · 弹幕 {float(signal['peak']) / max(1.0, float(signal['baseline'])):.1f}×"
                except (TypeError, ValueError):
                    spike = ""
            label = f"{int(candidate.score * 100):02d}  {candidate.title}\n{clock}{spike}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, candidate.id)
            self.results.addItem(item)
            card = HighlightCandidateCard(candidate, self.results)
            card.preview_requested.connect(self._preview_candidate)
            card.accept_requested.connect(self.add_to_bin_requested.emit)
            card.ignore_requested.connect(self.ignore_requested.emit)
            item.setSizeHint(QSize(0, card.sizeHint().height()))
            self.results.setItemWidget(item, card)
        for index, candidate in enumerate(accepted):
            bin_item = QListWidgetItem()
            bin_item.setData(Qt.ItemDataRole.UserRole, candidate.id)
            self.bin.addItem(bin_item)
            card = HighlightBinCard(candidate, index, len(accepted), self.bin)
            card.remove_requested.connect(self.remove_from_bin_requested.emit)
            card.move_requested.connect(self.candidate_move_requested.emit)
            bin_item.setSizeHint(QSize(0, card.sizeHint().height()))
            self.bin.setItemWidget(bin_item, card)
        self.bin_label.setText(f"剪辑候选箱  {self.bin.count()}")
        has_bin = self.bin.count() > 0
        self.bin_header.setVisible(has_bin)
        self.bin.setVisible(has_bin)
        self.generate_row_host.setVisible(has_bin)
        has_candidates = self.results.count() > 0
        self.candidates_tab.setEnabled(has_candidates)
        self._show_stage("candidates" if has_candidates else "settings")

    def current_id(self) -> str:
        item = self.results.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""

    def _item_clicked(self, item: QListWidgetItem) -> None:
        self.preview_requested.emit(0)

    def _preview_candidate(self, candidate_id: str) -> None:
        for index in range(self.results.count()):
            item = self.results.item(index)
            if str(item.data(Qt.ItemDataRole.UserRole) or "") == candidate_id:
                self.results.setCurrentItem(item)
                break
        self.preview_requested.emit(1)

    def _preview_current(self) -> None:
        self.preview_requested.emit(1)

    def _accept_current(self) -> None:
        cue_id = self.current_id()
        if cue_id:
            self.add_to_bin_requested.emit(cue_id)

    def _ignore_current(self) -> None:
        cue_id = self.current_id()
        if cue_id:
            self.ignore_requested.emit(cue_id)

    def _pick_xml(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(self, "导入弹幕 XML", "", "Danmaku XML (*.xml);;All files (*.*)")
        if path:
            self.xml_selected.emit(path)

    def _analyze(self) -> None:
        mode = str(self.mode.currentData() or "auto")
        if mode == "auto":
            mode = self._auto_mode
        if mode == "none":
            self.status.setText("请先识别字幕或导入弹幕 XML")
            return
        self.analyze_button.setEnabled(False)
        self.analyze_button.setText("正在分析…")
        self.cancel_button.show()
        self.analyze_requested.emit(
            {
                "mode": mode,
                "target_count": int(self.count_box.value()),
                "min_seconds": int(self.min_box.value()),
                "max_seconds": int(self.max_box.value()),
            }
        )

    def _analyze_current_subtitles(self) -> None:
        """Compact empty-state action for subtitle-only projects."""
        if not self._project or not (analysis_transcript_cues(self._project) or self._project.cues):
            self.status.setText("当前没有可分析的字幕")
            return
        self.mode.setCurrentIndex(max(0, self.mode.findData("subtitles")))
        self._analyze()

    def analysis_finished(self) -> None:
        self.analyze_button.setEnabled(self._auto_mode != "none")
        self.analyze_button.setText("分析录播")
        self.cancel_button.setEnabled(True)
        self.cancel_button.hide()

    def refresh_theme_palette(self) -> None:
        theme = theme_definition(theme_key())
        list_qss = (
            f"QListWidget {{ color: {theme.text}; background: {theme.surface}; "
            f"border: 1px solid {theme.border}; border-radius: 8px; }}"
        )
        self.results.setStyleSheet(list_qss)
        self.bin.setStyleSheet(list_qss)


def _clock_range(start_ms: int, end_ms: int) -> str:
    def clock(ms: int) -> str:
        total = max(0, int(ms) // 1000)
        minutes, seconds = divmod(total, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"
    return f"{clock(start_ms)} – {clock(end_ms)}"
