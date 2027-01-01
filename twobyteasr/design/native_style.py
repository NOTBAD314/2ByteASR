"""Opt-in native Qt controls. One Fusion proxy for the application's lifetime.

The proxy owns the paint and size tokens. Fusion still owns text layout, input,
accessibility and hit regions. The application palette supplies inherited ink
to widgets that paint themselves. Component-local styles remain local.
"""
from __future__ import annotations

from functools import lru_cache
from types import SimpleNamespace
from weakref import WeakSet

from shiboken6 import isValid

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QAbstractSpinBox, QComboBox, QFrame, QGroupBox,
    QLabel, QLineEdit, QMenu, QPlainTextEdit, QProgressBar, QProxyStyle, QPushButton,
    QScrollArea, QStackedWidget, QStyle, QStyleOptionButton, QTabBar, QTextEdit, QWidget,
)

from .control_tokens import METRICS, control_tokens
from .soft_qss import soft_tokens, tile_tokens
from .tray_colours import tray_colours
from .typography import heavy_font, playful_font
from .ui_theme import contrast_ratio

CE = QStyle.ControlElement
CT = QStyle.ContentsType
CC = QStyle.ComplexControl
PE = QStyle.PrimitiveElement
PM = QStyle.PixelMetric
SC = QStyle.SubControl
S = QStyle.StateFlag
Role = QPalette.ColorRole
AA = QPainter.RenderHint.Antialiasing
PRIMARY = frozenset(('primary', 'studioPrimary', 'studioPrimaryButton', 'studioEntryPrimary', 'hubPrimary',
                     'projectCardOpen', 'reviewEntryButton', 'cueStepNext'))
PANELS = frozenset(('settingTile', 'accordion', 'workflow', 'modalFooter', 'smartSourceCard',
                    'studioToolbar', 'studioFooter', 'contextPanel', 'cueListPanel', 'softCard', 'cueFilterTrack',
                    'cueStepper', 'cueLayerTrack', 'softCaptionField', 'softSegmented', 'studioToolTrack'))
STUDIO_SIZES = {'cueStepPrevious': (40, 33), 'cueStepNext': (40, 33), 'cueAiButton': (44, 32),
                'studioSubtitleTasks': (44, 32), 'cueMeterButton': (34, 34), 'cueFilterButton': (34, 34)}
STUDIO_TEXT = {'cueLayerChip': 12, 'filterChip': 13, 'cueStepPrevious': 20, 'cueStepNext': 20,
               'bulkReviewButton': 12, 'reviewEntryButton': 13, 'studioButton': 13, 'cueSearch': 13}
SEGMENTS = frozenset(('cueLayerChip', 'filterChip'))
CHROME = frozenset(('windowControl', 'windowControlClose'))
LABELS = {'brand': 11, 'headerSubtitle': 32, 'contentHeroTitle': 24, 'sectionTitle': 14,
          'settingTileTitle': 16, 'settingTileSummary': 13, 'smartDialogTitle': 18, 'headerStatus': 13,
          'studioFilename': 15, 'studioSaveState': 12, 'bulkReviewNote': 12, 'styleScopeSummary': 12,
          'softCaption': 12, 'softCardTitle': 14, 'softCardSummary': 12}


@lru_cache(maxsize=512)
def _color(value):
    return QColor(value)


def _colors(tokens):
    return SimpleNamespace(**{key: _color(value) for key, value in vars(tokens).items()
                              if isinstance(value, str) and value.startswith('#')})


def _box(painter, rect, fill, edge=None, radius=7, width=1):
    painter.setRenderHint(AA)
    painter.setBrush(fill)
    painter.setPen(QPen(edge, width) if edge else Qt.NoPen)
    inset = width / 2 if edge else 0
    painter.drawRoundedRect(QRectF(rect).adjusted(inset, inset, -inset, -inset), radius, radius)


def _mark(painter, center, color, points):
    painter.setRenderHint(AA)
    painter.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPolyline(QPolygonF([QPointF(center.x() + x, center.y() + y) for x, y in points]))


def _switch(widget):
    return widget is not None and (widget.objectName() in ('switch', 'styleSwitch')
                                    or widget.property('softSwitch') is True)


