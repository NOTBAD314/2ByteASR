"""Owned windows for the two movable panels. Each panel keeps its last dock."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QGuiApplication

from ..i18n import tr
from .workspace_preview import WorkspaceWindow, fitted_bounds, recover_title


class PanelWindow(WorkspaceWindow):
    def __init__(self, owner, name):
        super().__init__(owner, owner.panels[name])
        self.name = name
        self.setObjectName('studioPanelWindow_' + name)
        self.setWindowTitle(tr('兔白字幕 · {value0}（关闭窗口重新停靠）', value0=owner.title(name)))
        self.limit = owner.panels[name].maximumWidth()

    def closeEvent(self, event):
        event.setAccepted(self.owner is None or self.owner.page._close_requested or self.owner.float_panel(self.name, False))


class PanelWindows(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.windows = {}
        self._settle = QTimer(self, singleShot=True, interval=320)
        self._settle.timeout.connect(self.remember)
        self._recheck = QTimer(self, singleShot=True, interval=0)
        self._recheck.timeout.connect(self.screens_changed)

    def initial(self, name):
        panel = self.owner.panels[name]
        screen = self.owner.page.window().screen()
        area = screen.availableGeometry()
        width = min(680, max(430, panel.width()))
        x = area.right() - width - 24 if name == 'tools' else area.left() + 24
        bounds = x, area.top() + 80, width, max(420, round(area.height() * .75))
        return screen.name(), bounds

    def connected(self, layout):
        if not layout.floating:
            return layout
        names = {screen.name() for screen in QGuiApplication.screens()}
        floating = {name: pair for name, pair in layout.floating.items() if pair[0] in names}
        return layout.moved(floating=floating) if len(floating) != len(layout.floating) else layout

    def _removed(self, *_):
        self._recheck.start()

    def screens_changed(self):
        owner = self.owner
        safe = self.connected(owner.layout)
        if safe != owner.layout:
            with owner.view.transition():
                owner.view.restore()
                owner.layout = safe
                owner._apply()
            owner._keep()
            owner.page._show_studio_hint(tr('原显示器不可用，面板已重新停靠'))
        for window in self.windows.values():
            recover_title(window)

    def eventFilter(self, window, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize) and window.isVisible():
            self._settle.start()
        elif event.type() in (QEvent.Type.DevicePixelRatioChange, QEvent.Type.ScreenChangeInternal):
            self._recheck.start()
        return False

    def arrange(self):
        """Take the exact widgets out of the splitters. The splitter owner puts them back."""
        owner = self.owner
        for name, panel in owner.panels.items():
            window = self.windows.get(name)
            pos = owner.layout.floating.get(name)
            if pos is None:
                if window is not None and panel.parentWidget() is window:
                    window.hide()
                    panel.setMaximumWidth(window.limit)
                continue
            if window is None:
                try:
                    window = PanelWindow(owner, name)
                except RuntimeError:
                    # Native window allocation failed. The original panel has
                    # not moved yet. Keep it in its last dock and stay usable.
                    rest = dict(owner.layout.floating)
                    rest.pop(name)
                    owner.layout = owner.layout.moved(floating=rest)
                    owner.page._show_studio_hint(tr('原显示器不可用，面板已重新停靠'))
                    continue
                if not self.windows:
                    QGuiApplication.instance().screenRemoved.connect(self._removed)
                self.windows[name] = window
                window.installEventFilter(self)
            if panel.parentWidget() is not window:
                panel.setMaximumWidth(16777215)
                window.layout().addWidget(panel)
            display, bounds = pos
            screen = next((s for s in QGuiApplication.screens() if s.name() == display), None)
            if screen is None:
                self._recheck.start()
            elif not window.isMaximized():
                window.setGeometry(fitted_bounds(screen.availableGeometry(), bounds))

    def sync(self):
        owner = self.owner
        page = owner.page
        for name, window in self.windows.items():
            window.setVisible(name in owner.layout.floating and name in owner.open
                              and page.workspace_splitter.isVisible() and page.project is not None
                              and not page._close_requested)

    def capture(self, layout):
        if not layout.floating:
            return layout
        positions = dict(layout.floating)
        for name in layout.floating:
            window = self.windows.get(name)
            if window is not None and window.isVisible() and not window.isMinimized():
                rect = window.normalGeometry() if window.isMaximized() else window.geometry()
                if rect.isValid() and window.screen() is not None:
                    positions[name] = window.screen().name(), rect.getRect()
        return layout.moved(floating=positions)

    def remember(self):
        if not self.owner.view.only:
            for window in self.windows.values():
                recover_title(window)
            current = self.capture(self.owner.layout)
            if current != self.owner.layout:
                self.owner.layout = current
                self.owner._keep()

    def suspend(self):
        self._settle.stop()
        self.remember()
        for window in self.windows.values():
            window.hide()

    def retire(self, attic):
        self._settle.stop()
        self._recheck.stop()
        for name, window in self.windows.items():
            window.hide()
            panel = self.owner.panels[name]
            panel.hide()
            if panel.parentWidget() is window:
                panel.setParent(attic)
            window.retire(self)
        self.windows.clear()
