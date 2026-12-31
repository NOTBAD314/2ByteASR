"""Where the picture's controls stand: their own bar under the picture, in the playback capsule, or in 「更多」.

2026-12-23 (user, shot of a black strip under the picture): the bar takes the theme's surface instead of black, and
the user picks one of three layouts, remembered on this computer (``KEY``):

 - 完整工具栏: the bar under the picture (``preview_foot_bar``), as before;
 - 并入播放栏: no bar. 预览画质 and 播放音量 stand in the playback capsule, before the speed; the rest is behind the
   「画面工具」 button (a picture) at its end. A narrow window puts 画质, then 音量, there too (``timeline_bar_jia.BarFit``);
 - 隐藏: no bar. Everything is in 「更多」 > 画面工具.

The choice is a right click away on the bar under the picture and on the timeline bar (so a hidden bar is easy to
bring back), and in 「更多」 and 「显示」; 万能秒搜 opens all the tools in one menu (``show_tools``). The controls are
the page's own and are only moved, never made twice: their values, shortcuts and callers do not know which layout
is on.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QSettings, Qt, Signal

from ..i18n import bind_text, tr

KEY = 'studio/picture_bar_layout'               # UI state (QSettings), not the settings schema
FULL, INLINE, HIDDEN = 'full', 'inline', 'hidden'
DEFAULT = FULL
LAYOUTS = (
    (FULL, '完整工具栏', '画面下面单独一条，常用的都在外面'),
    (INLINE, '并入播放栏', '画质和音量放到播放按钮旁边，其余在它右边的「画面工具」按钮里'),
    (HIDDEN, '隐藏', '画面下面不留一条；全部在「更多」的「画面工具」里'),
)


def saved_layout() -> str:
    value = str(QSettings('2ByteASR', '2ByteASR').value(KEY, DEFAULT) or DEFAULT)
    return value if value in {key for key, _label, _tip in LAYOUTS} else DEFAULT


class PictureBarLayout(QObject):
    changed = Signal(str)

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.foot, self.bar, self.fit = page.preview_foot_bar, page._timeline_command_bar, page._timeline_bar_fit
        roles = [group.property('commandGroup') for group in page._timeline_group_widgets]
        self.capsule = page._timeline_group_widgets[roles.index('transport')]
        self.listed = page._timeline_command_groups[roles.index('transport')]       # what the bar's audits read
        self.layout = FULL
        self.more = None
        for bar in (self.foot, self.bar):
            bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            bar.customContextMenuRequested.connect(lambda point, bar=bar: self.popup(bar.mapToGlobal(point)))
        self._menu = self._tools = None
        self.choose(saved_layout(), remember=False)

    # ------------------------------------------------------------------ the choice
    def choose(self, layout: str, *, remember: bool = True) -> None:
        if layout not in {key for key, _label, _tip in LAYOUTS}:
            layout = DEFAULT
        if remember:
            QSettings('2ByteASR', '2ByteASR').setValue(KEY, layout)
        if layout == self.layout:
            return
        if self.layout == INLINE:
            self._leave_capsule()
        self.layout = layout
        if layout == INLINE:
            self._join_capsule()
        self.foot.setVisible(layout == FULL)
        self.bar.refit()
        self.bar.updateGeometry()
        self.changed.emit(layout)
        if remember and layout == HIDDEN:
            self.page._show_studio_hint(str(tr('画面工具在「更多」里；右键点时间轴工具栏可以放回来')))

    def _join_capsule(self) -> None:
        row, moved = self.capsule.layout(), self.foot.give()
        at = row.indexOf(self.page.speed_box)
        place = self.listed.index(self.page.speed_box)
        for offset, widget in enumerate(moved):
            row.insertWidget(at + offset, widget, 0, Qt.AlignmentFlag.AlignVCenter)
            self.listed.insert(place + offset, widget)
            widget.show()
        more = self._more_button()
        row.insertWidget(row.indexOf(self.page.speed_box) + 1, more, 0, Qt.AlignmentFlag.AlignVCenter)
        self.listed.append(more)
        more.show()
        self.fit.take_picture(self.foot.quality, self.page.volume_slider, self.foot.volume_icon)
        self.refresh_look(moved)

    def _leave_capsule(self) -> None:
        row, moved = self.capsule.layout(), self.foot.lent()
        self.fit.take_picture()
        for widget in (*moved, self.more):
            row.removeWidget(widget)
            if widget in self.listed:
                self.listed.remove(widget)
        self.more.hide()
        self.foot.take_back()
        self.refresh_look(moved)

    def refresh_look(self, moved=()) -> None:
        """The volume glyph in its bar's colour; a moved control's style worked out for where it is now."""
        for widget in moved:
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.updateGeometry()
        if self.layout == INLINE and self.foot.volume_icon is not None:
            from ..design.tray_colours import tray_colours
            self.foot.volume_icon.tint(tray_colours().ink_mute)
        else:
            self.foot._tint()

    # ------------------------------------------------------------------ what is not on a bar now
    def folded(self, *, every=False) -> tuple:
        """Which of 'quality' and 'volume' stand on no bar, so the picture's menu has to hold them. ``every``: both,
        wherever they stand."""
        def away(widget):
            return every or self.layout == HIDDEN or (self.layout == INLINE and widget.isHidden())
        return tuple(name for name, widget in (('quality', self.foot.quality), ('volume', self.page.volume_slider))
                     if widget is not None and away(widget))

    # ------------------------------------------------------------------ menus
    def _more_button(self):
        if self.more is None:
            from ..design.studio_theme import create_studio_menu
            from ..design.themed_icons import install_themed_icon
            from ..design.tool_menu import set_click_menu
            from .toolbar_more_menu import fill_picture_menu
            from PySide6.QtCore import QSize
            from PySide6.QtWidgets import QToolButton
            page = self.page
            button = self.more = page.picture_more_button = QToolButton(self.capsule)
            button.setObjectName('studioTool')
            button.setProperty('barMenu', True)
            install_themed_icon(button, 'fa5s.image')          # 「更多」 beside it is the bar's 「⋯」
            for name in ('toolTip', 'accessibleName'):
                bind_text(button, '画面工具：标尺、3D 视图和截图；窗口窄时画质和音量也在这里', property=name)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setIconSize(QSize(16, 16))
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            from .timeline_bar_jia import button_width
            button.setFixedWidth(button_width(button, False))
            menu = create_studio_menu(button, theme_on_show=True)
            set_click_menu(button, menu, lambda: fill_picture_menu(page, menu, layouts=True))
        return self.more

    def fill_choices(self, menu) -> None:
        """The three layouts, the one in use ticked, then 恢复默认."""
        from ..design.rich_menu import add_header
        menu.clear()
        add_header(menu, tr('画面工具栏'))
        for key, label, tip in LAYOUTS:
            action = menu.addAction(str(tr(label)))
            action.setData(key)
            action.setCheckable(True)
            action.setChecked(key == self.layout)
            action.setToolTip(str(tr(tip)))
            action.triggered.connect(lambda _checked=False, key=key: self.choose(key))
        menu.addSeparator()
        back = menu.addAction(str(tr('恢复默认')), lambda: self.choose(DEFAULT))
        back.setEnabled(self.layout != DEFAULT)
        menu.setToolTipsVisible(True)

    def choices_menu(self, host):
        """「画面工具栏」 as a submenu of ``host``: one per host, kept on it and filled as it opens."""
        menu = getattr(host, '_picture_bar_choices', None)
        if menu is None:
            from ..design.studio_theme import create_studio_menu
            menu = host._picture_bar_choices = create_studio_menu(host, theme_on_show=True)
            menu.aboutToShow.connect(lambda: self.fill_choices(menu))
        menu.setTitle(str(tr('画面工具栏')))
        return menu

    def tools_menu(self, host):
        """「画面工具」 as a submenu of ``host``: all of it, for the layout without a bar."""
        menu = getattr(host, '_picture_tools', None)
        if menu is None:
            from ..design.studio_theme import create_studio_menu
            from .toolbar_more_menu import fill_picture_menu
            menu = host._picture_tools = create_studio_menu(host, theme_on_show=True)
            menu.aboutToShow.connect(lambda: fill_picture_menu(self.page, menu))
        menu.setTitle(str(tr('画面工具')))
        return menu

    def show_tools(self):
        """Every tool of the picture in one menu at the playback capsule, in any layout (万能秒搜)."""
        from .toolbar_more_menu import fill_picture_menu
        if self._tools is None:
            from ..design.studio_theme import create_studio_menu
            self._tools = create_studio_menu(self.page, theme_on_show=True)
        fill_picture_menu(self.page, self._tools, layouts=True, whole=True)
        self._tools.popup(self.capsule.mapToGlobal(QPoint(0, self.capsule.height())))
        return self._tools

    def popup(self, point):
        """The right click on either bar."""
        if self._menu is None:
            from ..design.studio_theme import create_studio_menu
            self._menu = create_studio_menu(self.page, theme_on_show=True)
        self.fill_choices(self._menu)
        self._menu.popup(point)
        return self._menu


def install(page) -> None:
    """Once both bars are built (``timeline_bar_jia.arrange_steps``)."""
    if getattr(page, 'preview_foot_bar', None) is not None and getattr(page, 'volume_slider', None) is not None:
        page.picture_bar_layout = PictureBarLayout(page)


def add_layout_entry(page, menu) -> None:
    """「画面工具栏」 in 「更多」 and 「显示」, with 「画面工具」 before it in 「更多」 when no bar shows them."""
    layout = getattr(page, 'picture_bar_layout', None)
    if layout is not None:
        menu.addMenu(layout.choices_menu(menu))


def add_tools_entry(page, menu) -> None:
    layout = getattr(page, 'picture_bar_layout', None)
    if layout is not None and layout.layout == HIDDEN:
        menu.addMenu(layout.tools_menu(menu))
