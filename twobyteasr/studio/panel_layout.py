"""Where the workbench's two side panels are: the subtitle list (with AI, sources and names) and the tool panel.

2026-12-16 (user): 「工具面板和字幕列表等的面板，最好也能自由变换位置，比如变到左下或右下，跟轨道并排或彻底删除」.
Four places: left and right of the picture (``upper_splitter``, positions 0 and 2) and left and right of the tracks
(``lower_splitter``, positions 0 and 2). A place nobody is in holds a hidden spare widget, so the picture and the
tracks always stay position 1 and every reader of the splitters' sizes keeps its meaning. Two panels in one place
share it as tabs (``panel_layout_ui.PanelGroup``).

Only the panels change parent. The picture's native window, the tracks and everything above them keep theirs.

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
from .workspace_store import BUILT_IN, DEFAULT, PANELS, PLACES, Layout, WorkspaceStore, clean_name

PLACE_IN = {'left': ('upper', 0), 'right': ('upper', 2), 'bottom_left': ('lower', 0), 'bottom_right': ('lower', 2)}
PICTURE_WIDTH = 360          # the picture keeps at least this beside the panels
PICTURE_HEIGHT = 240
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
        remembered = self.store.current if self._restoring() else None
        if remembered is not None:
            self.layout, self.custom = remembered, True
            self.open = set(PANELS) - remembered.closed
            self._arrange()
            self._show_open()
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

    # ---- what the user does

    def move(self, name: str, place: str) -> None:
        if place not in PLACES or (self.layout.places[name] == place and name in self.open and self.arranged[name] == place
                                   and self.layout.front == name):
            return
        self._read_sizes()
        panel, widths = self.panels[name], dict(self.layout.widths)
        came_alone = not self.together()
        taken = self.layout.places[self.other(name)] == place and self.other(name) in self.open
        if came_alone and not taken and panel.isVisible() and panel.width() > 0:
            widths[place] = panel.width() / max(1, self._width())          # it takes its width along
        self.layout = self.layout.moved(places={**self.layout.places, name: place}, front=name, widths=widths)
        self.open.add(name)
        self.custom = True
        self._apply()
        self._keep()

    def close(self, name: str) -> None:
        self.custom = True
        self._read_sizes()
        self.open.discard(name)
        self._apply()
        self._keep()

    def show(self, name: str) -> None:
        """Open it, or bring its tab to the front."""
        if name == 'tools':
            self.page._show_context_panel()
        else:
            self.page._set_major_panel_visible('cue_list', True)

    def set_open(self, name: str, wanted: bool) -> None:
        self.show(name) if wanted else self.close(name)

    # ---- workspaces

    def workspaces(self) -> list[tuple[str, str]]:
        """(key, name to show): the built-in ones, then the user's in the order they were saved."""
        return [(key, tr(name)) for key, name, _layout in BUILT_IN] + [(f'user:{name}', name) for name in self.store.saved]

    def use(self, key: str) -> None:
        layout = self.store.named(key)
        if layout is None:
            return
        self.layout, self.store.active = layout, key
        self.custom = key != 'default'             # 默认 is the layout the app always had: each project's own widths
        self.open = set(PANELS) - layout.closed
        self._apply(height=True)
        if key == 'default':
            self.page._apply_default_workspace_layout()
        self._keep()

    def save_as(self, name: str) -> str:
        """Keep the present layout under ``name`` (an existing one is replaced) and return its key."""
        name = clean_name(name)
        if not name:
            return ''
        self._read_sizes()
        name = self.store.same_name(name) or name
        self.custom = True
        self.store.saved[name] = self.layout.moved(closed=frozenset(set(PANELS) - self.open))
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
        self._keep()
        return True

    def forget(self, name: str) -> None:
        """Delete a saved workspace. What is on the screen stays."""
        self.store.saved.pop(name, None)
        if self.store.active == f'user:{name}':
            self.store.active = 'default'
        self._keep()

    # ---- a project opens

    def open_for_project(self) -> None:
        if self.custom and self._restoring():
            self._show_open()
            return
        self.page._set_major_panel_visible('cue_list', True)
        self.page._set_major_panel_visible('context', True)

    def project_opened(self) -> None:
        """After the project's own sizes: the user's layout goes over them."""
        if self.custom and self._restoring():
            self._fit_window()
            self._put_sizes(height=True)

    def project_sizes(self) -> list[int]:
        """``upper_sizes`` of a project file: list, picture, tools, as every version reads them. With a panel
        somewhere else the project keeps the numbers it had."""
        sizes = self.page.upper_splitter.sizes()
        if self.arranged == DEFAULT.places:
            return sizes
        project = self.page.project
        before = (project.studio_state.get('layout') or {}).get('upper_sizes') if project is not None else None
        if isinstance(before, list) and len(before) == 3:
            return before
        total = sum(sizes)
        left, right = round(DEFAULT.widths['left'] * total), round(DEFAULT.widths['right'] * total)
        return [left, total - left - right, right]

    # ---- how it gets there

    def _width(self) -> int:
        return self.page.workspace_splitter.width()

    def _middle(self, kind: str) -> QWidget:
        return self.page.center_splitter if kind == 'upper' else self.page.timeline_host

    def _middle_width(self, kind: str) -> int:
        if kind == 'upper':
            return PICTURE_WIDTH
        host = self.page.timeline_host
        return max(host.minimumWidth(), host.minimumSizeHint().width())

    def _least(self, panel: QWidget) -> int:
        return max(panel.minimumWidth(), panel.minimumSizeHint().width())

    def _fitted(self) -> dict:
        """The wanted places, or both panels as tabs when this window is too narrow for one at each side of the tracks."""
        places = dict(self.layout.places)
        if {places['list'], places['tools']} == {'bottom_left', 'bottom_right'} and self.open == set(PANELS):
            least = sum(self._least(panel) for panel in self.panels.values()) + self._middle_width('lower') + 12
            if 0 < self._width() < least:
                places['list'] = places['tools']
        return places

    def _fit_window(self) -> None:
        if self.custom and self._fitted() != self.arranged:
            self._apply()

    def _apply(self, *, height: bool = False) -> None:
        monitor = self.page.source_monitor
        playing = monitor.isVisible() and not monitor.paused
        self._arrange()
        self._show_open()
        self._put_sizes(height=height)
        if playing and monitor.paused and monitor.isVisible():
            monitor.toggle_play()                   # it stops whenever it is hidden, and changing parent hides it

    def _arrange(self) -> None:
        places = self._fitted()
        self._busy += 1
        try:
            holds = dict(self._spares)
            if places['list'] == places['tools']:
                if self.group is None:
                    from .panel_layout_ui import PanelGroup
                    self.group = PanelGroup(self, self._attic)
                holds[places['list']] = self.group
            else:
                holds.update({place: self.panels[name] for name, place in places.items()})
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
        finally:
            self._busy -= 1
        self._tell()

    def _tell(self) -> None:
        """The top bar's two buttons say what can be seen; the panel's own button points where it folds to."""
        page = self.page
        actions = getattr(page, 'workspace_actions', {})
        for name, button, action in (('list', page.cue_list_toggle_button, actions.get('cue_list')),
                                     ('tools', page.context_expand_button, actions.get('context'))):
            for control in (button, action):
                if control is not None:
                    control.blockSignals(True)
                    control.setChecked(not self.panels[name].isHidden())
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
        if total < 400:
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
                splitter.setSizes([left, max(1, room - left - right), right])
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
        if total < 300:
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
        if total < 400 or not self.page.workspace_splitter.isVisible():
            return
        widths = dict(self.layout.widths)
        for place, (kind, index) in PLACE_IN.items():
            splitter = self.splitters[kind]
            if not splitter.widget(index).isHidden() and splitter.sizes()[index] > 0:
                widths[place] = splitter.sizes()[index] / total
        rows = getattr(self.page.timeline, 'puppet_rows', None)
        above, below = rows.divided() if rows is not None else self.page.workspace_splitter.sizes()
        self.layout = self.layout.moved(widths=widths, timeline=below / max(1, above + below))

    def _remember(self) -> None:
        if self.custom and self._restoring():
            self._read_sizes()
            self._keep()

    def _leave(self) -> None:
        """The app closes: a divider let go a moment ago, and the file still being written."""
        if self._settle.isActive():
            self._settle.stop()
            self._remember()
        self.store.flush()

    def _keep(self) -> None:
        self.store.current = self.layout.moved(closed=frozenset(set(PANELS) - self.open)) if self.custom else None
        self.store.save()
        self.changed.emit()

    def _divider_moved(self, *_args) -> None:
        if not self._busy and self.custom:
            self._settle.start()

    def reveal_tools(self):
        """Only explicit commands may reopen the tools or bring their tab forward."""
        if 'tools' not in self.open or self.panels['tools'].isHidden():
            self._seen('tools', True)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Resize and watched is self.page.workspace_splitter:
            if self.custom:
                self._refit.start()
        elif kind in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent) and not self._busy:
            name = next((name for name, panel in self.panels.items() if panel is watched), None)
            if name == 'tools' and kind == QEvent.Type.ShowToParent and name not in self.open:
                self._show_open()
            elif name is not None:
                self._seen(name, kind == QEvent.Type.ShowToParent)
        return False

    def _seen(self, name: str, shown: bool) -> None:
        """Somebody else showed or hid a panel."""
        if shown:
            self.open.add(name)
            self.layout = self.layout.moved(front=name)
        else:
            self.open.discard(name)
        self._show_open()
        if self._fitted() != self.arranged:
            self._apply()
        if self.custom:
            if shown and self.page.workspace_splitter.isVisible():
                self._reopened.start()              # the splitter gives a panel that was closed only its least width
            self._settle.start()
