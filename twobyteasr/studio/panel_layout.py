"""Where the workbench's two side panels are: the subtitle list (with AI, sources and names) and the tool panel.

2026-12-16 (user): 「工具面板和字幕列表等的面板，最好也能自由变换位置，比如变到左下或右下，跟轨道并排或彻底删除」.
Four places: left and right of the picture (``upper_splitter``, positions 0 and 2) and left and right of the tracks
(``lower_splitter``, positions 0 and 2). A place nobody is in holds a hidden spare widget, so the picture and the
tracks always stay position 1 and every reader of the splitters' sizes keeps its meaning. Two panels in one place
share it as tabs (``panel_layout_ui.PanelGroup``).

Moving individual panels never reparents the picture. Changing both rows can move its whole
splitter, without detaching the picture from its own host or changing its native surface.

The panels are still shown and hidden by ``show`` / ``hide`` / ``setVisible`` from many places (the top bar's buttons,
commands that need a tool page, the source monitor). This object watches the two panels for that and keeps the tabs,
the buttons and the remembered layout in step, so none of those callers has to know where a panel is.

Until the user moves or closes a panel from its menu or picks a workspace (``custom`` is False), a project opens as
before: both panels open, each project's own widths. From then on the last layout is the one that comes back.
"""
from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer, Signal
from PySide6.QtWidgets import QSplitter, QWidget

from ..i18n import tr
from .workspace_store import DEFAULT, PANELS, PLACES, PREVIEW_MODES, WORKSPACES, Layout, WorkspaceStore, clean_name
from .workspace_view import PANES, WorkspaceView

PLACE_IN = {'left': ('upper', 0), 'right': ('upper', 2), 'bottom_left': ('lower', 0), 'bottom_right': ('lower', 2)}
PICTURE_WIDTH = 360          # the picture keeps at least this beside the panels
PICTURE_HEIGHT = 240
PICTURE_FLOOR = 120         # the same floor the tool panel provides when it is beside the picture
LOW_PANEL_HEIGHT = 366       # a panel beside the tracks gets this much when the window has it: the list with its footer
TABS_HEIGHT = 30             # and this more when both share the place


