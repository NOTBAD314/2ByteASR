"""Moving the workbench's side panels by hand: the tabs two panels share, the landing places shown while one is
dragged by its header, the header's menu and the 工作区 menu. Where the panels go is ``panel_layout``'s business.

While a panel is dragged nothing in the workbench changes size. The landing places are one click-through window over
it (native video windows cannot cover that), painted again only when the pointer enters another place.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QInputDialog, QLineEdit, QMenu, QMessageBox, QTabBar, QToolButton,
                               QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from .panel_layout import PLACE_IN, TABS_HEIGHT, PanelLayout
from .workspace_store import MAX_NAME, PANELS, PLACES, clean_name

PLACE_NAMES = {'left': '左侧', 'right': '右侧', 'bottom_left': '左下（时间轴左边）', 'bottom_right': '右下（时间轴右边）'}


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


# ---------------------------------------------------------------- two panels in one place
class GroupTabs(QTabBar):
    """The two panels' names over the shared place, painted in the workbench's colours."""

    HEIGHT = TABS_HEIGHT

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('panelGroupTabs')
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._under = -1

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(13)
        return font

    def tabSizeHint(self, index):  # noqa: N802 - Qt override
        return QSize(QFontMetrics(self._font()).horizontalAdvance(self.tabText(index)) + 30, self.HEIGHT)

    def minimumTabSizeHint(self, index):  # noqa: N802 - Qt override
        return QSize(60, self.HEIGHT)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        under = self.tabAt(event.position().toPoint())
        if under != self._under:
            self._under = under
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self._under = -1
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        theme, painter = _theme(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for index in range(self.count()):
            rect, current = self.tabRect(index), index == self.currentIndex()
            font = self._font()
            font.setBold(current)
            painter.setFont(font)
            painter.setPen(QColor(theme.text if current or index == self._under else theme.text_secondary))
            painter.drawText(rect.adjusted(6, 0, -6, -2), Qt.AlignmentFlag.AlignCenter, QFontMetrics(font).elidedText(
                self.tabText(index), Qt.TextElideMode.ElideRight, rect.width() - 12))
            if current:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(theme.accent))
                painter.drawRoundedRect(QRectF(rect.x() + 12, rect.bottom() - 2, rect.width() - 24, 2.5), 1.2, 1.2)
        painter.end()


class PanelGroup(QFrame):
    """Both panels in one place: their names as tabs, one of them seen."""

    def __init__(self, layout: PanelLayout, parent=None):
        super().__init__(parent)
        self.setObjectName('panelGroup')
        self.owner = layout
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.tabs = GroupTabs(self)
        for name in PANELS:
            self.tabs.setTabData(self.tabs.addTab(layout.title(name)), name)
        column.addWidget(self.tabs)
        self.setMaximumWidth(max(760, *(min(panel.maximumWidth(), 760) for panel in layout.panels.values())))
        self.tabs.currentChanged.connect(self._chosen)
        layout.drag.watch(self.tabs, lambda point: self.tabs.tabData(self.tabs.tabAt(point)) or self.tabs.tabData(self.tabs.currentIndex()))

    def take(self) -> None:
        for name in PANELS:
            panel = self.owner.panels[name]
            if panel.parentWidget() is not self:
                self.layout().addWidget(panel, 1)

    def sync(self) -> None:
        """One tab for each open panel, the seen one chosen."""
        self.tabs.blockSignals(True)
        for index in range(self.tabs.count()):
            name = self.tabs.tabData(index)
            self.tabs.setTabText(index, self.owner.title(name))
            self.tabs.setTabVisible(index, name in self.owner.open)
            if not self.owner.panels[name].isHidden():
                self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)

    def _chosen(self, index: int) -> None:
        name = self.tabs.tabData(index)
        if name in self.owner.open:
            self.owner.show(name)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        theme, painter = _theme(), QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.panel))
        painter.setPen(QColor(theme.border))
        painter.drawLine(0, self.tabs.geometry().bottom(), self.width(), self.tabs.geometry().bottom())
        painter.end()


# ---------------------------------------------------------------- dragging
class LandingGuide(QWidget):
    """The places a dragged panel can go to, over the whole workbench; the one under the pointer is filled."""

    def __init__(self, owner: QWidget):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        super().__init__(owner, flags)
        self.setObjectName('panelLandingGuide')
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.zones: dict[str, tuple[QRect, str]] = {}
        self.target: str | None = None
        self.middle = QPoint()              # of the picture: no panel goes there, so it says how this works

    def aim(self, target: str | None) -> None:
        if target != self.target:
            self.target = target
            self.update()

    def _label(self, painter, centre: QPoint, text: str, *, strong: bool, room: int) -> None:
        theme, font = _theme(), QFont(self.font())
        font.setPixelSize(14 if strong else 13)
        font.setBold(strong)
        text = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, max(40, room - 36))
        size = QSize(QFontMetrics(font).horizontalAdvance(text) + 26, 32)
        pill = QRect(centre - QPoint(size.width() // 2, size.height() // 2), size)
        painter.setPen(QPen(QColor(theme.accent if strong else theme.border_strong), 1))
        painter.setBrush(QColor(theme.accent if strong else theme.surface_elevated))
        painter.drawRoundedRect(pill, 16, 16)
        painter.setFont(font)
        painter.setPen(QColor(theme.text_on_accent if strong else theme.text))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        theme, painter = _theme(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        veil = QColor(theme.app_background)
        veil.setAlpha(70)
        painter.fillRect(self.rect(), veil)
        for place, (rect, text) in self.zones.items():
            aimed = place == self.target
            fill, line = QColor(theme.accent), QColor(theme.accent)
            fill.setAlpha(120 if aimed else 34)
            line.setAlpha(255 if aimed else 150)
            path = QPainterPath()
            path.addRoundedRect(QRectF(rect.adjusted(5, 5, -5, -5)), 10, 10)
            painter.setBrush(fill)
            painter.setPen(QPen(line, 2 if aimed else 1.5, Qt.PenStyle.SolidLine if aimed else Qt.PenStyle.DashLine))
            painter.drawPath(path)
            self._label(painter, rect.center(), text, strong=aimed, room=rect.width())
        self._label(painter, self.middle, tr('松手放下 · Esc 取消'), strong=False, room=360)
        painter.end()


class PanelDrag(QObject):
    """A press on a panel's header that moves away becomes a drag; released over a place, the panel goes there.
    Esc, the right button or another program in front leaves everything as it was."""

    def __init__(self, layout: PanelLayout):
        super().__init__(layout)
        self.owner = layout
        self._headers: dict[int, object] = {}
        self._press: tuple | None = None            # (widget, panel, global point)
        self.panel: str | None = None               # the one being dragged
        self.guide: LandingGuide | None = None

    def watch(self, widget: QWidget, panel_at) -> None:
        """``panel_at(point)``: the panel whose header is there, or None."""
        self._headers[id(widget)] = panel_at
        widget.installEventFilter(self)

    # ---- the places

    def landing(self, name: str) -> dict[str, tuple[QRect, str]]:
        """Place → (its rectangle in the workbench, what dropping there does)."""
        owner, host, zones = self.owner, self.owner.page.workspace_host, {}
        panel, other = owner.panels[name], owner.other(name)
        total = owner.splitters['upper'].width()
        for place, (kind, index) in PLACE_IN.items():
            splitter = owner.splitters[kind]
            area = QRect(splitter.mapTo(host, QPoint()), splitter.size())
            box = splitter.widget(index)
            here = owner.arranged[name] == place
            if not box.isHidden():
                rect = QRect(box.mapTo(host, QPoint()), box.size())
                text = (tr('放回原处') if here else tr('和「{value0}」放在一起', value0=owner.title(other)))
            else:
                width = max(200, min(round(total * .3), panel.width() or round(total * .24)))
                rect = QRect(area.x() if index == 0 else area.right() - width + 1, area.y(), width, area.height())
                text = tr(PLACE_NAMES[place])
            zones[place] = rect, text
        return zones

    # ---- the drag

    def _begin(self, name: str) -> None:
        host = self.owner.page.workspace_host
        self.panel = name
        if self.guide is None:
            self.guide = LandingGuide(host.window())
        self.guide.zones, self.guide.target = self.landing(name), None
        picture = self.owner.page.center_splitter
        self.guide.middle = picture.mapTo(host, picture.rect().center())
        self.guide.setGeometry(QRect(host.mapToGlobal(QPoint()), host.size()))
        self.guide.show()
        self.guide.raise_()
        QApplication.setOverrideCursor(Qt.CursorShape.ClosedHandCursor)
        from ..design.app_events import listen_types
        listen_types(self, 'ShortcutOverride', 'KeyPress', 'ApplicationStateChange')

    def _aim(self, point: QPoint) -> str | None:
        local = self.guide.mapFromGlobal(point)
        target = next((place for place, (rect, _text) in self.guide.zones.items() if rect.contains(local)), None)
        self.guide.aim(target)
        return target

    def finish(self, *, drop: bool) -> None:
        name, self.panel, self._press = self.panel, None, None
        if name is None:
            return
        from ..design.app_events import unlisten
        unlisten(self)
        QApplication.restoreOverrideCursor()
        target = self.guide.target
        self.guide.hide()
        if drop and target is not None and self.owner.arranged[name] != target:
            self.owner.move(name, target)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if self.panel is not None:
            if kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
                if event.key() == Qt.Key.Key_Escape:
                    event.accept()
                    if kind == QEvent.Type.KeyPress:
                        self.finish(drop=False)
                    return True
                return False
            if kind == QEvent.Type.ApplicationStateChange:
                # PySide hands it over as a plain QEvent without the state: ask the application.
                if QApplication.applicationState() != Qt.ApplicationState.ApplicationActive:
                    self.finish(drop=False)
                return False
        panel_at = self._headers.get(id(watched))
        if panel_at is None:
            return False
        if kind == QEvent.Type.MouseButtonPress:
            if self.panel is not None:                  # another button during the drag
                self.finish(drop=False)
                return True
            name = panel_at(event.position().toPoint()) if event.button() == Qt.MouseButton.LeftButton else None
            self._press = (watched, name, event.globalPosition().toPoint()) if name else None
            return False
        if kind == QEvent.Type.MouseMove and self._press is not None and self._press[0] is watched:
            point = event.globalPosition().toPoint()
            if not event.buttons() & Qt.MouseButton.LeftButton:
                self.finish(drop=False)                  # the release went to another window
                self._press = None
                return False
            if self.panel is None:
                if (point - self._press[2]).manhattanLength() < QApplication.startDragDistance():
                    return False
                self._begin(self._press[1])
            self._aim(point)
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            dragged, self._press = self.panel is not None, None
            if dragged:
                self._aim(event.globalPosition().toPoint())
                self.finish(drop=True)
            return False
        if kind == QEvent.Type.ContextMenu and self.panel is None:
            name = panel_at(event.pos())
            if name:
                open_panel_menu(self.owner, name, event.globalPos())
                return True
        return False


# ---------------------------------------------------------------- menus
def _icon(name):
    from ..design.themed_icons import themed_icon
    return themed_icon(name, 'secondary')


def fill_panel_menu(layout: PanelLayout, name: str, menu: QMenu) -> None:
    from ..design.rich_menu import add_header
    _prepare(menu)
    other = layout.other(name)
    text = tr('还原面板') if layout.view.only == name else tr('临时放大此面板')
    menu.addAction(_icon('fa5s.expand-arrows-alt'), _key(layout, text, 'maximize'), lambda: layout.maximize(name))
    floating = name in layout.layout.floating
    text = tr('重新停靠') if floating else tr('移到独立窗口')
    menu.addAction(_icon('fa5s.external-link-alt'), text, lambda: layout.float_panel(name, not floating))
    add_header(menu, tr('「{value0}」放在', value0=layout.title(name)))
    for place in PLACES:
        action = menu.addAction(tr(PLACE_NAMES[place]), lambda place=place: layout.move(name, place))
        action.setCheckable(True)                    # a check mark, no icon: the themed menu shows one or the other
        action.setChecked(layout.arranged[name] == place)
    beside = menu.addAction(_icon('fa5s.clone'), tr('和「{value0}」放在一起', value0=layout.title(other)),
                            lambda: layout.move(name, layout.arranged[other]))
    beside.setEnabled(other in layout.open and not layout.together() and other not in layout.layout.floating)
    if not beside.isEnabled():
        if other in layout.layout.floating:
            beside.setToolTip(tr('请先把另一个面板放回工作台'))
        else:
            beside.setToolTip(tr('两个面板已合并成页签') if layout.together() else tr('请先打开另一个面板'))
    menu.addSeparator()
    menu.addAction(_icon('fa5s.times'), tr('关闭「{value0}」', value0=layout.title(name)), lambda: layout.close(name))
    menu.addSeparator()
    more = menu.addMenu(_icon('fa5s.window-restore'), tr('工作区'))
    fill_workspace_menu(layout, more)


def open_panel_menu(layout: PanelLayout, name: str, point: QPoint) -> QMenu:
    from ..design.studio_theme import create_studio_menu
    menu = create_studio_menu(layout.page)
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    fill_panel_menu(layout, name, menu)
    menu.popup(point)
    return menu


def _prepare(menu):
    menu.setProperty('workspaceControl', True)
    menu.setToolTipsVisible(True)
    for item in menu.actions():
        child = item.menu()
        if child is not None and child.parent() is menu:
            child.deleteLater()
    menu.clear()


def _key(layout, label, name):
    """Show the live binding without installing a second QAction shortcut."""
    from .shortcut_registry import display
    binding = layout.page._shortcut_values.get('workspace_' + name, '')
    return f'{label}\t{display(binding)}' if binding else label


def fill_workspace_menu(layout: PanelLayout, menu: QMenu) -> None:
    """One click from the top bar to each task. Less common management stays together."""
    from ..design.rich_menu import add_header
    _prepare(menu)
    store, view = layout.store, layout.view
    if store.write_error:
        add_header(menu, tr('布局未保存，请检查磁盘空间和写入权限'))
    elif store.problem:
        add_header(menu, tr('配置无法读取，已使用默认布局'))
    if view.only:
        menu.addAction(_icon('fa5s.compress'), _key(layout, tr('还原面板'), 'maximize'), view.restore)
    add_header(menu, tr('工作区'))
    names = dict(layout.workspaces())
    other_screens = view.preview.other_screens()

    def profile(parent, key):
        title = names[key].replace('&', '&&')
        if key == 'dual' and not other_screens:
            title = tr('双屏工作（需连接另一台显示器）')
        action = parent.addAction(_key(layout, title, key) if key != 'default' else title)
        action.setData(key)
        action.setCheckable(True)
        action.setChecked(key == store.active)
        action.setEnabled(key != 'dual' or bool(other_screens))
        action.triggered.connect(lambda _checked=False, key=key: layout.use(key))

    from .workspace_store import MODES
    for key, _name, _layout in MODES:
        profile(menu, key)
    menu.addSeparator()
    for key in ('default', 'captions', 'edit', 'highlights', 'style', 'audio', 'dual', 'picture'):
        profile(menu, key)
    if store.saved:
        saved = menu.addMenu(_icon('fa5s.bookmark'), tr('自定义布局'))
        saved.setProperty('workspaceControl', True)
        for name in store.saved:
            profile(saved, f'user:{name}')
    if store.previous:
        prior = names[store.previous[0]].replace('&', '&&')
        title = tr('上一个工作区 · {value0}', value0=prior)
        menu.addAction(_icon('fa5s.history'), _key(layout, title, 'previous'), layout.restore_previous)
    menu.addSeparator()
    for name in PANELS:
        action = menu.addAction(layout.title(name))
        action.setCheckable(True)
        action.setChecked(name in layout.open)
        action.triggered.connect(lambda checked, name=name: layout.set_open(name, checked))
    for pane, title in (('preview', tr('放大预览')), ('timeline', tr('放大时间轴'))):
        if view.only != pane:
            menu.addAction(_key(layout, title, 'max_' + pane), lambda pane=pane: layout.maximize(pane))
    label = tr('放回预览窗口') if view.preview.outside else tr('独立预览窗口')
    menu.addAction(_icon('fa5s.external-link-alt'), _key(layout, label, 'preview_window'), layout.toggle_preview)
    focus = menu.addMenu(_icon('fa5s.crosshairs'), tr('聚焦面板'))
    focus.setProperty('workspaceControl', True)
    for name, title in (('list', layout.title('list')), ('tools', layout.title('tools')),
                        ('preview', tr('预览画面')), ('timeline', tr('时间轴'))):
        action = focus.addAction(_key(layout, title, 'focus_' + name))
        action.triggered.connect(lambda _checked=False, name=name: layout.focus_panel(name))
    if len(other_screens) > 1:
        screens = menu.addMenu(tr('预览显示器'))
        screens.setProperty('workspaceControl', True)
        for screen in other_screens:
            name = screen.name()
            size = screen.availableGeometry().size()
            label = f'{name}  ·  {size.width()} × {size.height()}'
            action = screens.addAction(label, lambda name=name: layout.set_preview('second', name))
            action.setCheckable(True)
            action.setChecked(layout.layout.preview == 'second' and name == layout.layout.display)
    menu.addSeparator()
    menu.addAction(_icon('fa5s.plus'), tr('把现在的布局存成工作区…'), lambda: ask_and_save(layout))
    manage = menu.addMenu(_icon('fa5s.sliders-h'), tr('管理当前布局'))
    manage.setProperty('workspaceControl', True)
    manage.addAction(_icon('fa5s.clone'), tr('复制为新工作区…'), lambda: ask_and_copy(layout))
    manage.addAction(_icon('fa5s.undo'), tr('重置当前布局'), layout.reset)
    own = store.active[5:] if store.active.startswith('user:') else ''
    if own:
        shown = own.replace('&', '&&')
        manage.addAction(_icon('fa5s.save'), tr('用现在的布局更新「{value0}」', value0=shown), lambda: layout.save_as(own))
        manage.addAction(_icon('fa5s.pen'), tr('重命名「{value0}」…', value0=shown), lambda: ask_and_rename(layout, own))
        manage.addAction(_icon('fa5s.trash'), tr('删除「{value0}」…', value0=shown), lambda: ask_and_forget(layout, own))
    menu.addAction(_icon('fa5s.undo'), tr('恢复默认布局'), lambda: layout.use('default'))


def _ask_name(layout: PanelLayout, title: str, text: str) -> str:
    with layout.view.transition():
        value, accepted = QInputDialog.getText(layout.page, title, tr('工作区的名字'), QLineEdit.EchoMode.Normal, text)
    return clean_name(value) if accepted else ''


def _free_name(layout: PanelLayout) -> str:
    number = 1
    while layout.store.same_name(tr('我的工作区 {value0}', value0=number)):
        number += 1
    return tr('我的工作区 {value0}', value0=number)[:MAX_NAME]


def ask_and_save(layout: PanelLayout) -> str:
    name = _ask_name(layout, tr('保存工作区'), _free_name(layout))
    if not name:
        return ''
    known = layout.store.same_name(name)
    if known is not None:
        from ..design.studio_theme import studio_message_box
        with layout.view.transition():
            answer = studio_message_box(layout.page, QMessageBox.Icon.Question, tr('保存工作区'),
                                        tr('已经有一个「{value0}」，用现在的布局换掉它吗？', value0=known),
                                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                        QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return ''
    return layout.save_as(name)


def ask_and_copy(layout: PanelLayout) -> str:
    name = _ask_name(layout, tr('复制工作区'), _free_name(layout))
    if not name:
        return ''
    result = layout.duplicate(name)
    if not result:
        layout.page._show_studio_hint(tr('已经有这个名字的工作区，请换一个名字'))
    return result


def ask_and_rename(layout: PanelLayout, old: str) -> bool:
    name = _ask_name(layout, tr('重命名工作区'), old)
    if not name or name == old:
        return False
    if layout.rename(old, name):
        return True
    from ..design.studio_theme import studio_message_box
    with layout.view.transition():
        studio_message_box(layout.page, QMessageBox.Icon.Information, tr('重命名工作区'),
                           tr('已经有一个「{value0}」，换个名字吧。', value0=name))
    return False


def ask_and_forget(layout: PanelLayout, name: str) -> bool:
    from ..design.studio_theme import studio_message_box
    with layout.view.transition():
        answer = studio_message_box(layout.page, QMessageBox.Icon.Question, tr('删除工作区'),
                                    tr('删除工作区「{value0}」？现在的布局不会变。', value0=name),
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
    if answer != QMessageBox.StandardButton.Yes:
        return False
    layout.forget(name)
    return True


# ---------------------------------------------------------------- headers
def _menu_button(layout: PanelLayout, name: str, parent=None) -> QToolButton:
    from ..design.studio_theme import create_studio_menu
    from ..design.themed_icons import install_themed_icon
    from ..design.tool_menu import set_click_menu
    button = QToolButton(parent)
    button.setObjectName('studioTool')
    button.setProperty('hideMenuIndicator', True)
    button.setProperty('workspaceControl', True)
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    install_themed_icon(button, 'fa5s.ellipsis-v', 'secondary')
    button.setIconSize(QSize(14, 14))
    button.setFixedSize(24, 28)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    bind_text(button, '换位置、关闭、工作区（也可以拖标题移动面板）', property='toolTip')
    bind_text(button, '面板菜单', property='accessibleName')
    menu = create_studio_menu(button, theme_on_show=True)
    set_click_menu(button, menu, lambda: fill_panel_menu(layout, name, menu))
    return button


def install(page) -> PanelLayout:
    """Built once at the end of the workbench: headers to drag, their menus, and the layout of last time."""
    layout = page.panel_layout = PanelLayout(page)
    from .workspace_modes import install_modes
    install_modes(page, layout)
    button = page.workspace_menu_button
    for control in (button, page.workspace_more_button, page.cue_list_toggle_button,
                    page.context_expand_button, page.context_fold_button):
        control.setProperty('workspaceControl', True)
        control.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def describe():
        label = dict(layout.workspaces()).get(layout.store.active, tr('默认'))
        hint = tr('当前工作区 · {value0}', value0=label)
        button.setAccessibleName(hint)
        button.setToolTip(hint + '\n' + _key(layout, tr('放大鼠标所在面板 / 还原'), 'maximize'))
    layout.changed.connect(describe)
    describe()
    tabs, tools = page.source_tabs, page.context_panel

    def list_header(_point):
        return 'list'

    def above_the_pages(point):
        return 'list' if point.y() < tabs.tabBar().geometry().bottom() else None

    def tool_header(point):
        # A collapsed tab strip may never have been laid out, e.g. when a
        # saved subtitle workspace is restored in a new process.
        return 'tools' if page.context_header.geometry().contains(point) else None

    layout.drag.watch(tabs.tabBar(), list_header)
    layout.drag.watch(tabs, above_the_pages)
    layout.drag.watch(tools, tool_header)
    tabs.setCornerWidget(_menu_button(layout, 'list'), Qt.Corner.TopRightCorner)
    header = page.context_header
    header.insertWidget(header.indexOf(page.context_fold_button), _menu_button(layout, 'tools'))
    return layout
