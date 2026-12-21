"""The bar under the picture: 预览画质 and 播放音量 on the left, 标尺, 3D 视图 1 / 2 / 4 and 截图 on the right.

2026-12-20 (user, toolbar layout 甲): these are about the picture, so they left the timeline bar and stand right
under it. It is a row of the preview's own layout, not something drawn over the picture: on Windows the picture is a
native window and nothing of Qt's shows above it. The bar is as dark as the picture in every theme, so its colours are
worked out from the theme's picture colour (``tray_colours``), not from the light surfaces.

The controls are the page's own (``page.preview_scale_box``, ``page.volume_slider``, ``page.ruler_button``), moved
here by ``timeline_bar_jia``; 保存当前帧 and 制作封面 are behind 「截图」 (``toolbar_more_menu.fill_capture_menu``).

The bar is as wide as the picture's column, which a 1280 px window or a dragged splitter makes narrow (370 px in a
1280 window as it opens). It then gives way in the order of ``STEPS``: the volume slider gets shorter, 「3D 视图」
loses its caption (1 / 2 / 4 stay), 标尺 and 截图 show their icon and caret without the word, the gaps tighten, and
in a column narrower than that 标尺, 3D 视图 and 截图 go behind one 「…」 (``toolbar_more_menu.fill_picture_menu``).
It never asks the column to be wider, and nothing in it is drawn cut.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QToolButton

from ..i18n import bind_text, tr

HEIGHT = 36
VOLUME_WIDTH, VOLUME_NARROW, VOLUME_TIGHT = 92, 56, 44
STEPS = ('volume', 'caption', 'words', 'tight', 'fold')         # what a narrow column takes, in this order


def foot_colours(theme=None) -> dict:
    """The bar's colours for ``theme`` (the current one when omitted): dark ground, light ink."""
    from ..design.tray_colours import tray_colours
    from ..design.ui_theme import blend_hex, contrast_ratio
    tray = tray_colours(theme)
    ground = tray.picture
    lit = max((tray.accent, tray.accent_text, blend_hex(tray.accent, '#ffffff', 0.35)),
              key=lambda colour: (contrast_ratio(colour, ground) >= 3.0, -abs(contrast_ratio(colour, ground) - 5.0)))
    return dict(
        ground=ground,
        edge=blend_hex(ground, '#ffffff', 0.14),
        chip=blend_hex(ground, '#ffffff', 0.10),
        chip_hover=blend_hex(ground, '#ffffff', 0.17),
        line=blend_hex(ground, '#ffffff', 0.24),
        ink=blend_hex('#ffffff', ground, 0.10),
        mute=blend_hex('#ffffff', ground, 0.34),
        lit=lit,                                    # the accent where it has to read on the dark ground
        accent=tray.accent, on_accent=tray.on_accent,
    )


def _caret(colour: str) -> str:
    from ..design.soft_qss import qss_svg
    return qss_svg('foot-caret', '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
                                 f'<path d="M3 5.5 L8 11 L13 5.5 Z" fill="{colour}"/></svg>')


