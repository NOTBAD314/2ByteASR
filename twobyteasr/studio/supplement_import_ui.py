"""Review accepted local speech supplements before committing an import."""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from ..i18n import tr


def confirm_import(page, project, plan):
    from ..timeline.studio_edit_sequence import timeline_duration_ms

    if project.render_settings.get("_cue_domain") != "timeline":
        raise ValueError(tr("补录字幕使用工程时间，请先打开时间轴版原工程。"))
    if any(cue.end_ms > timeline_duration_ms(project) for cue in plan.cues):
        raise ValueError(tr("有补录字幕超出当前工程，请确认文件与工程版本一致。"))
    existing = {(cue.start_ms, cue.end_ms, cue.text) for cue in project.cues}
    if any((cue.start_ms, cue.end_ms, cue.text) in existing for cue in plan.cues):
        raise ValueError(tr("补录中有字幕已在当前工程，请移除重复条目再导入。"))
    dialog = QDialog(page)
    dialog.setWindowTitle(tr("确认补录字幕"))
    dialog.resize(570, 350)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(tr("请确认下列字幕来自当前工程的听审记录。确认后会新增字幕轨，可一次撤销。")))
    preview = QPlainTextEdit(dialog)
    preview.setReadOnly(True)
    preview.setPlainText("\n".join(f"{cue.start_ms / 1000:.3f}–{cue.end_ms / 1000:.3f} s   {cue.text}"
                                   for cue in plan.cues))
    layout.addWidget(preview)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, parent=dialog)
    accept = buttons.addButton(tr("确认写入当前工程"), QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
    accept.setAutoDefault(False)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog.exec() == QDialog.DialogCode.Accepted
