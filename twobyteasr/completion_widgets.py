"""Native completion controls sharing the current application theme."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QGridLayout, QLayout, QPushButton,
    QSizePolicy, QStyle, QStyleOptionComboBox, QStylePainter, QWidget, QLabel, QToolButton)

from .i18n import current_language, translate
from .theme_manager import theme_key
from .themed_icons import themed_icon
from .ui_theme import theme_definition


COMPLETION_RADIUS_MAIN = 12
COMPLETION_RADIUS_SMALL = 8
COMPLETION_SECONDARY_GAP = 64
COMPLETION_SECONDARY_HORIZONTAL_GAP = 24
COMPLETION_SECONDARY_WIDTH = 272
COMPLETION_SECONDARY_HEIGHT = 50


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
    """Page-scoped surfaces and responsive spacing, without result semantics."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('completionContent')
        self.refresh_theme_palette()

    def refresh_theme_palette(self):
        t = theme_definition(theme_key())
        self.setStyleSheet(f"""
QFrame#resultSummaryCard {{ background:{t.surface}; border:1px solid {t.border}; border-radius:{COMPLETION_RADIUS_MAIN}px; }}
QTextEdit#resultFiles {{ background:{t.panel}; color:{t.text}; border:1px solid {t.border}; border-radius:{COMPLETION_RADIUS_MAIN}px; padding:12px; }}
QTextEdit#resultConsole {{ color:{t.text}; border:1px solid {t.border}; border-radius:{COMPLETION_RADIUS_MAIN}px; padding:12px; }}
QPushButton[completionRole="secondary"], QToolButton[completionRole="secondary"] {{
 background:{t.selected}; color:{t.text}; border:1px solid {t.border}; border-radius:{COMPLETION_RADIUS_SMALL}px;
 font-size:14px; font-weight:600; padding:10px 20px;
}}
QPushButton[completionRole="secondary"]:hover, QToolButton[completionRole="secondary"]:hover {{ background:{t.accent_soft}; border-color:{t.accent}; }}
QPushButton[completionRole="secondary"]:pressed, QToolButton[completionRole="secondary"]:pressed {{ background:{t.border}; }}
QPushButton[completionRole="secondary"]:focus, QToolButton[completionRole="secondary"]:focus {{ border:2px solid {t.focus}; }}
QPushButton[completionRole="secondary"]:disabled, QToolButton[completionRole="secondary"]:disabled {{ color:{t.text_muted}; }}
QToolButton[completionRole="chip"] {{ background:{t.selected}; color:{t.text}; border:1px solid {t.border}; border-radius:{COMPLETION_RADIUS_SMALL}px; font-size:13px; padding:4px 10px; }}
QToolButton[completionRole="chip"]:hover {{ background:{t.accent_soft}; border-color:{t.accent}; }}
QToolButton[completionRole="chip"]:focus {{ border-color:{t.focus}; }}
QComboBox[completionRole="secondary"] {{ border-radius:{COMPLETION_RADIUS_SMALL}px; }}
QMenu[completionRole="secondary"] {{ border-radius:{COMPLETION_RADIUS_SMALL}px; }}
QMenu[completionRole="secondary"]::item {{ border-radius:{COMPLETION_RADIUS_SMALL}px; }}
""")

    def bind_actions(self, layout, top_stretch, cards, *, viewport=None,
                     summary_layout=None, summary_copy=None):
        self._action_layout = layout
        self._top_stretch = top_stretch
        self._action_cards = tuple(cards)
        self._viewport = viewport
        self._summary_layout = summary_layout
        self._summary_copy = summary_copy
        if viewport is not None:
            viewport.installEventFilter(self)
        self._adapt_density()

    def _adapt_density(self):
        if not hasattr(self, '_action_layout'):
            return
        available = self._viewport.height() if self._viewport is not None else self.height()
        compact = self.width() >= 960 and available < 840
        height = 160 if compact else 190
        for card in self._action_cards:
            if card.height() != height:
                card.setFixedHeight(height)
        self._action_layout.setStretch(self._top_stretch, 4)
        if self._summary_layout is not None:
            tight = self.width() >= 960 and available < 680
            self._summary_layout.setContentsMargins(20, 8 if tight else 14, 20, 8 if tight else 14)
            self._summary_copy.setSpacing(3 if tight else 6)

    def eventFilter(self, watched, event):
        if watched is getattr(self, '_viewport', None) and event.type() == QEvent.Type.Resize:
            self._adapt_density()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adapt_density()