def foot_qss(theme=None) -> str:
    """The bar's own sheet. Every rule names the bar's own controls (``>``): the 标尺 and 截图 menus are children of
    its buttons and keep the page's look."""
    c = foot_colours(theme)
    caret = _caret(c['mute'])
    chip = (f"background: {c['chip']}; color: {c['ink']}; border: 1px solid {c['line']}; border-radius: 8px;"
            " font-size: 12px; font-weight: 800;")
    bar = 'QFrame#previewFootBar'
    quality, slider = f'{bar} > QComboBox#previewScaleBox', f'{bar} > QSlider'
    held, button, segment = f'{bar} > QFrame#footChip', f'{bar} > QToolButton#footChipButton', f'{bar} > QFrame#footSegment'
    return f"""
{bar} {{ background: {c['ground']}; border: 0; border-top: 1px solid {c['edge']}; }}
{bar} > QLabel, {held} > QLabel, {segment} > QLabel {{ background: transparent; border: 0; color: {c['mute']};
    font-size: 12px; font-weight: 800; }}
{quality} {{ {chip}
    min-height: 24px; max-height: 24px; padding: 0 2px 0 9px; }}
{quality}:hover {{ background: {c['chip_hover']}; border-color: {c['line']}; }}
{quality}:focus {{ background: {c['chip']}; border-color: {c['lit']}; }}
{quality}::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right;
    width: 16px; height: 16px; margin-right: 4px; border: 0; border-radius: 0; background: transparent; }}
{quality}::drop-down:hover {{ background: transparent; }}
{quality}::down-arrow, {quality}::down-arrow:on {{ image: url({caret}); width: 9px; height: 9px; }}
{slider} {{ background: transparent; min-height: 18px; }}
{slider}::groove:horizontal {{ height: 5px; border: 0; border-radius: 2px; background: {c['line']}; }}
{slider}::sub-page:horizontal {{ background: {c['lit']}; border-radius: 2px; }}
{slider}::add-page:horizontal {{ background: {c['line']}; border-radius: 2px; }}
{slider}::handle:horizontal {{ image: none; width: 13px; height: 13px; margin: -4px 0;
    border: 0; border-radius: 6px; background: #ffffff; }}
{slider}::handle:horizontal:hover {{ background: {c['ink']}; }}
{held} {{ {chip} }}
{held}:hover {{ background: {c['chip_hover']}; }}
{held}[active="true"] {{ border-color: {c['lit']}; }}
{held} > QToolButton, {button} {{
    color: {c['ink']}; font-size: 12px; font-weight: 800; min-height: 24px; max-height: 24px; min-width: 0; }}
{held} > QToolButton {{ background: transparent; border: 0; border-radius: 0; padding: 0 18px 0 0; }}
{held} > QToolButton:hover, {held} > QToolButton:pressed {{ background: transparent; border: 0; color: #ffffff; }}
{button} {{ {chip} padding: 0 18px 0 8px; }}
{button}:hover, {button}:pressed {{ background: {c['chip_hover']}; border-color: {c['line']}; }}
{held} > QToolButton::menu-indicator, {button}::menu-indicator {{ image: url({caret}); subcontrol-origin: padding;
    subcontrol-position: right center; right: 6px; width: 9px; height: 9px; }}
{segment} {{ {chip} }}
{segment} > QToolButton {{ background: transparent; color: {c['ink']}; border: 0;
    border-radius: 6px; padding: 0; min-width: 24px; max-width: 24px; min-height: 20px; max-height: 20px;
    font-size: 12px; font-weight: 600; }}
{segment} > QToolButton:hover {{ background: {c['chip_hover']}; }}
{segment} > QToolButton:checked {{ background: {c['accent']}; color: {c['on_accent']}; }}
"""


class _IconLabel(QLabel):
    """A glyph in one of the bar's colours; a click can stand for the control beside it."""

    clicked = Signal()

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.name = name
        self.setFixedSize(16, 16)

    def tint(self, colour: str) -> None:
        from ..design.themed_icons import colored_icon
        ratio = self.devicePixelRatioF()
        pixmap = colored_icon(self.name, colour).pixmap(QSize(14, 14), ratio)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setPixmap(pixmap)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class ViewCountSwitch(QFrame):
    """「3D 视图 1 | 2 | 4」: how many views the monitor shows, set with one click (was a button plus a corner switch)."""

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.setObjectName('footSegment')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(26)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 2, 3, 2)
        row.setSpacing(2)
        self.caption = QLabel(self)
        bind_text(self.caption, '3D 视图')
        row.addWidget(self.caption)
        row.addSpacing(4)
        self.buttons = {}
        from .toolbar_more_menu import VIEW_COUNTS
        tips = dict(VIEW_COUNTS)
        grid = page.space_views
        for count in (1, 2, 4):
            button = QToolButton(self)
            button.setText(str(count))
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            bind_text(button, tips[count], property='toolTip')
            button.setAccessibleName(str(tr('3D 视图')) + ' ' + str(count))
            button.clicked.connect(lambda _checked=False, count=count: grid.set_count(count))
            row.addWidget(button)
            self.buttons[count] = button
        grid.count_changed.connect(self.show_count)
        self.show_count(grid.count)

    def show_count(self, count: int) -> None:
        button = self.buttons.get(int(count))
        if button is not None:
            button.setChecked(True)


