"""A save that could not be done, said where the user is (2026-12-31).

「保存」 in the question before leaving a project used to end in silence when the file could not be written: the
reason went to a line inside the workbench, the window was on Home, and every further press looked like a button
that does not work. The only way on was 「不保存」, which threw the edits away. Now a window gives the reason and
offers a new project file with all the edits in it; what the user was about to do goes on after that save.
"""
from __future__ import annotations

from pathlib import Path

from ..i18n import tr


def reason_of(error) -> str:
    from .persistence_queue import SaveConflictError
    from .studio_save import _why_not_saved
    if isinstance(error, OldProject):
        return tr('这个工程文件不是现在的格式，不能直接写回去。')
    if isinstance(error, SaveConflictError):
        return tr('这个工程文件在别处被改过，直接保存会盖掉那边的内容。')
    return {
        '磁盘已满，没有保存。修改仍在内存中，清出空间后按 Ctrl+S': tr('磁盘已满，写不进去。'),
        '文件占用，未保存。稍后按 Ctrl+S 重试': tr('工程文件正被别的程序占用。'),
        '这个文件夹不能写入，没有保存。修改仍在内存中，可按 Ctrl+S 重试': tr('工程所在的文件夹不能写入。'),
    }.get(_why_not_saved(error), tr('写入工程文件时出错。'))


class OldProject(PermissionError):
    """The file is of an older version. It stays as it is; the edits belong in a new file."""


def free_copy(path) -> Path:
    path = Path(path)
    for n in range(1, 1000):
        copy = path.with_name(f"{path.stem} - {tr('副本')}{f' {n}' if n > 1 else ''}.2byteproj")
        if not copy.exists():
            return copy
    raise FileExistsError(str(path))


def waiting_navigation(page):
    """What the page was asked to do after this save, taken off the page."""
    pending = getattr(page, '_navigation_after_manual_save', None)
    page._navigation_after_manual_save = None
    if pending and pending[0] is page.session.project and pending[1] == page.session.generation:
        return pending[2]
    return None


def _shown(page) -> bool:
    from PySide6.QtWidgets import QWidget
    return isinstance(page, QWidget) and page.window().isVisible()


def still_editing(page) -> None:
    """The save was not even started: a caption being typed would not go in, or a save is being prepared."""
    from PySide6.QtCore import QTimer
    if not _shown(page) or getattr(page, '_save_refused_open', False):
        return

    def tell():
        from shiboken6 import isValid
        if isValid(page):
            from ..design.soft_message import SoftMessage
            box = SoftMessage(page.window(), tr('修改还没有存进去'),
                              tr('有一处正在编辑的内容还没有确认。回到工作台确认它，再按 Ctrl+S。'), tone='warning')
            box.setObjectName('saveRefused')
            box.exec()
            box.deleteLater()
    QTimer.singleShot(0, page, tell)


def drop_uncommitted(page) -> bool:
    """The archived document cannot recover text still in an editor or IME."""
    if not _shown(page):
        return False
    from ..design.soft_message import soft_question
    return soft_question(page.window(), tr('还有未确认的字幕文字'),
                         tr('版本历史只保留已提交的内容。要丢弃编辑框里的草稿吗？'),
                         accept_text=tr('丢弃草稿'), reject_text=tr('返回编辑'), destructive=True)


def drop_anyway(page) -> bool:
    """The question before said the edits can be brought back later. This time they cannot: ask again."""
    if not _shown(page):
        return False
    from ..design.soft_message import soft_question
    return soft_question(page.window(), tr('这次的修改没能留进版本历史'),
                         tr('现在选「不保存」，之后就找不回来了。'),
                         accept_text=tr('仍然不保存'), reject_text=tr('取消'), destructive=True)


def offer_copy(controller, error, leave=None):
    """Say why, and save into a new file if the user wants that. ``leave`` goes on after it."""
    from PySide6.QtCore import QTimer
    page = controller.page
    if not _shown(page) or getattr(page, '_save_refused_open', False):
        return False
    page._save_refused_open = True            # from here on, so nobody asks a second time
    # A new file helps when this one cannot be written, not when the content could not be read out.
    can_copy = isinstance(error, OSError)
    bound = (controller.session.project, controller.session.generation)

    def current():
        from shiboken6 import isValid
        return (isValid(page) and not getattr(page, '_close_requested', False)
                and bound == (controller.session.project, controller.session.generation))

    def ask():
        # The question before this one is still closing when the save gives up at once.
        from shiboken6 import isValid
        if not isValid(page):
            return
        wanted = False
        try:
            if current():
                from ..design.soft_message import SoftMessage
                more = (tr('可以另存一份新工程，这次的修改都在里面，原来的文件不动。') if can_copy else
                        tr('修改还在工作台里。请回到工作台再按一次 Ctrl+S，先不要选「不保存」。'))
                box = SoftMessage(page.window(), tr('修改还没有存进去'), reason_of(error) + '\n' + more, tone='warning',
                                  accept_text=tr('另存一份') if can_copy else '', reject_text=tr('先不存') if can_copy else '')
                box.setObjectName('saveRefused')
                box.setToolTip(str(error))
                wanted = box.exec() == SoftMessage.DialogCode.Accepted and can_copy
                box.deleteLater()
        finally:
            page._save_refused_open = False
        if wanted and current():
            save_copy()

    def save_copy():
        from .persistence_queue import SaveConflictError
        from .studio_save import request_formal_save
        from .studio_project import save_project
        old = controller.session.project_path
        target = free_copy(old)
        if not isinstance(error, (OldProject, SaveConflictError)):     # that folder refused: another one
            from PySide6.QtWidgets import QFileDialog
            name, _ = QFileDialog.getSaveFileName(page.window(), tr('另存工程副本'), str(target),
                                                  '2ByteASR Project (*.2byteproj)')
            if not name or not current():
                return
            target = Path(name).with_suffix('.2byteproj')

        def done(path, trouble):
            if trouble is not None:
                offer_copy(controller, trouble, leave)
            elif current() and leave is not None:
                leave()
        request_formal_save(controller, save_project_fn=save_project, message_box_fn=None, on_finished=done,
                            destination=target)
    QTimer.singleShot(0, page, ask)
    return True
