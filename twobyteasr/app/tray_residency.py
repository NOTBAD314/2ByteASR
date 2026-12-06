"""Optional idle desktop residency using the normal project and IPC lifecycles."""
import sys

from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from ..i18n import tr
from .application_settings import read_studio_preferences


class TrayResidency:
    def __init__(self, window):
        self.window = window
        self.icon = None
        self.menu = None
        self.exiting = False

    def park_if_idle(self, studio):
        window = self.window
        if self.exiting or window._pending_update or read_studio_preferences().get("tray_residency") is not True:
            return False
        if (not QSystemTrayIcon.isSystemTrayAvailable() or window._update_blockers()
                or getattr(window, "_background_running", False) or getattr(studio, "_recognition_running", False)):
            return False
        if studio is not None and (studio.project is not None or getattr(getattr(studio, "_readiness", None), "active", False)):
            # MainWindow already confirmed the dirty project. The hub releases
            # the decoder, review player, source monitor and project workers.
            if not studio.show_project_hub(skip_dirty_guard=True):
                return False
        # Recognition may still be importing in its startup prewarm thread.
        release = getattr(sys.modules.get("twobyteasr.recognition.asr"), "end_local_asr_session", None)
        if release is not None:
            release(force=True)
        if self.icon is None:
            self.menu = QMenu(window)
            self.menu.addAction(tr("打开主窗口"), self.open)
            self.menu.addAction(tr("彻底退出"), self.quit)
            self.icon = QSystemTrayIcon(window.windowIcon(), window)
            self.icon.setToolTip("2ByteASR")
            self.icon.setContextMenu(self.menu)
            self.icon.activated.connect(self.activated)
        self.icon.show()
        window.hide()
        return True

    def activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.open()

    def open(self):
        self.window._desktop_intake.receive_external([])

    def quit(self):
        self.exiting = True
        self.open()
        self.window.close()
        # A cancelled dirty-project prompt leaves the window usable.
        if self.window.isVisible() and not getattr(self.window, "_studio_close_pending", False):
            self.exiting = False

    def dispose(self):
        if self.icon is not None:
            self.icon.hide()
            self.icon.deleteLater()
            self.menu.deleteLater()
            self.icon = self.menu = None