class _ActiveWatch(QFrame):
    """The 标尺 chip: the page's own button without its icon (that one is tinted for a light bar), with a glyph of
    ours beside it; the chip shows the button's ``active`` state."""

    def __init__(self, button, parent=None):
        super().__init__(parent)
        self.setObjectName('footChip')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(26)
        self.button = button
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 0, 0, 0)
        row.setSpacing(5)
        self.glyph = _IconLabel('fa5s.ruler-combined', self)
        self.glyph.setToolTip(button.toolTip())
        self.glyph.clicked.connect(button.click)
        row.addWidget(self.glyph)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        button.setIconSize(QSize(0, 0))                     # never its own icon here: the glyph stands for it
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addWidget(button)
        button.installEventFilter(self)
        self.colours = None

    def set_compact(self, compact: bool) -> None:
        """A narrow bar: the glyph and the caret, without the word."""
        style = Qt.ToolButtonStyle.ToolButtonIconOnly if compact else Qt.ToolButtonStyle.ToolButtonTextOnly
        if self.button.toolButtonStyle() != style:
            self.button.setToolButtonStyle(style)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.DynamicPropertyChange and bytes(event.propertyName()) == b'active':
            self.sync()
        return False

    def sync(self) -> None:
        active = bool(self.button.property('active'))
        if self.colours:
            self.glyph.tint(self.colours['lit'] if active else self.colours['mute'])
        if bool(self.property('active')) != active:
            self.setProperty('active', active)
            self.style().unpolish(self)
            self.style().polish(self)


