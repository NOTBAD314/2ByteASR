"""A project whose saved history does not lead to its saved content: the content is read, and the user says what to open.

The two disagree and nothing in the file says which one is damaged, so the content is never taken over
silently and never held back either (FI-1 of the QA list, 2026-12-25). The writer already took the content as a new
starting point, or noted the difference as a step of its own. No file is changed before the next save.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from ..design.studio_theme import apply_secondary_surface_theme
from ..i18n import tr

CONTENT, FORMAL, COPY = 'content', 'formal', 'copy'


def opens(project) -> bool:
    """Whether the writer takes this project with its history. It is let go again."""
    from .unified_document import bind, release
    try:
        writer = bind(project)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return False
    release(project)
    return writer is None or not writer.unmatched


def choose(page, path, error, *, recovered):
    """``(what, found)``: CONTENT, FORMAL, (COPY, the other save), or None for leaving it closed."""
    from . import damaged_project
    from .project_recovery_dialog import saved_at
    found = None
    if not recovered:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            found = damaged_project.newest_readable(path, opens)
        finally:
            QApplication.restoreOverrideCursor()
    box = QMessageBox(page)
    box.setObjectName('unmatchedHistory')
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr('编辑历史和内容对不上'))
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(tr('工程内容和撤销记录对不上，说不准是哪一边坏了。'))
    lines = [tr('「打开内容」会照文件里的字幕和片段打开，以前的步骤不一定还能撤销。打开后请先核对字幕时间。')]
    if recovered:
        lines.append(tr('这一份是自动恢复点。正式保存的工程没有动过，也可以改用它。'))
    elif found is not None:
        at, day = saved_at(found.path)
        lines.append(tr('旁边还有一份完整的{kind}：{when}，{count} 条字幕。改用它时，现在这个文件会改名留着。',
                        kind=tr(found.kind), when=f'{day} {at}'.strip(), count=found.cue_count))
    lines.append(tr('在你下次保存之前，原来的文件不会改动。'))
    box.setInformativeText('\n'.join(lines))
    box.setDetailedText(str(error))
    content = box.addButton(tr('打开内容'), QMessageBox.ButtonRole.AcceptRole)
    content.setObjectName('unmatchedHistoryContent')
    other = None
    if recovered:
        other = box.addButton(tr('打开正式保存的工程'), QMessageBox.ButtonRole.ActionRole)
    elif found is not None:
        other = box.addButton(tr('用这份{kind}', kind=tr(found.kind)), QMessageBox.ButtonRole.ActionRole)
    if other is not None:
        other.setObjectName('unmatchedHistoryOther')
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(content)
    apply_secondary_surface_theme(box)
    box.exec()
    clicked = box.clickedButton()
    if clicked is content:
        return CONTENT, None
    if other is not None and clicked is other:
        return (FORMAL, None) if recovered else (COPY, found)
    return None, None
