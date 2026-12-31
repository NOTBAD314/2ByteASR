"""Explicit, undoable review of editorial tails in existing projects."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHeaderView, QLabel,
                              QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..projects.document_read import read_fields
from ..subtitle_rules.display_timing import project_display_tail_plan


def _cue_signature(project):
    instances=read_fields(project, 'studio_state').get('caption_timeline',{}).get('instances',{})
    return {c.id: (c.start_ms, c.end_ms, c.speaker_id, c.text, tuple(c.evidence_refs),repr(c.transform),
                   tuple(instances.get(c.id,{}).get(key) for key in
                         ('protected_start','protected_end','manual_timing','source_start_ms','source_end_ms','source_path')))
            for c in project.cues}


class DisplayHandoffPreview(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.project = page.project
        self.project_id = self.project.project_id
        self.ends, self.audit = project_display_tail_plan(self.project)
        self.before = _cue_signature(self.project)
        self.setWindowTitle('预览说话人交接边界')
        self.resize(820, 460)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('在阅读预算内优先顺接短交接，显示决定与声学事实分别记录；可靠字时的显示补偿单独处理。\n'
                               '应用只改变表中列出的结束时间；字幕文字、说话人、位置和动效保持原样，可一次撤销。'))
        self.table = QTableWidget(0, 5, self)
        self.table.setHorizontalHeaderLabels(['字幕', '文字', '原结束时间', '预览结束时间', '依据'])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        for cue in self.project.cues:
            if cue.id not in self.ends:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            decisions=[p for p in self.audit['pairs_before'] if p['left']==cue.id]
            editorial=any(p['classification']=='editorial_handoff' for p in decisions)
            reason='编辑显示顺接；原始发声证据不变' if editorial else '按可用字时或来源收口显示拖尾'
            for col, value in enumerate((cue.id, cue.text, f'{cue.end_ms / 1000:.3f}s',
                                        f'{self.ends[cue.id] / 1000:.3f}s', reason)):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.table.setItem(row, col, item)
        layout.addWidget(self.table)
        counts = self.audit['counts']
        layout.addWidget(QLabel(f"可收口 {len(self.ends)} 条；来源重叠说明 {counts['source_overlap_unverified']} 对；"
                               f"证据不足 {counts['uncertain']} 对；独立重叠保留 {counts['acoustic']} 对。"))
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, self)
        self.apply_button = buttons.addButton('应用结束时间（可撤销）', QDialogButtonBox.AcceptRole)
        self.apply_button.setEnabled(bool(self.ends))
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self):
        current = self.page.project
        if (current is not self.project or current.project_id != self.project_id
                or _cue_signature(current) != self.before
                or project_display_tail_plan(current)[0] != self.ends):
            self.page._show_studio_hint('工程在预览期间已改变，请重新预览交接边界。')
            self.reject()
            return
        if self.ends:
            from ..timeline.studio_commands import RepairDisplayHandoffsCommand
            self.page.undo_stack.push(RepairDisplayHandoffsCommand(current, self.ends, self.audit, self.page._changed))
        self.accept()


def _selected_range(page):
    selected = getattr(page, "selected_cue_ids", lambda: [])()
    return tuple(selected) if len(selected) > 1 else ()


def _apply_gaps(page, project, decisions):
    from ..timeline.studio_commands import BridgeShortGapsCommand
    ends = {row["cue_id"]:row["after"] for row in decisions if row["bridged"]}
    page._last_display_handoff_audit = decisions
    if ends:
        page.undo_stack.push(BridgeShortGapsCommand(project, ends, page._changed, audit=decisions))
    page._show_studio_hint(f"已衔接 {len(ends)} 处字幕显示空隙，可撤销。")
    return len(ends)


class ShortGapPreview(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.project = page.project
        self.before = _cue_signature(self.project)
        self.selected = _selected_range(page)
        self.overrides = set()
        self.setWindowTitle("修复字幕闪轴")
        self.resize(950, 480)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.threshold = QSpinBox(self)
        self.threshold.setRange(1, 60_000)
        self.threshold.setSuffix(" ms")
        self.threshold.setValue(500)
        form.addRow("最大空隙", self.threshold)
        self.per_speaker = QCheckBox("分别衔接每个说话人", self)
        form.addRow(self.per_speaker)
        layout.addLayout(form)
        self.summary = QLabel(self)
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 6, self)
        self.table.setHorizontalHeaderLabels(["字幕交接（双击定位）", "空隙 (ms)", "原结束 (ms)",
                                              "新结束 (ms)", "保护原因 / 结果", "仍要衔接"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, self)
        self.apply_button = buttons.addButton("应用，可撤销", QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.threshold.valueChanged.connect(self.change_scope)
        self.per_speaker.toggled.connect(self.change_scope)
        self.table.itemChanged.connect(self.choose_override)
        self.table.cellDoubleClicked.connect(self.locate)
        self.refresh()

    def plan(self):
        from ..subtitle_rules.display_continuity import project_gap_plan
        return project_gap_plan(self.project, self.selected, threshold_ms=self.threshold.value(),
                                per_speaker=self.per_speaker.isChecked(), overrides=self.overrides,
                                inspect_hidden_lyrics=True)

    def change_scope(self, *_):
        self.overrides.clear()
        self.refresh()

    def choose_override(self, item):
        if item.column() != 5:
            return
        pair = item.data(Qt.ItemDataRole.UserRole)
        if not pair:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self.overrides.add(tuple(pair))
        else:
            self.overrides.discard(tuple(pair))
        self.refresh()

    def locate(self, index, column):
        if column == 5 or self.page.project is not self.project:
            return
        from ..playback.cue_audio_preview import PreviewUnavailable, caption_timeline_range
        row = self.decisions[index]
        try:
            _, (_, end), _ = caption_timeline_range(self.project, row["cue_id"])
        except PreviewUnavailable:
            self.page._show_studio_hint("工程已改变，请重新预览字幕闪轴。")
            return
        self.page._seek(max(0, end - 300) / 1000)

    def refresh(self, *_):
        self.decisions = self.plan()
        reasons = {
            "manual_timing": "人工时间轴", "authored_display_break": "保留空白",
            "protected_end": "保护结束时间", "protected_start": "保护开始时间",
            "no_display_extension": "禁止延长", "outside_selection": "选取范围以外",
            "locked_speaker_track": "说话人轨已锁定", "edited_display_boundary": "人工修改过边界",
            "protected_clip_boundary": "来源时间轴的剪辑断点", "special_caption_timing": "特效或人工歌词时间",
            "ordinary_clip_boundary": "普通剪辑断点", "automatic_lyric_boundary": "自动标记的背景歌词",
            "different_visible_language_layers": "显示语言层不同", "overlapping_display": "保留同时显示",
        }
        cue_text = {cue.id: cue.text for cue in self.project.cues}
        selected = self.table.currentRow()
        self.table.blockSignals(True)
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(self.decisions))
        for index, row in enumerate(self.decisions):
            pair = row["cue_id"], row["successor_id"]
            label = "自动衔接" if row["bridged"] and not row.get("override") else reasons[row["reason"]]
            if row.get("hidden_lyric"):
                label += "（歌词轨隐藏）"
            for col, value in enumerate((f'{row["cue_id"]} → {row["successor_id"]}', row["gap_ms"],
                                         row["before"], row["after"], label)):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                if col == 0:
                    item_text = f"{cue_text[pair[0]]} → {cue_text[pair[1]]}"
                    item.setText(f"{value}  {item_text}")
                    item.setToolTip(item_text)
                self.table.setItem(index, col, item)
            check = QTableWidgetItem()
            if row.get("overridable"):
                check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                check.setData(Qt.ItemDataRole.UserRole, pair)
                check.setCheckState(Qt.CheckState.Checked if row.get("override") else Qt.CheckState.Unchecked)
            self.table.setItem(index, 5, check)
        if 0 <= selected < len(self.decisions):
            self.table.setCurrentCell(selected, 0)
        self.table.setUpdatesEnabled(True)
        self.table.blockSignals(False)
        count = sum(row["bridged"] for row in self.decisions)
        chosen = sum(bool(row.get("override")) for row in self.decisions)
        self.summary.setText(f"可衔接 {count} 处（手动选择 {chosen} 处），保留 {len(self.decisions)-count} 处。")
        self.apply_button.setEnabled(bool(count))

    def apply(self):
        if (self.page.project is not self.project or _cue_signature(self.project) != self.before
                or self.plan() != self.decisions):
            self.page._show_studio_hint("工程已改变，请重新预览字幕闪轴。")
            self.reject()
            return
        _apply_gaps(self.page, self.project, self.decisions)
        self.accept()


def bridge_short_gaps(page):
    from ..subtitle_rules.display_continuity import project_gap_plan
    project = page.project
    if project is None:
        return 0
    if not isinstance(page, QWidget):
        return _apply_gaps(page, project, project_gap_plan(project, _selected_range(page)))
    dialog = ShortGapPreview(page)
    page._short_gap_preview = dialog
    dialog.open()
    return dialog


def open_handoff_preview(page):
    if page.project is None:
        return None
    dialog = DisplayHandoffPreview(page)
    page._display_handoff_preview = dialog  # Retain the modeless review object.
    dialog.open()
    return dialog