class PreviewFootBar(QFrame):
    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.setObjectName('previewFootBar')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)     # as wide as the picture, no wider
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(10, 0, 10, 0)
        self.row.setSpacing(8)
        self.volume_icon = self.ruler_chip = self.view_switch = self.capture_button = self.fold_button = None
        self.level = 0
        self._sheet = None
        self.refresh_theme_palette()

    # ------------------------------------------------------------------ a narrow column
    def _put(self, level: int) -> None:
        slider = getattr(self.page, 'volume_slider', None)
        if slider is not None and slider.parentWidget() is self:
            width = VOLUME_TIGHT if level >= 4 else VOLUME_NARROW if level >= 1 else VOLUME_WIDTH
            if slider.maximumWidth() != width:
                slider.setFixedWidth(width)
        side, gap = (6, 5) if level >= 4 else (10, 8)
        if self.row.spacing() != gap:
            self.row.setContentsMargins(side, 0, side, 0)
            self.row.setSpacing(gap)
        folded = level >= 5 and self.fold_button is not None
        for held in (self.ruler_chip, self.view_switch, self.capture_button):
            if held is not None and held.isHidden() != folded:
                held.setVisible(not folded)
        if self.fold_button is not None and self.fold_button.isHidden() == folded:
            self.fold_button.setVisible(folded)
        if self.view_switch is not None and self.view_switch.caption.isHidden() != (level >= 2):
            self.view_switch.caption.setVisible(level < 2)
        if self.ruler_chip is not None:
            self.ruler_chip.set_compact(level >= 3)
        if self.capture_button is not None:
            style = Qt.ToolButtonStyle.ToolButtonIconOnly if level >= 3 else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            if self.capture_button.toolButtonStyle() != style:
                self.capture_button.setToolButtonStyle(style)

    def needed(self) -> int:
        """The width the controls need as they are now."""
        for held in (self.view_switch, self.ruler_chip, self.capture_button):
            if held is not None:
                if held.layout() is not None:
                    held.layout().invalidate()
                held.updateGeometry()                       # the row keeps each widget's last hint otherwise
        self.row.invalidate()
        return self.row.sizeHint().width()

    def refit(self) -> None:
        """Take the fewest of ``STEPS`` that let everything show whole in this width. Tried from none each time, so
        the answer belongs to the width, whatever was taken before."""
        if self.row.count() == 0:
            return
        level = 0
        for level in range(len(STEPS) + 1):
            self._put(level)
            if self.needed() <= self.width():
                break
        self.level = level

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.refit()

    def changeEvent(self, event):  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == QEvent.Type.LanguageChange:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self.refit)                # after the words have changed

    def fill(self) -> None:
        """Take the picture's controls from the page; called once they exist (they are built with the timeline bar)."""
        page, row = self.page, self.row
        quality = getattr(page, 'preview_scale_box', None)
        if quality is not None:
            row.addWidget(quality)
        slider = getattr(page, 'volume_slider', None)
        if slider is not None:
            self.volume_icon = _IconLabel('fa5s.volume-up', self)
            bind_text(self.volume_icon, '播放音量', property='toolTip')
            row.addWidget(self.volume_icon)
            slider.setFixedWidth(VOLUME_WIDTH)
            slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)        # arrows and Space stay the Studio's shortcuts
            row.addWidget(slider)
        row.addStretch(1)
        ruler = getattr(page, 'ruler_button', None)
        if ruler is not None:
            self.ruler_chip = _ActiveWatch(ruler, self)
            row.addWidget(self.ruler_chip)
        if getattr(page, 'space_views', None) is not None:
            self.view_switch = page.space_view_switch = ViewCountSwitch(page, self)
            row.addWidget(self.view_switch)
        if getattr(page, 'save_frame_button', None) is not None or getattr(page, 'make_cover_button', None) is not None:
            row.addWidget(self._capture())
        if any(held is not None for held in (self.ruler_chip, self.view_switch, self.capture_button)):
            row.addWidget(self._fold())
        # A control that was polished on the timeline bar keeps that look after the move (seen in the real
        # window: a white 画质 box on this dark bar) until its style is worked out again.
        for moved in (quality, slider, ruler):
            if moved is not None:
                moved.style().unpolish(moved)
                moved.style().polish(moved)
                moved.updateGeometry()
        self._tint()
        self.refit()

    def _capture(self) -> QToolButton:
        from ..design.studio_theme import create_studio_menu
        from ..design.tool_menu import set_click_menu
        from .toolbar_more_menu import fill_capture_menu
        page = self.page
        button = self.capture_button = page.capture_menu_button = QToolButton(self)
        button.setObjectName('footChipButton')
        bind_text(button, '截图')
        bind_text(button, '截图：保存当前帧，或用这一帧制作封面', property='toolTip')
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setIconSize(QSize(13, 13))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedHeight(26)
        menu = create_studio_menu(button, theme_on_show=True)
        set_click_menu(button, menu, lambda: fill_capture_menu(page, menu))
        return button

    def _fold(self) -> QToolButton:
        """「…」, shown only in a column too narrow for 标尺, 3D 视图 and 截图 side by side."""
        from ..design.studio_theme import create_studio_menu
        from ..design.tool_menu import set_click_menu
        from .toolbar_more_menu import fill_picture_menu
        page = self.page
        button = self.fold_button = QToolButton(self)
        button.setObjectName('footChipButton')
        bind_text(button, '标尺、3D 视图和截图', property='toolTip')
        bind_text(button, '标尺、3D 视图和截图', property='accessibleName')
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setIconSize(QSize(13, 13))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setFixedHeight(26)
        menu = create_studio_menu(button, theme_on_show=True)
        set_click_menu(button, menu, lambda: fill_picture_menu(page, menu))
        button.hide()
        return button

    def _tint(self) -> None:
        from ..design.themed_icons import colored_icon
        colours = foot_colours()
        if self.volume_icon is not None:
            self.volume_icon.tint(colours['mute'])
        if self.ruler_chip is not None:
            self.ruler_chip.colours = colours
            self.ruler_chip.sync()
        if self.capture_button is not None:
            self.capture_button.setIcon(colored_icon('fa5s.camera', colours['mute']))
        if self.fold_button is not None:
            self.fold_button.setIcon(colored_icon('fa5s.ellipsis-h', colours['mute']))

    def refresh_theme_palette(self) -> None:
        """Called by the theme manager after a switch (and once here)."""
        sheet = foot_qss()
        if sheet != self._sheet:
            self._sheet = sheet
            self.setStyleSheet(sheet)
            self.refit()
        self._tint()
