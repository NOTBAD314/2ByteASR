"""Preserve an unsafe project and offer the existing read-only rescue dialog."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from ..design.studio_theme import apply_secondary_surface_theme
from ..i18n import tr


def show_load_failure(page, path, error, reopen=None) -> None:
    """Why the project did not open, and the newest other save that does (2026-12-12).

    2026-12-27: with no such save, a project that only lost its recognition record opens without it, if the user says so.
    """
    from . import damaged_project
    from .project_recovery_dialog import saved_at
    result = getattr(error, "result", None)
    state = damaged_project.state(path)
    found = None
    if state not in ("busy", "newer") and reopen is not None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            found = damaged_project.newest_readable(path) or damaged_project.without_record(path)
        finally:
            QApplication.restoreOverrideCursor()
    box = QMessageBox(page)
    box.setObjectName("subtitleConsistencyFailure")
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr("字幕工程需要检查"))
    box.setTextFormat(Qt.TextFormat.PlainText)
    use = without = rescue = None
    if state == "busy":
        box.setText(tr("现在读不到这个工程文件。可能正被别的程序占用，或者所在的磁盘、网络盘断开了。文件没有改动，等一下再打开。"))
    elif state == "newer":
        box.setText(tr("这个工程是用较新版本的 2ByteASR 保存的，请先更新程序再打开。文件没有改动。"))
    elif found is not None and found.kind == damaged_project.WITHOUT_RECORD:
        box.setText(tr("这个工程的识别记录坏了或不见了，也没有找到完整的副本。{count} 条字幕的文字和时间都还在。", count=found.cue_count))
        said = [tr("不带这份识别记录打开，可以照常修改和保存，只少了最初的识别记录。"),
                tr("原来的工程文件会改名留在旁边，坏掉的识别记录也不会删除。")]
        if not damaged_project.has_word_times(found.project):
            said.insert(1, tr("逐字时间也只记在那份识别记录里，会一起少掉。"))
        box.setInformativeText("\n".join(said))
        without = box.addButton(tr("不带这份识别记录打开"), QMessageBox.ButtonRole.AcceptRole)
        without.setObjectName("damagedProjectWithoutRecord")
    elif found is not None:
        at, day = saved_at(found.path)
        box.setText(tr("这个工程文件打不开了。找到一份能用的：{when} 的{kind}，{count} 条字幕。",
                       when=f"{day} {at}".strip(), kind=tr(found.kind), count=found.cue_count))
        box.setInformativeText(tr("用这一份打开后，坏掉的文件会改名留在旁边，不会删除。"))
        use = box.addButton(tr("用这一份打开"), QMessageBox.ButtonRole.AcceptRole)
        use.setObjectName("damagedProjectUse")
    elif result is not None:
        box.setText(tr("工程中的字幕时间或来源引用存在冲突，尚未进入工作台。原文件与已保存的人工文字保留。"))
        box.setInformativeText(str(error))
    else:
        box.setText(tr("这个工程文件打不开了，旁边也没有能用的自动保存或上一次保存。文件没有改动。"))
    if result is not None:
        box.setDetailedText(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    elif state != "busy":
        box.setDetailedText(str(error))
    if state == "damaged":
        rescue = box.addButton(tr("字幕救援…"), QMessageBox.ButtonRole.ActionRole)
        rescue.setObjectName("subtitleConsistencyRescue")
    close = box.addButton(QMessageBox.StandardButton.Close)
    box.setDefaultButton(use or close)
    apply_secondary_surface_theme(box)
    box.exec()
    clicked = box.clickedButton()
    if clicked is not None and clicked in (use, without):
        try:
            damaged_project.put_back(path, found)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(page, tr("字幕工程需要检查"), tr("没有换成，原文件没有改动：{reason}", reason=str(exc)))
            return
        reopen()
    elif rescue is not None and clicked is rescue:
        from ..exports.subtitle_rescue_ui import SubtitleRescueDialog
        # Retained by the owning page; the rescue worker keeps its own lifetime.
        dialog = SubtitleRescueDialog(str(Path(path)))
        page._subtitle_rescue_dialog = dialog
        dialog.show()


def show_alignment_warning(page, result) -> None:
    if not result.warnings:
        return
    count = len({issue.cue_id for issue in result.warnings})
    page.save_state.setText(tr("部分字级时间待更新"))
    page.save_state.setToolTip(
        tr("已保留当前文字与句级时间；可继续编辑或导出句级字幕。")
        + f"\n{count} " + tr("条字幕的旧字级记录需要检查。"))

