"""The cover actions share the workbench surface on Windows."""
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QStyleOptionToolButton, QStylePainter, QToolButton
from shiboken6 import isValid

from ..design.app_events import listen, unlisten


class CoverActionMenu(QMenu):
    def __init__(self, page, button):
        super().__init__(page)
        self.setWindowFlags(Qt.Widget)
        self.setFocusPolicy(Qt.StrongFocus)
        self._button = button
        self._previous_focus = None
        self.triggered.connect(self.hide)
        self.hide()

    def popup(self, pos, at=None):
        page = self.parentWidget()
        anchor = page.mapFromGlobal(pos)
        size = self.sizeHint().boundedTo(page.size())
        x = max(0, min(anchor.x(), page.width() - size.width()))
        y = max(0, min(anchor.y(), page.height() - size.height()))
        self.setGeometry(x, y, size.width(), size.height())
        if not self.isVisible():
            self._previous_focus = QApplication.focusWidget()
        self.setActiveAction(at)
        self.raise_()
        self.show()
        self.setFocus(Qt.PopupFocusReason)
        listen(self, (QEvent.MouseButtonPress, QEvent.WindowDeactivate, QEvent.ApplicationDeactivate),
               self._dismiss_outside)

    def _dismiss_outside(self, watched, event):
        kind = event.type()
        if kind == QEvent.WindowDeactivate and watched is not self.window():
            return False
        if kind == QEvent.MouseButtonPress:
            point = event.globalPosition().toPoint()
            if self.rect().contains(self.mapFromGlobal(point)) or self._button.rect().contains(
                    self._button.mapFromGlobal(point)):
                return False
        self._previous_focus = None
        self.hide()
        return False

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event):
        unlisten(self)
        previous, self._previous_focus = self._previous_focus, None
        super().hideEvent(event)
        if (previous is not None and isValid(previous) and previous.isVisible() and previous.isEnabled()
                and QApplication.activeWindow() is self.window()):
            previous.setFocus(Qt.PopupFocusReason)


class CoverMenuButton(QToolButton):
    """Keep the tool button's menu indicator with an in-window QMenu."""

    def __init__(self, page):
        super().__init__()
        self._menu = CoverActionMenu(page, self)
        self.clicked.connect(self._toggle_menu)

    def menu(self):
        return self._menu

    def showMenu(self):
        self._menu.popup(self.mapToGlobal(QPoint(0, self.height())))

    def _toggle_menu(self):
        if self._menu.isVisible():
            self._menu.hide()
        else:
            self.showMenu()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Down:
            self.showMenu()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.features |= QStyleOptionToolButton.ToolButtonFeature.HasMenu
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
