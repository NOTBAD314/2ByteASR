"""Menu rows with a title and a muted one-line caption, plus group headers.

2026-11-10 (user): menus listed bare commands, so people could not tell what
a command did without trying it. A ``RichMenuAction`` is an ordinary
``QAction`` (``trigger()``, ``triggered``, ``setEnabled`` and ``menu.actions()``
behave as usual) drawn as an icon, a title and a caption underneath.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QIcon, QPainter, QColor
from PySide6.QtWidgets import QApplication, QMenu, QWidget, QWidgetAction
from .typography import weighted_font

ROW_HEIGHT = 48
HEADER_HEIGHT = 26
ICON = 18
PAD = 10
ICON_LEFT = 7         # the middle of the icon column of a plain row (``control_tokens.METRICS``)
TEXT_LEFT = 34        # where a plain row's text starts beside an icon


def _tokens():
    from .control_tokens import popup_tokens
    return popup_tokens(_theme())


def _theme():
    from .themed_icons import _active_theme
    return _active_theme(None)


def close_popup_chain() -> None:
    """Close every open popup menu (the row's menu and its parents)."""
    for _ in range(8):
        popup = QApplication.activePopupWidget()
        if not isinstance(popup, QMenu):
            return
        popup.close()


class _RichRow(QWidget):
    def __init__(self, action: "RichMenuAction", parent=None):
        super().__init__(parent)
        self._action = action
        self._hover = False
        self._pressed = False
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setEnabled(action.isEnabled())
        action.changed.connect(self._sync)
        # The arrow keys move the menu's own current action: the row it is on must show it
        # (2026-12-23, only the pointer lit a row up).
        self._menu = parent if isinstance(parent, QMenu) else None
        if self._menu is not None:
            self._menu.hovered.connect(self._current_moved)

    def _current_moved(self, _action=None):
        self.update()

    def _lit(self) -> bool:
        if self._menu is not None:
            current = self._menu.activeAction()
            if current is not None:
                return current is self._action or current == self._action
        return self._hover

    def _sync(self):
        self.setEnabled(self._action.isEnabled())
        self.setToolTip(self._action.toolTip() if self._action.toolTip() != self._action.text() else "")
        self.updateGeometry()
        self.update()

    def _fonts(self):
        title = QFont(self.font())
        weighted_font(title, QFont.Weight.DemiBold)
        caption = QFont(self.font())
        caption.setPointSizeF(max(7.5, self.font().pointSizeF() - 1.5))
        return title, caption

    def sizeHint(self):
        title, caption = self._fonts()
        width = max(QFontMetrics(title).horizontalAdvance(self._action.text()),
                    QFontMetrics(caption).horizontalAdvance(self._action.caption))
        return QSize(max(250, width + TEXT_LEFT + PAD * 2 + 8), ROW_HEIGHT)

    def enterEvent(self, event):
        self._hover = True
        if self._menu is not None and self.isEnabled() and self._menu.isVisible():
            self._menu.setActiveAction(self._action)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._pressed = event.button() == Qt.MouseButton.LeftButton
        if self._pressed:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            activate = self._pressed and self.isEnabled() and self.rect().contains(event.position().toPoint())
            self._pressed = False
            event.accept()
            if not activate:
                return
            close_popup_chain()
            self._action.trigger()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        tokens = _tokens()
        if enabled and self._lit():
            painter.setPen(QColor(tokens.ring))
            painter.setBrush(QColor(tokens.hover))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, 1.5, -.5, -1.5), 8, 8)
        icon: QIcon = self._action.icon()
        x = ICON_LEFT
        if not icon.isNull():
            mode = QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled
            icon.paint(painter, x, (self.height() - ICON) // 2, ICON, ICON, Qt.AlignmentFlag.AlignCenter, mode)
        x = TEXT_LEFT
        title, caption = self._fonts()
        width = self.width() - x - PAD
        painter.setFont(title)
        painter.setPen(QColor(theme.text if enabled else tokens.disabled))
        painter.drawText(QRectF(x, 6, width, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(title).elidedText(self._action.text(), Qt.TextElideMode.ElideRight, int(width)))
        painter.setFont(caption)
        lit = enabled and self._lit()               # the quiet colour is made for the sheet, not for the lit row
        painter.setPen(QColor(theme.text if lit else tokens.heading if enabled else tokens.disabled))
        painter.drawText(QRectF(x, 25, width, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(caption).elidedText(self._action.caption, Qt.TextElideMode.ElideRight, int(width)))


class RichMenuAction(QWidgetAction):
    """A command row: icon, title and a muted caption on the second line."""

    def __init__(self, icon: QIcon, text: str, caption: str, parent=None):
        super().__init__(parent)
        self.setIcon(icon)
        self.setText(text)
        self.caption = caption

    def set_caption(self, caption: str) -> None:
        self.caption = caption
        self.changed.emit()

    def createWidget(self, parent):
        return _RichRow(self, parent)


class _Header(QWidget):
    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._text = text

    def sizeHint(self):
        return QSize(QFontMetrics(self.font()).horizontalAdvance(self._text) + PAD * 3, HEADER_HEIGHT)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        font = QFont(self.font())
        font.setPointSizeF(max(7.5, self.font().pointSizeF() - 1.5))
        weighted_font(font, QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(theme.accent_text))
        painter.drawText(QRectF(ICON_LEFT + 1, 6, self.width() - PAD * 2, HEADER_HEIGHT - 6),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._text)


class MenuHeaderAction(QWidgetAction):
    """A non-interactive group title inside a menu."""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setEnabled(False)

    def createWidget(self, parent):
        return _Header(self.text(), parent)


def add_header(menu: QMenu, text: str) -> MenuHeaderAction:
    action = MenuHeaderAction(text, menu)
    menu.addAction(action)
    return action


def add_rich(menu: QMenu, icon: QIcon, text: str, caption: str, slot=None) -> RichMenuAction:
    action = RichMenuAction(icon, text, caption, menu)
    if slot is not None:
        action.triggered.connect(lambda _checked=False: slot())
    menu.addAction(action)
    return action
