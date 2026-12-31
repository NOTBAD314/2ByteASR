"""Transient presentation of an existing Studio layout. Nothing here edits the project."""
from __future__ import annotations

from contextlib import contextmanager
from weakref import ref

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QLineEdit, QScrollArea
from shiboken6 import isValid

from ..i18n import tr
from .workspace_panels import PanelWindows
from .workspace_preview import WorkspacePreview
from .workspace_store import PANELS, SOURCE_PAGES

PANES = (*PANELS, 'preview', 'timeline')


class WorkspaceView(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.preview = WorkspacePreview(owner)
        self.panels = PanelWindows(owner)
        self.only = ''
        self.changing = False
        self.normal = None
        self._width_limits = {}
        self._row_limits = {}
        self._parked = None
        self._clamped = {}
        self._settled = QTimer(self, singleShot=True, interval=0)
        self._settled.timeout.connect(self._finish_resize)

    @property
    def page(self):
        return self.owner.page

    def widget(self, pane):
        if pane == 'preview':
            return self.preview.host if self.preview.outside else self.page.center_splitter
        if pane == 'timeline':
            return self.page.timeline_host
        return self.owner.panels[pane]

    def owns_window(self, window):
        return window is not None and (window is self.preview.window or window in self.panels.windows.values())

    def under_pointer(self):
        point = QCursor.pos()
        hit = QApplication.widgetAt(point)
        group = self.owner.group
        if group is not None and group.isVisible() and hit is group.tabs:
            return self.owner._front()
        for target in (hit, QApplication.focusWidget()):
            if target is None:
                continue
            for name in PANES:
                panel = self.widget(name)
                if panel.isVisible() and (target is panel or panel.isAncestorOf(target)):
                    return name
        return ''

    def available(self):
        page = self.page
        if getattr(page, '_shortcut_settings_panel', None) is not None:
            page._show_studio_hint(tr('请先保存或关闭快捷键设置'))
            return False
        if getattr(page, '_studio_ime_composing', False):
            page._show_studio_hint(tr('请先完成输入法选字，再切换工作区'))
            return False
        if self.owner.drag.panel is not None:
            page._show_studio_hint(tr('正在拖动面板，松开或按 Esc 再切换'))
            return False
        if not page.workspace_splitter.isVisible() or page._close_requested:
            return False
        return True

    def _scrollbars(self):
        page = self.page
        yield page.cue_table.verticalScrollBar()
        yield page.cue_table.horizontalScrollBar()
        yield page.timeline.vertical_scrollbar
        tab = page.context_drawer.currentWidget()
        if isinstance(tab, QScrollArea):
            yield tab.verticalScrollBar()
            yield tab.horizontalScrollBar()

    def _remember_scroll(self):
        result = {}
        for bar in self._scrollbars():
            wanted = self._clamped.get(bar, bar.value())
            # A user scroll between switches wins over any earlier clamped position.
            result[bar] = wanted if bar.value() == min(wanted, bar.maximum()) else bar.value()
        return result

    def _restore_scroll(self, saved):
        for bar, value in saved.items():
            if not isValid(bar):
                continue
            if bar.value() != value:
                bar.setValue(value)
            if bar.value() < value:
                self._clamped[bar] = value
            else:
                self._clamped.pop(bar, None)

    @staticmethod
    def _selection(focus):
        if isinstance(focus, QLineEdit) and focus.hasSelectedText():
            position = focus.cursorPosition()
            anchor = focus.selectionEnd() if position == focus.selectionStart() else focus.selectionStart()
            return anchor, position
        return None

    def _restore_focus(self, focus, selection):
        if self._parked is not None:
            target, saved = self._parked
            prior = target()
            if prior is None or not isValid(prior):
                self._parked = None
            elif prior.isVisible():
                focus, selection, self._parked = prior, saved, None
        if (focus is None or not isValid(focus)
                or not (self.page.isAncestorOf(focus) or self.owns_window(focus.window()))):
            return
        if focus.isVisible() and focus.isEnabled():
            if not focus.hasFocus():
                focus.setFocus(Qt.FocusReason.OtherFocusReason)
            if selection and self._selection(focus) != selection:
                anchor, position = selection
                focus.setSelection(anchor, position - anchor)
        elif self._parked is None:
            self._parked = ref(focus), selection

    @contextmanager
    def transition(self, *, keep_position=True):
        """A resize from a profile is not a zoom, a seek, a mouse edit or a save."""
        if self.changing:
            yield
            return
        page = self.page
        focus, scroll = QApplication.focusWidget(), self._remember_scroll()
        selection = self._selection(focus)
        timeline = page.timeline
        # A late observation of the same paused frame must not centre a
        # manually browsed view. Play and explicit navigation release this hold.
        if (keep_position and timeline._view_mode == 'manual' and getattr(page.video, '_paused', True)
                and not getattr(timeline, '_manual_view_hold', False)
                and timeline.visible_start_ms != timeline.playhead_ms - round(timeline.visible_duration_ms / 2)):
            timeline.hold_manual_view()
        timeline._workspace_resizing = True
        self._settled.stop()
        editor = getattr(timeline, '_inline_editor', None)
        if editor is not None:
            editor.setProperty('workspaceChange', True)
        self.changing = True
        self.owner._busy += 1
        try:
            from ..design.transitions import stop_panel_motion
            for panel in self.owner.panels.values():
                stop_panel_motion(panel)
            yield
        finally:
            try:
                self._restore_scroll(scroll)
                self._restore_focus(focus, selection)
            finally:
                self.owner._busy -= 1
                self.changing = False
                self._settled.start()
                if editor is not None and isValid(editor):
                    editor.setProperty('workspaceChange', False)

    def _finish_resize(self):
        # The splitter can post a LayoutRequest for the restored row.
        # Flush only its layout, never pump input or the entire event queue.
        page = self.page
        if not page._close_requested:
            page.timeline_host.layout().activate()
            page.timeline._workspace_resizing = False

    def restore_tabs(self):
        layout, page = self.owner.layout, self.page
        if layout.source and 'list' in self.owner.open:
            index = SOURCE_PAGES.index(layout.source)
            if page.source_tabs.currentIndex() != index:
                page.source_tabs.setCurrentIndex(index)
        if layout.tool and 'tools' in self.owner.open:
            from .tool_panel_pages import page_index
            index = page_index(layout.tool)
            if 0 <= index < page.context_drawer.count():
                page._picked_tool_page = page._last_context_tab = index
                page.context_drawer.setCurrentIndex(index)
                if layout.tool == 'highlight' and layout.clip_tool:
                    # Pick the existing tab, never start analysis or change the candidate list.
                    page._highlight_surface.set_tool(layout.clip_tool)

    def actual(self):
        from .studio_context_tabs import context_tab_state
        owner, page = self.owner, self.page
        if self.only:
            return self.normal['layout']
        owner._read_sizes()
        index = page.source_tabs.currentIndex()
        tool = context_tab_state(page.context_drawer.currentIndex())['context_tab_id']
        clips = getattr(page._highlight_surface, 'clips_tab_button', None) if tool == 'highlight' else None
        return self.panels.capture(self.preview.capture(owner.layout.moved(
            closed=frozenset(set(PANELS) - owner.open),
            source=SOURCE_PAGES[index] if 0 <= index < len(SOURCE_PAGES) else '',
            tool=tool, clip_tool=('clips' if clips.isChecked() else 'rough') if clips is not None else '')))

    def _splitters(self):
        page = self.page
        return page.workspace_splitter, page.upper_splitter, page.lower_splitter

    def size_upper_row(self, *, moving=False):
        """A single inspector must not cap the width of the whole vertical splitter.

        Only the upper row can lose its middle slot. Restore limits before
        moving a panel so its own window remembers the normal dock width.
        """
        owner = self.owner
        fill = set()
        if self.preview.outside and not moving:
            visible = [box for name, box in owner.panels.items()
                       if owner.arranged[name] in ('left', 'right') and not box.isHidden()]
            if len(visible) == 1:
                fill.add(visible[0])
                if owner.together() and owner.group is not None:
                    fill.add(owner.group)
        changed = False
        for box in self._row_limits.keys() - fill:
            box.setMaximumWidth(self._row_limits.pop(box))
            changed = True
        for box in fill:
            if box.maximumWidth() < 16777215:
                self._row_limits[box] = box.maximumWidth()
                box.setMaximumWidth(16777215)
                changed = True
        if changed and not moving:
            self.page.upper_splitter.refresh()
            self.page.workspace_splitter.refresh()
            self.page.workspace_host.layout().activate()

    def maximize(self, name):
        owner, page = self.owner, self.page
        if name in PANELS and self.widget(name).isHidden() and self.only != name:
            self.restore()
            owner.show(name)
        with self.transition():
            if self.only == name:
                self.restore()
                return True
            self.restore()
            if owner._settle.isActive():
                owner._settle.stop()
                owner._remember()
            owner._lower.stop()
            owner._reopened.stop()
            self.normal = dict(layout=self.actual(), sizes=[s.sizes() for s in self._splitters()],
                               fields=page._project_layout_fields())
            self.only = name
            if name == 'preview' and self.preview.outside:
                self.preview.fullscreen(True)
            elif name in owner.layout.floating:
                self.panels.windows[name].showMaximized()
            else:
                target = self.widget(name)
                row = target.parentWidget()
                if row is owner.group:
                    owner.group.tabs.hide()
                    row = row.parentWidget()
                for box in (target, owner.group if owner.together() and name in PANELS else None):
                    if box is not None and box.maximumWidth() < 16777215:
                        self._width_limits[box] = box.maximumWidth()
                        box.setMaximumWidth(16777215)
                for splitter in owner.splitters.values():
                    splitter.setVisible(splitter is row)
                    if splitter is row:
                        for i in range(splitter.count()):
                            box = splitter.widget(i)
                            box.setVisible(box is target or box.isAncestorOf(target))
            owner._tell()
        return True

    def restore(self):
        if not self.only:
            return False
        with self.transition():
            name, self.only = self.only, ''
            normal, self.normal = self.normal, None
            if name == 'preview' and self.preview.outside:
                self.preview.fullscreen(False)
            elif name in self.owner.layout.floating:
                self.panels.windows[name].showNormal()
            else:
                for widget, limit in self._width_limits.items():
                    widget.setMaximumWidth(limit)
                self._width_limits.clear()
                owner = self.owner
                if owner.group is not None:
                    owner.group.tabs.show()
                self.page.center_splitter.setVisible(not self.preview.outside)
                self.page.timeline_host.show()
                self.page.lower_splitter.show()
                self.page.upper_splitter.show()
                owner._show_open()
                for splitter, sizes in zip(self._splitters(), normal['sizes']):
                    splitter.setSizes(sizes)
            self.owner._tell()
        return True

    def focus(self, name):
        page = self.page
        self._parked = None
        if self.only and self.only != name:
            self.restore()
        if name in PANELS and self.widget(name).isHidden():
            self.owner.show(name)
        if name == 'list':
            page.source_tabs.setCurrentWidget(page.cue_list_panel)
        target = {'list': page.cue_table, 'tools': page.context_panel,
                  'timeline': page.timeline, 'preview': page.video}[name]
        if name == 'tools':
            # QTabWidget forwards focus to its hidden tab bar. Studio uses
            # ToolTabSelector for the real, keyboard-accessible tab buttons.
            selector = page.context_tools
            selected = selector.group.button(page.context_drawer.currentIndex())
            if selected is not None and selected.isVisible() and selected.isEnabled():
                target = selected
            elif selector.isVisible():
                target = next((button for button in selector.buttons
                               if button.isVisible() and button.isEnabled()), target)
        if not target.isVisible():
            target = self.widget(name)
        if target.window() != QApplication.activeWindow():
            target.window().raise_()
            target.window().activateWindow()
        target.setFocus(Qt.FocusReason.ShortcutFocusReason)
        return True

    def project_changed(self):
        self.restore()
        self._parked = None
        self._clamped.clear()
