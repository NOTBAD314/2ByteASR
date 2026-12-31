"""Move the existing picture host as a unit. No new canvas, clock, decoder or frame copy."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRect, QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QVBoxLayout, QWidget

from ..i18n import tr


def recover_title(window):
    if window.isVisible() and not (window.isMaximized() or window.isMinimized() or window.isFullScreen()):
        from ..app.window_constraints import constrain, title_reachable
        if not title_reachable(window.frameGeometry()):
            screen = window.screen() or QGuiApplication.primaryScreen()
            if screen is not None and screen.availableGeometry().isValid():
                window.setGeometry(fitted_bounds(screen.availableGeometry(), window.geometry().getRect()))
            constrain(window, user_placed=True)


class WorkspaceWindow(QWidget):
    """A native child can paint into two different backing stores over its lifetime."""

    def __init__(self, owner, surface):
        super().__init__(owner.page, Qt.WindowType.Window)
        self.owner = owner
        self._surface = surface
        self._painted_here = False
        surface.installEventFilter(self)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

    def eventFilter(self, watched, event):
        if watched is self._surface and event.type() == QEvent.Type.Paint:
            self._painted_here = watched.window() is self
        return False

    def retire(self, listener):
        """Destroy the last store to paint the transferred surface last.

        A dock can be followed by another event turn, or by immediate
        shutdown without any paint. Qt's offscreen backend keeps a native
        window registration in both stores. The owning window, not a timer,
        determines their lifetime. No empty shell retains a page or player.
        """
        host = self.owner.page.window()
        self._surface.removeEventFilter(self)
        self._surface = None
        self.removeEventFilter(listener)
        self.hide()
        self.owner = None
        if self._painted_here:
            self.setParent(None, Qt.WindowType.Window)
            host.destroyed.connect(lambda *_args, pending=self: pending.deleteLater())


def fitted_bounds(available: QRect, bounds: tuple) -> QRect:
    """Work in Qt logical pixels, including screens above or left of the primary one."""
    room = available.adjusted(12, 40, -12, -12)
    if room.width() < 360 or room.height() < 240:
        room = available
    if not bounds:
        width = min(1080, round(room.width() * .72))
        height = min(round(room.height() * .78), round(width * 9 / 16) + 64)
        bounds = (room.center().x() - width // 2, room.center().y() - height // 2, width, height)
    x, y, w, h = bounds
    w, h = min(room.width(), max(360, w)), min(room.height(), max(240, h))
    return QRect(max(room.left(), min(x, room.right() - w + 1)),
                 max(room.top(), min(y, room.bottom() - h + 1)), w, h)


class PreviewWindow(WorkspaceWindow):
    """A reusable owned window. Its close button returns the picture to the editor."""

    def __init__(self, owner):
        super().__init__(owner, owner.page.video)
        self.setObjectName('studioPreviewWindow')
        self.setWindowTitle(tr('兔白字幕 · 独立预览（关闭窗口放回工作台）'))

    def closeEvent(self, event):
        event.setAccepted(self.owner is None or self.owner.page._close_requested or self.owner.set_preview('docked'))


class WorkspacePreview(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.host = owner.page.center_splitter.widget(0)
        self.window: PreviewWindow | None = None
        self._save = QTimer(self, singleShot=True, interval=320)
        self._save.timeout.connect(self.remember)
        self._fit = QTimer(self, singleShot=True, interval=0)
        self._fit.timeout.connect(self.screens_changed)
        self._was_maximized = False
        self._check_placement = False
        self._placing = False
        self.docked_sizes = ()

    @property
    def outside(self):
        return self.window is not None and self.host.parentWidget() is self.window

    def other_screens(self):
        editor = self.owner.page.window().screen()
        return [screen for screen in QGuiApplication.screens() if screen is not editor]

    def _destination(self, layout):
        screens = self.other_screens() if layout.preview == 'second' else QGuiApplication.screens()
        if layout.display:
            return next((screen for screen in screens if screen.name() == layout.display), None)
        if layout.preview == 'second':
            return screens[0] if screens else None
        return self.owner.page.window().screen() or QGuiApplication.primaryScreen()

    def available(self, layout):
        return layout.preview == 'docked' or self._destination(layout) is not None

    def _create(self):
        window = self.window = PreviewWindow(self.owner)
        window.installEventFilter(self)
        app = QGuiApplication.instance()
        app.screenRemoved.connect(self._schedule_fit)
        app.screenAdded.connect(self._schedule_fit)
        handle = self.owner.page.window().windowHandle()
        if handle is not None:
            handle.screenChanged.connect(self._schedule_fit)
        return window

    def _schedule_fit(self, *_args):
        self._fit.start()

    def screens_changed(self):
        if not self.outside or self._placing:
            return
        layout = self.owner.layout
        screen = self._destination(layout)
        check, self._check_placement = self._check_placement, False
        if screen is None or not screen.availableGeometry().isValid():
            self.owner.recover_preview()
        elif (check and layout.preview == 'second' and self.window.isVisible()
              and self.window.isMaximized() and not self.owner.view.only
              and not self.window.frameGeometry().adjusted(-2, -2, 2, 2).contains(screen.availableGeometry())):
            # During the first DPI change Windows can restore the normal
            # rectangle and leave Qt's maximized flag set. Complete this
            # specific request once. Never fight a later user resize.
            from ..app.window_constraints import place_on_screen
            self._placing = True
            try:
                place_on_screen(self.window, screen, Qt.WindowState.WindowMaximized)
            finally:
                self._placing = False
        else:
            recover_title(self.window)

    def eventFilter(self, watched, event):
        if not self._placing and self.outside:
            if event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
                self._save.start()
            elif event.type() in (QEvent.Type.DevicePixelRatioChange, QEvent.Type.ScreenChangeInternal):
                self._schedule_fit()
        return False

    def capture(self, layout):
        if self.outside and self.window.isVisible() and not self.window.isMinimized():
            if layout.preview == 'window' and not self.window.isFullScreen():
                bounds = self.window.normalGeometry() if self.window.isMaximized() else self.window.geometry()
                screen = self.window.screen()
                if bounds.isValid() and screen is not None:
                    return layout.moved(display=screen.name(), bounds=bounds.getRect())
        return layout

    def remember(self):
        if self.outside and not self._placing and not self.owner.view.only:
            recover_title(self.window)
            current = self.capture(self.owner.layout)
            if current != self.owner.layout:
                self.owner.layout = current
                self.owner._keep()

    def sync(self):
        """The editor is the lifetime owner, including while a project is changing."""
        page = self.owner.page
        layout = self.owner.layout
        self._save.stop()
        if layout.preview == 'docked':
            self.dock()
            return
        if not page.workspace_splitter.isVisible() or not page.project or page._close_requested:
            return
        screen = self._destination(layout)
        if screen is None:
            self.owner.recover_preview()
            return
        self._placing = True
        try:
            window = self.window or self._create()
            if not self.outside:
                self.docked_sizes = tuple(page.center_splitter.sizes())
                window.layout().addWidget(self.host)
                self.host.show()
            page.center_splitter.hide()
            if window.isFullScreen() or window.isMaximized() or window.isMinimized():
                window.setWindowState(Qt.WindowState.WindowNoState)
            window.setGeometry(fitted_bounds(screen.availableGeometry(), layout.bounds))
            if layout.preview == 'second':
                self.owner.layout = layout.moved(display=screen.name())
                window.showMaximized()
                self._check_placement = True
                self._fit.start()
            else:
                window.show()
                self.owner.layout = self.capture(layout)
        except (RuntimeError, ValueError):
            self.owner.recover_preview()
        finally:
            self._placing = False

    def fullscreen(self, on):
        if on:
            self._was_maximized = self.window.isMaximized()
            self.window.showFullScreen()
        elif self._was_maximized:
            self.window.showMaximized()
        else:
            self.window.showNormal()

    def dock(self, *, retiring=False):
        self._check_placement = False
        self._save.stop()
        self._fit.stop()
        if not self.outside:
            return
        self._placing = True
        try:
            splitter = self.owner.page.center_splitter
            splitter.insertWidget(0, self.host)
            self.window.hide()
            if not retiring:
                self.host.show()
                splitter.show()
        finally:
            self._placing = False

    def suspend(self):
        if self.outside:
            self.remember()
            self.window.hide()

    def retire(self):
        if self.window is not None:
            self.host.hide()
            self.dock(retiring=True)
            self.window.retire(self)
            self.window = None