class _LabelInk(QObject):
    """A label with semantic ink exposes that ink through WindowText too."""

    names = {'brand': 'accent', 'headerStatus': 'success', 'muted': 'text_muted',
             'pageSubtitle': 'text_secondary', 'settingTileSummary': 'text_muted',
             'windowChromeTitle': 'text_muted', 'homeAiIcon': 'accent', 'styleScopeSummary': 'text_secondary',
             'softCaption': 'text_secondary', 'studioSaveState': 'text_muted'}

    def apply(self, widget):
        name = widget.objectName()
        if name not in self.names or widget.styleSheet():
            return
        color = getattr(self.parent().t, self.names[name])
        role = Role.Window if name == 'homeAiIcon' else Role.WindowText
        palette = widget.palette()
        if palette.color(QPalette.Active, role) != color:
            palette.setColor(QPalette.Active, role, color)
            palette.setColor(QPalette.Inactive, role, color)
            widget.setPalette(palette)
        if role == Role.Window:
            widget.setAutoFillBackground(True)

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind == QEvent.Show or (kind == QEvent.PaletteChange and widget.isVisible()):
            self.apply(widget)
        return False


class NativeStyle(QProxyStyle):
    """Leave native controls in place, including every existing signal connection."""

    def __init__(self, theme):
        super().__init__('Fusion')
        self.studios = WeakSet()
        self.shell = WeakSet()
        self.page_shells = WeakSet()
        self.deferred = WeakSet()
        self.labels = _LabelInk(self)
        self.retheme(theme)

    def retheme(self, theme):
        tokens = control_tokens(theme)
        self.t = _colors(theme)
        self.t.on = _color(theme.text_on_accent)
        self.t.warning_ink = _color(max((theme.surface, theme.text, '#ffffff', '#1d1b18'),
                                        key=lambda ink: contrast_ratio(ink, theme.warning)))
        self.t.hover = _color(theme.control_border_hover)
        self.c = _colors(tokens)
        self.popup = _colors(tokens.popup)
        self.tray = _colors(tray_colours(theme))
        self.tile = _colors(tile_tokens(theme))
        self.soft = _colors(soft_tokens(theme))

    @staticmethod
    def _page_container(widget):
        if widget.objectName() == 'accordion' and type(widget).__name__ == 'CollapsibleFrame':
            return True
        if type(widget) not in (QWidget, QScrollArea):
            return False
        parent = widget.parentWidget()
        return parent is not None and (isinstance(parent, QStackedWidget) or parent.isWindow())

    def defer_inactive(self, mask):
        """Stop Qt's recursive palette propagation at hidden neutral pages.

        Only use the application's own palette-inheriting containers.
        Their owner must not assign a local palette while deferred. A new
        child, a move to another owner or the first Show ends this lease.
        """
        for page in tuple(self.page_shells):
            if (not isValid(page) or not page.isHidden() or page.isWindow()
                    or not self._page_container(page) or not page.window().__dict__.get('_theme_scope_owner')
                    or page.testAttribute(Qt.WA_SetPalette) or page.styleSheet()):
                continue
            palette = page.palette()
            if palette.resolveMask():
                continue
            palette.setResolveMask(mask)
            page._w9_inherited_palette = palette
            self.deferred.add(page)
            page.setPalette(palette)

    def restore_inheritance(self, widget):
        for page in tuple(self.deferred):
            if not isValid(page):
                self.deferred.discard(page)
            elif page is widget or page.isVisible() or page.isAncestorOf(widget):
                self.deferred.discard(page)
                before = page.__dict__.pop('_w9_inherited_palette', None)
                current = page.palette()
                if before is None or current.resolveMask() & before.resolveMask() != before.resolveMask():
                    continue  # a new local palette replaced ours
                local = QPalette()
                if current != before or current.resolveMask() != before.resolveMask():
                    # A caller may have copied page.palette() and set just one
                    # role. Return the rest to inheritance on that copy too.
                    for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
                        for role in Role:
                            if role in (Role.NoRole, Role.NColorRoles) or not current.isBrushSet(group, role):
                                continue
                            value = current.brush(group, role)
                            if not before.isBrushSet(group, role) or value != before.brush(group, role):
                                local.setBrush(group, role, value)
                page.setPalette(local)

    def prepare(self, widget):
        """Run on Polish, not on every switch. Never replace a component's custom face."""
        name = widget.objectName()
        if self._page_container(widget):
            self.page_shells.add(widget)
        # The header fills every pixel in HeaderBar.paintEvent. The content
        # host owns the window ground (the picture hook paints above it).
        # Give Qt exact opaque boundaries so a parent repaint doesn't redraw
        # the header and action bar again after their own update.
        if name == 'appHeader' and type(widget).__name__ == 'HeaderBar':
            widget.setAttribute(Qt.WA_OpaquePaintEvent)
            self.shell.add(widget)
        elif name == 'appContent':
            widget.setAutoFillBackground(True)
            self.shell.add(widget)
        if isinstance(widget, QScrollArea) and not name:
            widget.setFrameShape(QFrame.NoFrame)
        if name in CHROME and isinstance(widget, QPushButton):
            widget.setMinimumSize(38, 30)
        elif name == 'headerLanguage' and isinstance(widget, QComboBox):
            widget.setMaximumHeight(38)
        elif name == 'styleScopeSummary' and isinstance(widget, QLabel):
            widget.setContentsMargins(10, 0, 0, 0)
        if (name in PANELS or name == 'contentRule' or
                isinstance(widget, QFrame) and (widget.property('softCard') or widget.property('styleTile'))):
            widget.setAttribute(Qt.WA_StyledBackground)
        if isinstance(widget, (QAbstractButton, QComboBox, QLineEdit)):
            widget.setAttribute(Qt.WA_Hover)
        if name in self.labels.names and isinstance(widget, QLabel) and not widget.testAttribute(Qt.WA_SetPalette):
            self.labels.apply(widget)
            widget.installEventFilter(self.labels)
        if widget.testAttribute(Qt.WA_SetFont) or widget.styleSheet():
            return
        if name in LABELS and isinstance(widget, QLabel):
            font = widget.font()
            if name == 'headerSubtitle':
                font = playful_font(font)
                font.setWeight(QFont.ExtraBold)
                font.setLetterSpacing(QFont.AbsoluteSpacing, 1)
            elif name not in ('settingTileSummary', 'studioSaveState', 'bulkReviewNote', 'styleScopeSummary'):
                heavy_font(font)
            if name == 'brand':
                font.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)
            parent = widget.parentWidget()
            list_title = name == 'sectionTitle' and parent and parent.objectName() == 'cueListContent'
            font.setPixelSize(20 if list_title else LABELS[name])
            widget.setFont(font)
        elif name in STUDIO_TEXT:
            font = widget.font()
            if name not in ('cueLayerChip', 'cueSearch'):
                heavy_font(font)
            font.setPixelSize(STUDIO_TEXT[name])
            widget.setFont(font)
        elif name in PRIMARY and isinstance(widget, QPushButton):
            widget.setFont(heavy_font(widget.font()))

    def bind_scope(self, widget):
        # Studio has its own scale; never inherit Home's Ctrl+wheel zoom.
        if widget.objectName() == 'subtitleStudio':
            self.studios.add(widget)
            if not widget.testAttribute(Qt.WA_SetFont):
                font = widget.font()
                font.setPixelSize(13)
                widget.setFont(font)

    @staticmethod
    def inherited_font(widget):
        # Scale inherited text on visible controls. Changing the main window
        # font propagates FontChange into every hidden page, including Studio.
        if not isinstance(widget, (QLabel, QAbstractButton, QAbstractSpinBox, QAbstractItemView, QComboBox,
                                   QLineEdit, QTextEdit, QPlainTextEdit, QGroupBox, QMenu, QTabBar, QProgressBar)):
            return False
        if widget.property('uiZoomOwnSize') or widget.styleSheet():
            return False
        parent = None if widget.isWindow() else widget.parentWidget()
        while parent is not None:
            if parent.testAttribute(Qt.WA_SetFont):
                return False  # already inherited its owner's scaled size
            if parent.isWindow():
                break
            parent = parent.parentWidget()
        return True

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == PM.PM_TabBarTabHSpace and isinstance(widget, QTabBar):
            owner = widget.parentWidget()
            if owner and owner.objectName() == 'studioSourceTabs':
                return 12  # leave room for four tabs and the pane menu at 275 px
        if metric == PM.PM_DefaultFrameWidth and isinstance(widget, QLineEdit):
            return 4
        if metric == PM.PM_IndicatorWidth:
            return 34 if _switch(widget) else 18
        if metric == PM.PM_IndicatorHeight:
            return 18
        if metric == PM.PM_ScrollBarExtent:
            return 12
        if metric == PM.PM_MenuPanelWidth:
            return METRICS.menu_padding
        return super().pixelMetric(metric, option, widget)

    def sizeFromContents(self, kind, option, size, widget=None):
        result = super().sizeFromContents(kind, option, size, widget)
        name = widget.objectName() if widget else ''
        if kind in (CT.CT_PushButton, CT.CT_ToolButton) and name in STUDIO_SIZES:
            return QSize(*STUDIO_SIZES[name])
        if kind == CT.CT_PushButton:
            if name in CHROME:
                return QSize(38, 30)
            # Fusion's default text button has an 80 px floor. The three
            # segments and two arrow buttons must fit a narrow subtitle pane.
            inset = 18 if name in SEGMENTS or name == 'bulkReviewButton' else 24
            height = 26 if name in ('cueLayerChip', 'bulkReviewButton') else 28 if name == 'filterChip' else 32
            return QSize(size.width() + inset, max(height, option.fontMetrics.height() + 6))
        if kind in (CT.CT_ComboBox, CT.CT_LineEdit, CT.CT_SpinBox) and widget and widget.property('fieldWidth') == 'caption':
            return QSize(result.width(), max(20, option.fontMetrics.height()))
        if kind == CT.CT_TabBarTab:
            result.setHeight(max(result.height(), option.fontMetrics.height() + 10))
        elif kind in (CT.CT_ComboBox, CT.CT_LineEdit, CT.CT_SpinBox):
            result.setHeight(max(result.height(), option.fontMetrics.height() + 12))
            result.setWidth(result.width() + 12)
        elif kind == CT.CT_MenuItem and option.text:
            result.setHeight(max(result.height(), METRICS.row))
            result.setWidth(result.width() + METRICS.menu_padding * 2)
        return result

    def _field(self, painter, rect, state):
        edge = self.t.hover if state & S.State_MouseOver else self.c.field_edge
        focus = bool(state & S.State_HasFocus)
        _box(painter, rect, self.c.field if state & S.State_Enabled else self.t.panel,
             self.t.focus if focus else edge, width=2 if focus else 1)

    def _check(self, painter, option, widget):
        rect, state = QRectF(option.rect), option.state
        enabled, on = state & S.State_Enabled, state & (S.State_On | S.State_NoChange)
        fill = self.t.accent if on else self.c.field
        edge = self.t.accent if on or state & S.State_MouseOver else self.c.field_edge
        if not enabled:
            fill, edge = (self.t.border_strong if on else self.t.panel), self.t.border
        if _switch(widget):
            _box(painter, rect, fill, edge, rect.height() / 2)
            left = bool(on) == (option.direction == Qt.RightToLeft)
            x = rect.left() + rect.height() / 2 if left else rect.right() - rect.height() / 2
            painter.setPen(Qt.NoPen)
            painter.setBrush(self.t.on if on and enabled else self.t.text_muted)
            r = max(1, rect.height() / 2 - 3)
            painter.drawEllipse(QPointF(x, rect.center().y()), r, r)
        else:
            _box(painter, rect, fill, edge, 4)
            if on:
                points = ((-4, 0), (4, 0)) if state & S.State_NoChange else ((-5, 0), (-1, 4), (5, -4))
                _mark(painter, rect.center(), self.t.on if enabled else self.t.text, points)

    def _panel(self, painter, rect, widget):
        name = widget.objectName()
        if name == 'cueListPanel':
            painter.fillRect(rect, self.tray.ground)
        elif name == 'studioToolbar':
            painter.fillRect(rect, self.t.app_background)
        elif name == 'contextPanel':
            painter.fillRect(rect, self.t.panel)
        elif name == 'studioToolTrack':
            _box(painter, rect, self.tray.capsule, radius=10)
        elif name in ('cueFilterTrack', 'cueLayerTrack', 'cueStepper'):
            _box(painter, rect, self.tray.capsule, self.tray.capsule_line, 16 if name == 'cueStepper' else 10)
        elif name in ('softCaptionField', 'softSegmented') or widget.property('softCard') or widget.property('styleTile'):
            fill = self.tile.plate_off if widget.property('off') else self.tile.plate
            _box(painter, rect, fill, self.t.accent if widget.property('focused') else None, 12)
        elif name in PANELS:
            chosen = widget.property('checked') or widget.property('selected')
            _box(painter, rect, self.t.selected if chosen else self.t.surface,
                 self.t.accent if chosen else self.t.border, 14)
        elif name == 'contentRule':
            painter.fillRect(rect, self.t.border)

    def drawPrimitive(self, element, option, painter, widget=None):
        rect, state = option.rect, option.state
        painter.save()
        try:
            if element == PE.PE_IndicatorCheckBox:
                self._check(painter, option, widget)
            elif element in (PE.PE_PanelLineEdit, PE.PE_FrameLineEdit):
                if widget is None or not isinstance(widget.parentWidget(), (QComboBox, QAbstractSpinBox)):
                    self._field(painter, rect, state)
            elif element == PE.PE_Frame and isinstance(widget, (QTextEdit, QPlainTextEdit)):
                self._field(painter, rect, state)
            elif element == PE.PE_FrameGroupBox:
                _box(painter, rect, self.t.panel, self.t.border, 8)
            elif element == PE.PE_PanelMenu:
                _box(painter, rect, self.popup.sheet, self.popup.edge, METRICS.menu_radius)
            elif element == PE.PE_FrameMenu:
                return  # PE_PanelMenu includes its border.
            elif element == PE.PE_PanelButtonTool:
                if state & (S.State_MouseOver | S.State_Sunken | S.State_On | S.State_Raised):
                    self._button(painter, option, widget)
            elif element == PE.PE_Widget and widget:
                self._panel(painter, rect, widget)
            else:
                super().drawPrimitive(element, option, painter, widget)
        finally:
            painter.restore()

    def _button(self, painter, option, widget):
        state = option.state
        role = (widget.property('buttonRole') or widget.property('softRole')) if widget else None
        name = widget.objectName() if widget else ''
        primary = role == 'primary' or name in PRIMARY or (widget and widget.property('emphasis') == 'accent')
        focus, hover = state & S.State_HasFocus, state & S.State_MouseOver
        down, chosen = state & S.State_Sunken, state & S.State_On
        if not state & S.State_Enabled:
            fill, edge, ink = self.t.panel, self.t.border, self.c.disabled
        elif primary or (chosen and name == 'filterChip'):
            fill = self.t.accent_pressed if down else self.t.accent_hover if hover else self.t.accent
            edge, ink = fill, self.t.on
        elif name == 'bulkReviewButton':
            fill, edge, ink = self.t.warning, self.t.warning, self.t.warning_ink
        elif chosen:
            fill, edge, ink = self.t.selected, self.t.accent, self.t.text
        elif name in SEGMENTS and not (down or hover or focus):
            return self.t.text
        elif widget and widget.parentWidget() and widget.parentWidget().objectName() == 'studioToolTrack':
            if not (down or hover or focus):
                return self.t.text
            fill, edge, ink = self.soft.fill_hover, self.soft.fill_hover, self.t.text
        elif role == 'ghost' and not (down or hover or focus):
            return self.t.text_secondary
        else:
            fill = self.c.second_pressed if down else self.c.second_hover if hover else self.c.second
            edge, ink = (self.t.hover if hover else self.c.second_edge), self.t.text
            if role == 'danger':
                edge, ink = self.c.danger_edge, self.t.danger
        radius = 15 if name in ('cueStepPrevious', 'cueStepNext') else 7
        _box(painter, option.rect, fill, self.t.focus if focus else edge, radius, width=2 if focus else 1)
        return ink

    def drawControl(self, element, option, painter, widget=None):
        painter.save()
        try:
            if element == CE.CE_PushButton:
                ink = self._button(painter, option, widget)
                label = QStyleOptionButton(option)
                label.palette.setColor(Role.ButtonText, ink)
                super().drawControl(CE.CE_PushButtonLabel, label, painter, widget)
            elif element == CE.CE_ShapedFrame and isinstance(widget, QFrame) and widget.frameShape() in (
                    QFrame.HLine, QFrame.VLine):
                rect = option.rect
                painter.setPen(self.t.border_strong)
                if widget.frameShape() == QFrame.HLine:
                    painter.drawLine(rect.left(), rect.center().y(), rect.right(), rect.center().y())
                else:
                    painter.drawLine(rect.center().x(), rect.top(), rect.center().x(), rect.bottom())
            elif element == CE.CE_TabBarTabShape:
                # PySide returns a borrowed native QRect. The label is drawn
                # from the same option immediately after the shape.
                rect = QRect(option.rect)
                if option.state & S.State_MouseOver:
                    _box(painter, rect.adjusted(2, 1, -2, -1), self.c.second_hover)
                if option.state & S.State_Selected:
                    shape = QTabBar.Shape
                    if option.shape in (shape.RoundedEast, shape.TriangularEast):
                        rect.setWidth(3)
                    elif option.shape in (shape.RoundedWest, shape.TriangularWest):
                        rect.setLeft(rect.right() - 2)
                    elif option.shape in (shape.RoundedSouth, shape.TriangularSouth):
                        rect.setHeight(3)
                    else:
                        rect.setTop(rect.bottom() - 2)
                    painter.fillRect(rect, self.t.accent)
            elif element == CE.CE_TabBarTabLabel and option.state & S.State_Selected:
                painter.setFont(heavy_font(painter.font()))
                super().drawControl(element, option, painter, widget)
            elif element == CE.CE_MenuItem:
                self._menu_item(painter, option)
            else:
                super().drawControl(element, option, painter, widget)
        finally:
            painter.restore()

    def _menu_item(self, painter, option):
        item = option.MenuItemType
        if option.menuItemType not in (item.Normal, item.DefaultItem, item.SubMenu, item.Separator):
            super().drawControl(CE.CE_MenuItem, option, painter)
            return
        rect = option.rect
        if option.menuItemType == item.Separator and not option.text:
            y, pad = rect.center().y(), METRICS.icon_left
            painter.setPen(self.popup.separator)
            painter.drawLine(rect.left() + pad, y, rect.right() - pad, y)
            return
        enabled = bool(option.state & S.State_Enabled)
        if enabled and option.state & S.State_Selected:
            _box(painter, rect, self.popup.hover, self.popup.ring, METRICS.row_radius)
        rtl = option.direction == Qt.RightToLeft
        icon_width = max(METRICS.icon, option.maxIconWidth)

        def part(left, right):
            return QStyle.visualRect(option.direction, rect, rect.adjusted(left, 0, -right, 0))

        icon = part(METRICS.icon_left, rect.width()-METRICS.icon_left-icon_width)
        if option.checked:
            _mark(painter, icon.center(), self.popup.check, ((-5, -1), (-1, 3), (5, -4)))
        elif not option.icon.isNull():
            option.icon.paint(painter, icon)
        text, _, shortcut = option.text.partition('\t')
        margin = METRICS.text_left + (icon_width if option.menuHasCheckableItems or option.maxIconWidth else 0)
        room = part(margin, METRICS.row_right)
        ink = self.t.text if enabled else self.popup.disabled
        painter.setPen(ink)
        if option.menuItemType == item.SubMenu:
            direction = -1 if rtl else 1
            _mark(painter, part(rect.width() - METRICS.row_right, 0).center(), ink,
                  ((-2 * direction, -4), (2 * direction, 0), (-2 * direction, 4)))
        align = Qt.AlignVCenter | Qt.TextShowMnemonic | Qt.TextSingleLine
        if shortcut:
            painter.drawText(room, align | Qt.AlignTrailing, shortcut)
            room = part(margin, METRICS.row_right + painter.fontMetrics().horizontalAdvance(shortcut) + 10)
        if option.menuItemType == item.DefaultItem:
            painter.setFont(heavy_font(painter.font()))
        painter.drawText(room, align | Qt.AlignLeading, painter.fontMetrics().elidedText(text, Qt.ElideRight, room.width()))

    def drawComplexControl(self, kind, option, painter, widget=None):
        if kind not in (CC.CC_ComboBox, CC.CC_Slider, CC.CC_ScrollBar, CC.CC_SpinBox):
            return super().drawComplexControl(kind, option, painter, widget)
        state = option.state
        ink = self.t.text if state & S.State_Enabled else self.c.disabled

        def area(control):
            return QRectF(self.subControlRect(kind, option, control, widget))

        painter.save()
        try:
            if kind == CC.CC_SpinBox:
                if option.frame and (not widget or widget.property('fieldWidth') != 'caption'):
                    self._field(painter, option.rect, state)
                if option.buttonSymbols != QAbstractSpinBox.NoButtons:
                    for arrow, sign in ((SC.SC_SpinBoxUp, -1), (SC.SC_SpinBoxDown, 1)):
                        if not option.subControls & arrow:
                            continue
                        center = area(arrow).center()
                        if option.buttonSymbols == QAbstractSpinBox.PlusMinus:
                            _mark(painter, center, ink, ((-3, 0), (3, 0)))
                            if sign < 0:
                                _mark(painter, center, ink, ((0, -3), (0, 3)))
                        else:
                            _mark(painter, center, ink, ((-3, -sign), (0, sign), (3, -sign)))
                return
            if kind == CC.CC_ComboBox:
                if option.frame and (not widget or widget.property('fieldWidth') != 'caption'):
                    self._field(painter, option.rect, state)
                if option.subControls & SC.SC_ComboBoxArrow:
                    _mark(painter, area(SC.SC_ComboBoxArrow).center(), ink, ((-4, -2), (0, 2), (4, -2)))
                return
            horizontal = option.orientation == Qt.Horizontal
            if kind == CC.CC_ScrollBar:
                handle = area(SC.SC_ScrollBarSlider)
                x, y = (0, 3) if horizontal else (3, 0)
                color = self.t.text_muted if state & S.State_MouseOver else self.t.border_strong
                _box(painter, handle.adjusted(x, y, -x, -y), color, radius=3)
                return
            if option.tickPosition.value:
                # Let Fusion place all requested ticks with its own scale transform.
                from PySide6.QtWidgets import QStyleOptionSlider
                ticks = QStyleOptionSlider(option)
                ticks.subControls = SC.SC_SliderTickmarks
                super().drawComplexControl(kind, ticks, painter, widget)
            handle = area(SC.SC_SliderHandle)
            center, groove = handle.center(), area(SC.SC_SliderGroove)
            if horizontal:
                groove.setTop(center.y() - 2)
                groove.setHeight(4)
            else:
                groove.setLeft(center.x() - 2)
                groove.setWidth(4)
            filled = QRectF(groove)
            if horizontal:
                (filled.setLeft if option.upsideDown else filled.setRight)(center.x())
            else:
                (filled.setTop if option.upsideDown else filled.setBottom)(center.y())
            color = self.t.accent if state & S.State_Enabled else self.t.border_strong
            _box(painter, groove, self.t.border, radius=2)
            _box(painter, filled, color, radius=2)
            _box(painter, handle, self.c.raised, color, radius=handle.width() / 2, width=2)
        finally:
            painter.restore()


