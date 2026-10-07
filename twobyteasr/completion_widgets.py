"""Native completion controls sharing the current application theme."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QGridLayout, QLayout, QPushButton,
    QSizePolicy, QStyle, QStyleOptionComboBox, QStylePainter, QWidget, QLabel, QToolButton, QVBoxLayout)

from .i18n import current_language, translate
from .theme_manager import theme_key
from .themed_icons import themed_icon
from .ui_theme import theme_definition
from .ui_widgets import AnimatedButton
from .completion_summary import completion_translate


COMPLETION_RADIUS_MAIN = 12
COMPLETION_RADIUS_SMALL = 8
COMPLETION_SECONDARY_GAP = 16
COMPLETION_SECONDARY_HORIZONTAL_GAP = 18
COMPLETION_SECONDARY_WIDTH = 272
COMPLETION_SECONDARY_HEIGHT = 52
COMPLETION_MAIN_HEIGHT = 196
COMPLETION_MAX_WIDTH = 3400
COMPLETION_TOP_GAP = 28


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
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setTextFormat(Qt.TextFormat.PlainText)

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
QTextEdit#resultFiles, QTextEdit#resultConsole {{ background:transparent; color:{t.text}; border:0; border-radius:0; padding:18px; }}
QPushButton[completionRole="secondary"], QToolButton[completionRole="secondary"] {{
 background:{t.selected}; color:{t.text}; border:1px solid {t.border}; border-radius:{COMPLETION_RADIUS_SMALL}px;
 font-size:16px; font-weight:600; padding:10px 20px;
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

    def bind_actions(self, layout, cards, *, viewport=None,
                     summary_layout=None, summary_copy=None, page_layout=None, panels=(), action_grid=None):
        self._action_layout = layout
        self._action_cards = tuple(cards)
        self._viewport = viewport
        self._summary_layout = summary_layout
        self._summary_copy = summary_copy
        self._page_layout = page_layout
        self._panels = tuple(panels)
        self._action_grid = action_grid
        self._adapt_pending = False
        for panel in self._panels:
            panel.mode_changed.connect(self.request_adapt)
            panel.content_changed.connect(self.request_adapt)
        if viewport is not None:
            viewport.installEventFilter(self)
        self._adapt_width()

    def request_adapt(self):
        if not self._adapt_pending:
            self._adapt_pending = True
            QTimer.singleShot(0, self, self._adapt_width)

    def _adapt_width(self):
        self._adapt_pending = False
        if not hasattr(self, '_action_layout'):
            return
        if self._viewport is not None and self._page_layout is not None:
            # Width follows the actual scroll viewport. Short windows scroll;
            # they never shrink the font or cards to fit the viewport height.
            side = round(self._viewport.width() * .06)
            self._page_layout.setContentsMargins(side, COMPLETION_TOP_GAP, side, COMPLETION_TOP_GAP)
        if not self._panels or self._viewport is None:
            return
        height = self._viewport.height()
        compact = height < 760
        self._action_layout.setSpacing(8 if compact else 12)
        for index, panel in enumerate(self._panels):
            panel.set_summary_limit((2 if compact else 4) if index == 0 else (4 if compact else 6))
            panel.set_extra_height(0)
        if self._action_grid is not None:
            self._action_grid.set_height_allowance(0)
        self._action_layout.invalidate()
        self._action_layout.activate()
        margins = self._page_layout.contentsMargins()
        required = self._action_layout.sizeHint().height()
        available = max(0, height - margins.top() - margins.bottom())
        spare = max(0, available - required)
        default_summary = all(panel.mode == 'summary' and panel.visible_summary_rows() for panel in self._panels)
        if default_summary and not compact and spare:
            # Spread extra room among real rows first. There is no empty spacer,
            # tall one-line log shell or viewport-sized accent card.
            action_extra = min(24, round(spare * .16))
            if self._action_grid is not None:
                self._action_grid.set_height_allowance(action_extra)
            remaining = spare - action_extra
            row_counts = [max(1, len(panel.visible_summary_rows())) for panel in self._panels]
            total = sum(row_counts)
            for index, panel in enumerate(self._panels):
                extra = round(remaining * row_counts[index] / total)
                panel.set_extra_height(extra)
        self._action_layout.invalidate()
        self.setFixedHeight(self._action_layout.sizeHint().height())
        self.updateGeometry()

    def eventFilter(self, watched, event):
        if watched is getattr(self, '_viewport', None) and event.type() == QEvent.Type.Resize:
            self.request_adapt()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adapt_width()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(0)
        return hint


class CompletionAccordionHeader(QToolButton):
    """A full-width native toggle with its label and chevron at opposite ends."""
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setText(title)
        self.setCheckable(True)
        self.setArrowType(Qt.ArrowType.RightArrow)
        self.setProperty('completionRadius', COMPLETION_RADIUS_MAIN)
        self.setObjectName('completionAccordionHeader')
        self.setStyleSheet('font-size:15px; font-weight:600;')
        self.setFixedHeight(50)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.refresh_theme_palette()

    def sizeHint(self):
        return QSize(300, 50)

    def minimumSizeHint(self):
        return QSize(0, 50)

    def refresh_theme_palette(self):
        self._theme = theme_definition(theme_key())
        self.update()

    def content_rects(self):
        left = self._mode_rect().left()-12 if hasattr(self, 'mode') else self.width()-56
        return (QRectF(20, 0, max(0, left-20), self.height()),
                QRectF(self.width()-38, (self.height()-16)/2, 16, 16))

    def _mode_text(self):
        return completion_translate({'summary': '摘要 · 查看全部', 'full': '全部 · 返回摘要',
            'collapsed': '已收起 · 展开摘要'}[self.mode], current_language())

    def _mode_rect(self):
        font = QFont(self.font()); font.setPixelSize(13)
        width = QFontMetrics(font).horizontalAdvance(self._mode_text()) + 4
        collapse_width = QFontMetrics(font).horizontalAdvance(completion_translate('收起', current_language())) + 12
        right = self.width()-48-(collapse_width+8 if self.mode != 'collapsed' else 0)
        return QRectF(max(20, right-width), 0, width, self.height())

    def paintEvent(self, event):
        t = self._theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = t.selected if self.isDown() or self.isChecked() else t.surface_elevated if self.underMouse() else t.surface
        in_panel = isinstance(self.parentWidget(), CompletionInfoPanel)
        expanded = in_panel and getattr(self, 'mode', 'collapsed') != 'collapsed'
        painter.setPen(Qt.PenStyle.NoPen if in_panel else QPen(QColor(t.border), 1))
        painter.setBrush(QColor(fill))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, COMPLETION_RADIUS_MAIN, COMPLETION_RADIUS_MAIN)
        if expanded:
            path.addRect(QRectF(rect.left(), rect.bottom()-COMPLETION_RADIUS_MAIN,
                                rect.width(), COMPLETION_RADIUS_MAIN+1))
        painter.drawPath(path.simplified())
        if expanded:
            painter.setPen(QPen(QColor(t.border), 1))
            painter.drawLine(QPointF(20, self.height()-1), QPointF(self.width()-20, self.height()-1))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.focus), 2))
            painter.drawRoundedRect(rect.adjusted(3, 3, -3, -3), COMPLETION_RADIUS_MAIN-3, COMPLETION_RADIUS_MAIN-3)
        title, arrow = self.content_rects()
        font = QFont(self.font());font.setPixelSize(15);font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(t.text if self.isEnabled() else t.text_muted))
        painter.drawText(title, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        if hasattr(self, 'mode'):
            painter.setPen(QColor(t.text_secondary))
            small = QFont(self.font()); small.setPixelSize(13); painter.setFont(small)
            painter.drawText(self._mode_rect(),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                self._mode_text())
        x, y = arrow.left(), arrow.top()
        points = ([(x+3,y+5),(x+8,y+10),(x+13,y+5)] if self.arrowType() == Qt.ArrowType.DownArrow
                  else [(x+5,y+3),(x+10,y+8),(x+5,y+13)])
        pen = QPen(QColor(t.text_secondary), 2);pen.setCapStyle(Qt.PenCapStyle.RoundCap);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([QPointF(px,py) for px,py in points]))


class CompletionInfoPanel(QWidget):
    """Explicit summary, full technical detail and user-owned collapse modes."""
    mode_changed = Signal()
    content_changed = Signal()

    def __init__(self, header, detail, parent=None):
        super().__init__(parent)
        self.header, self.detail = header, detail
        self.mode = 'summary'
        self._summary_limit = 6
        self._extra_height = 0
        self._rows = []
        self.setObjectName('completionInfoPanel')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(1, 1, 1, 1)
        self.layout_box.setSpacing(0)
        self.layout_box.addWidget(header)
        self.summary = QWidget()
        self.summary.setObjectName('completionInfoSummary')
        self.summary_box = QVBoxLayout(self.summary)
        self.summary_box.setContentsMargins(18, 16, 18, 18)
        self.summary_box.setSpacing(5)
        self.layout_box.addWidget(self.summary)
        self.layout_box.addWidget(detail)
        detail.setMinimumHeight(170)
        detail.setFixedHeight(210)
        self.collapse_button = QToolButton(header)
        self.collapse_button.setText(completion_translate('收起', current_language()))
        self.collapse_button.setProperty('i18nText', '收起')
        self.collapse_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_button.setStyleSheet('border:none; background:transparent; font-size:13px; padding:4px;')
        self.collapse_button.clicked.connect(lambda: self.set_mode('collapsed'))
        header.installEventFilter(self)
        header.clicked.connect(self._header_clicked)
        header.toggled.connect(self._header_toggled)
        self._apply_mode()

    def paintEvent(self, event):
        theme = theme_definition(theme_key())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(theme.surface))
        painter.setPen(QPen(QColor(theme.border), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5),
                                COMPLETION_RADIUS_MAIN, COMPLETION_RADIUS_MAIN)

    def _header_clicked(self):
        if self.mode == 'collapsed':
            self.set_mode('summary')

    def _header_toggled(self, checked):
        if self.mode != 'collapsed':
            self.set_mode('full' if checked else 'summary')

    def eventFilter(self, watched, event):
        if watched is self.header and event.type() == QEvent.Type.Resize:
            self._place_collapse()
        return super().eventFilter(watched, event)

    def _place_collapse(self):
        width = self.collapse_button.fontMetrics().horizontalAdvance(self.collapse_button.text()) + 12
        self.collapse_button.setGeometry(max(0, self.header.width()-48-width), 9, width, 32)

    def set_mode(self, mode):
        if mode not in {'summary', 'full', 'collapsed'}:
            raise ValueError(mode)
        if self.mode == mode:
            return
        self.mode = mode
        self._apply_mode()
        self.mode_changed.emit()

    def _apply_mode(self):
        self.header.mode = self.mode
        self.header.blockSignals(True)
        self.header.setChecked(self.mode == 'full')
        self.header.blockSignals(False)
        self.header.setArrowType(Qt.ArrowType.RightArrow if self.mode == 'collapsed' else Qt.ArrowType.DownArrow)
        self.collapse_button.setText(completion_translate('收起', current_language()))
        self._place_collapse()
        self.header.setAccessibleDescription(completion_translate({'summary': '摘要 · 查看全部', 'full': '全部 · 返回摘要', 'collapsed': '已收起 · 展开摘要'}[self.mode], current_language()))
        self.collapse_button.setVisible(self.mode != 'collapsed')
        self.summary.setVisible(self.mode == 'summary')
        self.detail.setVisible(self.mode == 'full')
        self._refresh_rows()
        self.header.update()
        self.update()
        self.updateGeometry()

    def set_summary_lines(self, lines):
        for row in self._rows:
            self.summary_box.removeWidget(row)
            row.deleteLater()
        self._rows = []
        for text in lines:
            row = CompletionFilename()
            row.setStyleSheet('font-size:14px;')
            row.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row.set_full_name(str(text))
            self.summary_box.addWidget(row)
            self._rows.append(row)
        self._refresh_rows()
        self._apply_mode()
        self.content_changed.emit()

    def set_summary_limit(self, count):
        if count != self._summary_limit:
            self._summary_limit = count
            self._refresh_rows()

    def visible_summary_rows(self):
        return self._rows[:self._summary_limit]

    def set_extra_height(self, height):
        self._extra_height = max(0, min(int(height), self.max_extra_height()))
        self._refresh_rows()

    def max_extra_height(self):
        # A very large controlled-DPI desktop is not permission to turn ten
        # actual lines into metres of blank list rows. Keep the row cadence
        # tied to its real font; unsupported excess viewport stays unfilled.
        return sum(round(row.fontMetrics().height() * 1.5) for row in self.visible_summary_rows())

    def _refresh_rows(self):
        visible = self.visible_summary_rows()
        count = max(1, len(visible))
        for index, row in enumerate(self._rows):
            row.setVisible(index < self._summary_limit)
            row.setFixedHeight(row.fontMetrics().height() + 3 + self._extra_height // count
                + (1 if index < self._extra_height % count else 0))
        margins = self.summary_box.contentsMargins()
        height = margins.top() + margins.bottom() + sum(row.height() for row in visible)
        height += max(0, len(visible)-1) * self.summary_box.spacing()
        self.summary.setFixedHeight(height)
        self.setFixedHeight(2 + self.header.height() + (height if self.mode == 'summary' else self.detail.height() if self.mode == 'full' else 0))
        self.updateGeometry()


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
        self.setFixedHeight(COMPLETION_MAIN_HEIGHT)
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

    def title_font(self):
        font = QFont(self.font())
        font.setPixelSize(30)
        font.setWeight(QFont.Weight.Bold)
        return font

    def description_font(self):
        font = QFont(self.font())
        font.setPixelSize(16)
        return font

    def _text_heights(self, width):
        available = max(1, int(width) - 48)
        flags = Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap
        title_metrics = QFontMetrics(self.title_font())
        description_metrics = QFontMetrics(self.description_font())
        title = title_metrics.boundingRect(QRect(0, 0, available, 10000), flags, self.text()).height()
        description = description_metrics.boundingRect(QRect(0, 0, available, 10000), flags,
            translate(self.description, self.copy_language())).height()
        return max(title_metrics.height(), title), max(description_metrics.height(), description)

    def copy_language(self):
        source = self.property('i18nText') or self.text()
        return next((language for language in (current_language(), 'zh', 'en', 'ja')
                     if translate(source, language) == self.text()), current_language())

    def desired_height(self, width):
        title, description = self._text_heights(width)
        if getattr(self, '_slots_width', None) == width:
            title, description = self._content_slots
        return max(COMPLETION_MAIN_HEIGHT, 48 + 36 + 14 + title + 10 + description)

    def content_rects(self):
        title_height, description_height = getattr(self, '_content_slots', self._text_heights(self.width()))
        group_height = 36 + 14 + title_height + 10 + description_height
        top = (self.height()-group_height)/2
        title_top = top + 36 + 14
        description_top = title_top + title_height + 10
        return (
            QRectF((self.width()-36)/2, top, 36, 36),
            QRectF(24, title_top, max(0, self.width()-48), title_height),
            QRectF(24, description_top, max(0, self.width()-48), description_height),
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
        painter.setFont(self.title_font())
        painter.setPen(QColor(foreground))
        painter.drawText(title_rect,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, self.text())
        painter.setFont(self.description_font())
        description = translate(self.description, self.copy_language())
        painter.drawText(description_rect,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, description)


class CompletionMoreButton(QToolButton):
    """Native popup activation with a vertically centered disclosure arrow."""
    def content_rects(self):
        return (QRectF(20, 0, max(0, self.width()-64), self.height()),
                QRectF(self.width()-34, (self.height()-16)/2, 16, 16))

    def paintEvent(self, event):
        theme = theme_definition(theme_key())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.focus if self.hasFocus() else theme.border), 2 if self.hasFocus() else 1))
        painter.setBrush(QColor(theme.accent_soft if self.underMouse() else theme.selected))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), COMPLETION_RADIUS_SMALL, COMPLETION_RADIUS_SMALL)
        title, arrow = self.content_rects()
        font = QFont(self.font()); font.setPixelSize(16); font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(theme.text if self.isEnabled() else theme.text_muted))
        painter.drawText(title, Qt.AlignmentFlag.AlignCenter, self.text())
        x, y = arrow.left(), arrow.top()
        pen = QPen(QColor(theme.text_secondary), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([QPointF(x+3, y+5), QPointF(x+8, y+10), QPointF(x+13, y+5)]))


class CompletionSecondaryButton(AnimatedButton):
    """A local preferred height survives native theme/translation minima.

    Short completion windows scroll instead of compressing native supporting
    buttons to their platform's smaller default size hint.
    """
    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(max(COMPLETION_SECONDARY_HEIGHT, hint.height(), self.fontMetrics().height()+22))
        return hint

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setHeight(self.sizeHint().height())
        return hint


class CompletionActionGrid(QWidget):
    """Main and supporting actions share one equal-column responsive grid."""

    def __init__(self, cards, parent=None):
        super().__init__(parent)
        self.cards = tuple(cards)
        self.buttons = ()
        self.secondary_actions = ()
        self.retry_button = None
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.grid.setHorizontalSpacing(COMPLETION_SECONDARY_HORIZONTAL_GAP)
        self.grid.setVerticalSpacing(COMPLETION_SECONDARY_GAP)
        self.columns = 0
        self._height_allowance = 0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._arrange(3)

    @property
    def _columns(self):
        return self.columns

    def set_secondary_actions(self, buttons, *, retry_button=None):
        self.secondary_actions = tuple(buttons)
        self.retry_button = retry_button
        self.buttons = ((retry_button,) if retry_button is not None else ()) + self.secondary_actions
        for button in self.buttons:
            button.setFixedHeight(COMPLETION_SECONDARY_HEIGHT)
            button.setMinimumWidth(0)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setProperty('completionRole', 'secondary')
            button.setProperty('completionRadius', COMPLETION_RADIUS_SMALL)
            button.setStyleSheet('font-size:16px; padding:10px 20px;')
        columns = self.columns
        self.columns = 0
        self._arrange(columns)

    def _arrange(self, columns):
        if columns == self.columns:
            return
        while self.grid.count():
            self.grid.takeAt(0)
        for column in range(3):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)
        for index, card in enumerate(self.cards):
            self.grid.addWidget(card, index // columns, index % columns)
        secondary_row = (len(self.cards) + columns - 1) // columns
        for index, button in enumerate(self.secondary_actions):
            self.grid.addWidget(button, secondary_row + index // columns, index % columns)
        if self.retry_button is not None:
            retry_row = secondary_row + (len(self.secondary_actions) + columns - 1) // columns
            self.grid.addWidget(self.retry_button, retry_row, 0, 1, columns)
        self.columns = columns
        self._refresh_card_heights()
        self.updateGeometry()

    def _refresh_card_heights(self):
        if not self.columns:
            return
        width = (self.width() - (self.columns-1)*self.grid.horizontalSpacing()) // self.columns
        measured = [card._text_heights(width) for card in self.cards]
        slots = (max(item[0] for item in measured), max(item[1] for item in measured))
        height = max(COMPLETION_MAIN_HEIGHT, 48 + 36 + 14 + slots[0] + 10 + slots[1]) + self._height_allowance
        for card in self.cards:
            card._content_slots = slots
            card._slots_width = width
            card.update()
            if card.height() != height:
                card.setFixedHeight(height)

    def set_height_allowance(self, pixels):
        pixels = max(0, min(24, int(pixels)))
        if pixels != self._height_allowance:
            self._height_allowance = pixels
            self._refresh_card_heights()
            self.updateGeometry()

    def _reflow(self):
        minimum = max((max(308, button.minimumWidth(), button.fontMetrics().horizontalAdvance(button.text())
            + (64 if isinstance(button, CompletionMoreButton) else 40)) for button in self.secondary_actions), default=308)
        self._arrange(3 if self.width() >= minimum*3+2*self.grid.horizontalSpacing() else 1)
        self._refresh_card_heights()

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.FontChange, QEvent.Type.Show) and hasattr(self, 'grid'):
            self._reflow()
        return result

    def minimumSizeHint(self):
        # Parent scroll areas must be able to shrink us *before* resizeEvent
        # switches the grid. A three-column layout minimum would deadlock it.
        return QSize(230, self.grid.sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._reflow()


class CompletionSecondaryGroup(QWidget):
    """Standalone compatibility group using the same responsive column tokens."""
    def __init__(self, buttons, parent=None):
        super().__init__(parent)
        self.buttons = tuple(buttons)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(COMPLETION_SECONDARY_HORIZONTAL_GAP)
        self.grid.setVerticalSpacing(16)
        self.grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self._columns = 0
        self._visible_signature = None
        self._arranging = False
        for button in self.buttons:
            button.setFixedHeight(COMPLETION_SECONDARY_HEIGHT)
            button.setMinimumWidth(0)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setProperty('completionRole', 'secondary')
            button.setProperty('completionRadius', COMPLETION_RADIUS_SMALL)
            button.setStyleSheet('font-size:16px; padding:10px 20px;')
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
                self.grid.setColumnStretch(column, 1 if column < columns else 0)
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
        # CompletionPage uses CompletionActionGrid for both action rows.
        self._arrange(3 if self.width() >= 960 else 1)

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
