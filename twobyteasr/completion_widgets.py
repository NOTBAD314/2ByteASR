"""Native completion controls sharing the current application theme."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QGridLayout, QLayout, QPushButton,
    QSizePolicy, QStyle, QStyleOptionComboBox, QStylePainter, QWidget, QLabel)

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


class CompletionFilename(QLabel):
    """A single filename never sets the page minimum width."""
    def set_full_name(self, name):
        self._full_name = name
        self.setToolTip(name)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(getattr(self, '_full_name', ''),
            Qt.TextElideMode.ElideMiddle, max(0, self.width())))

    def minimumSizeHint(self):
        return QSize(0, self.fontMetrics().height())

    def sizeHint(self):
        return QSize(300, self.fontMetrics().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


class CompletionContent(QWidget):
    """Adapt vertical density to the actual viewport's logical space."""
    def bind_actions(self, layout, top_stretch, cards):
        self._action_layout = layout
        self._top_stretch = top_stretch
        self._action_cards = tuple(cards)
        self._adapt_density()

    def _adapt_density(self):
        if not hasattr(self, '_action_layout'):
            return
        compact = self.width() >= 960 and self.height() < 650
        height = 160 if compact else 190
        for card in self._action_cards:
            if card.height() != height:
                card.setFixedHeight(height)
        self._action_layout.setStretch(self._top_stretch, 0 if compact else 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adapt_density()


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
        self.setFixedHeight(190)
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

    def content_rects(self):
        compact = self.height() < 180
        return (
            QRectF(24, 18 if compact else 22, 28 if compact else 32, 28 if compact else 32),
            QRectF(24, 54 if compact else 65, self.width()-48, 50 if compact else 58),
            QRectF(24, 112 if compact else 130, self.width()-48, self.height()-(124 if compact else 143)),
        )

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
        icon_rect, title_rect, description_rect = self.content_rects()
        icon_rect = icon_rect.toRect()
        self._card_icon.paint(painter, icon_rect, mode=self._card_icon.Mode.Normal if self.isEnabled() else self._card_icon.Mode.Disabled)
        title_font = QFont(self.font())
        title_font.setPixelSize(20)
        title_font.setWeight(QFont.Weight.Bold)
        painter.setFont(title_font)
        painter.setPen(QColor(foreground))
        painter.drawText(title_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, self.text())
        description_font = QFont(self.font())
        description_font.setPixelSize(13)
        painter.setFont(description_font)
        description = translate(self.description, current_language())
        painter.drawText(description_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, description)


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
        return QSize(230, self.grid.sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(3 if self.width() >= 960 else 1)


class CompletionSecondaryGroup(QWidget):
    """One readable group below the cards, with wrapping at narrow widths."""
    def __init__(self, buttons, parent=None):
        super().__init__(parent)
        self.buttons = tuple(buttons)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._columns = 0
        for button in self.buttons:
            button.setMinimumHeight(40)
            button.setStyleSheet('font-size:14px; padding:8px 14px;')
        self._arrange(4)

    def _arrange(self, columns):
        if columns == self._columns:
            return
        while self.grid.count():
            self.grid.takeAt(0)
        for index, button in enumerate(self.buttons):
            if columns == 4:
                self.grid.addWidget(button, 0, index+1)
            else:
                self.grid.addWidget(button, index, 1, 1, 4, Qt.AlignmentFlag.AlignHCenter)
        for column in range(6):
            self.grid.setColumnStretch(column, 1 if column in (0, 5) else 0)
        self._columns = columns
        self.updateGeometry()

    def minimumSizeHint(self):
        return QSize(0, self.grid.minimumSize().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        required = sum(button.sizeHint().width() for button in self.buttons if not button.isHidden()) + 30
        self._arrange(4 if self.width() >= required else 1)
