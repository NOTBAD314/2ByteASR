"""Small widgets of the term library page (2026-10-17 redesign).

Plan: docs/exec-plans/active/2026-10-17-glossary-page-redesign.md.  The page
keeps its older control names (tests and acceptance scripts click them); the
redesign only moves rarely used controls into ``ActionPopup`` menus.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QFrame, QLabel, QLayout, QPushButton, QVBoxLayout, QWidget

from ..i18n import bind_text


def _theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


class AIMenuEntry(QPushButton):
    """One 「AI 帮忙 ▾」 entry: a tinted icon, a plain-words title, one line on
    what it does, and an optional badge (🔒 要能上网 / a count).

    2026-11-13 (user, option A): the old menu listed eight mechanisms
    (增量 / 完整建库 / 智能建词 / 联网补全); entries now say what they do.
    ``text()`` / ``setText()`` are the title, so task states such as
    「更新中（查看任务）」 still replace it."""

    def __init__(self, title: str = "", subtitle: str = "", icon: str = "", tone: str = "", parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QHBoxLayout, QSizePolicy
        self.setObjectName("termAiEntry")
        self.setProperty("tone", tone)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(12)
        self._icon_name = icon
        self.icon_label = QLabel(self)
        self.icon_label.setObjectName("termAiEntryIcon")
        self.icon_label.setProperty("tone", tone)
        self.icon_label.setFixedSize(34, 34)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.icon_label, 0, Qt.AlignmentFlag.AlignTop)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(1)
        self.title_label = QLabel(self)
        self.title_label.setObjectName("termAiEntryTitle")
        self.subtitle_label = QLabel(self)
        self.subtitle_label.setObjectName("termAiEntrySub")
        self.subtitle_label.setWordWrap(True)
        column.addWidget(self.title_label)
        column.addWidget(self.subtitle_label)
        row.addLayout(column, 1)
        self.badge = QLabel(self)
        self.badge.setObjectName("termAiEntryBadge")
        self.badge.hide()
        row.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setText(title)
        self.setSubtitle(subtitle)
        self.refresh_icon()

    def refresh_icon(self) -> None:
        # Qt applies "Button:disabled QLabel" whatever the button's state; the
        # labels carry the state themselves.
        dim = not self.isEnabled()
        for label in (self.title_label, self.subtitle_label):
            if bool(label.property("dim")) != dim:
                label.setProperty("dim", dim)
                label.style().unpolish(label)
                label.style().polish(label)
        if self._icon_name:
            from ..design.themed_icons import themed_icon
            self.icon_label.setPixmap(themed_icon(self._icon_name, "accent" if self.isEnabled() else "disabled")
                                      .pixmap(16, 16))

    def changeEvent(self, event):  # noqa: N802 - Qt API
        from PySide6.QtCore import QEvent
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self.refresh_icon()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt-style API
        self.title_label.setText(str(text))
        self.setAccessibleName(str(text))
        self.updateGeometry()

    def text(self) -> str:
        return self.title_label.text()

    def setSubtitle(self, text: str) -> None:  # noqa: N802 - Qt-style API (bind_text property="subtitle")
        self.subtitle_label.setText(str(text))
        self.subtitle_label.setVisible(bool(text))
        self.updateGeometry()

    def subtitle(self) -> str:
        return self.subtitle_label.text()

    def setBadge(self, text: str) -> None:  # noqa: N802 - bind_text property="badge"
        self.badge.setText(str(text))
        self.badge.setVisible(bool(text))

    def set_badge(self, text: str, tone: str = "warn") -> None:
        if self.badge.property("tone") != tone:
            self.badge.setProperty("tone", tone)
            self.badge.style().unpolish(self.badge)
            self.badge.style().polish(self.badge)
        self.setBadge(text)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API (the subtitle wraps)
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        layout = self.layout()
        return layout.heightForWidth(width) if layout is not None else super().heightForWidth(width)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        layout = self.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        layout = self.layout()
        return layout.minimumSize() if layout is not None else super().minimumSizeHint()


class ActionPopup(QFrame):
    """A small menu under a button that holds real buttons and controls.

    Unlike a QMenu, the entries stay the page's own widgets (their names,
    enabled state and click handlers do not change), and the menu can also
    hold combo boxes, such as the AI service and model of 「AI 更新 ▾」.
    """

    def __init__(self, anchor: QAbstractButton, name: str = "termActionPopup", *, min_width: int = 240):
        super().__init__(anchor, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setObjectName(name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setMinimumWidth(min_width)
        self.anchor = anchor
        self._hidden_at = 0.0
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(6, 6, 6, 6)
        self._layout.setSpacing(2)
        anchor.clicked.connect(self.toggle)

    def add_button(self, button: QAbstractButton, *, danger: bool = False, close: bool = True) -> QAbstractButton:
        button.setObjectName("termPopupItemDanger" if danger else "termPopupItem")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._layout.addWidget(button)
        if close:
            button.clicked.connect(self.hide)
        return button

    def add_entry(self, entry: "AIMenuEntry", *, close: bool = True) -> "AIMenuEntry":
        self._layout.addWidget(entry)
        if close:
            entry.clicked.connect(self.hide)
        return entry

    def add_caption(self, text: str) -> QLabel:
        label = bind_text(QLabel(), text)
        label.setObjectName("termPopupCaption")
        self._layout.addWidget(label)
        return label

    def add_widget(self, widget: QWidget) -> QWidget:
        self._layout.addWidget(widget)
        return widget

    def clear_items(self) -> None:
        while self._layout.count():
            widget = self._layout.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()

    def add_separator(self) -> QFrame:
        line = QFrame()
        line.setObjectName("termPopupSeparator")
        line.setFixedHeight(1)
        self._layout.addWidget(line)
        return line

    def hideEvent(self, event):  # noqa: N802 - Qt API
        self._hidden_at = time.monotonic()
        super().hideEvent(event)

    def _needed_height(self) -> int:
        """Rows at the popup's real width (wrapped entry subtitles included);
        adjustSize under-measures a menu whose rows wrap."""
        layout = self._layout
        margins = layout.contentsMargins()
        width = self.width() - margins.left() - margins.right()
        total, rows = margins.top() + margins.bottom(), 0
        for index in range(layout.count()):
            item = layout.itemAt(index)
            if item.isEmpty():
                continue
            height = max(item.minimumSize().height(), item.sizeHint().height())
            if item.hasHeightForWidth():
                height = max(item.minimumSize().height(), item.heightForWidth(width))
            total += height
            rows += 1
        return total + layout.spacing() * max(0, rows - 1)

    def toggle(self):
        if self.isVisible():
            self.hide()
        elif time.monotonic() - self._hidden_at > 0.25:
            # A press on the anchor already closed the popup (Qt closes a
            # popup on any outside press); its click must not reopen it.
            self.show_below()

    def show_below(self):
        # Polish first: style-sheet sizes (combo heights, paddings) must be
        # known before measuring, or rows overlap on the first opening.
        self.ensurePolished()
        for index in range(self._layout.count()):
            widget = self._layout.itemAt(index).widget()
            # A nested frame (the AI service bar) was squeezed below its own
            # rows once wrapped entries made the menu height-for-width.
            if widget is not None and widget.layout() is not None and not widget.hasHeightForWidth():
                widget.setMinimumHeight(widget.minimumSizeHint().height())
        self.adjustSize()
        needed = self._needed_height()
        if needed > self.height():
            self.resize(self.width(), needed)
        point = self.anchor.mapToGlobal(QPoint(0, self.anchor.height() + 4))
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = min(max(area.left(), point.x()), area.right() - self.width())
            y = point.y()
            if y + self.height() > area.bottom():
                y = self.anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 4
            point = QPoint(x, max(area.top(), y))
        self.move(point)
        self.show()
        # The window theme reaches a popup when it first shows; measure again.
        for _pass in range(3):
            needed = self._needed_height()
            if needed <= self.height():
                break
            self.resize(self.width(), needed)
        self.raise_()


class FlowLayout(QLayout):
    """Wrapping row of small widgets (chips); items of a line share its vertical centre."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent); self._items = []; self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)
        self.invalidate()

    def insertWidget(self, index, widget):  # noqa: N802 - Qt-style API
        self.addWidget(widget)
        self._items.insert(max(0, min(int(index), len(self._items) - 1)), self._items.pop())
        self.invalidate()

    def count(self): return len(self._items)
    def itemAt(self, i): return self._items[i] if 0 <= i < len(self._items) else None  # noqa: N802
    def takeAt(self, i):
        if 0 <= i < len(self._items):
            item = self._items.pop(i)
            self.invalidate()
            return item
        return None
    def expandingDirections(self): return Qt.Orientation(0)  # noqa: N802
    def hasHeightForWidth(self): return True  # noqa: N802
    def invalidate(self):
        self._height_hint = None
        super().invalidate()

    def heightForWidth(self, width):
        cached = getattr(self, "_height_hint", None)
        if cached is None or cached[0] != width:
            cached = self._height_hint = (width, self._place(QRect(0, 0, width, 0), True))
        return cached[1]
    def setGeometry(self, rect): super().setGeometry(rect); self._place(rect, False)  # noqa: N802
    def sizeHint(self): return self.minimumSize()  # noqa: N802

    def minimumSize(self):  # noqa: N802
        size = QSize()
        for item in self._items: size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, rect, measure):
        """Wrap into lines; items of one line share its vertical centre."""
        lines, current, x = [], [], rect.x()
        for item in self._items:
            hint = item.sizeHint()
            if current and x + hint.width() > rect.right() + 1:
                lines.append(current); current, x = [], rect.x()
            current.append((item, hint)); x += hint.width() + self._spacing
        if current: lines.append(current)
        y = rect.y()
        for line in lines:
            height = max(hint.height() for _item, hint in line)
            x = rect.x()
            for item, hint in line:
                if not measure:
                    item.setGeometry(QRect(QPoint(x, y + (height - hint.height()) // 2), hint))
                x += hint.width() + self._spacing
            y += height + self._spacing
        return max(0, y - self._spacing - rect.y())
