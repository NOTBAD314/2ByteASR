"""Text choices shared by completion, subtitle and movie export surfaces."""
from __future__ import annotations

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..i18n import bind_text
from ..subtitle_rules.punctuation_style import MODE_NONE, MODE_ORIGINAL, project_mode

LABEL_SETTING = "subtitle/label_combined_txt"


def saved_txt_labels():
    return QSettings("2ByteASR", "2ByteASR").value(LABEL_SETTING, False, type=bool)


def save_txt_labels(checked):
    QSettings("2ByteASR", "2ByteASR").setValue(LABEL_SETTING, bool(checked))


class HomeTranscriptLabels(QCheckBox):
    """Refresh the shared default when returning from Studio or completion."""
    def showEvent(self, event):
        with QSignalBlocker(self):
            self.setChecked(saved_txt_labels())
        super().showEvent(event)


def plain_checkbox(project):
    check = QCheckBox()
    bind_text(check, "去除标点（纯文字）")
    check.setChecked(project_mode(project) == MODE_NONE)
    bind_text(check, "仅影响本次导出。保留小数、时间和术语中的必要符号。", property="toolTip")
    return check


def punctuation_override(project, checked):
    mode = project_mode(project)
    if checked == (mode == MODE_NONE):
        return None
    return MODE_NONE if checked else MODE_ORIGINAL


class SubtitleTextOptions(QWidget):
    changed = Signal()

    def __init__(self, project):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        choices = QHBoxLayout()
        self.plain = plain_checkbox(project)
        self.labels = QCheckBox()
        bind_text(self.labels, "在合并 TXT 中标注说话人")
        self.labels.setChecked(saved_txt_labels())
        choices.addWidget(self.plain)
        choices.addWidget(self.labels)
        choices.addStretch()
        layout.addLayout(choices)
        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview.setObjectName("exportHint")
        self.preview.setWordWrap(True)
        self.preview.hide()
        layout.addWidget(self.preview)
        self._preview_key = None
        self.labels.toggled.connect(self.changed)
        self.plain.toggled.connect(self.changed)

    def options(self, project, formats, mode):
        from .studio_subtitle_export import SubtitleExportOptions
        return SubtitleExportOptions(frozenset(formats), mode, self.labels.isChecked(),
                                     punctuation_override(project, self.plain.isChecked()))

    def refresh(self, project, formats, mode, *, selection=None):
        active = "txt" in formats and mode in {"combined", "both"}
        self.labels.setEnabled(active)
        self.preview.setVisible(active)
        if active:
            options = self.options(project, formats, mode)
            key = (project.project_id, project.updated_at, selection, options.punctuation_mode,
                   project_mode(project), options.label_combined_txt)
            if key != self._preview_key:
                from .studio_subtitle_export import combined_txt_preview
                try:
                    sample = combined_txt_preview(project, options)
                except (KeyError, ValueError) as exc:
                    sample = str(exc)
                self.preview.setText(sample)
                self._preview_key = key

    def remember(self):
        if self.labels.isEnabled():
            save_txt_labels(self.labels.isChecked())
