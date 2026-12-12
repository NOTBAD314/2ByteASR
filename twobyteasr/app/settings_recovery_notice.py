"""Display a nonmodal notice after this or a background process restores settings."""
from PySide6.QtCore import QFileSystemWatcher, QTimer
from ..i18n import tr
from ..storage.studio_settings import take_recovery_notice


def watch_settings_recovery(owner, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    watcher = QFileSystemWatcher([str(path.parent)], owner)
    timer = QTimer(watcher)
    timer.setSingleShot(True)

    def consume():
        backup = take_recovery_notice(path)
        if backup is not None:
            owner._show_startup_notice(tr('工作台设置损坏，已重新建立。原文件在设置文件旁，备份名为\n{name}', name=backup.name))
    timer.timeout.connect(consume)
    watcher.directoryChanged.connect(lambda *_: timer.start(80) if not timer.isActive() else None)
    timer.start(250)
    return watcher