def apply(app, theme, palette):
    """Update the one style and notify only visible owners, as for classic themes."""
    from ..app.ui_zoom import reapply_all
    from .theme_manager import _install_root_filter
    from .theme_scopes import refresh
    from .themed_icons import refresh_themed_icons

    style = app.__dict__.get('_native_style')
    if style is None:
        style = app._native_style = NativeStyle(theme)
        app._theme_window_qss = ''
        app.setStyle(style)
        app.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)
        font = app.font()
        font.setPixelSize(14)
        app.setFont(font)
        _install_root_filter(app)
    else:
        style.retheme(theme)

    palette.setColor(Role.Link, style.t.accent)
    for role in (Role.Text, Role.ButtonText, Role.WindowText):
        palette.setColor(QPalette.Disabled, role, style.c.disabled)
    palette_changed = app.palette() != palette
    if palette_changed:
        style.defer_inactive(app.palette().resolveMask() | palette.resolveMask())
    app.setPalette(palette)
    for root in app.topLevelWidgets():
        if not root.isVisible():
            continue
        if root.objectName() != 'subtitleStudio':
            app._theme_root_filter.apply_root(root)
        if not palette_changed:
            root.update()
    for part in tuple(style.shell):
        if isValid(part) and part.isVisible():
            part.update()
    app._theme_root_filter.notify(app)
    refresh_themed_icons(app)
    # Some Studio children have a local palette and receive no PaletteChange
    # when the owning window changes. Refresh their visible pixels explicitly.
    for studio in tuple(style.studios):
        if not isValid(studio):
            continue
        if not studio.isVisible():
            studio._theme_refresh_pending = True
            continue
        refresh(studio)
        update_toolbar = getattr(studio, '_set_hub_toolbar_mode', None)
        if update_toolbar:
            update_toolbar(getattr(studio, '_project_view_state', '') == 'hub')
        tools = studio.__dict__.get('context_tools')
        if tools is not None and isValid(tools) and tools.isVisible():
            tools.sync()
        table = studio.__dict__.get('cue_table')
        if table is not None and isValid(table) and table.isVisible():
            table.viewport().update()
        studio.update()
    reapply_all(app)
