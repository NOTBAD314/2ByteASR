"""Open a tool menu on a completed click, outside native press tracking."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QPushButton, QStyle, QStyleOptionButton, QToolButton


class MenuPushButton(QPushButton):
    """Keep the source submenu available to overflow without a press-time popup."""

    def setMenu(self, menu):
        self._command_menu = menu
        set_click_menu(self, menu)

    def menu(self):
        return getattr(self, '_command_menu', None)

    def showMenu(self):
        menu = self.menu()
        if menu is not None and not menu.isVisible():
            menu._click_controller.toggle()

    def initStyleOption(self, option):
        super().initStyleOption(option)
        if self.menu() is not None:
            option.features |= QStyleOptionButton.ButtonFeature.HasMenu


class _ClickMenu(QObject):
    def __init__(self, button, menu, prepare, activate=None, cycle=None):
        super().__init__(menu)
        self.button = button
        self.menu = menu
        self.prepare = prepare
        self.pressed = False
        self.prepared = False
        self.hover_timer = None
        self.hover_action = None
        self.opened_at = None
        if isinstance(button, QToolButton):
            button.setMenu(menu)
            button.setPopupMode(QToolButton.ToolButtonPopupMode.DelayedPopup)
        button.installEventFilter(self)
        menu.installEventFilter(self)
        button.clicked.connect(activate or self.toggle)
        self.hold_timer = None
        if activate is not None:
            self.cycle = cycle
            self.hold_timer = QTimer(self, singleShot=True, interval=220)
            self.hold_timer.setTimerType(Qt.TimerType.PreciseTimer)
            self.hold_timer.timeout.connect(self._open_menu)
        if prepare is not None:
            # The same menu may also be opened as another menu's submenu.
            menu.aboutToShow.connect(self.prepare_submenu)

    def _open_menu(self):
        self.hold_timer.stop()
        self.pressed = False
        self.button.setDown(False)
        self.toggle()

    def prepare_submenu(self):
        if not self.prepared:
            self.prepare()

    def toggle(self):
        if self.menu.isVisible():
            self.menu.close()
            return
        if self.prepare is not None:
            self.prepare()
        self.prepared = True
        try:
            self.menu.setAttribute(Qt.WA_NoMouseReplay, False)
            self.menu.popup(self.button.mapToGlobal(QPoint(0, self.button.height())))
            self._keep_owner_visible()
            self._track_submenu(self.menu.mapFromGlobal(QCursor.pos()))
        finally:
            self.prepared = False

    def _keep_owner_visible(self):
        # Qt may clamp a tall popup across its button. Use the actual size
        # after aboutToShow has prepared the actions and the deferred theme.
        owner = QRect(self.button.mapToGlobal(QPoint()), self.button.size())
        popup = self.menu.frameGeometry()
        if not popup.intersects(owner):
            return
        bounds = self.button.screen().availableGeometry()
        x = max(bounds.left(), min(owner.left(), bounds.right() - popup.width() + 1))
        y = max(bounds.top(), min(owner.top(), bounds.bottom() - popup.height() + 1))
        sides = [QPoint(owner.right()+1, y), QPoint(owner.left()-popup.width(), y)]
        if self.button.layoutDirection() == Qt.RightToLeft:
            sides.reverse()
        for point in (QPoint(x, owner.bottom()+1), QPoint(x, owner.top()-popup.height()), *sides):
            if bounds.contains(QRect(point, popup.size())):
                self.menu.move(point)
                break

    def _track_submenu(self, pos):
        action = self.menu.actionAt(pos)
        if not action or not action.isEnabled() or not action.menu():
            self.hover_action = None
            return
        if self.menu.mapToGlobal(pos) == self.opened_at:
            return
        # Keep Studio's Fusion dwell on platforms with a longer native delay.
        # Qt still opens and places the submenu and owns the popup stack.
        dwell = 225
        if self.menu.style().styleHint(QStyle.SH_Menu_SubMenuPopupDelay, None, self.menu) <= dwell:
            return
        if action is not self.hover_action:
            self.hover_action = action
            if self.hover_timer is None:
                self.hover_timer = QTimer(self)
                self.hover_timer.setSingleShot(True)
                self.hover_timer.timeout.connect(self._open_hovered_submenu)
            self.hover_timer.start(dwell)

    def _open_hovered_submenu(self):
        action = self.hover_action
        pos = QCursor.pos()
        if (action is not None and QApplication.activePopupWidget() is self.menu
                and self.menu.actionAt(self.menu.mapFromGlobal(pos)) is action):
            self.opened_at = pos
            self.menu.setActiveAction(action)

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.menu:
            if kind == QEvent.Type.Enter:
                # The Windows popup grab can deliver Enter without MouseMove.
                self._track_submenu(self.menu.mapFromGlobal(QCursor.pos()))
            elif kind == QEvent.Type.MouseMove and not event.buttons():
                self._track_submenu(event.position().toPoint())
            elif kind in (QEvent.Type.Hide, QEvent.Type.Leave, QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress):
                self.hover_action = None
                if kind == QEvent.Type.Hide:
                    self.opened_at = None
            # A second click on the owner dismisses a popup. Consume that
            # press before Qt can replay it to the owner and reopen the menu.
            if (kind == QEvent.Type.MouseButtonPress and event.button() == Qt.LeftButton
                    and not self.menu.rect().contains(event.position().toPoint())
                    and self.button.rect().contains(self.button.mapFromGlobal(event.globalPosition().toPoint()))):
                self.menu.setAttribute(Qt.WA_NoMouseReplay)
                self.menu.close()
                return True
            return False
        if self.hold_timer is not None:
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                # QToolButton draws its native menu indicator in the bottom corner.
                corner = QRect(self.button.width() - 12, self.button.height() - 12, 12, 12)
                if event.button() == Qt.RightButton or (
                        event.button() == Qt.LeftButton and corner.contains(event.position().toPoint())):
                    self._open_menu()
                    return True
                if event.button() == Qt.LeftButton and self.cycle and event.modifiers() & Qt.AltModifier:
                    self.cycle()
                    return True
                if event.button() == Qt.LeftButton and not self.menu.isVisible():
                    self.hold_timer.start()
            if kind in (QEvent.Type.Hide, QEvent.Type.Leave, QEvent.Type.MouseButtonRelease):
                self.hold_timer.stop()
            if kind == QEvent.Type.ContextMenu:
                if event.reason() == event.Reason.Keyboard:
                    self._open_menu()
                return True
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and event.button() == Qt.LeftButton:
            self.pressed = not self.menu.isVisible()
            if not self.pressed:
                self.menu.close()
            self.button.setDown(self.pressed)
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.LeftButton:
            activate = self.pressed and self.button.rect().contains(event.position().toPoint())
            self.pressed = False
            self.button.setDown(False)
            if activate:
                self.button.click()
            return True
        if kind == QEvent.Type.KeyPress and event.key() in (Qt.Key_Down, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if not event.isAutoRepeat():
                if self.hold_timer is not None and event.key() != Qt.Key_Down:
                    self.button.click()
                else:
                    self.toggle()
            return True
        if kind == QEvent.Type.KeyRelease and event.key() in (Qt.Key_Down, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            return True
        if kind == QEvent.Type.Hide:
            self.pressed = False
            self.button.setDown(False)
        return False


def set_hold_menu(button, menu, prepare, activate, cycle=None):
    """Click for the current tool. Hold, right click or use the corner to choose another."""
    menu._click_controller = _ClickMenu(button, menu, prepare, activate, cycle)


def set_click_menu(button, menu, prepare=None):
    menu._click_controller = _ClickMenu(button, menu, prepare)
