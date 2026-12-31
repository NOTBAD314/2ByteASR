"""Resolve navigation while the export workspace still owns a running job."""
from ..i18n import tr


def prepare_to_leave(workspace, *, exiting=False, then=None):
    """Whether the page can be left now. ``then`` goes on later when the film first has to be prepared."""
    if workspace is None or not getattr(workspace, '_running', False):
        return True
    from PySide6.QtWidgets import QMessageBox
    box = QMessageBox(workspace)
    box.setWindowTitle(tr('压制还在进行'))
    box.setText(tr('选择如何处理当前压制。转到后台会保留进度并继续运行。'))
    background = box.addButton(tr('转到后台'), QMessageBox.ButtonRole.ActionRole)
    cancel = box.addButton(tr('取消压制'), QMessageBox.ButtonRole.DestructiveRole)
    stay = box.addButton(tr('继续'), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(stay)
    box.setEscapeButton(stay)
    box.exec()
    choice = box.clickedButton()
    if choice not in (background, cancel):
        return False
    if not workspace._running:
        return True  # the worker finished while the question was visible
    if choice is cancel:
        workspace._cancel_export()
        return True
    if not workspace._adopt_foreground():
        if getattr(workspace, '_leave_when_ready', False):
            workspace._after_leaving = then
        return False
    if exiting:
        # This queue runs inside the application. Leave the export workspace,
        # keeping the application alive so the newly adopted job can finish.
        workspace._back()
        return False
    return True
