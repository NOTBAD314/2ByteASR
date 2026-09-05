"""Speaker manager dialog (rename/merge speakers)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .studio_commands import (
    AssignSpeakerCommand,
    MergeSpeakerCommand,
    SetHostSpeakerCommand,
    SetSpeakerCommand,
    SetSpeakersVisibilityCommand,
)
from .studio_cue_table import _speaker_color
from .studio_helpers import _format_ms
from .studio_theme import (
    StudioComboBox,
    apply_secondary_surface_theme,
    studio_message_box,
)
from .studio_widgets import _icon

if TYPE_CHECKING:
    from .studio_ui import SubtitleStudioPage

class SpeakerManagerDialog(QDialog):
    def __init__(self, page: "SubtitleStudioPage"):
        super().__init__(page)
        self.page = page
        self.setWindowTitle("Speaker Manager")
        self.setObjectName("toolDialog")
        self.setMinimumSize(720, 480)
        self.resize(760, 520)
        apply_secondary_surface_theme(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        title = QLabel("说话人管理")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        note = QLabel("重命名、颜色、默认字幕 Style、合并与 Cue 分配都会进入 Studio 撤销历史。")
        note.setObjectName("studioSaveState")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(("颜色", "ID", "名称", "Cue", "总时长", "默认 Style"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        for column in (0, 1, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._load_selected)
        layout.addWidget(self.table, 1)

        editor = QGridLayout()
        editor.setHorizontalSpacing(8)
        editor.setVerticalSpacing(7)
        editor.addWidget(QLabel("名称"), 0, 0)
        self.name_edit = QLineEdit()
        editor.addWidget(self.name_edit, 0, 1)
        editor.addWidget(QLabel("颜色"), 0, 2)
        self.color_button = QPushButton("选择颜色")
        self.color_button.setObjectName("studioButton")
        self.color_button.clicked.connect(self._choose_color)
        editor.addWidget(self.color_button, 0, 3)
        editor.addWidget(QLabel("默认 Style"), 1, 0)
        self.style_combo = StudioComboBox()
        editor.addWidget(self.style_combo, 1, 1)
        # 三十八轮：diarization 说话人轨控制。隐藏=从成片/导出/高保真预览
        # 排除（编辑器保留可见）；试听=跳到该说话人代表性 Cue；仅保留=隐藏
        # 其它全部说话人（一步撤销）。
        self.visible_check = QCheckBox("在成片中显示此说话人的字幕")
        self.visible_check.stateChanged.connect(self._visibility_toggled)
        editor.addWidget(self.visible_check, 1, 2, 1, 2)
        self.apply_button = QPushButton("应用修改")
        self.apply_button.setObjectName("studioPrimary")
        self.apply_button.clicked.connect(self._apply_changes)
        editor.addWidget(self.apply_button, 2, 3)
        layout.addLayout(editor)

        actions = QHBoxLayout()
        actions.addWidget(QLabel("合并到"))
        self.merge_target = StudioComboBox()
        actions.addWidget(self.merge_target, 1)
        self.merge_button = QPushButton("Merge Speaker")
        self.merge_button.setObjectName("studioButton")
        self.merge_button.setIcon(_icon("fa5s.compress-arrows-alt"))
        self.merge_button.clicked.connect(self._merge)
        actions.addWidget(self.merge_button)
        self.assign_button = QPushButton("选中 Cue 改为该 Speaker")
        self.assign_button.setObjectName("studioButton")
        self.assign_button.setIcon(_icon("fa5s.user-check"))
        self.assign_button.clicked.connect(self._assign_selected_cues)
        actions.addWidget(self.assign_button)
        close = QPushButton("完成")
        close.setObjectName("studioPrimary")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)

        track_actions = QHBoxLayout()
        self.preview_button = QPushButton("试听代表性语音")
        self.preview_button.setObjectName("studioButton")
        self.preview_button.setIcon(_icon("fa5s.play"))
        self.preview_button.setToolTip("跳到该说话人最长的一条字幕并播放")
        self.preview_button.clicked.connect(self._preview_representative)
        track_actions.addWidget(self.preview_button)
        self.host_button = QPushButton("设为主播")
        self.host_button.setObjectName("studioButton")
        self.host_button.setIcon(_icon("fa5s.star"))
        self.host_button.setToolTip("人工指定主讲说话人（不做自动身份推断）")
        self.host_button.clicked.connect(self._set_host)
        track_actions.addWidget(self.host_button)
        self.keep_only_button = QPushButton("仅保留此说话人的字幕")
        self.keep_only_button.setObjectName("studioButton")
        self.keep_only_button.setIcon(_icon("fa5s.filter"))
        self.keep_only_button.setToolTip("隐藏其它全部说话人（成片与导出不再包含；可撤销）")
        self.keep_only_button.clicked.connect(self._keep_only)
        track_actions.addWidget(self.keep_only_button)
        track_actions.addStretch(1)
        layout.addLayout(track_actions)
        self._color = ""
        self.refresh()

    def _selected_speaker_id(self) -> str:
        row = self.table.currentRow()
        if row < 0:
            return ""
        item = self.table.item(row, 1)
        return str(item.data(Qt.ItemDataRole.UserRole) or item.text()) if item else ""

    def refresh(self, selected_id: str = "") -> None:
        project = self.page.project
        if project is None:
            return
        selected_id = selected_id or self._selected_speaker_id()
        self.table.setRowCount(0)
        for speaker in project.speakers:
            cues = [cue for cue in project.cues if cue.speaker_id == speaker.id]
            duration = sum(max(0, cue.end_ms - cue.start_ms) for cue in cues)
            row = self.table.rowCount()
            self.table.insertRow(row)
            color = _speaker_color(project, speaker.id)
            color_item = QTableWidgetItem("●")
            color_item.setForeground(color)
            color_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            identity = QTableWidgetItem(speaker.id)
            identity.setData(Qt.ItemDataRole.UserRole, speaker.id)
            display_name = speaker.name or speaker.id
            if speaker.is_host:
                display_name = f"★ {display_name}"
            if speaker.hidden:
                display_name = f"{display_name}（已隐藏）"
            values = (
                color_item,
                identity,
                QTableWidgetItem(display_name),
                QTableWidgetItem(str(len(cues))),
                QTableWidgetItem(_format_ms(duration)),
                QTableWidgetItem(speaker.style_id),
            )
            for column, item in enumerate(values):
                self.table.setItem(row, column, item)
            if speaker.id == selected_id:
                self.table.selectRow(row)
        if self.table.rowCount() and self.table.currentRow() < 0:
            self.table.selectRow(0)
        self._load_selected()

    def _load_selected(self) -> None:
        project = self.page.project
        speaker_id = self._selected_speaker_id()
        speaker = next((item for item in project.speakers if item.id == speaker_id), None) if project else None
        enabled = speaker is not None
        for control in (
            self.name_edit, self.color_button, self.style_combo, self.apply_button,
            self.assign_button, self.visible_check, self.preview_button,
            self.host_button, self.keep_only_button,
        ):
            control.setEnabled(enabled)
        self.visible_check.blockSignals(True)
        self.visible_check.setChecked(not speaker.hidden if speaker else True)
        self.visible_check.blockSignals(False)
        if not speaker or not project:
            return
        self.name_edit.setText(speaker.name or speaker.id)
        self._color = speaker.color or _speaker_color(project, speaker.id).name()
        self._update_color_button()
        self.style_combo.clear()
        for style in project.styles:
            self.style_combo.addItem(style.name or style.id, style.id)
        self.style_combo.setCurrentIndex(max(0, self.style_combo.findData(speaker.style_id)))
        self.merge_target.clear()
        for candidate in project.speakers:
            if candidate.id != speaker.id:
                self.merge_target.addItem(candidate.name or candidate.id, candidate.id)
        self.merge_button.setEnabled(self.merge_target.count() > 0)

    def _visibility_toggled(self, state: int) -> None:
        project = self.page.project
        speaker_id = self._selected_speaker_id()
        if not project or not speaker_id:
            return
        hidden = int(state) == 0
        self.page.undo_stack.push(SetSpeakerCommand(
            project,
            speaker_id,
            {"hidden": hidden},
            text="隐藏说话人" if hidden else "显示说话人",
            changed=self.page._speaker_structure_changed,
        ))
        self.refresh(speaker_id)

    def _preview_representative(self) -> None:
        project = self.page.project
        speaker_id = self._selected_speaker_id()
        if not project or not speaker_id:
            return
        cues = [cue for cue in project.cues if cue.speaker_id == speaker_id]
        if not cues:
            studio_message_box(
                self, QMessageBox.Icon.Information, "无字幕",
                f"{speaker_id} 还没有任何字幕，无法试听。",
            )
            return
        representative = max(cues, key=lambda cue: cue.end_ms - cue.start_ms)
        try:
            self.page._seek(representative.start_ms / 1000.0)
            self.page._toggle_playback()
        except Exception:
            self.page._seek(representative.start_ms / 1000.0)
        self.refresh(speaker_id)

    def _set_host(self) -> None:
        project = self.page.project
        speaker_id = self._selected_speaker_id()
        if not project or not speaker_id:
            return
        self.page.undo_stack.push(SetHostSpeakerCommand(
            project, speaker_id, self.page._speaker_structure_changed
        ))
        self.refresh(speaker_id)

    def _keep_only(self) -> None:
        project = self.page.project
        speaker_id = self._selected_speaker_id()
        if not project or not speaker_id:
            return
        hidden = [
            speaker.id for speaker in project.speakers
            if speaker.id != speaker_id and not speaker.hidden
        ]
        if not hidden:
            self.refresh(speaker_id)
            return
        self.page.undo_stack.push(SetSpeakersVisibilityCommand(
            project, hidden, self.page._speaker_structure_changed
        ))
        self.refresh(speaker_id)

    def _update_color_button(self) -> None:
        color = QColor(self._color)
        self.color_button.setText(color.name() if color.isValid() else "选择颜色")
        if color.isValid():
            self.color_button.setStyleSheet(f"background:{color.name()}; color:white; border:1px solid {color.darker(130).name()};")

    def _choose_color(self) -> None:
        dialog = QColorDialog(QColor(self._color), self)
        dialog.setWindowTitle("选择说话人颜色")
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        apply_secondary_surface_theme(dialog)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selectedColor().isValid():
            self._color = dialog.selectedColor().name()
            self._update_color_button()

    def _apply_changes(self) -> None:
        project = self.page.project
        speaker_id = self._selected_speaker_id()
        if not project or not speaker_id:
            return
        self.page.undo_stack.push(SetSpeakerCommand(
            project,
            speaker_id,
            {
                "name": self.name_edit.text().strip() or speaker_id,
                "color": self._color,
                "style_id": str(self.style_combo.currentData() or "default"),
            },
            changed=self.page._speaker_structure_changed,
        ))
        self.refresh(speaker_id)

    def _merge(self) -> None:
        project = self.page.project
        source_id = self._selected_speaker_id()
        target_id = str(self.merge_target.currentData() or "")
        if not project or not source_id or not target_id:
            return
        answer = studio_message_box(
            self,
            QMessageBox.Icon.Question,
            "合并说话人",
            f"将 {source_id} 的全部 Cue 合并到 {target_id}？\n此操作可用 Ctrl+Z 撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.page.undo_stack.push(MergeSpeakerCommand(
            project, source_id, target_id, self.page._speaker_structure_changed
        ))
        self.refresh(target_id)

    def _assign_selected_cues(self) -> None:
        project = self.page.project
        target_id = self._selected_speaker_id()
        cue_ids = self.page.selected_cue_ids()
        if not project or not target_id or not cue_ids:
            return
        try:
            self.page.undo_stack.push(AssignSpeakerCommand(
                project, cue_ids, target_id, self.page._speaker_structure_changed
            ))
        except ValueError as exc:
            studio_message_box(self, QMessageBox.Icon.Information, "无需修改", str(exc))
        self.refresh(target_id)
