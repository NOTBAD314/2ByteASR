"""Native completion controls sharing the current application theme."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QGridLayout, QLayout, QPushButton,
    QSizePolicy, QStyle, QStyleOptionComboBox, QStylePainter, QWidget)

from .i18n import current_language, translate
from .theme_manager import theme_key
from .themed_icons import themed_icon
from .ui_theme import theme_definition


class CompletionTaskSelector(QComboBox):
    """Elide the painted filename, keeping full selection and tooltip data."""

    def _elided_style_option(self):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        field = self.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                           QStyle.SubControl.SC_ComboBoxEditField, self)
        available = max(0, field.width() - 8)
        if not option.currentIcon.isNull():
            available = max(0, available - option.iconSize.width() - 4)
        option.currentText = self.fontMetrics().elidedText(option.currentText, Qt.TextElideMode.ElideMiddle, available)
        return option

    def paintEvent(self, event):
        if self.isEditable():
            return super().paintEvent(event)
        painter = QStylePainter(self)
        option = self._elided_style_option()
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


class CompletionActionCard(QPushButton):
    """A whole-card button; native keyboard and click semantics stay intact."""

    def __init__(self, title, description, icon_name, parent=None):
        super().__init__(title, parent)
        self.description = description
        self.icon_name = icon_name
        self.setObjectName("completionActionCard")
        self.setProperty("i18nText", title)
        self.setAccessibleDescription(description)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setFixedHeight(124)
        self.setMouseTracking(True)
        self.refresh_theme_palette()

    def sizeHint(self):
        return QSize(290, self.height())

    def minimumSizeHint(self):
        return QSize(230, self.height())

    def refresh_theme_palette(self):
        self._theme = theme_definition(theme_key())
        self._card_icon = themed_icon(self.icon_name, "on_accent", theme=self._theme)
        self.update()

    def paintEvent(self, event):
        theme = self._theme
        background = (theme.disabled if not self.isEnabled() else
                      theme.accent_pressed if self.isDown() else
                      theme.accent_hover if self.underMouse() else theme.accent)
        foreground = theme.text_muted if not self.isEnabled() else theme.text_on_accent
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 12, 12)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.focus), 2))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(5, 5, -5, -5), 9, 9)
        icon_rect = self.rect().adjusted(24, 25, 0, 0)
        icon_rect.setSize(QSize(30, 30))
        self._card_icon.paint(painter, icon_rect, mode=self._card_icon.Mode.Normal if self.isEnabled() else self._card_icon.Mode.Disabled)
        title_font = QFont(self.font())
        title_font.setPixelSize(20)
        title_font.setWeight(QFont.Weight.Bold)
        painter.setFont(title_font)
        painter.setPen(QColor(foreground))
        painter.drawText(self.rect().adjusted(66, 23, -20, -62), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        description_font = QFont(self.font())
        description_font.setPixelSize(13)
        painter.setFont(description_font)
        description = translate(self.description, current_language())
        painter.drawText(self.rect().adjusted(24, 69, -20, -18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, description)


class CompletionActionGrid(QWidget):
    """Equal cards in three columns, a readable vertical stack when narrow."""

    def __init__(self, cards, parent=None):
        super().__init__(parent)
        self.cards = tuple(cards)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.grid.setSpacing(12)
        self.columns = 0
        self._arrange(3)

    def _arrange(self, columns):
        if columns == self.columns:
            return
        while self.grid.count():
            self.grid.takeAt(0)
        for column in range(3):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)
        for index, card in enumerate(self.cards):
            self.grid.addWidget(card, index // columns, index % columns)
        self.columns = columns
        self.updateGeometry()

    def minimumSizeHint(self):
        # Parent scroll areas must be able to shrink us *before* resizeEvent
        # switches the grid. A three-column layout minimum would deadlock it.
        return QSize(230, 124)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(3 if self.width() >= 860 else 1)


class CompletionSecondaryBar(QWidget):
    """Keep the middle actions centered independently of either side's width."""

    def __init__(self, left, center, right, parent=None):
        super().__init__(parent)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        groups = []
        for layout in (left, center, right):
            group = QWidget(self)
            layout.setContentsMargins(0, 0, 0, 0)
            group.setLayout(layout)
            groups.append(group)
        self.left_group, self.center_group, self.right_group = groups
        self.wide = None
        self._arrange(False)

    def _arrange(self, wide):
        if wide == self.wide:
            return
        while self.grid.count():
            self.grid.takeAt(0)
        for column, stretch in enumerate((1, 0, 1)):
            self.grid.setColumnStretch(column, stretch)
        if wide:
            self.grid.addWidget(self.left_group, 0, 0)
            self.grid.addWidget(self.center_group, 0, 1, Qt.AlignmentFlag.AlignHCenter)
            self.grid.addWidget(self.right_group, 0, 2)
        else:
            self.grid.addWidget(self.left_group, 0, 0, 1, 3)
            self.grid.addWidget(self.center_group, 1, 0, 1, 3, Qt.AlignmentFlag.AlignHCenter)
            self.grid.addWidget(self.right_group, 2, 0, 1, 3)
        self.wide = wide
        self.updateGeometry()

    def minimumSizeHint(self):
        return QSize(0, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        side_width = max(self.left_group.sizeHint().width(), self.right_group.sizeHint().width())
        required = self.center_group.sizeHint().width() + 2 * side_width + 24
        self._arrange(self.width() >= max(1120, required))