class PanelLayout(QObject):
    changed = Signal()       # a panel moved, opened, closed or came to the front; or the workspaces changed

    def __init__(self, page, store: WorkspaceStore | None = None):
        super().__init__(page)
        self.page = page
        self.panels: dict[str, QWidget] = {'list': page.source_tabs, 'tools': page.context_panel}
        self.splitters: dict[str, QSplitter] = {'upper': page.upper_splitter, 'lower': page.lower_splitter}
        self.store = store or WorkspaceStore()
        self._attic = QWidget(page.workspace_host)         # spares and the empty tab box wait here, never shown
        self._attic.hide()
        self._spares = {place: self._spare(place) for place in PLACES}
        from .panel_layout_ui import PanelDrag
        self.drag = PanelDrag(self)
        self.group = None
        self._busy = 0
        self.arranged = dict(DEFAULT.places)               # where they are now (a narrow window may join them)
        self.layout: Layout = DEFAULT
        self.custom = False
        self.open = set(PANELS)
        self.view = WorkspaceView(self)
        # When both panels move downstairs only the preview foot bar sets
        # the top row's minimum. Protect the picture during the very first
        # resize, before the deferred narrow-window tab layout can run.
        page.center_splitter.setMinimumHeight(PICTURE_FLOOR)
        self._divider_dirty = False
        self._session_widths = False
        self._audio_priority = False
        remembered = self.store.current if self._restoring() else None
        if remembered is not None:
            self.layout, self.custom = self.view.panels.connected(remembered), True
            self.open = set(PANELS) - remembered.closed
            self._arrange()
            self._show_open()
        else:
            self.store.active = 'default'
        for panel in self.panels.values():
            panel.installEventFilter(self)
        self._settle = QTimer(self, singleShot=True, interval=700)
        self._settle.timeout.connect(self._remember)
        self._refit = QTimer(self, singleShot=True, interval=160)
        self._refit.timeout.connect(self._fit_window)
        self._reopened = QTimer(self, singleShot=True, interval=0)
        self._reopened.timeout.connect(self._put_sizes)
        self._wanted_height = 0
        self._lower = QTimer(self, singleShot=True, interval=60)
        self._lower.timeout.connect(self._set_height)
        for splitter in (page.upper_splitter, page.lower_splitter, page.workspace_splitter):
            splitter.splitterMoved.connect(self._divider_moved)
        page.workspace_splitter.installEventFilter(self)
        QCoreApplication.instance().aboutToQuit.connect(self._leave)

    def _spare(self, place) -> QWidget:
        """The default layout's splitters already hold what belongs in them; below, spares do."""
        kind, index = PLACE_IN[place]
        if kind == 'lower':
            return self.splitters['lower'].widget(index)
        spare = QWidget(self._attic)
        spare.hide()
        return spare

    def _restoring(self) -> bool:
        return self.page._studio_preferences().get('restore_layout', True) is not False

    # ---- what others ask

    def title(self, name: str) -> str:
        return tr('字幕列表') if name == 'list' else tr('工具面板')

    def together(self) -> bool:
        return self.arranged['list'] == self.arranged['tools']

    def other(self, name: str) -> str:
        return 'tools' if name == 'list' else 'list'

    def slide_side(self, name: str) -> str | None:
        """The window edge a panel slides in from; None where it just appears (beside the tracks, as a tab)."""
        place = self.arranged[name]
        return place if place in ('left', 'right') and not self.together() else None

    def state(self) -> tuple:
        return set(self.open), self.layout.front

    def put_back(self, state) -> None:
        """Undo a panel opened for a moment (the shortcut settings use the tool panel's room)."""
        self.open, front = set(state[0]), state[1]
        self.layout = self.layout.moved(front=front)
        self._show_open()
        self._keep()

    def before_fold(self) -> None:
        """A toolbar fold remembers widths for this session, including the untouched default."""
        self.view.restore()
        if not self._busy and self.page.workspace_splitter.isVisible():
            self._read_sizes()
            self._session_widths = True

    # ---- what the user does

    def move(self, name: str, place: str) -> None:
        self.view.restore()
        if place not in PLACES or (self.layout.places[name] == place and name in self.open and self.arranged[name] == place
                                   and self.layout.front == name):
            return
        self._read_sizes()
        panel, widths = self.panels[name], dict(self.layout.widths)
        came_alone = not self.together()
        taken = self.layout.places[self.other(name)] == place and self.other(name) in self.open
        if came_alone and not taken and name not in self.layout.floating and panel.isVisible() and panel.width() > 0:
            widths[place] = panel.width() / max(1, self._width())          # it takes its width along
        floating = {other: pos for other, pos in self.layout.floating.items() if other != name}
        self.layout = self.layout.moved(places={**self.layout.places, name: place}, front=name, widths=widths,
                                        floating=floating)
        self.open.add(name)
        self.custom = True
        with self.view.transition():
            self._apply()
        self._keep()

    def close(self, name: str) -> None:
        self.view.restore()
        self.custom = True
        self._read_sizes()
        self.open.discard(name)
        with self.view.transition():
            self._apply()
        self._keep()

    def show(self, name: str) -> None:
        """Open it, or bring its tab to the front."""
        if self.view.only and self.view.only != name:
            self.view.restore()
        if name == 'tools':
            self.page._show_context_panel()
        else:
            self.page._set_major_panel_visible('cue_list', True)

    def set_open(self, name: str, wanted: bool) -> None:
        self.show(name) if wanted else self.close(name)

    def float_panel(self, name: str, outside: bool) -> bool:
        if name not in PANELS or not self.view.available():
            return False
        if not outside:
            self.move(name, self.layout.places[name])
            return True
        if name in self.layout.floating:
            return self.focus_panel(name)
        self.view.restore()
        self._read_sizes()
        pos = self.view.panels.initial(name)
        self.layout = self.layout.moved(floating={**self.layout.floating, name: pos}, front=name)
        self.open.add(name)
        self.custom = True
        with self.view.transition():
            self._apply()
        self._keep()
        return name in self.layout.floating

    # ---- workspaces

    def workspaces(self) -> list[tuple[str, str]]:
        """(key, name to show): the built-in ones, then the user's in the order they were saved."""
        return [(key, tr(name)) for key, name, _layout in WORKSPACES] + [(f'user:{name}', name) for name in self.store.saved]

    def use(self, key: str) -> bool:
        layout = self.store.named(key)
        if layout is None:
            return False
        if key in self.store.sizes:
            widths, timeline = self.store.sizes[key]
            layout = layout.moved(widths=widths, timeline=timeline)
        return self._switch(key, layout, preset=True)

    def _switch(self, key: str, layout: Layout, *, preset=False, reset=False) -> bool:
        if not self.view.available():
            return False
        if not self.view.preview.available(layout):
            if key == 'dual' and preset:
                self.page._show_studio_hint(tr('双屏工作需要另一台显示器。也可以在本屏打开独立预览。'))
                return False
            layout = layout.moved(preview='docked', display='', bounds=())
            self.page._show_studio_hint(tr('原显示器不可用，预览已放回工作台'))
        with self.view.transition():
            self.view.restore()
            if self._settle.isActive():
                self._settle.stop()
                self._read_sizes()
            self._lower.stop()
            self._reopened.stop()
            before = self.view.actual()
            # Fitted pixel shares differ from preset shares even without user input.
            # Repeatedly choosing the same preset must not erase the way back.
            if key != self.store.active or ((reset or not preset or (key == 'default' and self.custom))
                                             and layout != before):
                self.store.previous = self.store.active, before
            self.layout, self.store.active = self.view.panels.connected(layout), key
            self.custom = key != 'default' or bool(layout.floating or layout.closed or layout.preview != 'docked'
                                                   or layout.places != DEFAULT.places)
            self._session_widths = False
            self.open = set(PANELS) - layout.closed
            self.view.preview.sync()
            self.view.restore_tabs()
            self._place_panel_rows(self._fitted())
            self._apply(height=True)
            if key == 'default' and preset:
                self.page._apply_default_workspace_layout()
        self._keep()
        return True

    def restore_previous(self) -> bool:
        if self.store.previous is None:
            self.page._show_studio_hint(tr('还没有可恢复的上一个工作区'))
            return False
        return self._switch(*self.store.previous)

    def reset(self) -> bool:
        """Reload the saved profile without deleting it or changing any project setting."""
        if not self.view.available():
            return False
        self._divider_dirty = False
        self.store.sizes.pop(self.store.active, None)
        active = self.store.active
        return self._switch(active, self.store.named(active) or DEFAULT, preset=True, reset=True)

    def duplicate(self, name: str) -> str:
        name = clean_name(name)
        if not name or self.store.same_name(name):
            return ''
        return self.save_as(name)

    def cycle_saved(self) -> bool:
        keys = [f'user:{name}' for name in self.store.saved]
        if not keys:
            self.page._show_studio_hint(tr('先在「工作区」保存一份自定义布局'))
            return False
        active = self.store.active
        return self.use(keys[(keys.index(active) + 1) % len(keys)] if active in keys else keys[0])

    def maximize(self, name: str = '') -> bool:
        if not self.view.available():
            return False
        name = name or self.view.only or self.view.under_pointer()
        if name not in PANES:
            self.page._show_studio_hint(tr('请把鼠标移到要放大的面板上'))
            return False
        return self.view.maximize(name)

    def focus_panel(self, name: str) -> bool:
        return name in PANES and self.view.available() and self.view.focus(name)

    def set_preview(self, mode: str, display: str = '') -> bool:
        if mode not in PREVIEW_MODES or not self.view.available():
            return False
        layout = self.view.actual().moved(preview=mode, display=display, bounds=())
        if not self.view.preview.available(layout):
            self.page._show_studio_hint(tr('没有可用的第二台显示器'))
            return False
        with self.view.transition():
            self.view.restore()
            self.layout, self.custom = layout, True
            self.view.preview.sync()
            self._apply(height=True)
        self._keep()
        return self.layout.preview == mode

    def toggle_preview(self) -> bool:
        return self.set_preview('docked' if self.view.preview.outside else 'window')

    def recover_preview(self) -> None:
        """A removed display must not trap the only picture outside the editor."""
        with self.view.transition():
            self.view.restore()
            self.layout = self.layout.moved(preview='docked', display='', bounds=())
            self.view.preview.dock()
            self._apply(height=True)
        self.page._show_studio_hint(tr('原显示器不可用，预览已放回工作台'))
        self._keep()

    def save_as(self, name: str) -> str:
        """Keep the present layout under ``name`` (an existing one is replaced) and return its key."""
        name = clean_name(name)
        if not name:
            return ''
        snapshot = self.view.actual()
        name = self.store.same_name(name) or name
        if self.store.active != f'user:{name}':
            self.store.previous = self.store.active, snapshot
        self.custom = True
        self.store.saved[name] = self.layout = snapshot
        self.store.active = f'user:{name}'
        self._keep()
        return self.store.active

    def rename(self, old: str, new: str) -> bool:
        new = clean_name(new)
        if old not in self.store.saved or not new or self.store.same_name(new) not in (None, old):
            return False
        self.store.saved = {(new if name == old else name): layout for name, layout in self.store.saved.items()}
        if self.store.active == f'user:{old}':
            self.store.active = f'user:{new}'
        if self.store.previous and self.store.previous[0] == f'user:{old}':
            self.store.previous = f'user:{new}', self.store.previous[1]
        self._keep()
        return True

    def forget(self, name: str) -> None:
        """Delete a saved workspace. What is on the screen stays."""
        self.store.saved.pop(name, None)
        if self.store.active == f'user:{name}':
            self.store.active = 'default'
        if self.store.previous and self.store.previous[0] == f'user:{name}':
            self.store.previous = None
        self._keep()

    # ---- a project opens

    def open_for_project(self) -> None:
        self.view.project_changed()
        self._session_widths = False
        if self.custom and self._restoring():
            self._show_open()
            return
        if self.custom:
            # The user chose per-project defaults in Settings. No retired
            # floating window may reappear on the newly opened document.
            self.layout, self.custom, self.open = DEFAULT, False, set(PANELS)
            self.store.active = 'default'
            with self.view.transition(keep_position=False):
                self.view.preview.dock()
                self._arrange()
                self._show_open()
        self.page._set_major_panel_visible('cue_list', True)
        self.page._set_major_panel_visible('context', True)

    def project_opened(self) -> None:
        """After the project's own sizes: the user's layout goes over them."""
        if self.custom and self._restoring():
            with self.view.transition(keep_position=False):
                self.view.preview.sync()
                self.view.restore_tabs()
                self._fit_window()
                self._put_sizes(height=True)

    def project_sizes(self) -> list[int]:
        """``upper_sizes`` of a project file: list, picture, tools, as every version reads them. With a panel
        somewhere else the project keeps the numbers it had."""
        sizes = self.page.upper_splitter.sizes()
        if self.arranged == DEFAULT.places and not self.view.preview.outside:
            return sizes
        project = self.page.project
        before = (project.studio_state.get('layout') or {}).get('upper_sizes') if project is not None else None
        if isinstance(before, list) and len(before) == 3:
            return before
        total = sum(sizes) or max(1, self._width() - 2 * self.page.upper_splitter.handleWidth())
        left, right = round(DEFAULT.widths['left'] * total), round(DEFAULT.widths['right'] * total)
        return [left, total - left - right, right]

    # ---- how it gets there

    def _width(self) -> int:
        return self.page.workspace_splitter.width()

    def _middle(self, kind: str) -> QWidget:
        return self.page.center_splitter if kind == 'upper' else self.page.timeline_host

    def _middle_width(self, kind: str) -> int:
        if kind == 'upper':
            return 0 if self.view.preview.outside else PICTURE_WIDTH
        host = self.page.timeline_host
        return max(host.minimumWidth(), host.minimumSizeHint().width())

    def _least(self, panel: QWidget) -> int:
        return max(panel.minimumWidth(), panel.minimumSizeHint().width())

    def _fitted(self) -> dict:
        """The wanted places, or both panels as tabs when this window is too narrow for one at each side of the tracks."""
        places = dict(self.layout.places)
        places.update({name: 'window:' + name for name in self.layout.floating})
        if {places['list'], places['tools']} == {'bottom_left', 'bottom_right'} and self.open == set(PANELS):
            least = sum(self._least(panel) for panel in self.panels.values()) + self._middle_width('lower') + 12
            if 0 < self._width() < least:
                places['list'] = places['tools']
        return places

    def _fit_window(self) -> None:
        if not self.custom or self.view.only or not self.page.workspace_splitter.isVisible():
            return
        if self._fitted() != self.arranged:
            with self.view.transition(keep_position=False):
                self._apply()
        elif self.page.upper_splitter.height() < PICTURE_HEIGHT and not self.view.preview.outside:
            with self.view.transition(keep_position=False):
                self._put_height(True)

    def _place_panel_rows(self, places):
        """Move an entire pair of side panels without restyling their descendants.

        Both horizontal splitters have the same layout. Only for a workspace
        change that moves both sides together, exchange the rows and their
        middle slots. The native picture stays in the same picture container.
        Panel drags, floating panels and tab groups keep the usual path.
        """
        page = self.page
        rows = page.workspace_splitter
        upper, lower = page.upper_splitter, page.lower_splitter
        lower_pair = {'list': 'bottom_left', 'tools': 'bottom_right'}
        if not ((self.arranged == DEFAULT.places and places == lower_pair)
                or (self.arranged == lower_pair and places == DEFAULT.places)):
            return
        if (rows.count() != 2 or rows.widget(0) is not upper or rows.widget(1) is not lower
                or upper.widget(1) is not page.center_splitter or lower.widget(1) is not page.timeline_host
                or getattr(page.timeline, 'puppet_rows', None) is not None):
            return
        restore = [child for child in (page.center_splitter, page.timeline_host) if not child.isHidden()]
        lower.insertWidget(1, page.center_splitter)
        upper.insertWidget(1, page.timeline_host)
        rows.insertWidget(0, lower)
        page.upper_splitter, page.lower_splitter = lower, upper
        self.splitters.update(upper=lower, lower=upper)
        lower.setObjectName('studioUpperSplitter')
        upper.setObjectName('studioLowerSplitter')
        rows.setStretchFactor(0, 1)
        rows.setStretchFactor(1, 0)
        for side in ('left', 'right'):
            other = 'bottom_' + side
            self._spares[side], self._spares[other] = self._spares[other], self._spares[side]
        for widget in restore:
            widget.show()
        for row in (lower, upper):
            if row.isHidden():
                row.show()

    def _apply(self, *, height: bool = False) -> None:
        monitor = self.page.source_monitor
        playing = monitor.isVisible() and not monitor.paused
        self._arrange()
        self._show_open()
        self._put_sizes(height=height)
        if playing and monitor.paused and monitor.isVisible():
            monitor.toggle_play()                   # it stops whenever it is hidden, and changing parent hides it

    def _arrange(self) -> None:
        self._busy += 1
        try:
            if self.view._row_limits:
                self.view.size_upper_row(moving=True)
            self.view.panels.arrange()
            places = self._fitted()
            holds = dict(self._spares)
            if places['list'] == places['tools']:
                if self.group is None:
                    from .panel_layout_ui import PanelGroup
                    self.group = PanelGroup(self, self._attic)
                holds[places['list']] = self.group
            else:
                holds.update({place: self.panels[name] for name, place in places.items() if place in PLACES})
            for kind, splitter in self.splitters.items():
                places_here = [place for place, (where, _index) in PLACE_IN.items() if where == kind]
                for index, widget in enumerate((holds[places_here[0]], self._middle(kind), holds[places_here[1]])):
                    if splitter.widget(index) is not widget:
                        splitter.insertWidget(index, widget)
            if places['list'] == places['tools']:
                self.group.take()
            unused = [spare for place, spare in self._spares.items() if holds[place] is not spare]
            if self.group is not None and self.group not in holds.values():
                unused.append(self.group)
            for widget in unused:
                if widget.parentWidget() is not self._attic:
                    widget.setParent(self._attic)
                    widget.hide()
            self.arranged = places
        finally:
            self._busy -= 1

    def _front(self) -> str | None:
        """The one to see when both share a place."""
        if not self.open:
            return None
        return self.layout.front if self.layout.front in self.open else next(iter(self.open))

    def _show_open(self) -> None:
        self._busy += 1
        try:
            together, front = self.together(), self._front()
            for spare in self._spares.values():
                spare.hide()
            for name, panel in self.panels.items():
                panel.setVisible(name in self.open and (not together or name == front))
            if self.group is not None:
                self.group.setVisible(together and bool(self.open))
                self.group.sync()
            self.view.panels.sync()
            if self.view.preview.outside:
                self.page.upper_splitter.setVisible(any(
                    self.arranged[name] in ('left', 'right') for name in self.open))
            elif self.page.upper_splitter.isHidden():
                self.page.upper_splitter.show()
            if not self.view.only:
                self.view.size_upper_row()
        finally:
            self._busy -= 1
        self._tell()

    def _tell(self) -> None:
        """The top bar's two buttons say what can be seen; the panel's own button points where it folds to."""
        page = self.page
        audio = self.store.active == 'audio'
        if audio != self._audio_priority and page.workspace_splitter.isVisible() and page.project is not None:
            self._audio_priority = audio
            page._fit_studio_toolbar(True)
        actions = getattr(page, 'workspace_actions', {})
        for name, button, action in (('list', page.cue_list_toggle_button, actions.get('cue_list')),
                                     ('tools', page.context_expand_button, actions.get('context'))):
            for control in (button, action):
                if control is not None:
                    control.blockSignals(True)
                    control.setChecked(self.panels[name].isVisible() if self.view.only else not self.panels[name].isHidden())
                    control.blockSignals(False)
        fold = getattr(page, 'context_fold_button', None)
        if fold is not None:
            place = self.arranged['tools']
            icon = {'left': 'fa5s.chevron-left', 'right': 'fa5s.chevron-right'}.get(place, 'fa5s.chevron-down')
            if fold.property('_fold_icon') != icon:
                from ..design.themed_icons import install_themed_icon
                fold.setProperty('_fold_icon', icon)
                install_themed_icon(fold, icon)
        self.changed.emit()

    def _put_sizes(self, *, height: bool = False) -> None:
        total = self._width()
        if total < 400 or self.view.only:
            return
        self._busy += 1
        try:
            for kind, splitter in self.splitters.items():
                sides = [place for place, (where, _index) in PLACE_IN.items() if where == kind]
                wanted = []
                for place in sides:
                    box = splitter.widget(PLACE_IN[place][1])
                    if box.isHidden():
                        wanted.append([0, 0])
                        continue
                    least = self._least(box)
                    share = round(self.layout.widths[place] * total)
                    wanted.append([max(least, min(box.maximumWidth(), share)), least])
                room = total - splitter.handleWidth() * sum(1 for size, _least in wanted if size)
                over = sum(size for size, _least in wanted) + self._middle_width(kind) - room
                spare = sum(size - least for size, least in wanted)
                if over > 0 and spare > 0:
                    for row in wanted:
                        row[0] -= round((row[0] - row[1]) * min(1, over / spare))
                left, right = wanted[0][0], wanted[1][0]
                middle = 0 if self._middle(kind).isHidden() else max(1, room - left - right)
                splitter.setSizes([left, middle, right])
            self._put_height(height)
        finally:
            self._busy -= 1
        self.page._update_editor_compactness()
        self.page._update_cue_table_layout()

    def _put_height(self, asked: bool) -> None:
        """The tracks' height: the layout's when a workspace or a project is opened; otherwise only raised when a
        panel came down beside them and would be too low to use."""
        splitter = self.page.workspace_splitter
        total = sum(splitter.sizes())
        if total < 300 or self.page.upper_splitter.isHidden():
            return
        now = splitter.sizes()[1]
        below = any(place.startswith('bottom') and not self.panels[name].isHidden() for name, place in self.arranged.items())
        target = round(self.layout.timeline * total) if asked else now
        if below:
            target = max(target, LOW_PANEL_HEIGHT + (TABS_HEIGHT if self.together() else 0))
        self._wanted_height = min(target, total - PICTURE_HEIGHT)
        if self._set_height() > self._wanted_height:
            self._lower.start()                     # the tools over the tracks may need a row less once they have settled

    def _set_height(self) -> int:
        splitter = self.page.workspace_splitter
        total, now = sum(splitter.sizes()), splitter.sizes()[1]
        target = max(self.splitters['lower'].minimumSizeHint().height(), self._wanted_height)
        if target != now:
            splitter.setSizes([total - target, target])
        return target

    def _read_sizes(self) -> None:
        """The layout takes the sizes the panels have now."""
        total = self._width()
        if total < 400 or not self.page.workspace_splitter.isVisible() or self.view.only:
            return
        widths = dict(self.layout.widths)
        for place, (kind, index) in PLACE_IN.items():
            if kind == 'upper' and self.view.preview.outside:
                continue
            splitter = self.splitters[kind]
            if not splitter.widget(index).isHidden() and splitter.sizes()[index] > 0:
                widths[place] = splitter.sizes()[index] / total
        rows = getattr(self.page.timeline, 'puppet_rows', None)
        above, below = rows.divided() if rows is not None else self.page.workspace_splitter.sizes()
        timeline = self.layout.timeline if self.page.upper_splitter.isHidden() else below / max(1, above + below)
        self.layout = self.layout.moved(widths=widths, timeline=timeline)
        if self._divider_dirty:
            self._divider_dirty = False
            active = self.store.active
            if active != 'default' and not active.startswith('user:'):
                self.store.sizes[active] = widths, timeline

    def _remember(self) -> None:
        if self.custom and self._restoring():
            self._read_sizes()
            self._keep()

    def _finish_pending(self):
        self.view.preview.remember()
        self.view.panels.remember()
        if self._settle.isActive():
            self._settle.stop()
            self._remember()

    def prepare_close(self) -> None:
        """Release owned windows now. The existing shutdown worker waits for disk."""
        self._finish_pending()
        self._refit.stop()
        self._reopened.stop()
        self._lower.stop()
        # The persisted layout deliberately stays detached. Take the actual
        # widgets back before their windows and PanelLayout can be destroyed
        # in different orders. No document state or layout file is written here.
        self._busy += 1
        try:
            self.view.panels.retire(self._attic)
            self.view.preview.retire()
        finally:
            self._busy -= 1

    def _leave(self) -> None:
        """The app closes: a divider let go a moment ago, and the file still being written."""
        self._finish_pending()
        self.store.flush()

    def _keep(self) -> None:
        self.store.current = self.layout.moved(closed=frozenset(set(PANELS) - self.open)) if self.custom else None
        self.store.save()
        self.changed.emit()

    def _divider_moved(self, *_args) -> None:
        if not self._busy and self.custom and not self.view.only:
            self._divider_dirty = True
            self._settle.start()

    def reveal_tools(self):
        """Only explicit commands may reopen the tools or bring their tab forward."""
        if self.view.only and self.view.only != 'tools':
            self.view.restore()
        if 'tools' not in self.open or self.panels['tools'].isHidden():
            self._seen('tools', True)

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.page.workspace_splitter:
            if kind == QEvent.Type.Hide:
                self.view.preview.suspend()
                self.view.panels.suspend()
            elif kind == QEvent.Type.Show:
                if self.layout.preview != 'docked':
                    QTimer.singleShot(0, self.view.preview, self.view.preview.sync)
                if self.layout.floating:
                    QTimer.singleShot(0, self.view.panels, self.view.panels.sync)
        if kind == QEvent.Type.Resize and watched is self.page.workspace_splitter:
            if self.custom:
                self._refit.start(0 if watched.height() < PICTURE_HEIGHT + LOW_PANEL_HEIGHT + TABS_HEIGHT else 160)
        elif kind in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent) and not self._busy:
            name = next((name for name, panel in self.panels.items() if panel is watched), None)
            if name == 'tools' and kind == QEvent.Type.ShowToParent and name not in self.open:
                self._show_open()
            elif name is not None:
                self._seen(name, kind == QEvent.Type.ShowToParent)
        return False

    def _seen(self, name: str, shown: bool) -> None:
        """Somebody else showed or hid a panel."""
        self.view.restore()
        if shown:
            self.open.add(name)
            self.layout = self.layout.moved(front=name)
        else:
            self.open.discard(name)
        self._show_open()
        if self._fitted() != self.arranged:
            self._apply()
        if shown and (self.custom or self._session_widths) and self.page.workspace_splitter.isVisible():
            self._reopened.start()              # the splitter gives a panel that was closed only its least width
        if self.custom:
            self._settle.start()