class CompletionAccordionHeader(QToolButton):
    """A full-width native toggle with its label and chevron at opposite ends."""
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setText(title)
        self.setCheckable(True)
        self.setArrowType(Qt.ArrowType.RightArrow)
        self.setProperty('completionRadius', COMPLETION_RADIUS_MAIN)
        self.setObjectName('completionAccordionHeader')
        self.setStyleSheet('font-size:14px; font-weight:600;')
        self.setFixedHeight(46)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.refresh_theme_palette()

    def sizeHint(self):
        return QSize(300, 46)

    def minimumSizeHint(self):
        return QSize(0, 46)

    def refresh_theme_palette(self):
        self._theme = theme_definition(theme_key())
        self.update()

    def content_rects(self):
        return (QRectF(20, 0, max(0, self.width()-76), self.height()),
                QRectF(self.width()-38, (self.height()-16)/2, 16, 16))

    def paintEvent(self, event):
        t = self._theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = t.selected if self.isDown() or self.isChecked() else t.surface_elevated if self.underMouse() else t.surface
        painter.setPen(QPen(QColor(t.focus if self.hasFocus() else t.border), 2 if self.hasFocus() else 1))
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), COMPLETION_RADIUS_MAIN, COMPLETION_RADIUS_MAIN)
        title, arrow = self.content_rects()
        font = QFont(self.font());font.setPixelSize(14);font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(t.text if self.isEnabled() else t.text_muted))
        painter.drawText(title, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        x, y = arrow.left(), arrow.top()
        points = ([(x+3,y+5),(x+8,y+10),(x+13,y+5)] if self.arrowType() == Qt.ArrowType.DownArrow
                  else [(x+5,y+3),(x+10,y+8),(x+5,y+13)])
        pen = QPen(QColor(t.text_secondary), 2);pen.setCapStyle(Qt.PenCapStyle.RoundCap);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([QPointF(px,py) for px,py in points]))


class CompletionActionCard(QPushButton):
    """A whole-card button; native keyboard and click semantics stay intact."""

    def __init__(self, title, description, icon_name, parent=None):
        super().__init__(title, parent)
        self.description = description
        self.icon_name = icon_name
        self.setObjectName("completionActionCard")
        self.setProperty("completionRadius", COMPLETION_RADIUS_MAIN)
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
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), COMPLETION_RADIUS_MAIN, COMPLETION_RADIUS_MAIN)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.focus), 2))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(5, 5, -5, -5), COMPLETION_RADIUS_MAIN-3, COMPLETION_RADIUS_MAIN-3)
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
    """Equal supporting controls in a centered, language-stable action grid."""
    def __init__(self, buttons, parent=None):
        super().__init__(parent)
        self.buttons = tuple(buttons)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(COMPLETION_SECONDARY_HORIZONTAL_GAP)
        self.grid.setVerticalSpacing(16)
        self.grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._columns = 0
        self._visible_signature = None
        self._arranging = False
        for button in self.buttons:
            button.setFixedSize(COMPLETION_SECONDARY_WIDTH, COMPLETION_SECONDARY_HEIGHT)
            button.setProperty('completionRole', 'secondary')
            button.setProperty('completionRadius', COMPLETION_RADIUS_SMALL)
            button.setStyleSheet('font-size:14px; padding:10px 20px;')
            self.grid.addWidget(button, 0, self.grid.count())
            button.installEventFilter(self)
        self._reflow()

    def _arrange(self, columns):
        visible = tuple(button for button in self.buttons if not button.isHidden())
        signature = tuple(self.buttons.index(button) for button in visible)
        if columns == self._columns and signature == self._visible_signature:
            return
        self._arranging = True
        try:
            while self.grid.count():
                self.grid.takeAt(0)
            for column in range(4):
                self.grid.setColumnStretch(column, 0)
                self.grid.setColumnMinimumWidth(column, 0)
            for index, button in enumerate(visible):
                self.grid.addWidget(button, index // columns, index % columns)
            self._columns = columns
            self._visible_signature = signature
        finally:
            self._arranging = False
        self.updateGeometry()

    def _reflow(self):
        if self._arranging:
            return
        visible = [button for button in self.buttons if not button.isHidden()]
        count = len(visible)
        # The usual three controls stay in three identical columns across
        # languages. A fourth retry control uses a balanced two-by-two grid.
        columns = 2 if count == 4 else max(1, count)
        required = columns * COMPLETION_SECONDARY_WIDTH + max(0, columns-1)*COMPLETION_SECONDARY_HORIZONTAL_GAP
        self._arrange(columns if self.width() >= required else 1)

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show) and hasattr(self, 'grid'):
            self._reflow()
        return result

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.FontChange):
            self._reflow()
        return super().eventFilter(watched, event)

    def minimumSizeHint(self):
        return QSize(0, self.grid.minimumSize().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow()
