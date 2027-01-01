"""Two direct choices on the existing layout owner. No separate settings or project state."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QToolButton

from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text
from .studio_context_tabs import CONTEXT_TAB_IDS
from .workspace_store import PROFESSIONAL_MODE, SUBTITLE_MODE


class ModeSwitch(QFrame):
    """The menu keeps the full names. The two buttons are always a single click away."""

    def __init__(self, page, owner):
        super().__init__(page.studio_toolbar)
        self.owner = owner
        self.setObjectName('workspaceModes')
        self.setProperty('workspaceControl', True)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.minimal = None
        self._compact = None
        self.buttons = {}
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        for key, label, full, icon in (
            (SUBTITLE_MODE, '极简字幕', '极简字幕模式', 'fa5s.closed-captioning'),
            (PROFESSIONAL_MODE, '专业剪辑', '专业剪辑模式', 'fa5s.sliders-h'),
        ):
            button = QToolButton(self)
            button.setObjectName('workspaceModeButton')
            button.setProperty('workspaceControl', True)
            button.setFocusPolicy(Qt.TabFocus)  # clicking must not commit an inline edit
            button.setCursor(Qt.PointingHandCursor)
            button.setCheckable(True)
            button.setIconSize(QSize(16, 16))
            bind_text(button, label)
            bind_text(button, full, property='accessibleName')
            bind_text(button, full, property='toolTip')
            install_themed_icon(button, icon, 'primary')
            button.clicked.connect(lambda _on=False, key=key: self.pick(key))
            self.buttons[key] = button
            row.addWidget(button)
        self.refresh_theme_palette()
        self.fit(page.width())
        self.hide()
        # Resolving the media may return space after the first fit. Wait
        # until the navigation group has recomputed its own size hint.
        self._refit = QTimer(self, singleShot=True, interval=0)
        self._refit.timeout.connect(page._sync_navigation_chrome)
        page.relink_button.installEventFilter(self)
        page.studio_link_capsule.installEventFilter(self)

    def eventFilter(self, target, event):
        if event.type() in (QEvent.HideToParent, QEvent.ShowToParent) and not self.isHidden():
            self._refit.start()
        return super().eventFilter(target, event)

    def fit(self, width):
        compact = width < 1200
        if compact != self._compact:
            self._compact = compact
            for button in self.buttons.values():
                button.setToolButtonStyle(Qt.ToolButtonIconOnly if compact else Qt.ToolButtonTextOnly)
            self.updateGeometry()

    def refresh_theme_palette(self):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        from ..design.typography import emphasis_qss
        t = theme_definition(theme_key())
        self.setStyleSheet(emphasis_qss(f"""
            QFrame#workspaceModes {{ background: {t.control_background}; border: 1px solid {t.border};
                border-radius: 11px; }}
            QToolButton#workspaceModeButton {{ color: {t.text_secondary}; background: transparent;
                border: 1px solid transparent; border-radius: 8px; padding: 4px 9px; font-weight: 600; }}
            QToolButton#workspaceModeButton:hover {{ color: {t.text}; background: {t.selected}; }}
            QToolButton#workspaceModeButton:checked {{ background: {t.accent_soft}; color: {t.accent_text};
                font-weight: 700; }}
            QToolButton#workspaceModeButton:focus {{ border: 1px solid {t.accent}; }}
        """))

    def pick(self, key):
        # The owner may decline a transition (IME, an unfinished drag, etc.).
        # In that case put the check back on the actual workspace.
        # Re-selecting the preset also brings closed panels back.
        self.owner.use(key)
        self.sync()

    def label_tools(self, *_args):
        page = self.owner.page
        if self.minimal and page.context_drawer.currentIndex() == CONTEXT_TAB_IDS.index('style'):
            bind_text(page.context_title, '字幕样式')
        else:
            bind_text(page.context_title, '工具面板')

    def sync(self):
        page = self.owner.page
        active = self.owner.store.active
        for key, button in self.buttons.items():
            button.setChecked(active == key)
        minimal = active == SUBTITLE_MODE
        if self.minimal == minimal:
            return
        self.minimal = page._minimal_workspace = minimal
        page.context_tools.focus_on(CONTEXT_TAB_IDS.index('style') if minimal else None)
        self.label_tools()
        for button, icon, highlight in (
            (page.studio_export_button, 'fa5s.file-export', minimal),
            (page.studio_render_button, 'fa5s.file-video', not minimal),
        ):
            emphasis = 'accent' if highlight else None
            if button.property('emphasis') != emphasis:
                button.setProperty('emphasis', emphasis)
                install_themed_icon(button, icon, 'on_accent' if highlight else 'primary')
                button.style().unpolish(button)
                button.style().polish(button)
                button.update()
        page._timeline_bar_fit.set_minimal(minimal)
        from .toolbar_more_menu import describe_picture_tools
        describe_picture_tools(page)
        page.preview_foot_bar.refit()
        if page.project is not None:
            page._sync_navigation_chrome()


def install_modes(page, owner):
    switch = page.workspace_modes = ModeSwitch(page, owner)
    bar = page.studio_toolbar.layout()
    bar.insertWidget(bar.indexOf(page.subtitle_tasks_button) + 1, switch)
    page._hub_toolbar_hidden.append(switch)
    owner.changed.connect(switch.sync)
    page.context_drawer.currentChanged.connect(switch.label_tools)
    switch.sync()
